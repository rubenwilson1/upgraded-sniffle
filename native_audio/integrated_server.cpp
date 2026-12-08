// Servicios Radio Broadcaster: servidor integrado Icecast/Shoutcast (HTTP).
// Porta server.py (MountPointState, ServerPortInstance): fuentes SOURCE/PUT
// de Icecast, fuente Shoutcast de una palabra, oyentes GET/HEAD con metadatos
// ICY, autenticacion basica por mount point, limite de oyentes y
// /status-json.xsl. TLS y ACME no estan aqui todavia: una conexion que
// empieza por 0x16 se cierra (igual que la app actual sin TLS configurado).
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#define SRB_EXPORT __declspec(dllexport)
using srb_socket_t = SOCKET;
constexpr srb_socket_t SRB_INVALID_SOCKET = INVALID_SOCKET;
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <netdb.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
#include <cerrno>
#define SRB_EXPORT __attribute__((visibility("default")))
using srb_socket_t = int;
constexpr srb_socket_t SRB_INVALID_SOCKET = -1;
#endif

namespace srb_iserver {

constexpr std::size_t kListenerQueue = 80;
constexpr std::size_t kBurstChunks = 40;
constexpr std::size_t kMetaInt = 8192;

static void net_init() {
#if defined(_WIN32)
    static std::once_flag once;
    std::call_once(once, [] {
        WSADATA data;
        WSAStartup(MAKEWORD(2, 2), &data);
    });
#endif
}

static void close_socket(srb_socket_t s) {
    if (s == SRB_INVALID_SOCKET) return;
#if defined(_WIN32)
    closesocket(s);
#else
    ::close(s);
#endif
}

static void shutdown_socket(srb_socket_t s) {
    if (s == SRB_INVALID_SOCKET) return;
#if defined(_WIN32)
    shutdown(s, SD_BOTH);
#else
    shutdown(s, SHUT_RDWR);
#endif
}

static void set_timeouts(srb_socket_t s, unsigned recv_ms, unsigned send_ms) {
#if defined(_WIN32)
    DWORD r = recv_ms, w = send_ms;
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<const char*>(&r), sizeof(r));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, reinterpret_cast<const char*>(&w), sizeof(w));
#else
    timeval r{}, w{};
    r.tv_sec = recv_ms / 1000;
    r.tv_usec = static_cast<long>(recv_ms % 1000) * 1000;
    w.tv_sec = send_ms / 1000;
    w.tv_usec = static_cast<long>(send_ms % 1000) * 1000;
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &r, sizeof(r));
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &w, sizeof(w));
#endif
#if defined(SO_NOSIGPIPE)
    int one = 1;
    setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one));
#endif
}

// Resultado de recibir: >0 bytes, 0 cierre limpio, -1 error, -2 tiempo agotado.
static long recv_some(srb_socket_t s, char* buf, std::size_t n, int flags = 0) {
#if defined(_WIN32)
    const int r = recv(s, buf, static_cast<int>(n), flags);
    if (r >= 0) return r;
    const int e = WSAGetLastError();
    return (e == WSAETIMEDOUT || e == WSAEWOULDBLOCK) ? -2 : -1;
#else
    for (;;) {
        const ssize_t r = recv(s, buf, n, flags);
        if (r >= 0) return static_cast<long>(r);
        if (errno == EINTR) continue;
        return (errno == EAGAIN || errno == EWOULDBLOCK) ? -2 : -1;
    }
#endif
}

static bool send_all(srb_socket_t s, const char* data, std::size_t size) {
    while (size) {
#if defined(_WIN32)
        const int r = send(s, data, static_cast<int>(std::min<std::size_t>(size, 1 << 20)), 0);
        if (r <= 0) return false;
#else
#ifdef MSG_NOSIGNAL
        const ssize_t r = send(s, data, size, MSG_NOSIGNAL);
#else
        const ssize_t r = send(s, data, size, 0);
#endif
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return false;
#endif
        data += r;
        size -= static_cast<std::size_t>(r);
    }
    return true;
}

static bool send_all(srb_socket_t s, const std::string& text) {
    return send_all(s, text.data(), text.size());
}

static std::string normalize_mount(const std::string& raw) {
    std::string m = raw;
    const auto b = m.find_first_not_of(" \t\r\n");
    const auto e = m.find_last_not_of(" \t\r\n");
    m = b == std::string::npos ? std::string() : m.substr(b, e - b + 1);
    if (m.empty()) m = "/stream";
    return m[0] == '/' ? m : "/" + m;
}

static std::string upper(std::string s) {
    for (auto& c : s) if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 32);
    return s;
}

static std::string lower(std::string s) {
    for (auto& c : s) if (c >= 'A' && c <= 'Z') c = static_cast<char>(c + 32);
    return s;
}

static std::string guess_content_type(const std::string& codec) {
    const std::string c = upper(codec.empty() ? "MP3" : codec);
    if (c.find("OGG") != std::string::npos || c.find("VORBIS") != std::string::npos ||
        c.find("OPUS") != std::string::npos) return "audio/ogg";
    if (c.find("AAC") != std::string::npos) return "audio/aacp";
    if (c.find("FLAC") != std::string::npos) return "audio/flac";
    return "audio/mpeg";
}

static std::string trim(const std::string& s) {
    const auto b = s.find_first_not_of(" \t\r\n\v\f");
    if (b == std::string::npos) return std::string();
    const auto e = s.find_last_not_of(" \t\r\n\v\f");
    return s.substr(b, e - b + 1);
}

static std::string base64_decode(const std::string& in) {
    static const std::string chars =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    unsigned val = 0;
    int bits = -8;
    for (unsigned char c : in) {
        if (c == '=') break;
        const auto p = chars.find(static_cast<char>(c));
        if (p == std::string::npos) continue;
        val = (val << 6) | static_cast<unsigned>(p);
        bits += 6;
        if (bits >= 0) {
            out.push_back(static_cast<char>((val >> bits) & 0xFF));
            bits -= 8;
        }
    }
    return out;
}

static std::string json_escape(const std::string& s) {
    std::string o;
    for (unsigned char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            case '\b': o += "\\b"; break;
            case '\f': o += "\\f"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    o += buf;
                } else {
                    o.push_back(static_cast<char>(c));
                }
        }
    }
    return o;
}

struct Listener {
    std::mutex m;
    std::condition_variable cv;
    std::deque<std::string> q;
    bool closed = false;
};

struct Mount {
    std::mutex m;
    std::string mount;
    std::string content_type = "audio/mpeg";
    std::string name = "Radio Broadcaster";
    std::string genre = "Variado";
    int bitrate = 128;
    int max_listeners = 100;
    bool auth_enabled = false;
    std::map<std::string, std::string> users;
    std::string title;
    bool source_connected = false;
    std::uint64_t source_id = 0;
    srb_socket_t source_socket = SRB_INVALID_SOCKET;
    std::uint64_t bytes_received = 0;
    std::vector<std::shared_ptr<Listener>> listeners;
    std::deque<std::string> burst;

    bool check_credentials(const std::string* user, const std::string* pwd) {
        // Llamar con m tomado.
        if (!auth_enabled) return true;
        if (!user || !pwd) return false;
        auto it = users.find(*user);
        return it != users.end() && it->second == *pwd;
    }

    int listener_count() {
        std::lock_guard<std::mutex> lock(m);
        return static_cast<int>(listeners.size());
    }

    std::shared_ptr<Listener> add_listener() {
        std::lock_guard<std::mutex> lock(m);
        if (static_cast<int>(listeners.size()) >= max_listeners) return nullptr;
        auto l = std::make_shared<Listener>();
        for (const auto& chunk : burst) {
            if (l->q.size() >= kListenerQueue) break;
            l->q.push_back(chunk);
        }
        listeners.push_back(l);
        return l;
    }

    void remove_listener(const std::shared_ptr<Listener>& l) {
        std::lock_guard<std::mutex> lock(m);
        listeners.erase(std::remove(listeners.begin(), listeners.end(), l), listeners.end());
    }

    // source_id 0: sin comprobar la fuente (el encoder local publica directo).
    bool broadcast(const char* data, std::size_t size, std::uint64_t source) {
        if (!size) return false;
        std::lock_guard<std::mutex> lock(m);
        if (source != 0 && source_id != source) return false;
        bytes_received += size;
        std::string chunk(data, size);
        burst.push_back(chunk);
        while (burst.size() > kBurstChunks) burst.pop_front();
        for (auto& l : listeners) {
            std::lock_guard<std::mutex> ll(l->m);
            if (l->q.size() >= kListenerQueue) l->q.pop_front();
            l->q.push_back(chunk);
            l->cv.notify_one();
        }
        return true;
    }
};

class Core : public std::enable_shared_from_this<Core> {
public:
    Core(std::string host, unsigned port)
        : host_(host.empty() ? "0.0.0.0" : std::move(host)), port_(port) {}

    std::shared_ptr<Mount> register_mount(const std::string& mount_raw,
                                          const std::string& codec,
                                          const std::string* name,
                                          const std::string* genre, int bitrate,
                                          int max_listeners, bool auth,
                                          std::map<std::string, std::string> users) {
        const std::string key = normalize_mount(mount_raw);
        std::lock_guard<std::mutex> lock(mutex_);
        std::shared_ptr<Mount> st;
        for (auto& p : mounts_) {
            if (p.first == key) st = p.second;
        }
        if (!st) {
            st = std::make_shared<Mount>();
            st->mount = key;
            mounts_.emplace_back(key, st);
        }
        std::lock_guard<std::mutex> ml(st->m);
        st->content_type = guess_content_type(codec);
        if (name) st->name = *name;
        if (genre) st->genre = *genre;
        st->bitrate = bitrate;
        st->max_listeners = std::max(1, max_listeners);
        st->auth_enabled = auth;
        st->users = std::move(users);
        return st;
    }

    bool unregister_mount(const std::string& mount_raw) {
        const std::string key = normalize_mount(mount_raw);
        std::lock_guard<std::mutex> lock(mutex_);
        mounts_.erase(std::remove_if(mounts_.begin(), mounts_.end(),
                                     [&](const auto& p) { return p.first == key; }),
                      mounts_.end());
        return mounts_.empty();
    }

    std::shared_ptr<Mount> find_mount(const std::string& mount_raw) {
        const std::string key = normalize_mount(mount_raw);
        std::lock_guard<std::mutex> lock(mutex_);
        for (auto& p : mounts_) if (p.first == key) return p.second;
        return nullptr;
    }

    std::vector<std::shared_ptr<Mount>> mounts() {
        std::lock_guard<std::mutex> lock(mutex_);
        std::vector<std::shared_ptr<Mount>> v;
        for (auto& p : mounts_) v.push_back(p.second);
        return v;
    }

    bool start() {
        net_init();
        std::lock_guard<std::mutex> lock(mutex_);
        if (running_) return true;
        addrinfo hints{};
        hints.ai_family = AF_INET;
        hints.ai_socktype = SOCK_STREAM;
        hints.ai_flags = AI_PASSIVE;
        addrinfo* res = nullptr;
        const std::string port_text = std::to_string(port_);
        if (getaddrinfo(host_.c_str(), port_text.c_str(), &hints, &res) != 0 || !res) {
            last_error_ = "No se pudo resolver la direccion";
            return false;
        }
        srb_socket_t s = socket(res->ai_family, res->ai_socktype, res->ai_protocol);
        if (s == SRB_INVALID_SOCKET) {
            freeaddrinfo(res);
            last_error_ = "No se pudo crear el socket";
            return false;
        }
        int one = 1;
        setsockopt(s, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char*>(&one), sizeof(one));
        if (bind(s, res->ai_addr, static_cast<int>(res->ai_addrlen)) != 0 || listen(s, 64) != 0) {
            freeaddrinfo(res);
            close_socket(s);
            last_error_ = "No se pudo abrir el puerto";
            return false;
        }
        freeaddrinfo(res);
        sockaddr_storage ss{};
#if defined(_WIN32)
        int len = sizeof(ss);
#else
        socklen_t len = sizeof(ss);
#endif
        if (getsockname(s, reinterpret_cast<sockaddr*>(&ss), &len) == 0 &&
            ss.ss_family == AF_INET) {
            bound_port_ = ntohs(reinterpret_cast<sockaddr_in*>(&ss)->sin_port);
        }
        listen_socket_ = s;
        running_ = true;
        last_error_.clear();
        accept_thread_ = std::thread([self = shared_from_this()] { self->accept_loop(); });
        return true;
    }

    unsigned port() const { return bound_port_ ? bound_port_ : port_; }
    bool running() const { return running_; }

    void stop() {
        std::vector<std::shared_ptr<Mount>> ms;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (!running_) return;
            running_ = false;
        }
        if (accept_thread_.joinable()) accept_thread_.join();
        {
            std::lock_guard<std::mutex> lock(mutex_);
            close_socket(listen_socket_);
            listen_socket_ = SRB_INVALID_SOCKET;
        }
        {
            std::lock_guard<std::mutex> lock(conn_mutex_);
            for (auto s : conns_) shutdown_socket(s);
        }
        for (auto& m : mounts()) {
            std::lock_guard<std::mutex> ml(m->m);
            for (auto& l : m->listeners) {
                std::lock_guard<std::mutex> ll(l->m);
                l->closed = true;
                l->cv.notify_all();
            }
        }
        std::unique_lock<std::mutex> lock(conn_mutex_);
        conn_cv_.wait_for(lock, std::chrono::seconds(4), [&] { return active_ == 0; });
    }

    ~Core() { stop(); }

    std::string status_json() {
        std::string o = "{\"icestats\": {\"source\": [";
        bool first = true;
        for (auto& m : mounts()) {
            std::lock_guard<std::mutex> ml(m->m);
            if (!first) o += ", ";
            first = false;
            o += "{\"mount\": \"" + json_escape(m->mount) + "\"";
            o += ", \"listenurl\": \"http://127.0.0.1:" + std::to_string(port()) +
                 json_escape(m->mount) + "\"";
            o += ", \"server_name\": \"" + json_escape(m->name) + "\"";
            o += ", \"title\": \"" + json_escape(m->title) + "\"";
            o += ", \"genre\": \"" + json_escape(m->genre) + "\"";
            o += ", \"bitrate\": " + std::to_string(m->bitrate);
            o += ", \"content_type\": \"" + json_escape(m->content_type) + "\"";
            o += std::string(", \"source_connected\": ") + (m->source_connected ? "true" : "false");
            o += std::string(", \"http_auth_enabled\": ") + (m->auth_enabled ? "true" : "false");
            o += ", \"listeners\": " + std::to_string(m->listeners.size());
            o += ", \"max_listeners\": " + std::to_string(m->max_listeners);
            o += ", \"bytes_received\": " + std::to_string(m->bytes_received);
            o += "}";
        }
        o += "]}}";
        return o;
    }

private:
    void accept_loop() {
        while (running_) {
            srb_socket_t ls = listen_socket_;
            fd_set fds;
            FD_ZERO(&fds);
            FD_SET(ls, &fds);
            timeval tv{0, 200000};
#if defined(_WIN32)
            const int n = select(0, &fds, nullptr, nullptr, &tv);
#else
            const int n = select(ls + 1, &fds, nullptr, nullptr, &tv);
#endif
            if (n <= 0) continue;
            srb_socket_t c = accept(ls, nullptr, nullptr);
            if (c == SRB_INVALID_SOCKET) continue;
            {
                std::lock_guard<std::mutex> lock(conn_mutex_);
                ++active_;
                conns_.insert(c);
            }
            try {
                std::thread([self = shared_from_this(), c] {
                    self->handle_connection(c);
                    std::lock_guard<std::mutex> lock(self->conn_mutex_);
                    self->conns_.erase(c);
                    --self->active_;
                    self->conn_cv_.notify_all();
                }).detach();
            } catch (...) {
                close_socket(c);
                std::lock_guard<std::mutex> lock(conn_mutex_);
                conns_.erase(c);
                --active_;
            }
        }
    }

    void handle_connection(srb_socket_t c) {
        set_timeouts(c, 10000, 10000);
        char first = 0;
        if (recv_some(c, &first, 1, MSG_PEEK) <= 0) { close_socket(c); return; }
        if (first == 0x16) { close_socket(c); return; }  // TLS aun no portado
        try {
            handle_client(c);
        } catch (...) {
            close_socket(c);
        }
    }

    // Devuelve false si hay que cerrar sin mas (error o tiempo agotado).
    bool read_header_block(srb_socket_t c, std::string* head, std::string* leftover) {
        set_timeouts(c, 5000, 10000);
        std::string buf;
        auto has = [&](const char* needle) { return buf.find(needle) != std::string::npos; };
        while (!has("\r\n\r\n") && !has("\n\n")) {
            char tmp[4096];
            const long n = recv_some(c, tmp, sizeof(tmp));
            if (n == -1 || n == -2) return false;
            if (n == 0) break;
            buf.append(tmp, static_cast<std::size_t>(n));
            if (has("\r\n")) {
                static const char* methods[] = {"GET ", "HEAD ", "POST ", "PUT ", "SOURCE ", "OPTIONS "};
                bool known = false;
                for (auto m : methods) if (buf.rfind(m, 0) == 0) known = true;
                if (!known) { *head = buf; leftover->clear(); return true; }
            }
            if (buf.size() > 16384) break;
        }
        auto p = buf.find("\r\n\r\n");
        if (p != std::string::npos) {
            *head = buf.substr(0, p);
            *leftover = buf.substr(p + 4);
            return true;
        }
        p = buf.find("\n\n");
        if (p != std::string::npos) {
            *head = buf.substr(0, p);
            *leftover = buf.substr(p + 2);
            return true;
        }
        *head = buf;
        leftover->clear();
        return true;
    }

    void handle_client(srb_socket_t c) {
        std::string head, leftover;
        if (!read_header_block(c, &head, &leftover) || head.empty()) {
            close_socket(c);
            return;
        }
        std::vector<std::string> lines;
        {
            std::size_t pos = 0;
            while (pos <= head.size()) {
                auto nl = head.find('\n', pos);
                std::string line = head.substr(pos, nl == std::string::npos ? std::string::npos : nl - pos);
                while (!line.empty() && line.front() == '\r') line.erase(line.begin());
                while (!line.empty() && line.back() == '\r') line.pop_back();
                if (!line.empty()) lines.push_back(line);
                if (nl == std::string::npos) break;
                pos = nl + 1;
            }
        }
        if (lines.empty()) { close_socket(c); return; }
        std::vector<std::string> parts;
        {
            std::size_t pos = 0;
            for (;;) {
                auto sp = lines[0].find(' ', pos);
                parts.push_back(lines[0].substr(pos, sp == std::string::npos ? std::string::npos : sp - pos));
                if (sp == std::string::npos) break;
                pos = sp + 1;
            }
        }
        if (parts.size() == 1) {
            auto ms = mounts();
            std::shared_ptr<Mount> st = ms.empty()
                ? register_mount("/stream", "MP3", nullptr, nullptr, 128, 100, false, {})
                : ms.front();
            handle_shoutcast_source(c, st, leftover);
            return;
        }
        const std::string method = upper(parts[0]);
        std::string path = parts.size() > 1 ? parts[1] : "/";
        const auto q = path.find('?');
        if (q != std::string::npos) path = path.substr(0, q);
        std::map<std::string, std::string> headers;
        for (std::size_t i = 1; i < lines.size(); ++i) {
            const auto colon = lines[i].find(':');
            if (colon == std::string::npos) continue;
            headers[lower(trim(lines[i].substr(0, colon)))] = trim(lines[i].substr(colon + 1));
        }
        if (method == "SOURCE" || method == "PUT") {
            handle_icecast_source(c, method, path, headers, leftover);
        } else if (method == "GET" || method == "HEAD") {
            if (path == "/status-json.xsl" || path == "/status.json") send_status(c);
            else handle_listener(c, method, path, headers);
        } else {
            send_all(c, "HTTP/1.0 405 Method Not Allowed\r\n\r\n");
            close_socket(c);
        }
    }

    void handle_icecast_source(srb_socket_t c, const std::string& method, const std::string& path,
                               std::map<std::string, std::string>& headers,
                               const std::string& leftover) {
        const std::string req = normalize_mount(path);
        std::shared_ptr<Mount> st = find_mount(req);
        if (!st) {
            auto ms = mounts();
            if (ms.size() == 1) st = ms.front();
        }
        if (!st) st = register_mount(req, "MP3", nullptr, nullptr, 128, 100, false, {});
        {
            std::lock_guard<std::mutex> ml(st->m);
            if (headers.count("content-type")) st->content_type = headers["content-type"];
            if (headers.count("ice-name")) st->name = headers["ice-name"];
            if (headers.count("ice-genre")) st->genre = headers["ice-genre"];
            if (headers.count("ice-bitrate")) {
                try { st->bitrate = static_cast<int>(std::stod(headers["ice-bitrate"])); } catch (...) {}
            }
        }
        if (method == "PUT" && lower(headers["expect"]) == "100-continue") {
            if (!send_all(c, "HTTP/1.1 100 Continue\r\n\r\n")) { close_socket(c); return; }
        } else {
            if (!send_all(c, "HTTP/1.0 200 OK\r\n\r\n")) { close_socket(c); return; }
        }
        pump_source(c, st, leftover);
    }

    void handle_shoutcast_source(srb_socket_t c, const std::shared_ptr<Mount>& st,
                                 const std::string& leftover) {
        if (!send_all(c, "OK2\r\nicy-caps:11\r\n\r\n")) { close_socket(c); return; }
        set_timeouts(c, 5000, 10000);
        std::string buf = leftover;
        while (buf.find("\r\n\r\n") == std::string::npos && buf.find("\n\n") == std::string::npos) {
            char tmp[4096];
            const long n = recv_some(c, tmp, sizeof(tmp));
            if (n == -1 || n == -2) { close_socket(c); return; }
            if (n == 0) break;
            buf.append(tmp, static_cast<std::size_t>(n));
            if (buf.size() > 8192) break;
        }
        std::string audio;
        auto p = buf.find("\r\n\r\n");
        if (p != std::string::npos) audio = buf.substr(p + 4);
        else if ((p = buf.find("\n\n")) != std::string::npos) audio = buf.substr(p + 2);
        pump_source(c, st, audio);
    }

    void pump_source(srb_socket_t c, const std::shared_ptr<Mount>& st, const std::string& initial) {
        const std::uint64_t id = ++next_source_id_;
        srb_socket_t previous = SRB_INVALID_SOCKET;
        {
            std::lock_guard<std::mutex> ml(st->m);
            previous = st->source_socket;
            st->source_socket = c;
            st->source_id = id;
            st->source_connected = true;
        }
        if (previous != SRB_INVALID_SOCKET && previous != c) shutdown_socket(previous);
        set_timeouts(c, 10000, 10000);
        bool ok = true;
        if (!initial.empty() && !st->broadcast(initial.data(), initial.size(), id)) ok = false;
        char buf[4096];
        while (ok && running_) {
            {
                std::lock_guard<std::mutex> ml(st->m);
                if (st->source_id != id) break;
            }
            const long n = recv_some(c, buf, sizeof(buf));
            if (n == -2) continue;
            if (n <= 0) break;
            if (!st->broadcast(buf, static_cast<std::size_t>(n), id)) break;
        }
        {
            std::lock_guard<std::mutex> ml(st->m);
            if (st->source_id == id) {
                st->source_id = 0;
                st->source_socket = SRB_INVALID_SOCKET;
                st->source_connected = false;
            }
        }
        close_socket(c);
    }

    void handle_listener(srb_socket_t c, const std::string& method, const std::string& path,
                         std::map<std::string, std::string>& headers) {
        const std::string req = normalize_mount(path);
        std::shared_ptr<Mount> st = find_mount(req);
        if (!st && req == "/") {
            auto ms = mounts();
            if (ms.size() == 1) st = ms.front();
        }
        if (!st) {
            send_all(c, "HTTP/1.0 404 Not Found\r\n\r\nMountpoint no encontrado\r\n");
            close_socket(c);
            return;
        }
        bool auth_enabled;
        std::string name;
        {
            std::lock_guard<std::mutex> ml(st->m);
            auth_enabled = st->auth_enabled;
            name = st->name;
        }
        if (auth_enabled) {
            std::string user, pwd;
            bool have = false;
            const std::string auth = headers.count("authorization") ? headers["authorization"] : "";
            if (lower(auth).rfind("basic ", 0) == 0) {
                const std::string decoded = base64_decode(trim(auth.substr(auth.find(' ') + 1)));
                const auto colon = decoded.find(':');
                if (colon != std::string::npos) { user = decoded.substr(0, colon); pwd = decoded.substr(colon + 1); }
                else { user = ""; pwd = decoded; }
                have = true;
            }
            bool ok;
            {
                std::lock_guard<std::mutex> ml(st->m);
                ok = have && st->check_credentials(&user, &pwd);
            }
            if (!ok) {
                std::string realm = name;
                std::replace(realm.begin(), realm.end(), '"', '\'');
                send_all(c, "HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic realm=\"" + realm +
                            "\"\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n\r\n"
                            "Autenticacion HTTP requerida.\r\n");
                close_socket(c);
                return;
            }
        }
        int max_l;
        {
            std::lock_guard<std::mutex> ml(st->m);
            max_l = st->max_listeners;
        }
        if (st->listener_count() >= max_l) {
            send_all(c, "HTTP/1.0 503 Service Unavailable\r\nContent-Type: text/plain; charset=utf-8\r\n"
                        "Connection: close\r\n\r\nLimite maximo de oyentes alcanzado.\r\n");
            close_socket(c);
            return;
        }
        std::shared_ptr<Listener> l;
        if (method != "HEAD") {
            l = st->add_listener();
            if (!l) {
                send_all(c, "HTTP/1.0 503 Service Unavailable\r\nConnection: close\r\n\r\n");
                close_socket(c);
                return;
            }
        }
        const bool want_meta = headers.count("icy-metadata") && headers["icy-metadata"] == "1";
        const std::size_t metaint = want_meta ? kMetaInt : 0;
        std::string content_type, genre;
        int bitrate;
        {
            std::lock_guard<std::mutex> ml(st->m);
            content_type = st->content_type;
            genre = st->genre;
            bitrate = st->bitrate;
            name = st->name;
        }
        std::string response = "HTTP/1.0 200 OK\r\nContent-Type: " + content_type +
            "\r\nCache-Control: no-cache, no-store\r\nPragma: no-cache\r\nConnection: close\r\n"
            "icy-name: " + name + "\r\nicy-genre: " + genre + "\r\nicy-br: " + std::to_string(bitrate) + "\r\n";
        if (metaint) response += "icy-metaint: " + std::to_string(metaint) + "\r\n";
        response += "Access-Control-Allow-Origin: *\r\n\r\n";
        bool ok = send_all(c, response);
        if (ok && method != "HEAD") {
            set_timeouts(c, 10000, 10000);
            std::size_t remaining = metaint;
            bool has_title = false;
            std::string last_title;
            while (ok && running_) {
                std::string chunk;
                {
                    std::unique_lock<std::mutex> lock(l->m);
                    l->cv.wait_for(lock, std::chrono::seconds(1),
                                   [&] { return !l->q.empty() || l->closed; });
                    if (l->closed && l->q.empty()) break;
                    if (l->q.empty()) continue;
                    chunk = std::move(l->q.front());
                    l->q.pop_front();
                }
                if (!metaint) { ok = send_all(c, chunk); continue; }
                std::size_t off = 0;
                while (ok && off < chunk.size()) {
                    const std::size_t part = std::min(chunk.size() - off, remaining);
                    ok = send_all(c, chunk.data() + off, part);
                    off += part;
                    remaining -= part;
                    if (!ok || remaining) continue;
                    std::string title;
                    {
                        std::lock_guard<std::mutex> ml(st->m);
                        title = st->title;
                    }
                    unsigned char framed[4081] = {};
                    std::size_t count = 0;
                    if (!has_title || title != last_title) {
                        std::string label = "StreamTitle='";
                        for (unsigned char ch : title) {
                            if (label.size() >= 4080) break;
                            if (ch == '\'') label += "\xe2\x80\x99";
                            else if (ch) label += static_cast<char>(ch);
                        }
                        label += "';";
                        count = std::min<std::size_t>(4080, label.size());
                        framed[0] = static_cast<unsigned char>((count + 15) / 16);
                        std::memcpy(framed + 1, label.data(), count);
                        last_title = title;
                        has_title = true;
                    }
                    ok = send_all(c, reinterpret_cast<const char*>(framed), 1 + framed[0] * 16);
                    remaining = metaint;
                }
            }
        }
        if (l) st->remove_listener(l);
        close_socket(c);
    }

    void send_status(srb_socket_t c) {
        const std::string payload = status_json();
        send_all(c, "HTTP/1.1 200 OK\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: " +
                    std::to_string(payload.size()) +
                    "\r\nAccess-Control-Allow-Origin: *\r\nConnection: close\r\n\r\n" + payload);
        close_socket(c);
    }

    std::string host_;
    unsigned port_;
    unsigned bound_port_ = 0;
    std::mutex mutex_;
    std::vector<std::pair<std::string, std::shared_ptr<Mount>>> mounts_;
    std::atomic<bool> running_{false};
    srb_socket_t listen_socket_ = SRB_INVALID_SOCKET;
    std::thread accept_thread_;
    std::string last_error_;
    std::mutex conn_mutex_;
    std::condition_variable conn_cv_;
    std::set<srb_socket_t> conns_;
    int active_ = 0;
    std::atomic<std::uint64_t> next_source_id_{0};
};

static std::map<std::string, std::string> parse_users(const char* text) {
    std::map<std::string, std::string> users;
    if (!text) return users;
    std::string all(text);
    std::size_t pos = 0;
    while (pos < all.size()) {
        auto nl = all.find('\n', pos);
        const std::string line = all.substr(pos, nl == std::string::npos ? std::string::npos : nl - pos);
        const auto tab = line.find('\t');
        if (tab != std::string::npos) users[line.substr(0, tab)] = line.substr(tab + 1);
        if (nl == std::string::npos) break;
        pos = nl + 1;
    }
    return users;
}

using Handle = std::shared_ptr<Core>;

} // namespace srb_iserver

extern "C" {

SRB_EXPORT void* srb_iserver_create(const char* host, unsigned port) {
    try {
        return new srb_iserver::Handle(
            std::make_shared<srb_iserver::Core>(host ? host : "", port));
    } catch (...) { return nullptr; }
}

SRB_EXPORT int srb_iserver_register_mount(void* h, const char* mount, const char* codec,
                                          const char* name, const char* genre, int bitrate,
                                          int max_listeners, int auth_enabled,
                                          const char* users_tab_newline) {
    if (!h) return 0;
    try {
        auto& core = *static_cast<srb_iserver::Handle*>(h);
        std::string n = name ? name : "", g = genre ? genre : "";
        core->register_mount(mount ? mount : "/stream", codec ? codec : "MP3",
                             name ? &n : nullptr, genre ? &g : nullptr, bitrate,
                             max_listeners, auth_enabled != 0,
                             srb_iserver::parse_users(users_tab_newline));
        return 1;
    } catch (...) { return 0; }
}

SRB_EXPORT int srb_iserver_unregister_mount(void* h, const char* mount) {
    if (!h) return -1;
    return (*static_cast<srb_iserver::Handle*>(h))->unregister_mount(mount ? mount : "/stream") ? 1 : 0;
}

SRB_EXPORT int srb_iserver_start(void* h) {
    if (!h) return 0;
    try { return (*static_cast<srb_iserver::Handle*>(h))->start() ? 1 : 0; } catch (...) { return 0; }
}

SRB_EXPORT unsigned srb_iserver_port(void* h) {
    return h ? (*static_cast<srb_iserver::Handle*>(h))->port() : 0;
}

SRB_EXPORT int srb_iserver_running(void* h) {
    return h && (*static_cast<srb_iserver::Handle*>(h))->running() ? 1 : 0;
}

SRB_EXPORT void srb_iserver_stop(void* h) {
    if (h) (*static_cast<srb_iserver::Handle*>(h))->stop();
}

SRB_EXPORT void srb_iserver_destroy(void* h) {
    if (!h) return;
    auto* handle = static_cast<srb_iserver::Handle*>(h);
    (*handle)->stop();
    delete handle;
}

SRB_EXPORT int srb_iserver_set_title(void* h, const char* mount, const char* title) {
    if (!h) return 0;
    auto m = (*static_cast<srb_iserver::Handle*>(h))->find_mount(mount ? mount : "/stream");
    if (!m) return 0;
    std::lock_guard<std::mutex> lock(m->m);
    m->title = title ? title : "";
    return 1;
}

SRB_EXPORT int srb_iserver_broadcast(void* h, const char* mount, const char* data, std::size_t size) {
    if (!h || !data) return 0;
    auto m = (*static_cast<srb_iserver::Handle*>(h))->find_mount(mount ? mount : "/stream");
    return m && m->broadcast(data, size, 0) ? 1 : 0;
}

SRB_EXPORT int srb_iserver_listener_count(void* h, const char* mount) {
    if (!h) return -1;
    auto m = (*static_cast<srb_iserver::Handle*>(h))->find_mount(mount ? mount : "/stream");
    return m ? m->listener_count() : -1;
}

SRB_EXPORT int srb_iserver_status(void* h, char* out, std::size_t capacity) {
    if (!h) return -1;
    const std::string s = (*static_cast<srb_iserver::Handle*>(h))->status_json();
    if (out && capacity > s.size()) {
        std::memcpy(out, s.data(), s.size());
        out[s.size()] = 0;
    }
    return static_cast<int>(s.size());
}

} // extern "C"
