// JSON estricto para configuración y parrilla (FASE 4b).
//
// DOM propio sin dependencias: null, bool, entero, real, texto, array y
// objeto (con orden de inserción, como los dict de Python). Acepta UTF-8
// con escapes \uXXXX (incluidos pares sustitutos) y números JSON estándar;
// rechaza NaN/Infinity, comas finales, comillas simples y comentarios, como
// hace json de Python en modo estricto.
//
// Intercambio con Python: volcado a una secuencia de tokens tipados
// (srb_json_dump_tokens) y reconstrucción + serialización desde tokens
// (srb_json_build_serialize), evitando recorrer el DOM por ctypes.
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

#if defined(_WIN32)
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {

struct JValue {
    enum Type : uint8_t { Null, Bool, Int, Real, Str, Arr, Obj } type = Null;
    bool b = false;
    int64_t i = 0;
    double d = 0.0;
    std::string s;
    std::vector<JValue> items;
    std::vector<std::pair<std::string, JValue>> members;
};

struct Parser {
    const char* p;
    const char* end;
    const char* begin;
    std::string err;

    bool fail(const char* msg) {
        if (err.empty()) {
            char where[48];
            std::snprintf(where, sizeof(where), " (byte %ld)", static_cast<long>(p - begin));
            err = msg;
            err += where;
        }
        return false;
    }
    void ws() {
        while (p < end && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) ++p;
    }
    bool literal(const char* word) {
        const size_t n = std::strlen(word);
        if (static_cast<size_t>(end - p) < n || std::memcmp(p, word, n) != 0) return false;
        p += n;
        return true;
    }
    bool parse(JValue& v) {
        ws();
        if (p >= end) return fail("JSON inesperadamente vacío");
        switch (*p) {
            case 'n': if (literal("null")) { v.type = JValue::Null; return true; } break;
            case 't': if (literal("true")) { v.type = JValue::Bool; v.b = true; return true; } break;
            case 'f': if (literal("false")) { v.type = JValue::Bool; v.b = false; return true; } break;
            case '"': return parse_string(v);
            case '[': return parse_array(v);
            case '{': return parse_object(v);
            default: return parse_number(v);
        }
        return fail("valor JSON no reconocido");
    }
    bool parse_string(JValue& v) {
        v.type = JValue::Str;
        return raw_string(v.s);
    }
    bool hex4(uint32_t& out) {
        if (end - p < 4) return fail("escape \\u incompleto");
        out = 0;
        for (int k = 0; k < 4; ++k) {
            char c = *p++;
            out <<= 4;
            if (c >= '0' && c <= '9') out |= static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') out |= static_cast<uint32_t>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') out |= static_cast<uint32_t>(c - 'A' + 10);
            else return fail("escape \\u con dígitos no hex");
        }
        return true;
    }
    void utf8(std::string& out, uint32_t cp) {
        if (cp < 0x80) {
            out += static_cast<char>(cp);
        } else if (cp < 0x800) {
            out += static_cast<char>(0xC0 | (cp >> 6));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            out += static_cast<char>(0xE0 | (cp >> 12));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (cp >> 18));
            out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        }
    }
    bool raw_string(std::string& out) {
        ++p;  // comilla inicial
        out.clear();
        while (p < end) {
            char c = *p++;
            if (c == '"') return true;
            if (c == '\\') {
                if (p >= end) return fail("escape al final del texto");
                char e = *p++;
                switch (e) {
                    case '"': out += '"'; break;
                    case '\\': out += '\\'; break;
                    case '/': out += '/'; break;
                    case 'b': out += '\b'; break;
                    case 'f': out += '\f'; break;
                    case 'n': out += '\n'; break;
                    case 'r': out += '\r'; break;
                    case 't': out += '\t'; break;
                    case 'u': {
                        uint32_t cp;
                        if (!hex4(cp)) return false;
                        if (cp >= 0xD800 && cp <= 0xDBFF) {
                            if (end - p < 2 || p[0] != '\\' || p[1] != 'u')
                                return fail("sustituto alto sin pareja");
                            p += 2;
                            uint32_t lo;
                            if (!hex4(lo)) return false;
                            if (lo < 0xDC00 || lo > 0xDFFF)
                                return fail("pareja sustituta inválida");
                            cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                        } else if (cp >= 0xDC00 && cp <= 0xDFFF) {
                            return fail("sustituto bajo sin pareja");
                        }
                        utf8(out, cp);
                        break;
                    }
                    default: return fail("escape no reconocido");
                }
            } else if (static_cast<unsigned char>(c) < 0x20) {
                return fail("control sin escapar en texto");
            } else {
                out += c;
            }
        }
        return fail("texto sin cerrar");
    }
    bool parse_number(JValue& v) {
        const char* start = p;
        if (p < end && *p == '-') ++p;
        if (p >= end) return fail("número incompleto");
        if (*p == '0') {
            ++p;
        } else if (*p >= '1' && *p <= '9') {
            while (p < end && *p >= '0' && *p <= '9') ++p;
        } else {
            return fail("número mal formado");
        }
        bool is_real = false;
        if (p < end && *p == '.') {
            is_real = true;
            ++p;
            if (p >= end || *p < '0' || *p > '9') return fail("decimal sin dígitos");
            while (p < end && *p >= '0' && *p <= '9') ++p;
        }
        if (p < end && (*p == 'e' || *p == 'E')) {
            is_real = true;
            ++p;
            if (p < end && (*p == '+' || *p == '-')) ++p;
            if (p >= end || *p < '0' || *p > '9') return fail("exponente sin dígitos");
            while (p < end && *p >= '0' && *p <= '9') ++p;
        }
        std::string text(start, p);
        if (is_real) {
            v.type = JValue::Real;
            v.d = std::strtod(text.c_str(), nullptr);
        } else {
            errno = 0;
            char* tail = nullptr;
            long long val = std::strtoll(text.c_str(), &tail, 10);
            if (errno == ERANGE) {  // entero enorme: como Python, pero vía double
                v.type = JValue::Real;
                v.d = std::strtod(text.c_str(), nullptr);
            } else {
                v.type = JValue::Int;
                v.i = static_cast<int64_t>(val);
            }
        }
        return true;
    }
    bool parse_array(JValue& v) {
        v.type = JValue::Arr;
        ++p;
        ws();
        if (p < end && *p == ']') { ++p; return true; }
        while (true) {
            JValue item;
            if (!parse(item)) return false;
            v.items.push_back(std::move(item));
            ws();
            if (p >= end) return fail("array sin cerrar");
            if (*p == ',') { ++p; continue; }
            if (*p == ']') { ++p; return true; }
            return fail("se esperaba , o ] en array");
        }
    }
    bool parse_object(JValue& v) {
        v.type = JValue::Obj;
        ++p;
        ws();
        if (p < end && *p == '}') { ++p; return true; }
        while (true) {
            ws();
            if (p >= end || *p != '"') return fail("clave de objeto sin comillas");
            std::string key;
            if (!raw_string(key)) return false;
            ws();
            if (p >= end || *p != ':') return fail("se esperaba : en objeto");
            ++p;
            JValue val;
            if (!parse(val)) return false;
            v.members.emplace_back(std::move(key), std::move(val));
            ws();
            if (p >= end) return fail("objeto sin cerrar");
            if (*p == ',') { ++p; continue; }
            if (*p == '}') { ++p; return true; }
            return fail("se esperaba , o } en objeto");
        }
    }
};

// Menor número de dígitos significativos que re-lee el mismo double,
// formateado como el repr de Python: fijo si -4 < decpt <= 16, científico
// si no, siempre con punto o exponente.
void format_real(std::string& out, double v) {
    char buf[40];
    int prec = 1;
    for (; ; ++prec) {
        std::snprintf(buf, sizeof(buf), "%.*g", prec, v);
        if (std::strtod(buf, nullptr) == v || prec == 17) break;
    }
    char ebuf[48];
    std::snprintf(ebuf, sizeof(ebuf), "%.*e", prec - 1, v);
    bool neg = ebuf[0] == '-';
    const char* mant = ebuf + (neg ? 1 : 0);
    std::string digits;
    int exp10 = 0;
    for (const char* q = mant; *q; ++q) {
        if (*q == 'e' || *q == 'E') {
            exp10 = std::atoi(q + 1);
            break;
        }
        if (*q >= '0' && *q <= '9') digits += *q;
    }
    const int decpt = exp10 + 1;
    const int p = static_cast<int>(digits.size());
    if (neg) out += '-';
    if (decpt > -4 && decpt <= 16) {
        if (decpt >= p) {
            out += digits;
            out.append(static_cast<size_t>(decpt - p), '0');
            out += ".0";
        } else if (decpt > 0) {
            out += digits.substr(0, static_cast<size_t>(decpt));
            out += '.';
            out += digits.substr(static_cast<size_t>(decpt));
        } else {
            out += "0.";
            out.append(static_cast<size_t>(-decpt), '0');
            out += digits;
        }
    } else {
        out += digits[0];
        if (p > 1) {
            out += '.';
            out += digits.substr(1);
        }
        char eexp[8];
        std::snprintf(eexp, sizeof(eexp), "e%+03d", exp10);
        out += eexp;
    }
}

void escape_into(std::string& out, const std::string& s) {
    out += '"';
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else {
                    out += static_cast<char>(c);
                }
        }
    }
    out += '"';
}

void serialize_into(std::string& out, const JValue& v, int indent, int level) {
    auto newline = [&out](int indent, int level) {
        out += '\n';
        out.append(static_cast<size_t>(indent * (level + 1)), ' ');
    };
    auto close_line = [&out](int indent, int level) {
        out += '\n';
        out.append(static_cast<size_t>(indent * level), ' ');
    };
    switch (v.type) {
        case JValue::Null: out += "null"; break;
        case JValue::Bool: out += v.b ? "true" : "false"; break;
        case JValue::Int: {
            char buf[24];
            std::snprintf(buf, sizeof(buf), "%lld", static_cast<long long>(v.i));
            out += buf;
            break;
        }
        case JValue::Real: format_real(out, v.d); break;
        case JValue::Str: escape_into(out, v.s); break;
        case JValue::Arr:
            if (v.items.empty()) { out += "[]"; break; }
            out += '[';
            for (size_t k = 0; k < v.items.size(); ++k) {
                if (k) out += ',';
                if (indent) newline(indent, level);
                serialize_into(out, v.items[k], indent, level + 1);
            }
            if (indent) close_line(indent, level);
            out += ']';
            break;
        case JValue::Obj:
            if (v.members.empty()) { out += "{}"; break; }
            out += '{';
            for (size_t k = 0; k < v.members.size(); ++k) {
                if (k) out += ',';
                if (indent) newline(indent, level);
                escape_into(out, v.members[k].first);
                out += ':';
                if (indent) out += ' ';
                serialize_into(out, v.members[k].second, indent, level + 1);
            }
            if (indent) close_line(indent, level);
            out += '}';
            break;
    }
}

// Tokens: un int32 de tipo seguido de su carga.
//   0 null, 1 bool(int32), 2 entero(int64), 3 real(double),
//   4 texto(int32 len + bytes), 5 abrir array, 6 cerrar array,
//   7 abrir objeto, 8 clave(int32 len + bytes), 9 cerrar objeto.
bool dump_tokens(const JValue& v, std::vector<uint8_t>& out) {
    auto put32 = [&out](int32_t x) {
        for (int k = 0; k < 4; ++k) out.push_back(static_cast<uint8_t>((x >> (8 * k)) & 0xFF));
    };
    auto put64 = [&out](int64_t x) {
        for (int k = 0; k < 8; ++k) out.push_back(static_cast<uint8_t>((x >> (8 * k)) & 0xFF));
    };
    switch (v.type) {
        case JValue::Null: put32(0); return true;
        case JValue::Bool: put32(1); put32(v.b ? 1 : 0); return true;
        case JValue::Int: put32(2); put64(v.i); return true;
        case JValue::Real: {
            put32(3);
            int64_t bits;
            std::memcpy(&bits, &v.d, 8);
            put64(bits);
            return true;
        }
        case JValue::Str:
            put32(4);
            put32(static_cast<int32_t>(v.s.size()));
            out.insert(out.end(), v.s.begin(), v.s.end());
            return true;
        case JValue::Arr:
            put32(5);
            for (const JValue& item : v.items) if (!dump_tokens(item, out)) return false;
            put32(6);
            return true;
        case JValue::Obj:
            put32(7);
            for (const auto& kv : v.members) {
                put32(8);
                put32(static_cast<int32_t>(kv.first.size()));
                out.insert(out.end(), kv.first.begin(), kv.first.end());
                if (!dump_tokens(kv.second, out)) return false;
            }
            put32(9);
            return true;
    }
    return false;
}

struct TokenReader {
    const uint8_t* p;
    const uint8_t* end;
    bool fail() { return false; }
    bool take32(int32_t& x) {
        if (end - p < 4) return fail();
        x = 0;
        for (int k = 0; k < 4; ++k) x |= static_cast<int32_t>(p[k]) << (8 * k);
        p += 4;
        return true;
    }
    bool take64(int64_t& x) {
        if (end - p < 8) return fail();
        x = 0;
        for (int k = 0; k < 8; ++k) x |= static_cast<int64_t>(p[k]) << (8 * k);
        p += 8;
        return true;
    }
    bool value(JValue& v, int32_t depth) {
        if (depth > 512) return fail();
        int32_t tag;
        if (!take32(tag)) return fail();
        switch (tag) {
            case 0: v.type = JValue::Null; return true;
            case 1: {
                int32_t b;
                if (!take32(b)) return fail();
                v.type = JValue::Bool;
                v.b = b != 0;
                return true;
            }
            case 2: {
                int64_t i;
                if (!take64(i)) return fail();
                v.type = JValue::Int;
                v.i = i;
                return true;
            }
            case 3: {
                int64_t bits;
                if (!take64(bits)) return fail();
                v.type = JValue::Real;
                std::memcpy(&v.d, &bits, 8);
                return true;
            }
            case 4: {
                int32_t len;
                if (!take32(len) || len < 0 || end - p < len) return fail();
                v.type = JValue::Str;
                v.s.assign(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
                p += len;
                return true;
            }
            case 5: {
                v.type = JValue::Arr;
                while (true) {
                    if (p >= end) return fail();
                    const uint8_t* peek = p;
                    int32_t t;
                    if (!take32(t)) return fail();
                    if (t == 6) return true;
                    p = peek;
                    JValue item;
                    if (!value(item, depth + 1)) return fail();
                    v.items.push_back(std::move(item));
                }
            }
            case 7: {
                v.type = JValue::Obj;
                while (true) {
                    if (p >= end) return fail();
                    const uint8_t* peek = p;
                    int32_t t;
                    if (!take32(t)) return fail();
                    if (t == 9) return true;
                    if (t != 8) return fail();
                    int32_t len;
                    if (!take32(len) || len < 0 || end - p < len) return fail();
                    std::string key(reinterpret_cast<const char*>(p), static_cast<size_t>(len));
                    p += len;
                    JValue val;
                    if (!value(val, depth + 1)) return fail();
                    v.members.emplace_back(std::move(key), std::move(val));
                }
            }
            default: return fail();
        }
    }
};

}  // namespace

extern "C" SRB_EXPORT void* srb_json_parse(const char* text, size_t len,
                                           char* err, size_t err_size) {
    Parser parser{text, text + len, text, {}};
    auto* root = new (std::nothrow) JValue();
    if (!root) return nullptr;
    if (!parser.parse(*root)) {
        if (err && err_size) std::snprintf(err, err_size, "%s", parser.err.c_str());
        delete root;
        return nullptr;
    }
    parser.ws();
    if (parser.p != parser.end) {
        if (err && err_size) std::snprintf(err, err_size, "%s", "contenido tras el valor JSON");
        delete root;
        return nullptr;
    }
    return root;
}

extern "C" SRB_EXPORT void srb_json_free(void* doc) {
    delete static_cast<JValue*>(doc);
}

extern "C" SRB_EXPORT int64_t srb_json_dump_tokens(const void* doc, uint8_t* out,
                                                   int64_t capacity) {
    if (!doc) return -1;
    std::vector<uint8_t> tokens;
    if (!dump_tokens(*static_cast<const JValue*>(doc), tokens)) return -1;
    if (static_cast<int64_t>(tokens.size()) > capacity) {
        return -static_cast<int64_t>(tokens.size()) - 1;
    }
    if (!tokens.empty()) std::memcpy(out, tokens.data(), tokens.size());
    return static_cast<int64_t>(tokens.size());
}

extern "C" SRB_EXPORT int64_t srb_json_serialize_tokens(const uint8_t* tokens, size_t len,
                                                        char* out, int64_t capacity,
                                                        int32_t indent) {
    TokenReader reader{tokens, tokens + len};
    JValue root;
    if (!reader.value(root, 0) || reader.p != reader.end) return -1;
    std::string text;
    serialize_into(text, root, indent, 0);
    if (static_cast<int64_t>(text.size()) > capacity) {
        return -static_cast<int64_t>(text.size()) - 1;
    }
    if (!text.empty()) std::memcpy(out, text.data(), text.size());
    return static_cast<int64_t>(text.size());
}
