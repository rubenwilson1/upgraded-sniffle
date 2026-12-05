// Sesión de encoder multiplataforma: conexión TCP, handshake Icecast/Shoutcast,
// bombeo del stream codificado y actualización de metadatos, todo en C++.
// Reutiliza el analizador de respuestas y la bomba de mixer.cpp, que ya son
// neutros de plataforma; aquí viven los transportes de socket y tubería.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <atomic>
#include <chrono>
#include <mutex>
#include <new>
#include <string>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <io.h>
#define SRB_EXPORT __declspec(dllexport)
using srb_socket_t = SOCKET;
static const srb_socket_t srb_invalid_socket = INVALID_SOCKET;
static int srb_os_error() { return WSAGetLastError(); }
#else
#include <cerrno>
#include <fcntl.h>
#include <netdb.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <unistd.h>
#define SRB_EXPORT __attribute__((visibility("default")))
using srb_socket_t = int;
static const srb_socket_t srb_invalid_socket = -1;
static int srb_os_error() { return errno; }
#endif

// De mixer.cpp (misma biblioteca), neutros de plataforma.
using SrbStreamRead = std::size_t (*)(void*, unsigned char*, std::size_t);
using SrbStreamWrite = std::size_t (*)(void*, const unsigned char*, std::size_t);
using SrbStreamObserve = int (*)(const unsigned char*, std::size_t);
extern "C" int srb_encoder_response(void* reader, SrbStreamRead read, int shoutcast);
extern "C" int srb_encoded_pump(void* reader, SrbStreamRead read, void* sender,
    SrbStreamWrite send, SrbStreamObserve observe);

namespace {

enum SrbEncResult {
    SRB_ENC_OK = 0,
    SRB_ENC_ERR_RESOLVE = 1,
    SRB_ENC_ERR_CONNECT = 2,
    SRB_ENC_ERR_TIMEOUT = 3,
    SRB_ENC_ERR_IO = 4,
    SRB_ENC_REJECTED = 5,
};

void ensure_winsock() {
#if defined(_WIN32)
    static std::once_flag once;
    std::call_once(once, [] {
        WSADATA data;
        WSAStartup(MAKEWORD(2, 2), &data);
    });
#endif
}

void copy_error_text(int error, char* out, std::size_t out_size) {
    if (!out || !out_size) return;
    out[0] = '\0';
#if defined(_WIN32)
    DWORD flags = FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS;
    DWORD count = FormatMessageA(flags, nullptr, static_cast<DWORD>(error),
        MAKELANGID(LANG_NEUTRAL, SUBLANG_DEFAULT), out, static_cast<DWORD>(out_size), nullptr);
    while (count && (out[count - 1] == '\r' || out[count - 1] == '\n' || out[count - 1] == '.'))
        out[--count] = '\0';
#else
    char buffer[256];
#if defined(__GLIBC__) && defined(_GNU_SOURCE)
    const char* text = strerror_r(error, buffer, sizeof(buffer));
#else
    const char* text = strerror_r(error, buffer, sizeof(buffer)) == 0 ? buffer : "error de red";
#endif
    std::snprintf(out, out_size, "%s", text);
#endif
}

struct EncoderSession {
    srb_socket_t sock = srb_invalid_socket;
    unsigned io_timeout_ms = 10000;
    std::atomic<bool> closing{false};
    std::atomic<int> os_error{0};
    std::mutex send_mutex;
};

// Espera legible/escribible con límite, en rodajas para notar el cierre limpio.
// Devuelve 1 listo, 0 tiempo agotado o cierre pedido, -1 error (os_error).
int wait_socket(srb_socket_t sock, bool writable, std::chrono::steady_clock::time_point deadline,
    const std::atomic<bool>& closing, int* os_error) {
    for (;;) {
        if (closing.load()) return 0;
        const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(
            deadline - std::chrono::steady_clock::now());
        if (left.count() <= 0) return 0;
        const auto slice = std::min<std::chrono::milliseconds>(left, std::chrono::milliseconds(100));
        fd_set set;
        FD_ZERO(&set);
        FD_SET(sock, &set);
        timeval wait{static_cast<long>(slice.count() / 1000),
                     static_cast<long>((slice.count() % 1000) * 1000)};
#if defined(_WIN32)
        const int nfds = 0;  // en Windows se ignora
#else
        const int nfds = static_cast<int>(sock) + 1;
#endif
        const int ready = select(nfds, writable ? nullptr : &set, writable ? &set : nullptr,
                                 nullptr, &wait);
        if (ready > 0) return 1;
        if (ready < 0) {
            const int error = srb_os_error();
#if defined(_WIN32)
            if (error == WSAEINTR) continue;
#else
            if (error == EINTR) continue;
#endif
            *os_error = error;
            return -1;
        }
    }
}

std::size_t socket_send_all(EncoderSession& session, const unsigned char* src,
    std::size_t bytes, unsigned timeout_ms) {
    std::lock_guard<std::mutex> guard(session.send_mutex);
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeout_ms);
    while (bytes) {
        int error = 0;
        const int ready = wait_socket(session.sock, true, deadline, session.closing, &error);
        if (ready <= 0) {
            if (error) {
                session.os_error = error;
            } else if (ready == 0 && !session.closing.load()) {
#if defined(_WIN32)
                session.os_error = WSAETIMEDOUT;
#else
                session.os_error = ETIMEDOUT;
#endif
            }
            return 0;
        }
#if defined(_WIN32)
        const int sent = send(session.sock, reinterpret_cast<const char*>(src),
                              static_cast<int>(std::min<std::size_t>(bytes, 1 << 20)), 0);
        if (sent <= 0) {
            session.os_error = sent == 0 ? WSAECONNRESET : WSAGetLastError();
            return 0;
        }
#else
        const ssize_t sent = send(session.sock, src, bytes, MSG_NOSIGNAL);
        if (sent <= 0) {
            session.os_error = sent == 0 ? EPIPE : errno;
            return 0;
        }
#endif
        src += sent;
        bytes -= static_cast<std::size_t>(sent);
    }
    return 1;  // distinto de cero: todo enviado (la bomba solo comprueba != 0)
}

std::size_t session_send_cb(void* opaque, const unsigned char* src, std::size_t bytes) {
    auto& session = *static_cast<EncoderSession*>(opaque);
    const std::size_t total = bytes;
    // socket_send_all envía todo o nada; informamos del bloque completo o de 0.
    return socket_send_all(session, src, bytes, session.io_timeout_ms) ? total : 0;
}

std::size_t session_recv_cb(void* opaque, unsigned char* dst, std::size_t bytes) {
    auto& session = *static_cast<EncoderSession*>(opaque);
    const auto deadline = std::chrono::steady_clock::now()
        + std::chrono::milliseconds(session.io_timeout_ms);
    int error = 0;
    const int ready = wait_socket(session.sock, false, deadline, session.closing, &error);
    if (ready <= 0) {
        if (error) session.os_error = error;
        return 0;
    }
    const int received = recv(session.sock, reinterpret_cast<char*>(dst),
                              static_cast<int>(bytes), 0);
    if (received <= 0) {
        if (received < 0) session.os_error = srb_os_error();
        return 0;
    }
    return static_cast<std::size_t>(received);
}

std::size_t pipe_read_cb(void* opaque, unsigned char* dst, std::size_t bytes) {
    const auto fd = static_cast<int>(reinterpret_cast<intptr_t>(opaque));
#if defined(_WIN32)
    const int got = _read(fd, dst, static_cast<unsigned int>(std::min<std::size_t>(bytes, 1u << 24)));
#else
    const ssize_t got = ::read(fd, dst, bytes);
#endif
    return got > 0 ? static_cast<std::size_t>(got) : 0;
}

void close_socket(srb_socket_t sock) {
    if (sock == srb_invalid_socket) return;
#if defined(_WIN32)
    shutdown(sock, SD_BOTH);
    closesocket(sock);
#else
    shutdown(sock, SHUT_RDWR);
    ::close(sock);
#endif
}

const char kB64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

std::string base64_encode(const unsigned char* data, std::size_t size) {
    std::string out;
    out.reserve((size + 2) / 3 * 4);
    for (std::size_t i = 0; i < size; i += 3) {
        const unsigned a = data[i];
        const unsigned b = i + 1 < size ? data[i + 1] : 0;
        const unsigned c = i + 2 < size ? data[i + 2] : 0;
        out.push_back(kB64[a >> 2]);
        out.push_back(kB64[((a & 3) << 4) | (b >> 4)]);
        out.push_back(i + 1 < size ? kB64[((b & 15) << 2) | (c >> 6)] : '=');
        out.push_back(i + 2 < size ? kB64[c & 63] : '=');
    }
    return out;
}

// Mismo alfabeto que urllib.parse.quote_plus con safe=''.
std::string url_encode_plus(const std::string& text) {
    std::string out;
    char hex[4];
    for (const unsigned char ch : text) {
        if ((ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z')
            || (ch >= '0' && ch <= '9') || ch == '_' || ch == '.' || ch == '-' || ch == '~') {
            out.push_back(static_cast<char>(ch));
        } else if (ch == ' ') {
            out.push_back('+');
        } else {
            std::snprintf(hex, sizeof(hex), "%%%02X", ch);
            out += hex;
        }
    }
    return out;
}

int tcp_connect(const char* host, int port, unsigned timeout_ms, srb_socket_t* out,
    char* err, std::size_t err_size) {
    ensure_winsock();
    addrinfo hints{};
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    char service[16];
    std::snprintf(service, sizeof(service), "%d", port);
    addrinfo* addresses = nullptr;
    if (getaddrinfo(host, service, &hints, &addresses) != 0 || !addresses) {
        copy_error_text(srb_os_error(), err, err_size);
        return SRB_ENC_ERR_RESOLVE;
    }
    srb_socket_t sock = socket(addresses->ai_family, addresses->ai_socktype, addresses->ai_protocol);
    if (sock == srb_invalid_socket) {
        copy_error_text(srb_os_error(), err, err_size);
        freeaddrinfo(addresses);
        return SRB_ENC_ERR_CONNECT;
    }
#if defined(_WIN32)
    u_long nonblocking = 1;
    ioctlsocket(sock, FIONBIO, &nonblocking);
#else
    const int flags = fcntl(sock, F_GETFL, 0);
    fcntl(sock, F_SETFL, flags | O_NONBLOCK);
#endif
    const int rc = connect(sock, addresses->ai_addr, static_cast<int>(addresses->ai_addrlen));
    freeaddrinfo(addresses);
    int pending =
#if defined(_WIN32)
        rc == SOCKET_ERROR && WSAGetLastError() == WSAEWOULDBLOCK;
    const int immediate_error = rc == SOCKET_ERROR && !pending ? WSAGetLastError() : 0;
#else
        rc != 0 && errno == EINPROGRESS;
    const int immediate_error = rc != 0 && !pending ? errno : 0;
#endif
    if (immediate_error) {
        copy_error_text(immediate_error, err, err_size);
        close_socket(sock);
        return SRB_ENC_ERR_CONNECT;
    }
    static const std::atomic<bool> never_closing{false};
    int wait_error = 0;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(timeout_ms);
    const int ready = wait_socket(sock, true, deadline, never_closing, &wait_error);
    if (ready <= 0) {
        if (ready == 0) {
            if (err && err_size) std::snprintf(err, err_size, "%s", "tiempo de conexion agotado");
            close_socket(sock);
            return SRB_ENC_ERR_TIMEOUT;
        }
        copy_error_text(wait_error, err, err_size);
        close_socket(sock);
        return SRB_ENC_ERR_CONNECT;
    }
    int socket_error = 0;
    socklen_t length = sizeof(socket_error);
    getsockopt(sock, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&socket_error), &length);
    if (socket_error) {
        copy_error_text(socket_error, err, err_size);
        close_socket(sock);
        return SRB_ENC_ERR_CONNECT;
    }
#if defined(_WIN32)
    nonblocking = 0;
    ioctlsocket(sock, FIONBIO, &nonblocking);
#else
    fcntl(sock, F_SETFL, flags);
#endif
    *out = sock;
    return SRB_ENC_OK;
}

}  // namespace

extern "C" SRB_EXPORT void* srb_enc_session_create() {
    return new (std::nothrow) EncoderSession();
}

extern "C" SRB_EXPORT void srb_enc_session_close(void* ptr) {
    auto* session = static_cast<EncoderSession*>(ptr);
    if (!session) return;
    std::lock_guard<std::mutex> guard(session->send_mutex);
    session->closing = true;
    close_socket(session->sock);
    session->sock = srb_invalid_socket;
}

extern "C" SRB_EXPORT void srb_enc_session_destroy(void* ptr) {
    auto* session = static_cast<EncoderSession*>(ptr);
    if (!session) return;
    srb_enc_session_close(ptr);
    delete session;
}

extern "C" SRB_EXPORT int srb_enc_session_is_connected(void* ptr) {
    auto* session = static_cast<EncoderSession*>(ptr);
    return session && session->sock != srb_invalid_socket && !session->closing.load() ? 1 : 0;
}

// Abre la conexión y hace el handshake completo. user/password van ya codificados
// como deben viajar: UTF-8 para el Basic de Icecast, latin1 para la contraseña
// Shoutcast. Devuelve SRB_ENC_OK si el servidor aceptó, SRB_ENC_REJECTED si lo
// rechazó (http_code lleva el código, o -1 si la respuesta no tenía código), o
// un error de red con detalle en err.
extern "C" SRB_EXPORT int srb_enc_session_open(void* ptr,
    const char* host, int port, int shoutcast,
    const char* user, const char* password, const char* mount,
    const char* name, const char* content_type,
    int bitrate, int sample_rate, int channels,
    unsigned connect_timeout_ms, unsigned io_timeout_ms,
    int* http_code, char* err, std::size_t err_size) {
    auto* session = static_cast<EncoderSession*>(ptr);
    if (!session || !host || !password) return SRB_ENC_ERR_CONNECT;
    if (http_code) *http_code = 0;
    srb_enc_session_close(ptr);
    session->closing = false;
    session->os_error = 0;
    session->io_timeout_ms = io_timeout_ms;
    srb_socket_t sock = srb_invalid_socket;
    const int connected = tcp_connect(host, port, connect_timeout_ms, &sock, err, err_size);
    if (connected != SRB_ENC_OK) return connected;
    session->sock = sock;

    std::string request;
    if (!shoutcast) {
        const std::string auth = std::string(user ? user : "") + ":" + password;
        const std::string auth64 = base64_encode(
            reinterpret_cast<const unsigned char*>(auth.data()), auth.size());
        char line[256];
        request = "SOURCE ";
        request += mount && *mount ? mount : "/live";
        request += " HTTP/1.0\r\nAuthorization: Basic " + auth64;
        request += "\r\nUser-Agent: RadioBroadcaster/1.0\r\nContent-Type: ";
        request += content_type ? content_type : "audio/mpeg";
        request += "\r\nice-name: ";
        request += name ? name : "";
        std::snprintf(line, sizeof(line), "\r\nice-bitrate: %d", bitrate);
        request += line;
        std::snprintf(line, sizeof(line), "\r\nice-audio-info: bitrate=%d;samplerate=%d;channels=%d",
                      bitrate, sample_rate, channels);
        request += line;
        request += "\r\nice-public: 1\r\n\r\n";
    } else {
        request = password;
        request += "\r\n";
    }

    if (!socket_send_all(*session, reinterpret_cast<const unsigned char*>(request.data()),
                         request.size(), connect_timeout_ms)) {
        copy_error_text(session->os_error.load(), err, err_size);
        srb_enc_session_close(ptr);
        return SRB_ENC_ERR_IO;
    }
    session->os_error = 0;
    const int code = srb_encoder_response(session, session_recv_cb, shoutcast);
    if (code != 200) {
        if (http_code) *http_code = code;
        srb_enc_session_close(ptr);
        session->closing = false;  // la sesión puede reutilizarse
        return SRB_ENC_REJECTED;
    }
    if (shoutcast) {
        char line[128];
        std::string icy = "icy-name:";
        icy += name ? name : "";
        icy += "\r\nicy-genre:Various\r\nicy-pub:1\r\n";
        std::snprintf(line, sizeof(line), "icy-br:%d\r\n", bitrate);
        icy += line;
        icy += "content-type:";
        icy += content_type ? content_type : "audio/mpeg";
        icy += "\r\n\r\n";
        if (!socket_send_all(*session, reinterpret_cast<const unsigned char*>(icy.data()),
                             icy.size(), connect_timeout_ms)) {
            copy_error_text(session->os_error.load(), err, err_size);
            srb_enc_session_close(ptr);
            return SRB_ENC_ERR_IO;
        }
    }
    return SRB_ENC_OK;
}

// Bombea el audio codificado desde la tubería del codificador al servidor.
// Devuelve 0 si el observador pidió parar, 1 en fin de tubería, -1 si falló el
// envío (código del sistema en *error).
extern "C" SRB_EXPORT int srb_enc_session_pump_fd(void* ptr, intptr_t fd,
    SrbStreamObserve observe, unsigned long* error) {
    auto* session = static_cast<EncoderSession*>(ptr);
    if (!session || session->sock == srb_invalid_socket) return -1;
    session->os_error = 0;
    const int result = srb_encoded_pump(reinterpret_cast<void*>(fd), pipe_read_cb,
                                        session, session_send_cb, observe);
    if (error) *error = static_cast<unsigned long>(session->os_error.load());
    return result;
}

// Actualiza los metadatos ("canción actual") con una petición HTTP corta.
// Todas las cadenas llegan en UTF-8 y se codifican como urllib.parse.urlencode.
extern "C" SRB_EXPORT int srb_enc_metadata_update(int shoutcast,
    const char* host, int port, const char* user, const char* password,
    const char* mount, const char* title, unsigned timeout_ms,
    char* err, std::size_t err_size) {
    if (!host || !title) return SRB_ENC_ERR_CONNECT;
    std::string path;
    if (shoutcast) {
        path = "/admin.cgi?pass=" + url_encode_plus(password ? password : "")
             + "&mode=updinfo&song=" + url_encode_plus(title);
    } else {
        path = "/admin/metadata?mount=" + url_encode_plus(mount ? mount : "")
             + "&mode=updinfo&song=" + url_encode_plus(title);
    }
    srb_socket_t sock = srb_invalid_socket;
    const int connected = tcp_connect(host, port, timeout_ms, &sock, err, err_size);
    if (connected != SRB_ENC_OK) return connected;

    EncoderSession session;
    session.sock = sock;
    session.io_timeout_ms = timeout_ms;
    char line[512];
    std::string request = "GET " + path + " HTTP/1.0\r\n";
    std::snprintf(line, sizeof(line), "Host: %s:%d\r\n", host, port);
    request += line;
    if (!shoutcast) {
        const std::string auth = std::string(user ? user : "") + ":" + (password ? password : "");
        const std::string auth64 = base64_encode(
            reinterpret_cast<const unsigned char*>(auth.data()), auth.size());
        request += "Authorization: Basic " + auth64 + "\r\n";
    } else {
        request += "User-Agent: Mozilla/5.0\r\n";
    }
    request += "Connection: close\r\n\r\n";

    if (!socket_send_all(session, reinterpret_cast<const unsigned char*>(request.data()),
                         request.size(), timeout_ms)) {
        copy_error_text(session.os_error.load(), err, err_size);
        close_socket(sock);
        return SRB_ENC_ERR_IO;
    }
    unsigned char buffer[1024];
    session_recv_cb(&session, buffer, sizeof(buffer));  // basta con recibir respuesta
    close_socket(sock);
    return SRB_ENC_OK;
}
