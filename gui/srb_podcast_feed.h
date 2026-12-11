#pragma once

#include <QByteArray>
#include <QString>
#include <QStringList>
#include <QUrl>
#include <QXmlStreamReader>
#include <cmath>

namespace srb_podcast {

inline constexpr qsizetype max_feed_bytes = 8 * 1024 * 1024;

struct Episode {
    QUrl url;
    double duration = 0;
};

enum class FeedError { none, too_large, invalid_xml, no_audio };

inline bool http_url(const QUrl& url) {
    return url.isValid() && !url.host().isEmpty() &&
           (url.scheme() == QStringLiteral("http") ||
            url.scheme() == QStringLiteral("https"));
}

inline double feed_duration(const QString& text) {
    const QStringList parts = text.trimmed().split(QLatin1Char(':'));
    if (parts.size() > 3) return 0;
    double duration = 0;
    for (const QString& part : parts) {
        bool ok = false;
        const double v = part.toDouble(&ok);
        if (!ok || !std::isfinite(v) || v < 0) return 0;
        duration = duration * 60 + v;
    }
    return std::isfinite(duration) ? duration : 0;
}

// The first playable RSS enclosure, as in the Python scheduler. Resolve
// relative links against the feed's final URL after redirects. Parse the
// complete document before trusting any episode, and accept no DTD.
inline FeedError parse_feed(const QByteArray& bytes, const QUrl& feed_url,
                            Episode& episode) {
    episode = Episode{};
    if (bytes.size() > max_feed_bytes) return FeedError::too_large;
    if (bytes.isEmpty()) return FeedError::invalid_xml;
    QXmlStreamReader xml(bytes);
    Episode first;
    Episode item;
    int depth = 0;
    int item_depth = 0;
    while (!xml.atEnd()) {
        const auto token = xml.readNext();
        if (token == QXmlStreamReader::DTD) return FeedError::invalid_xml;
        if (token == QXmlStreamReader::StartElement) {
            ++depth;
            if (depth == 1 && xml.qualifiedName() != QLatin1String("rss")) {
                return FeedError::invalid_xml;
            }
            if (!item_depth && xml.qualifiedName() == QLatin1String("item")) {
                item_depth = depth;
                item = Episode{};
            } else if (item_depth && depth == item_depth + 1) {
                if (item.url.isEmpty() &&
                    xml.qualifiedName() == QLatin1String("enclosure")) {
                    const auto attrs = xml.attributes();
                    const QString href = attrs.value(QStringLiteral("url")).toString().trimmed();
                    const QString mime = attrs.value(QStringLiteral("type")).toString().trimmed();
                    if (!href.isEmpty() && (mime.isEmpty() ||
                        mime.startsWith(QLatin1String("audio/"), Qt::CaseInsensitive))) {
                        const QUrl resolved = feed_url.resolved(QUrl(href));
                        if (http_url(resolved)) item.url = resolved;
                    }
                } else if (xml.name() == QLatin1String("duration") &&
                           xml.namespaceUri() == QLatin1String(
                               "http://www.itunes.com/dtds/podcast-1.0.dtd")) {
                    item.duration = feed_duration(xml.readElementText(
                        QXmlStreamReader::SkipChildElements));
                    --depth;
                }
            }
        } else if (token == QXmlStreamReader::EndElement) {
            if (item_depth && depth == item_depth) {
                if (first.url.isEmpty() && !item.url.isEmpty()) first = item;
                item_depth = 0;
            }
            --depth;
        }
    }
    if (xml.hasError()) return FeedError::invalid_xml;
    if (first.url.isEmpty()) return FeedError::no_audio;
    episode = first;
    return FeedError::none;
}

}  // namespace srb_podcast
