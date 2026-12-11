// Servidor TLS directo de audio remoto (puerto de DirectAudioServer de
// remote_transport.py). Protocolo: paquetes con prefijo de longitud de 2
// bytes big-endian (máx. 4000). El cliente envía un paquete JSON
// {"user","password","bitrate"}; el servidor responde "OK" o "ERR" y, si la
// autenticación pasa, envía los paquetes Opus publicados para ese bitrate.
//
// TLS en Windows; en Linux queda un stub que compila para CI
// (el servidor real solo corre en Windows). La validación de credenciales
// vive fuera: AuthFn decide usuario, contraseña y bitrate.

#include "direct_byte_transport.h"
#if defined(_WIN32) && defined(SRB_ORIGIN_MEMORY_TLS)
#include "direct_tls_memory.h"
#endif

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <wincrypt.h>
#include <ncrypt.h>
#define SECURITY_WIN32
#include <security.h>
#include <schannel.h>
// SDK antiguos (runner de CI) no definen SCH_NO_AUTO_CRED_UPDATE.
#ifndef SCH_NO_AUTO_CRED_UPDATE
#define SCH_NO_AUTO_CRED_UPDATE 0x00000100
#endif
#pragma comment(lib, "ws2_32.lib")
#pragma comment(lib, "secur32.lib")
#pragma comment(lib, "crypt32.lib")
#pragma comment(lib, "ncrypt.lib")
#endif

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

// Cadena de hora (chain_clock.cpp, misma biblioteca): el servidor
// intercala su mensaje de hora entre los paquetes de audio de cada
// cliente que la pide ("srb_clock_v1": true en el saludo), como
// _send_pending de remote_transport.py.
extern "C" int srb_chain_clock_packet(uint8_t* out, int cap);

namespace {

constexpr std::size_t kMaxPacket = 4000;
// Intervalo entre mensajes de hora, como remote_transport.py (5 s).
constexpr unsigned long long kClockIntervalMs = 5000;
constexpr std::size_t kMaxPending = 8;  // como queue.Queue(maxsize=8)

// 1 permitir, 0 rechazar. bitrate llega tal cual lo pidió el cliente.
typedef int (*SrbDsAuthFn)(const char* user, const char* password,
                           int bitrate, void* user_data);

bool ds_valid_bitrate(int rate) {
    return rate >= 6000 && rate <= 512000 && rate % 1000 == 0;
}

// JSON mínimo para el token del cliente (lo genera nuestro propio receptor,
// request_token de remote_transport.py): extractor tolerante, sin escapes
// raros más allá de los habituales.
bool ds_json_string(const std::string& doc, const char* key, std::string* out) {
    const std::string needle = std::string("\"") + key + "\"";
    std::size_t p = doc.find(needle);
    if (p == std::string::npos) return false;
    p = doc.find(':', p + needle.size());
    if (p == std::string::npos) return false;
    p = doc.find('"', p + 1);
    if (p == std::string::npos) return false;
    std::string value;
    for (std::size_t i = p + 1; i < doc.size(); ++i) {
        const char c = doc[i];
        if (c == '\\' && i + 1 < doc.size()) {
            const char e = doc[++i];
            switch (e) {
                case 'n': value.push_back('\n'); break;
                case 't': value.push_back('\t'); break;
                case 'r': value.push_back('\r'); break;
                case 'b': value.push_back('\b'); break;
                case 'f': value.push_back('\f'); break;
                default: value.push_back(e); break;
            }
        } else if (c == '"') {
            *out = value;
            return true;
        } else {
            value.push_back(c);
        }
    }
    return false;
}

bool ds_json_int(const std::string& doc, const char* key, int* out) {
    const std::string needle = std::string("\"") + key + "\"";
    std::size_t p = doc.find(needle);
    if (p == std::string::npos) return false;
    p = doc.find(':', p + needle.size());
    if (p == std::string::npos) return false;
    ++p;
    while (p < doc.size() && (doc[p] == ' ' || doc[p] == '\t')) ++p;
    if (p >= doc.size() || (doc[p] != '-' && (doc[p] < '0' || doc[p] > '9')))
        return false;
    try {
        *out = std::stoi(doc.substr(p));
        return true;
    } catch (...) {
        return false;
    }
}

// Booleano JSON tolerante: solo true/false literales; ausencia no es error.
bool ds_json_bool(const std::string& doc, const char* key, bool* out) {
    const std::string needle = std::string("\"") + key + "\"";
    std::size_t p = doc.find(needle);
    if (p == std::string::npos) return false;
    p = doc.find(':', p + needle.size());
    if (p == std::string::npos) return false;
    ++p;
    while (p < doc.size() && (doc[p] == ' ' || doc[p] == '\t')) ++p;
    if (doc.compare(p, 4, "true") == 0) {
        *out = true;
        return true;
    }
    if (doc.compare(p, 5, "false") == 0) {
        *out = false;
        return true;
    }
    return false;
}

}  // namespace

#ifdef _WIN32
namespace {

struct WsaInit {
    WsaInit() { WSADATA d; WSAStartup(MAKEWORD(2, 2), &d); }
    ~WsaInit() { WSACleanup(); }
};
WsaInit g_wsa;

#ifndef SRB_ORIGIN_MEMORY_TLS
// Primer bloque PEM con la etiqueta dada -> DER.
bool pem_block(const char* path, const char* label, std::vector<BYTE>* der) {
    FILE* f = nullptr;
    if (fopen_s(&f, path, "rb") != 0 || !f) return false;
    std::string text;
    char buf[1024];
    std::size_t n;
    while ((n = fread(buf, 1, sizeof(buf), f)) > 0) text.append(buf, n);
    fclose(f);
    const std::string begin = std::string("-----BEGIN ") + label + "-----";
    const std::string end = std::string("-----END ") + label + "-----";
    const std::size_t b = text.find(begin);
    const std::size_t e = text.find(end);
    if (b == std::string::npos || e == std::string::npos || e <= b) return false;
    std::string b64;
    for (char c : text.substr(b + begin.size(), e - b - begin.size()))
        if (c != '\r' && c != '\n' && c != ' ' && c != '\t') b64.push_back(c);
    DWORD size = 0;
    if (!CryptStringToBinaryA(b64.c_str(), 0, CRYPT_STRING_BASE64, nullptr,
                              &size, nullptr, nullptr))
        return false;
    der->resize(size);
    return CryptStringToBinaryA(b64.c_str(), 0, CRYPT_STRING_BASE64,
                                der->data(), &size, nullptr, nullptr) != 0;
}

// Certificado PEM + clave PKCS8 sin cifrar -> CERT_CONTEXT con clave NCrypt,
// listo para SCHANNEL_CRED (remote_identity.py genera EC P-256 en PKCS8).
PCCERT_CONTEXT load_cert_context(const char* cert_path, const char* key_path) {
    std::vector<BYTE> cert_der, key_der;
    if (!pem_block(cert_path, "CERTIFICATE", &cert_der) ||
        !pem_block(key_path, "PRIVATE KEY", &key_der)) return nullptr;
    PCCERT_CONTEXT ctx = CertCreateCertificateContext(
        X509_ASN_ENCODING, cert_der.data(), static_cast<DWORD>(cert_der.size()));
    if (!ctx) return nullptr;
    NCRYPT_PROV_HANDLE prov = 0;
    NCRYPT_KEY_HANDLE key = 0;
    SECURITY_STATUS result = NCryptOpenStorageProvider(&prov, MS_KEY_STORAGE_PROVIDER, 0);
    if (result == SEC_E_OK) {
        result = NCryptImportKey(prov, 0, NCRYPT_PKCS8_PRIVATE_KEY_BLOB, nullptr, &key,
                                key_der.data(), static_cast<DWORD>(key_der.size()), 0);
    }
    SecureZeroMemory(key_der.data(), key_der.size());
    if (result != SEC_E_OK) {
        std::fprintf(stderr, "Remote TLS: CNG key import 0x%08lx\n", static_cast<unsigned long>(result));
        if (prov) NCryptFreeObject(prov);
        CertFreeCertificateContext(ctx);
        return nullptr;
    }
    CERT_KEY_CONTEXT kc = {};
    kc.cbSize = sizeof(kc);
    kc.hNCryptKey = key;
    kc.dwKeySpec = CERT_NCRYPT_KEY_SPEC;
    if (!CertSetCertificateContextProperty(ctx, CERT_KEY_CONTEXT_PROP_ID, 0,
                                           &kc)) {
        NCryptFreeObject(key);
        NCryptFreeObject(prov);
        CertFreeCertificateContext(ctx);
        return nullptr;
    }
    return ctx;
}

// Socket TLS de un cliente: handshake AcceptSecurityContext y lectura /
// escritura de la corriente descifrada.
struct TlsSocket {
    SOCKET s = INVALID_SOCKET;
    CredHandle* cred = nullptr;
    CtxtHandle ctx = {};
    bool have_ctx = false;
    SecPkgContext_StreamSizes sizes = {};
    std::vector<char> plain;
    std::size_t plain_pos = 0;
    std::vector<char> enc;

    static int socket_read(void* owner, char* data, std::size_t size) {
        auto& self = *static_cast<TlsSocket*>(owner);
        return recv(self.s, data, static_cast<int>(size), 0);
    }

    static int socket_write(void* owner, const char* data, std::size_t size) {
        auto& self = *static_cast<TlsSocket*>(owner);
        return send(self.s, data, static_cast<int>(size), 0);
    }

    srb_direct::ByteTransport transport{this, socket_read, socket_write};

    bool send_all(const char* data, std::size_t len) {
        return transport.write_all(data, len);
    }

    bool recv_encrypted() {
        return transport.read_more(enc);
    }

    bool handshake() {
        const DWORD flags = ASC_REQ_STREAM | ASC_REQ_SEQUENCE_DETECT |
                            ASC_REQ_REPLAY_DETECT | ASC_REQ_CONFIDENTIALITY |
                            ASC_REQ_ALLOCATE_MEMORY;
        // The server awaits ClientHello before the first SSPI call.
        if (enc.empty() && !recv_encrypted()) return false;
        for (;;) {
            SecBuffer in_bufs[2] = {
                {static_cast<ULONG>(enc.size()), SECBUFFER_TOKEN, enc.data()},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc in_desc = {SECBUFFER_VERSION, 2, in_bufs};
            SecBuffer out_buf = {0, SECBUFFER_TOKEN, nullptr};
            SecBufferDesc out_desc = {SECBUFFER_VERSION, 1, &out_buf};
            DWORD attrs = 0;
            TimeStamp expiry;
            SECURITY_STATUS st = AcceptSecurityContext(
                cred, have_ctx ? &ctx : nullptr, &in_desc, flags,
                SECURITY_NATIVE_DREP, have_ctx ? nullptr : &ctx, &out_desc,
                &attrs, &expiry);
            if (st == SEC_E_OK || st == SEC_I_CONTINUE_NEEDED) have_ctx = true;
            if (in_bufs[1].BufferType == SECBUFFER_EXTRA) {
                enc.erase(enc.begin(),
                          enc.end() - static_cast<long>(in_bufs[1].cbBuffer));
            } else if (st != SEC_E_INCOMPLETE_MESSAGE) {
                enc.clear();
            }
            if (out_buf.pvBuffer) {
                bool ok = true;
                if (out_buf.cbBuffer)
                    ok = send_all(static_cast<const char*>(out_buf.pvBuffer),
                                  out_buf.cbBuffer);
                FreeContextBuffer(out_buf.pvBuffer);
                if (!ok) return false;
            }
            if (st == SEC_E_OK)
                return QueryContextAttributes(&ctx, SECPKG_ATTR_STREAM_SIZES,
                                              &sizes) == 0;
            if (st == SEC_I_CONTINUE_NEEDED || st == SEC_E_INCOMPLETE_MESSAGE) {
                if (!recv_encrypted()) return false;
                continue;
            }
            return false;
        }
    }

    // Descifra el siguiente record completo hacia `plain`.
    bool decrypt_more() {
        for (;;) {
            SecBuffer bufs[4] = {
                {static_cast<ULONG>(enc.size()), SECBUFFER_DATA, enc.data()},
                {0, SECBUFFER_EMPTY, nullptr},
                {0, SECBUFFER_EMPTY, nullptr},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc desc = {SECBUFFER_VERSION, 4, bufs};
            SECURITY_STATUS st = DecryptMessage(&ctx, &desc, 0, nullptr);
            if (st == SEC_E_INCOMPLETE_MESSAGE) {
                if (!recv_encrypted()) return false;
                continue;
            }
            if (st != SEC_E_OK) return false;
            plain.clear();
            plain_pos = 0;
            std::size_t extra = 0;
            for (const SecBuffer& b : bufs) {
                if (b.BufferType == SECBUFFER_DATA) {
                    const char* p = static_cast<const char*>(b.pvBuffer);
                    plain.insert(plain.end(), p, p + b.cbBuffer);
                } else if (b.BufferType == SECBUFFER_EXTRA) {
                    extra += b.cbBuffer;
                }
            }
            if (extra)
                enc.erase(enc.begin(), enc.end() - static_cast<long>(extra));
            else
                enc.clear();
            return true;
        }
    }

    bool read_exact(char* dst, std::size_t len) {
        while (len) {
            if (plain_pos >= plain.size()) {
                if (!decrypt_more()) return false;
                if (plain.empty()) continue;
            }
            const std::size_t avail = plain.size() - plain_pos;
            const std::size_t take = avail < len ? avail : len;
            std::memcpy(dst, plain.data() + plain_pos, take);
            plain_pos += take;
            dst += take;
            len -= take;
        }
        return true;
    }

    bool send_plain(const char* data, std::size_t len) {
        while (len) {
            const std::size_t chunk =
                len > sizes.cbMaximumMessage ? sizes.cbMaximumMessage : len;
            std::vector<char> buf(sizes.cbHeader + chunk + sizes.cbTrailer);
            std::memcpy(buf.data() + sizes.cbHeader, data, chunk);
            SecBuffer bufs[4] = {
                {sizes.cbHeader, SECBUFFER_STREAM_HEADER, buf.data()},
                {static_cast<ULONG>(chunk), SECBUFFER_DATA,
                 buf.data() + sizes.cbHeader},
                {sizes.cbTrailer, SECBUFFER_STREAM_TRAILER,
                 buf.data() + sizes.cbHeader + chunk},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc desc = {SECBUFFER_VERSION, 4, bufs};
            if (EncryptMessage(&ctx, 0, &desc, 0) != 0) return false;
            const std::size_t total =
                bufs[0].cbBuffer + bufs[1].cbBuffer + bufs[2].cbBuffer;
            if (!send_all(buf.data(), total)) return false;
            data += chunk;
            len -= chunk;
        }
        return true;
    }

    bool write_packet(const void* packet, std::size_t len) {
        if (!len || len > kMaxPacket) return false;
        const char header[2] = {static_cast<char>((len >> 8) & 0xff),
                                static_cast<char>(len & 0xff)};
        return send_plain(header, 2) &&
               send_plain(static_cast<const char*>(packet), len);
    }

    ~TlsSocket() { close(); }

    void close() {
        if (s != INVALID_SOCKET) {
            shutdown(s, SD_BOTH);
            closesocket(s);
            s = INVALID_SOCKET;
        }
        if (have_ctx) {
            DeleteSecurityContext(&ctx);
            have_ctx = false;
        }
    }
};

#else
struct TlsSocket {
    SOCKET s = INVALID_SOCKET;
    SSL_CTX* cred = nullptr;
    srb_direct::MemoryTls tls;

    static int socket_read(void* owner, char* data, std::size_t size) {
        return recv(static_cast<TlsSocket*>(owner)->s, data, static_cast<int>(size), 0);
    }
    static int socket_write(void* owner, const char* data, std::size_t size) {
        return send(static_cast<TlsSocket*>(owner)->s, data, static_cast<int>(size), 0);
    }
    srb_direct::ByteTransport transport{this, socket_read, socket_write};
    bool handshake() { return tls.handshake(cred, transport); }
    bool read_exact(char* dst, std::size_t len) { return tls.read_exact(dst, len); }
    bool write_packet(const void* packet, std::size_t len) {
        if (!len || len > kMaxPacket) return false;
        const char header[2] = {static_cast<char>((len >> 8) & 0xff),
                                static_cast<char>(len & 0xff)};
        return tls.write_all(header, 2) && tls.write_all(static_cast<const char*>(packet), len);
    }
    ~TlsSocket() {
        if (s != INVALID_SOCKET) {
            shutdown(s, SD_BOTH);
            closesocket(s);
        }
    }
};
#endif

}  // namespace
#endif  // _WIN32

namespace {

struct DirectServer {
    std::mutex mutex;
    SrbDsAuthFn auth = nullptr;
    void* auth_user = nullptr;
    std::atomic<bool> stopping{false};
    std::atomic<bool> running{false};
    std::thread listener_thread;
    int port = 0;
#ifdef _WIN32
    SOCKET listener = INVALID_SOCKET;
#ifdef SRB_ORIGIN_MEMORY_TLS
    srb_direct::Context cred;
#else
    CredHandle cred = {};
    bool have_cred = false;
    PCCERT_CONTEXT cert = nullptr;
#endif
    struct Client {
        TlsSocket tls;
        using Cancel = void (*)(void*);
        Cancel cancel_carrier = nullptr;
        bool (*carrier_stopping)(void*) = nullptr;
        bool external = false;
        std::atomic<int> rate{0};
        std::string name;
        bool clock_capable = false;
        std::thread thread;
        std::mutex mutex;
        std::condition_variable cv;
        std::deque<std::vector<unsigned char>> pending;
        std::atomic<bool> closed{false};
    };
    std::vector<std::unique_ptr<Client>> clients;
    std::condition_variable external_finished;
    std::size_t active_external = 0;

    ~DirectServer();
#endif
};

#ifdef _WIN32
void ds_client_close(DirectServer::Client* c) {
    {
        std::lock_guard<std::mutex> lock(c->mutex);
        if (c->closed.exchange(true)) return;
        if (c->cancel_carrier) c->cancel_carrier(c->tls.transport.carrier);
        if (c->tls.s != INVALID_SOCKET) shutdown(c->tls.s, SD_BOTH);
    }
    c->cv.notify_all();
}

// Hilo por cliente: handshake TLS, autenticación y envío de paquetes.
void ds_client_run(DirectServer* srv, DirectServer::Client* client) {
    TlsSocket& tls = client->tls;
    if (tls.s != INVALID_SOCKET) {
        int one = 1;
        setsockopt(tls.s, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<char*>(&one),
                   sizeof(one));
    }
    if (tls.handshake()) {
        char hdr[2];
        if (tls.read_exact(hdr, 2)) {
            const std::size_t size =
                (static_cast<unsigned char>(hdr[0]) << 8) |
                static_cast<unsigned char>(hdr[1]);
            std::string doc(size, '\0');
            if (size && size <= kMaxPacket && tls.read_exact(doc.data(), size)) {
                std::string user, password;
                int rate = 0;
                const bool pass =
                    ds_json_string(doc, "user", &user) &&
                    ds_json_string(doc, "password", &password) &&
                    ds_json_int(doc, "bitrate", &rate) &&
                    ds_valid_bitrate(rate) && srv->auth &&
                    srv->auth(user.c_str(), password.c_str(), rate,
                              srv->auth_user);
                if (pass) {
                    {
                        std::lock_guard<std::mutex> lock(client->mutex);
                        client->name = user;
                        bool wants_clock = false;
                        client->clock_capable = ds_json_bool(doc, "srb_clock_v1", &wants_clock) && wants_clock;
                        client->rate.store(rate);
                    }
                    if (tls.write_packet("OK", 2)) {
                        // Bucle de envío hasta cierre o fin del servidor
                        // (_send_pending de remote_transport.py): la hora
                        // propia cada 5 s al cliente que la pidió, haya o no
                        // audio pendiente, y luego el paquete de audio.
                        unsigned long long last_clock = 0;
                        for (;;) {
                            std::vector<unsigned char> packet;
                            {
                                std::unique_lock<std::mutex> lock(client->mutex);
                                client->cv.wait_for(lock,
                                    std::chrono::seconds(1), [&] {
                                    return client->closed ||
                                           !client->pending.empty();
                                });
                                if (client->closed || (client->carrier_stopping &&
                                    client->carrier_stopping(tls.transport.carrier))) break;
                                if (!client->pending.empty()) {
                                    packet.swap(client->pending.front());
                                    client->pending.pop_front();
                                }
                            }
                            if (client->clock_capable) {
                                const unsigned long long now_ms =
                                    GetTickCount64();
                                if (now_ms - last_clock >= kClockIntervalMs) {
                                    uint8_t clock_buf[24];
                                    const int clock_len =
                                        srb_chain_clock_packet(
                                            clock_buf, sizeof(clock_buf));
                                    if (clock_len > 0) {
                                        last_clock = now_ms;
                                        if (!tls.write_packet(
                                                clock_buf,
                                                static_cast<std::size_t>(
                                                    clock_len)))
                                            break;
                                    }
                                }
                            }
                            if (!packet.empty() &&
                                !tls.write_packet(packet.data(), packet.size()))
                                break;
                        }
                    }
                } else {
                    tls.write_packet("ERR", 3);
                }
            }
        }
    }
    ds_client_close(client);
}

void ds_listen_run(DirectServer* srv) {
    while (!srv->stopping) {
        fd_set readable;
        FD_ZERO(&readable);
        FD_SET(srv->listener, &readable);
        timeval timeout = {0, 200000};
        const int ready = select(0, &readable, nullptr, nullptr, &timeout);
        if (ready < 0) break;
        if (!ready || srv->stopping.load()) continue;
        SOCKET raw = accept(srv->listener, nullptr, nullptr);
        if (raw == INVALID_SOCKET) {
            if (WSAGetLastError() == WSAEWOULDBLOCK) continue;
            break;
        }
        u_long blocking = 0;
        if (ioctlsocket(raw, FIONBIO, &blocking) != 0) {
            closesocket(raw);
            continue;
        }
        auto client = std::make_unique<DirectServer::Client>();
        client->tls.s = raw;
#ifdef SRB_ORIGIN_MEMORY_TLS
        client->tls.cred = srv->cred.get();
#else
        client->tls.cred = &srv->cred;
#endif
        DirectServer::Client* ptr = client.get();
        {
            std::lock_guard<std::mutex> lock(srv->mutex);
            srv->clients.push_back(std::move(client));
            ptr->thread = std::thread(ds_client_run, srv, ptr);
        }
    }
    srv->running = false;
}
#endif  // _WIN32

#ifdef _WIN32
DirectServer::~DirectServer() {}
#endif

}  // namespace

extern "C" SRB_EXPORT int srb_ds_abi() { return 1; }

extern "C" SRB_EXPORT void* srb_ds_create(SrbDsAuthFn auth, void* user) {
    try {
        auto* srv = new DirectServer();
        srv->auth = auth;
        srv->auth_user = user;
        return srv;
    } catch (...) {
        return nullptr;
    }
}

extern "C" SRB_EXPORT int srb_ds_listen(void* h, const char* host, int port,
                                        const char* cert_path,
                                        const char* key_path) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || srv->running) return 0;
#ifdef _WIN32
#ifdef SRB_ORIGIN_MEMORY_TLS
    srv->cred = srb_direct::server_context(cert_path, key_path);
    if (!srv->cred) return 0;
#else
    srv->cert = load_cert_context(cert_path, key_path);
    if (!srv->cert) return 0;
    SCHANNEL_CRED sc = {};
    sc.dwVersion = SCHANNEL_CRED_VERSION;
    sc.cCreds = 1;
    sc.paCred = &srv->cert;
    sc.grbitEnabledProtocols = SP_PROT_TLS1_2_SERVER | SP_PROT_TLS1_3_SERVER;
    sc.dwFlags = SCH_NO_AUTO_CRED_UPDATE | SCH_CRED_NO_SYSTEM_MAPPER;
    const SECURITY_STATUS credentials = AcquireCredentialsHandleA(
        nullptr, UNISP_NAME_A, SECPKG_CRED_INBOUND, nullptr, &sc,
        nullptr, nullptr, &srv->cred, nullptr);
    if (credentials != SEC_E_OK) {
        std::fprintf(stderr, "Remote TLS: SChannel credentials 0x%08lx\n",
                     static_cast<unsigned long>(credentials));
        CertFreeCertificateContext(srv->cert);
        srv->cert = nullptr;
        return 0;
    }
    srv->have_cred = true;
#endif
    srv->listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (srv->listener == INVALID_SOCKET) return 0;
    sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons(static_cast<u_short>(port));
    if (!host || !*host || !std::strcmp(host, "0.0.0.0"))
        addr.sin_addr.s_addr = INADDR_ANY;
    else if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
        closesocket(srv->listener);
        srv->listener = INVALID_SOCKET;
        return 0;
    }
    int yes = 1;
    setsockopt(srv->listener, SOL_SOCKET, SO_REUSEADDR,
               reinterpret_cast<char*>(&yes), sizeof(yes));
    if (bind(srv->listener, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) ||
        listen(srv->listener, SOMAXCONN)) {
        closesocket(srv->listener);
        srv->listener = INVALID_SOCKET;
        return 0;
    }
    u_long nonblocking = 1;
    int bound_size = sizeof(addr);
    if (ioctlsocket(srv->listener, FIONBIO, &nonblocking) != 0 ||
        getsockname(srv->listener, reinterpret_cast<sockaddr*>(&addr), &bound_size) != 0) {
        closesocket(srv->listener);
        srv->listener = INVALID_SOCKET;
        return 0;
    }
    srv->stopping = false;
    srv->running = true;
    srv->port = ntohs(addr.sin_port);
    srv->listener_thread = std::thread(ds_listen_run, srv);
    return 1;
#else
    (void)host; (void)port; (void)cert_path; (void)key_path;
    return 0;
#endif
}

// Serve the same authenticated origin protocol over an established carrier.
// This runs on the caller's worker; cancel must be thread-safe and unblock
// read/write. The caller keeps the carrier alive until this call returns.
extern "C" SRB_EXPORT int srb_ds_serve_carrier(
    void* h, void* carrier, srb_direct::ByteTransport::Read read,
    srb_direct::ByteTransport::Write write, void (*cancel)(void*),
    bool (*stopping)(void*)) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || !carrier || !read || !write || !cancel || !stopping) return 0;
#ifdef _WIN32
    DirectServer::Client* ptr = nullptr;
    try {
        auto client = std::make_unique<DirectServer::Client>();
        client->tls.transport = {carrier, read, write};
        client->cancel_carrier = cancel;
        client->carrier_stopping = stopping;
        client->external = true;
        ptr = client.get();
        {
            std::lock_guard<std::mutex> lock(srv->mutex);
            if (!srv->running.load() || srv->stopping.load()) return 0;
#ifdef SRB_ORIGIN_MEMORY_TLS
            ptr->tls.cred = srv->cred.get();
#else
            ptr->tls.cred = &srv->cred;
#endif
            srv->clients.push_back(std::move(client));
            ++srv->active_external;
        }
    } catch (...) { return 0; }
    try { ds_client_run(srv, ptr); }
    catch (...) { ds_client_close(ptr); }
    {
        std::lock_guard<std::mutex> lock(srv->mutex);
        const auto it = std::find_if(srv->clients.begin(), srv->clients.end(),
            [ptr](const auto& client) { return client.get() == ptr; });
        if (it != srv->clients.end()) srv->clients.erase(it);
        --srv->active_external;
        srv->external_finished.notify_all();
    }
    return 1;
#else
    return 0;
#endif
}

extern "C" SRB_EXPORT int srb_ds_port(void* h) {
    auto* srv = static_cast<DirectServer*>(h);
    return srv ? srv->port : 0;
}

extern "C" SRB_EXPORT int srb_ds_publish(void* h, int rate,
                                         const unsigned char* packet,
                                         int len) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || !packet || len <= 0 || len > static_cast<int>(kMaxPacket))
        return 0;
    int delivered = 0;
#ifdef _WIN32
    std::lock_guard<std::mutex> lock(srv->mutex);
    // Limpieza perezosa de clientes cerrados.
    for (auto it = srv->clients.begin(); it != srv->clients.end();) {
        DirectServer::Client* c = it->get();
        if (!c->external && c->closed && c->thread.joinable()) c->thread.join();
        if (!c->external && c->closed)
            it = srv->clients.erase(it);
        else
            ++it;
    }
    for (auto& c : srv->clients) {
        if (!c->rate || c->rate != rate || c->closed) continue;
        {
            std::lock_guard<std::mutex> clock(c->mutex);
            if (c->pending.size() >= kMaxPending)
                c->pending.pop_front();  // descarta el más viejo, como la app
            c->pending.emplace_back(packet, packet + len);
        }
        c->cv.notify_one();
        ++delivered;
    }
#else
    (void)rate;
#endif
    return delivered;
}

extern "C" SRB_EXPORT int srb_ds_active(void* h, int* out, int cap) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || !out || cap <= 0) return 0;
    int count = 0;
#ifdef _WIN32
    std::lock_guard<std::mutex> lock(srv->mutex);
    for (auto& c : srv->clients) {
        if (!c->rate || c->closed) continue;
        bool seen = false;
        for (int i = 0; i < count; ++i)
            if (out[i] == c->rate) { seen = true; break; }
        if (!seen && count < cap) out[count++] = c->rate;
    }
#endif
    return count;
}

// JSON: [{"name":"locutor","kbps":128}, ...] para el diálogo de usuarios.
extern "C" SRB_EXPORT int64_t srb_ds_clients_json(void* h, char* out,
                                                  int64_t cap) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv) return 0;
    std::string doc = "[";
#ifdef _WIN32
    std::lock_guard<std::mutex> lock(srv->mutex);
    bool first = true;
    for (auto& c : srv->clients) {
        std::lock_guard<std::mutex> client_lock(c->mutex);
        if (!c->rate || c->closed) continue;
        if (!first) doc.push_back(',');
        first = false;
        doc += "{\"name\":\"";
        for (char ch : c->name) {
            if (ch == '"' || ch == '\\') doc.push_back('\\');
            doc.push_back(ch);
        }
        doc += "\",\"kbps\":" + std::to_string(c->rate / 1000) + "}";
    }
#endif
    doc.push_back(']');
    if (!out || cap <= 0) return -static_cast<int64_t>(doc.size() + 1);
    const int64_t n = static_cast<int64_t>(doc.size()) < cap - 1
                          ? static_cast<int64_t>(doc.size())
                          : cap - 1;
    std::memcpy(out, doc.data(), n);
    out[n] = '\0';
    return n;
}

extern "C" SRB_EXPORT int srb_ds_disconnect(void* h, const char* name,
                                            int maximum) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || !name) return 0;
    int count = 0;
#ifdef _WIN32
    std::lock_guard<std::mutex> lock(srv->mutex);
    for (auto& c : srv->clients) {
        {
            std::lock_guard<std::mutex> client_lock(c->mutex);
            if (c->closed || c->name != name) continue;
            if (maximum > 0 && c->rate <= maximum) continue;
        }
        ds_client_close(c.get());
        ++count;
    }
#else
    (void)maximum;
#endif
    return count;
}

extern "C" SRB_EXPORT void srb_ds_stop(void* h) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv || srv->stopping.exchange(true)) return;
#ifdef _WIN32
    if (srv->listener_thread.joinable()) srv->listener_thread.join();
    if (srv->listener != INVALID_SOCKET) {
        closesocket(srv->listener);
        srv->listener = INVALID_SOCKET;
    }
    {
        std::unique_lock<std::mutex> lock(srv->mutex);
        for (auto& c : srv->clients) ds_client_close(c.get());
        srv->external_finished.wait(lock, [srv] { return !srv->active_external; });
        for (auto& c : srv->clients) {
            if (c->thread.joinable()) c->thread.join();
        }
        srv->clients.clear();
    }
#ifdef SRB_ORIGIN_MEMORY_TLS
    srv->cred.reset();
#else
    if (srv->have_cred) {
        FreeCredentialsHandle(&srv->cred);
        srv->have_cred = false;
    }
    if (srv->cert) {
        CertFreeCertificateContext(srv->cert);
        srv->cert = nullptr;
    }
#endif
#endif
    srv->running = false;
    srv->port = 0;
}

extern "C" SRB_EXPORT void srb_ds_destroy(void* h) {
    auto* srv = static_cast<DirectServer*>(h);
    if (!srv) return;
    srb_ds_stop(h);
    delete srv;
}
