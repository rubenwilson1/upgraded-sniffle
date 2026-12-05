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

#include "json_internal.h"

using namespace srbjson;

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
