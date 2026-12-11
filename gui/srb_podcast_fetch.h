#pragma once

#include "srb_podcast_cache.h"
#include <QFile>
#include <QHash>
#include <QList>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QTimer>
#include <functional>
#include <memory>
#include <utility>

namespace srb_podcast {

// Resolves RSS and optionally stores its episode. Callbacks and network
// operations run on the owner's Qt thread; playback remains its own job.
class Fetcher final : public QObject {
public:
    using Completion = std::function<void(const Episode&, const QString&,
                                          const QString&)>;

    explicit Fetcher(QDir directory, QObject* parent = nullptr)
        : QObject(parent), network_(new QNetworkAccessManager(this)),
          directory_(std::move(directory)) {}

    void request(const QUrl& feed, bool download, Completion on_done = {}) {
        if (!http_url(feed)) {
            if (on_done) on_done({}, {}, tr("La URL del RSS debe ser HTTP o HTTPS"));
            return;
        }
        const QByteArray key = (download ? QByteArrayLiteral("file:") :
                                 QByteArrayLiteral("stream:")) + feed.toEncoded();
        auto found = pending_.find(key);
        if (found != pending_.end()) {
            if (on_done) found.value()->callbacks.append(std::move(on_done));
            return;
        }
        auto job = std::make_shared<Job>();
        job->download = download;
        if (on_done) job->callbacks.append(std::move(on_done));
        pending_.insert(key, job);
        auto* reply = get(feed);
        const auto read_feed = [job, reply]() {
            if (!job->error.isEmpty()) return;
            const qint64 left = max_feed_bytes - job->feed.size();
            job->feed += reply->read(left + 1);
            if (job->feed.size() > max_feed_bytes) {
                job->error = tr("RSS demasiado grande");
                reply->abort();
            }
        };
        QTimer::singleShot(60000, reply, [reply] {
            if (!reply->isFinished()) reply->abort();
        });
        connect(reply, &QIODevice::readyRead, this, read_feed);
        connect(reply, &QNetworkReply::finished, this,
                [this, key, job, reply, read_feed]() {
            reply->deleteLater();
            if (job->error.isEmpty() && !successful(reply)) {
                job->error = tr("No se pudo leer el RSS");
            }
            if (job->error.isEmpty()) read_feed();
            if (job->error.isEmpty()) {
                switch (parse_feed(job->feed, reply->url(), job->episode)) {
                case FeedError::none: break;
                case FeedError::too_large: job->error = tr("RSS demasiado grande"); break;
                case FeedError::invalid_xml: job->error = tr("RSS no válido"); break;
                case FeedError::no_audio: job->error = tr("RSS sin episodio de audio disponible"); break;
                }
            }
            job->feed.clear();
            if (!job->error.isEmpty() || !job->download) finish(key, job);
            else download_episode(key, job);
        });
    }

private:
    struct Job {
        bool download = false;
        QList<Completion> callbacks;
        QByteArray feed;
        Episode episode;
        QString path;
        QString error;
        std::unique_ptr<CacheWriter> writer;
    };

    QNetworkReply* get(const QUrl& url) {
        QNetworkRequest req(url);
        req.setHeader(QNetworkRequest::UserAgentHeader,
                      QStringLiteral("Servicios Radio Broadcaster"));
        // Same-scheme or HTTP to HTTPS, no local-file redirection.
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute,
                         QNetworkRequest::NoLessSafeRedirectPolicy);
        req.setMaximumRedirectsAllowed(8);
        req.setTransferTimeout(30000);
        auto* reply = network_->get(req);
        reply->setReadBufferSize(128 * 1024);
        return reply;
    }

    static bool successful(const QNetworkReply* reply) {
        const int status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        return reply->error() == QNetworkReply::NoError && http_url(reply->url()) &&
               status >= 200 && status < 300 && status != 206;
    }

    void finish(const QByteArray& key, const std::shared_ptr<Job>& job) {
        pending_.remove(key);
        job->writer.reset();
        for (const auto& callback : std::as_const(job->callbacks)) {
            callback(job->episode, job->error.isEmpty() ? job->path : QString(), job->error);
        }
    }

    void download_episode(const QByteArray& key, const std::shared_ptr<Job>& job) {
        if (!QDir().mkpath(directory_.absolutePath())) {
            job->error = tr("No se pudo crear la caché del podcast");
            finish(key, job);
            return;
        }
        job->path = cache_path(directory_, job->episode.url);
        QFile cached(job->path);
        if (QFileInfo(cached).isFile() && cached.open(QIODevice::ReadOnly)) {
            const bool valid = cached.size() <= max_episode_bytes && audio_header(cached.read(16));
            cached.close();
            if (valid) {
                finish(key, job);
                return;
            }
        }
        job->writer = std::make_unique<CacheWriter>(job->path);
        if (!job->writer->open()) {
            job->error = tr("No se pudo abrir la caché del podcast");
            finish(key, job);
            return;
        }
        auto* reply = get(job->episode.url);
        QTimer::singleShot(10 * 60 * 1000, reply, [reply] {
            if (!reply->isFinished()) reply->abort();
        });
        const auto consume = [job, reply]() {
            if (!job->error.isEmpty()) return;
            while (reply->bytesAvailable() > 0) {
                const QByteArray bytes = reply->read(65536);
                if (bytes.isEmpty()) return;
                if (!job->writer->append(bytes)) {
                    job->error = tr("Episodio no válido, demasiado grande o no se pudo guardar");
                    if (!reply->isFinished()) reply->abort();
                    return;
                }
            }
        };
        connect(reply, &QIODevice::readyRead, this, consume);
        connect(reply, &QNetworkReply::finished, this, [this, key, job, reply, consume]() {
            reply->deleteLater();
            if (job->error.isEmpty() && !successful(reply)) {
                job->error = tr("No se pudo descargar el episodio");
            }
            if (job->error.isEmpty()) consume();
            if (job->error.isEmpty() && !job->writer->commit()) {
                job->error = tr("El episodio no contiene audio o no se pudo guardar");
            }
            finish(key, job);
        });
    }

    QNetworkAccessManager* network_;
    QDir directory_;
    QHash<QByteArray, std::shared_ptr<Job>> pending_;
};

}  // namespace srb_podcast
