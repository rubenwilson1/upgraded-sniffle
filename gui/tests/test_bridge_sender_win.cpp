// Windows origin paired with the existing Python bridge and receiver.
#include "../srb_bridge_sender.h"
#include <QCoreApplication>
#include <cstdlib>
#include <cstring>
#include <iostream>

extern "C" {
void* srb_ds_create(int (*)(const char*, const char*, int, void*), void*);
int srb_ds_listen(void*, const char*, int, const char*, const char*);
void srb_ds_destroy(void*);
int srb_ds_port(void*);
int srb_ds_publish(void*, int, const unsigned char*, int);
int srb_ds_serve_carrier(void*, void*, int (*)(void*, char*, std::size_t),
                        int (*)(void*, const char*, std::size_t), void (*)(void*), bool (*)(void*));
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    if (argc != 5) return 2;
    if (!QSslSocket::supportsSsl()) {
        std::cerr << "No packaged TLS backend\n";
        return 3;
    }
    void* server = srb_ds_create(+[](const char* user, const char* pass, int rate, void*) {
        return int(std::strcmp(user, "origin-test") == 0 &&
                   std::strcmp(pass, "origin-loopback-only") == 0 && rate == 128000);
    }, nullptr);
    if (!server || !srb_ds_listen(server, "127.0.0.1", 0, argv[1], argv[2])) {
        srb_ds_destroy(server);
        std::cerr << "Could not start origin TLS listener\n";
        return 4;
    }
    std::cout << srb_ds_port(server) << std::endl;
    srb_bridge_sender::Config cfg;
    cfg.host = QStringLiteral("127.0.0.1");
    cfg.port = std::atoi(argv[3]);
    cfg.room = QStringLiteral("room_loopback_test_2026");
    cfg.username = QStringLiteral("bridge-test");
    cfg.password = QStringLiteral("bridge-loopback-only");
    cfg.fingerprint = QString::fromLatin1(argv[4]);
    const unsigned char packet[] = {0x10, 0x02, 0x20, 0x03};
    bool published = false;
    {
        srb_bridge_sender::Sender sender(server, srb_ds_serve_carrier, cfg, {});
        QElapsedTimer timer;
        timer.start();
        while (timer.elapsed() < 15000) {
            if (srb_ds_publish(server, 128000, packet, sizeof(packet)) > 0) {
                published = true;
                if (timer.elapsed() > 6000) break;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
        if (!published) std::cerr << "No authenticated origin subscriber\n";
        std::cerr << "Bridge sender: stopping\n";
    }
    std::cerr << "Origin server: stopping\n";
    srb_ds_destroy(server);
    std::cerr << "Origin server: stopped\n";
    return published ? 0 : 5;
}
