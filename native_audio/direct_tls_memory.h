#pragma once

#include "direct_byte_transport.h"
#include <openssl/ssl.h>
#include <openssl/err.h>
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdio>
#include <limits>
#include <memory>

namespace srb_direct {

struct FreeContext {
    void operator()(SSL_CTX* ctx) const { SSL_CTX_free(ctx); }
};
using Context = std::unique_ptr<SSL_CTX, FreeContext>;

inline Context server_context(const char* certificate, const char* key) {
    Context ctx(SSL_CTX_new(TLS_server_method()));
    if (!ctx || !SSL_CTX_set_min_proto_version(ctx.get(), TLS1_2_VERSION)) return {};
    SSL_CTX_set_options(ctx.get(), SSL_OP_NO_RENEGOTIATION | SSL_OP_NO_COMPRESSION);
    if (SSL_CTX_use_certificate_chain_file(ctx.get(), certificate) != 1 ||
        SSL_CTX_use_PrivateKey_file(ctx.get(), key, SSL_FILETYPE_PEM) != 1 ||
        SSL_CTX_check_private_key(ctx.get()) != 1) return {};
    return ctx;
}

// TLS over any verified carrier or direct TCP. The origin's existing PEM
// is loaded directly into SSL_CTX; no key import or extra persisted copy.
class MemoryTls {
public:
    ~MemoryTls() { SSL_free(ssl_); }
    MemoryTls() = default;
    MemoryTls(const MemoryTls&) = delete;
    MemoryTls& operator=(const MemoryTls&) = delete;

    bool handshake(SSL_CTX* ctx, ByteTransport carrier) {
        carrier_ = carrier;
        if (!ctx || !carrier_.read || !carrier_.write || ssl_) return false;
        ssl_ = SSL_new(ctx);
        if (!ssl_) return false;
        BIO* in = BIO_new(BIO_s_mem());
        BIO* out = BIO_new(BIO_s_mem());
        if (!in || !out) { BIO_free(in); BIO_free(out); return false; }
        SSL_set_bio(ssl_, in, out);
        SSL_set_accept_state(ssl_);
        return run([this] { return SSL_do_handshake(ssl_); }) == 1;
    }

    bool read_exact(char* data, std::size_t count) {
        while (count) {
            std::size_t got = 0;
            if (run([&] { return SSL_read_ex(ssl_, data, count, &got); }) != 1 || !got) return false;
            data += got;
            count -= got;
        }
        return true;
    }

    bool write_all(const char* data, std::size_t count) {
        while (count) {
            const auto chunk = std::min<std::size_t>(count, 16384);
            std::size_t sent = 0;
            if (run([&] { return SSL_write_ex(ssl_, data, chunk, &sent); }) != 1 || !sent) return false;
            data += sent;
            count -= sent;
        }
        return true;
    }

private:
    bool flush() {
        BIO* out = SSL_get_wbio(ssl_);
        while (BIO_ctrl_pending(out)) {
            const int n = BIO_read(out, buffer_.data(), int(buffer_.size()));
            if (n <= 0 || !carrier_.write_all(buffer_.data(), std::size_t(n))) return false;
        }
        return true;
    }

    template<class Operation>
    int run(Operation op) {
        if (!ssl_) return 0;
        for (;;) {
            ERR_clear_error();
            const int result = op();
            const int error = result == 1 ? SSL_ERROR_NONE : SSL_get_error(ssl_, result);
            if (!flush()) return 0;
            if (result == 1) return 1;
            if (error == SSL_ERROR_WANT_READ) {
                const int n = carrier_.read(carrier_.carrier, buffer_.data(), buffer_.size());
                if (n <= 0 || std::size_t(n) > buffer_.size() ||
                    BIO_write(SSL_get_rbio(ssl_), buffer_.data(), n) != n) return 0;
            } else if (error != SSL_ERROR_WANT_WRITE) {
                return 0;
            }
        }
    }

    SSL* ssl_ = nullptr;
    ByteTransport carrier_;
    std::array<char, 16384> buffer_{};
};

}  // namespace srb_direct
