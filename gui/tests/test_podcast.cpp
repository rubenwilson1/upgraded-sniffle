#include "../srb_podcast_fetch.h"
#include <QCoreApplication>
#include <QEventLoop>
#include <QTcpServer>
#include <QTcpSocket>
#include <QTemporaryDir>
#include <cstdlib>
#include <iostream>

static void check(bool pass, const char* why) {
    if (!pass) { std::cerr << why << '\n'; std::exit(EXIT_FAILURE); }
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    using namespace srb_podcast;
    QTcpServer server;
    check(server.listen(QHostAddress::LocalHost), "loopback listener");
    const auto url = [&server](const QString& path) {
        return QUrl(QStringLiteral("http://127.0.0.1:%1%2").arg(server.serverPort()).arg(path));
    };
    const QByteArray rss = R"xml(<?xml version="1.0"?>
<rss xmlns:i="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<item><enclosure url="bad.mp4" type="video/mp4"/></item>
<item><i:duration>01:02:03</i:duration><enclosure url="./audio.mp3?x=1&amp;y=2" type="audio/mpeg"/></item>
<item><enclosure url="later.mp3"/></item>
</channel></rss>)xml";
    Episode episode;
    check(parse_feed(rss, url("/feed"), episode) == FeedError::none, "parse valid RSS");
    check(episode.url == url("/audio.mp3?x=1&y=2") && episode.duration == 3723,
          "first audio enclosure and correct duration");
    check(parse_feed(rss + "<broken", url("/feed"), episode) == FeedError::invalid_xml,
          "reject trailing invalid XML without emitting an episode");
    check(parse_feed("<!DOCTYPE rss><rss/>", url("/feed"), episode) == FeedError::invalid_xml,
          "reject DTD");
    check(parse_feed("<rss><channel><item><enclosure url='file:///tmp/audio.mp3'/></item></channel></rss>",
          url("/feed"), episode) == FeedError::no_audio, "reject non-HTTP enclosures");
    check(parse_feed(QByteArray(max_feed_bytes + 1, 'x'), url("/feed"), episode) == FeedError::too_large,
          "reject oversize feed");
    check(feed_duration("07:30") == 450 && feed_duration("3600") == 3600 &&
          feed_duration("0") == 0 && feed_duration("abc") == 0, "duration formats");

    int feeds = 0, media = 0;
    const QByteArray sample("ID3recorded episode audio", 25);
    QObject::connect(&server, &QTcpServer::newConnection, &app, [&] {
        while (auto* sock = server.nextPendingConnection()) {
            QObject::connect(sock, &QTcpSocket::disconnected, sock, &QObject::deleteLater);
            QObject::connect(sock, &QTcpSocket::readyRead, sock, [&, sock] {
                if (!sock->canReadLine()) return;
                const QByteArray line = sock->readLine();
                if (line.contains(" /audio.mp3?")) {
                    ++media;
                } else {
                    ++feeds;
                }
                const QByteArray bytes = line.contains(" /audio.mp3?") ? sample : rss;
                const QByteArray mime = line.contains(" /audio.mp3?") ? "audio/mpeg" : "application/rss+xml";
                sock->write("HTTP/1.1 200 OK\r\nContent-Type: " + mime +
                            "\r\nContent-Length: " + QByteArray::number(bytes.size()) +
                            "\r\nConnection: close\r\n\r\n" + bytes);
                sock->disconnectFromHost();
            });
        }
    });
    QTemporaryDir temporary;
    check(temporary.isValid(), "test cache directory");
    Fetcher fetch(QDir(temporary.path()));
    QEventLoop loop;
    const auto run = [&loop] {
        QTimer timeout;
        timeout.setSingleShot(true);
        QObject::connect(&timeout, &QTimer::timeout, &loop, [&loop] { loop.exit(1); });
        timeout.start(5000);
        check(loop.exec() == 0, "request returned before deadline");
    };
    fetch.request(url("/feed"), false, [&](const Episode& got, const QString& path,
                                           const QString& error) {
        check(got.duration == 3723 && path.isEmpty() && error.isEmpty(), "stream URL only");
        loop.quit();
    });
    run();
    check(feeds == 1 && media == 0, "resolving stream does not download episode");
    fetch.request(url("/feed"), true);
    fetch.request(url("/feed"), true, [&](const Episode&, const QString& path, const QString& error) {
        QFile f(path);
        check(error.isEmpty() && f.open(QIODevice::ReadOnly) && f.readAll() == sample, "complete cached media");
        loop.quit();
    });
    run();
    check(feeds == 2 && media == 1, "joins active precache request");
    fetch.request(url("/feed"), true, [&](const Episode&, const QString& path, const QString& error) {
        check(error.isEmpty() && QFileInfo(path).isFile(), "cache hit");
        loop.quit();
    });
    run();
    check(feeds == 3 && media == 1, "cache hit does not fetch media twice");
    const QString rejected = QDir(temporary.path()).filePath(QStringLiteral("invalid.mp3"));
    {
        CacheWriter writer(rejected);
        check(writer.open(), "open temporary episode");
        check(!writer.append("<html>not playable</html>"), "reject HTML media");
    }
    check(!QFileInfo::exists(rejected), "reject without leaving a cached file");
    check(feed_duration("1e400") == 0, "reject non-finite duration");
    std::cout << "podcast feed/cache/fetch: ok\n";
}
