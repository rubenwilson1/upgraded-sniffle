#pragma once

#include <QCryptographicHash>
#include <QElapsedTimer>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSslCertificate>
#include <QSslConfiguration>
#include <QSslError>
#include <QSslSocket>
#include <atomic>
#include <algorithm>
#include <condition_variable>
#include <functional>
#include <mutex>
#include <thread>
#include <utility>

namespace srb_bridge_sender {

struct Config {
    QString host, room, username, password, fingerprint;
    int port = 8766;
};

// A worker owns the outer TLS socket. Only that thread calls Qt socket
// methods. Shutdown sets an atomic flag, observed by each bounded wait.
class Sender {
public:
    using Serve = int (*)(void*, void*, int (*)(void*, char*, std::size_t),
                          int (*)(void*, const char*, std::size_t), void (*)(void*), bool (*)(void*));
    using Trust = std::function<void(const QString&)>;
    Sender(void* server, Serve serve, Config config, Trust trust)
        : worker_([this, server, serve, config = std::move(config), trust = std::move(trust)] {
              run(server, serve, config, trust);
          }) {}
    ~Sender() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stop_.store(true);
        }
        wake_.notify_all();
        if (worker_.joinable()) worker_.join();
    }
    Sender(const Sender&) = delete;
    Sender& operator=(const Sender&) = delete;

private:
    struct Link {
        QSslSocket socket;
        const std::atomic<bool>* stop = nullptr;
        std::atomic<bool> cancelled{false};
        bool stopping() const { return stop->load() || cancelled.load(); }
        static bool is_stopping(void* argument) { return static_cast<Link*>(argument)->stopping(); }
        static void cancel(void* argument) { static_cast<Link*>(argument)->cancelled.store(true); }
        static int read(void* argument, char* out, std::size_t count) {
            auto& x = *static_cast<Link*>(argument);
            QElapsedTimer elapsed;
            elapsed.start();
            while (!x.stopping() && elapsed.elapsed() < 10000) {
                if (x.socket.bytesAvailable()) return int(x.socket.read(out, qint64(count)));
                if (x.socket.state() != QAbstractSocket::ConnectedState) return -1;
                x.socket.waitForReadyRead(200);
            }
            return -1;
        }
        static int write(void* argument, const char* data, std::size_t count) {
            auto& x = *static_cast<Link*>(argument);
            if (x.stopping() || x.socket.state() != QAbstractSocket::ConnectedState) return -1;
            const auto wrote = x.socket.write(data, qint64(count));
            if (wrote <= 0) return -1;
            QElapsedTimer elapsed;
            elapsed.start();
            while (!x.stopping() && elapsed.elapsed() < 10000) {
                if (!x.socket.bytesToWrite() && !x.socket.encryptedBytesToWrite()) return int(wrote);
                if (x.socket.state() != QAbstractSocket::ConnectedState) return -1;
                x.socket.waitForBytesWritten(200);
            }
            return -1;
        }
    };

    static QString digest(const QSslCertificate& cert) {
        if (cert.isNull()) return {};
        return QString::fromLatin1(QCryptographicHash::hash(cert.toDer(), QCryptographicHash::Sha256).toHex());
    }

    // In pin mode we finish TLS with the certificate presented by this
    // connection, then require an exact pin before sending any credentials.
    bool connect_outer(Link& link, const Config& conf, bool discovery, bool* verify_error) {
        auto tls = QSslConfiguration::defaultConfiguration();
        tls.setProtocol(QSsl::TlsV1_2OrLater);
        tls.setPeerVerifyMode(discovery || !conf.fingerprint.isEmpty()
                                  ? QSslSocket::VerifyNone : QSslSocket::VerifyPeer);
        link.socket.setSslConfiguration(tls);
        link.socket.setPeerVerifyName(conf.host);
        link.socket.setSocketOption(QAbstractSocket::KeepAliveOption, 1);
        if (verify_error) {
            QObject::connect(&link.socket, &QSslSocket::sslErrors, &link.socket,
                             [verify_error](const QList<QSslError>& errors) {
                                 if (!errors.isEmpty()) *verify_error = true;
                             });
        }
        link.socket.connectToHostEncrypted(conf.host, quint16(conf.port));
        QElapsedTimer elapsed;
        elapsed.start();
        while (!link.stopping() && elapsed.elapsed() < 10000) {
            if (link.socket.isEncrypted()) return true;
            if (link.socket.state() == QAbstractSocket::UnconnectedState) return false;
            link.socket.waitForEncrypted(200);
        }
        return false;
    }

    bool joined(Link& link, const Config& cfg) {
        const auto hello = QJsonDocument(QJsonObject{
            {QStringLiteral("user"), cfg.username}, {QStringLiteral("password"), cfg.password},
            {QStringLiteral("room"), cfg.room}, {QStringLiteral("role"), QStringLiteral("send")}
        }).toJson(QJsonDocument::Compact) + '\n';
        if (hello.size() > 4096 || Link::write(&link, hello.constData(), std::size_t(hello.size())) != hello.size()) return false;
        QByteArray response;
        while (response.size() < 3 && !link.stopping()) {
            if (!link.socket.bytesAvailable()) {
                if (link.socket.state() != QAbstractSocket::ConnectedState) return false;
                link.socket.waitForReadyRead(200); // the other side may join later
                continue;
            }
            response += link.socket.read(3 - response.size());
            if (!QByteArrayLiteral("OK\n").startsWith(response)) return false;
        }
        return response == QByteArrayLiteral("OK\n");
    }

    void run(void* server, Serve serve, const Config& conf, const Trust& trust) {
        int delay = 1;
        while (!stop_.load()) {
            bool verify_error = false;
            Link link;
            link.stop = &stop_;
            if (connect_outer(link, conf, false, &verify_error)) {
                if (!conf.fingerprint.isEmpty() && digest(link.socket.peerCertificate()) != conf.fingerprint) return;
                if (joined(link, conf)) {
                    delay = 1;
                    serve(server, &link, Link::read, Link::write, Link::cancel, Link::is_stopping);
                }
            } else if (verify_error && conf.fingerprint.isEmpty() && !stop_.load()) {
                Link probe;
                probe.stop = &stop_;
                if (connect_outer(probe, conf, true, nullptr)) {
                    const QString pin = digest(probe.socket.peerCertificate());
                    if (!pin.isEmpty() && trust && !stop_.load()) trust(pin);
                    return;
                }
            }
            link.socket.abort();
            std::unique_lock<std::mutex> lock(mutex_);
            wake_.wait_for(lock, std::chrono::seconds(delay), [this] { return stop_.load(); });
            delay = std::min(delay * 2, 30);
        }
    }

    std::atomic<bool> stop_{false};
    std::mutex mutex_;
    std::condition_variable wake_;
    std::thread worker_;
};

}  // namespace srb_bridge_sender
