#pragma once

#include "srb_podcast_feed.h"
#include <QCryptographicHash>
#include <QDir>
#include <QFileInfo>
#include <QSaveFile>
#include <QSet>

namespace srb_podcast {

inline constexpr qint64 max_episode_bytes = 1024ll * 1024ll * 1024ll;

inline QString cache_path(const QDir& directory, const QUrl& url) {
    // Python usa la URL (incluida su query) y una extensión conocida.
    static const QSet<QString> extensions = {
        QStringLiteral("mp3"), QStringLiteral("wav"), QStringLiteral("flac"),
        QStringLiteral("ogg"), QStringLiteral("opus"), QStringLiteral("m4a"),
        QStringLiteral("aac"), QStringLiteral("wma"), QStringLiteral("aiff"),
        QStringLiteral("aif"), QStringLiteral("alac")};
    QString ext = QFileInfo(url.path()).suffix().toLower();
    if (!extensions.contains(ext)) ext = QStringLiteral("mp3");
    const QByteArray key = QCryptographicHash::hash(
        url.toEncoded(), QCryptographicHash::Sha256).toHex();
    return directory.filePath(QString::fromLatin1(key) + QLatin1Char('.') + ext);
}

inline bool audio_header(const QByteArray& head) {
    return head.startsWith("ID3") || head.startsWith("OggS") ||
           head.startsWith("fLaC") ||
           (head.size() >= 12 && head.startsWith("RIFF") &&
               head.mid(8, 4) == "WAVE") ||
           (head.size() >= 12 && head.mid(4, 4) == "ftyp") ||
           (head.size() >= 2 && static_cast<unsigned char>(head.at(0)) == 0xff &&
               (static_cast<unsigned char>(head.at(1)) & 0xe0) == 0xe0);
}

// Guarda de forma atómica; contenido parcial o que no es audio nunca se
// convierte en un acierto de caché. Consumir piezas pequeñas desde la red.
class CacheWriter {
public:
    explicit CacheWriter(const QString& path) : file_(path) {}
    bool open() { return file_.open(QIODevice::WriteOnly); }
    bool append(const QByteArray& bytes) {
        if (bytes.size() > max_episode_bytes - size_) return false;
        if (header_.size() < 16) header_ += bytes.left(16 - header_.size());
        if (header_.size() >= 16 && !audio_header(header_)) return false;
        if (file_.write(bytes) != bytes.size()) return false;
        size_ += bytes.size();
        return true;
    }
    bool commit() { return size_ > 0 && audio_header(header_) && file_.commit(); }
private:
    QSaveFile file_;
    QByteArray header_;
    qint64 size_ = 0;
};

}  // namespace srb_podcast
