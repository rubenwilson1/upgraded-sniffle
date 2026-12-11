#pragma once

#include <QByteArray>
#include <QProcess>
#include <QString>
#include <QStringList>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <thread>

namespace srb_podcast {

// One producer thread owns one decoder process. QProcess is used with
// blocking reads on that thread only, so a full FIFO applies backpressure
// to FFmpeg without blocking the interface or growing a Qt event queue.
class Input {
public:
    using Write = std::int64_t (*)(void*, const float*, std::int64_t);
    using Finish = void (*)(void*, int);

    Input(const QString& exe, const QString& path, bool remote, void* deck,
          Write write, Finish finish)
        : worker_([this, exe, path, remote, deck, write, finish] {
            run(exe, path, remote, deck, write, finish);
        }) {}
    ~Input() { stop_.store(true); if (worker_.joinable()) worker_.join(); }
    Input(const Input&) = delete;
    Input& operator=(const Input&) = delete;

private:
    void run(const QString& exe, const QString& path, bool remote,
             void* deck, Write write, Finish finish) {
        QProcess proc;
        proc.setStandardErrorFile(QProcess::nullDevice());
        QStringList args{QStringLiteral("-nostdin"), QStringLiteral("-v"),
                         QStringLiteral("error"), QStringLiteral("-protocol_whitelist"),
                         remote ? QStringLiteral("http,https,tcp,tls,crypto,httpproxy,pipe")
                                : QStringLiteral("file,pipe")};
        if (remote) {
            args << QStringLiteral("-rw_timeout") << QStringLiteral("15000000")
                 << QStringLiteral("-user_agent") << QStringLiteral("Servicios Radio Broadcaster");
        }
        args << QStringLiteral("-i") << path << QStringLiteral("-map")
             << QStringLiteral("0:a:0") << QStringLiteral("-vn")
             << QStringLiteral("-ac") << QStringLiteral("2")
             << QStringLiteral("-ar") << QStringLiteral("44100")
             << QStringLiteral("-f") << QStringLiteral("f32le") << QStringLiteral("pipe:1");
        proc.start(exe, args, QIODevice::ReadOnly);
        if (!proc.waitForStarted(2500)) {
            if (!stop_.load()) finish(deck, 1);
            return;
        }
        proc.setReadChannel(QProcess::StandardOutput);
        std::array<float, 2048> pcm{};
        QByteArray tail;
        bool decoder_failed = false;
        auto activity = std::chrono::steady_clock::now();
        while (!stop_.load()) {
            if (proc.bytesAvailable() <= 0 && proc.state() != QProcess::NotRunning) {
                proc.waitForReadyRead(75);
            }
            const QByteArray part = proc.read(qint64(sizeof(pcm)) - tail.size());
            if (!part.isEmpty()) {
                tail += part;
                const auto frames = tail.size() / 8;
                if (frames > 0) {
                    std::memcpy(pcm.data(), tail.constData(), std::size_t(frames) * 8);
                    tail.remove(0, frames * 8);
                    std::int64_t off = 0;
                    while (off < frames && !stop_.load()) {
                        const auto n = write(deck, pcm.data() + off * 2, frames - off);
                        if (n < 0) { decoder_failed = true; break; }
                        if (n == 0) std::this_thread::sleep_for(std::chrono::milliseconds(10));
                        off += n;
                    }
                    if (decoder_failed) break;
                }
                activity = std::chrono::steady_clock::now();
            } else if (proc.state() == QProcess::NotRunning) {
                decoder_failed = proc.exitStatus() != QProcess::NormalExit ||
                                 proc.exitCode() != 0 || !tail.isEmpty();
                break;
            } else if (std::chrono::steady_clock::now() - activity > std::chrono::seconds(15)) {
                decoder_failed = true;
                break;
            }
        }
        if (proc.state() != QProcess::NotRunning) {
            proc.kill();
            proc.waitForFinished(500);
        }
        if (!stop_.load()) finish(deck, decoder_failed ? 1 : 0);
    }

    std::atomic<bool> stop_{false};
    std::thread worker_;
};

}  // namespace srb_podcast
