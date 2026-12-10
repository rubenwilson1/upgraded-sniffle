#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../srb_clock.cpp"
#include <cassert>
#ifndef _WIN32
#include <arpa/inet.h>
#endif


#ifndef _WIN32
static void test_udp_loopback() {
    UdpSocket server;
    server.fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    assert(server.fd >= 0 && server.timeouts());
    sockaddr_in loop{};
    loop.sin_family = AF_INET;
    loop.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    assert(bind(server.fd, reinterpret_cast<sockaddr*>(&loop), sizeof(loop)) == 0);
    socklen_t size = sizeof(loop);
    assert(getsockname(server.fd, reinterpret_cast<sockaddr*>(&loop), &size) == 0);
    std::thread t([&] {
        sockaddr_in from{};
        socklen_t length = sizeof(from);
        std::array<uint8_t, kPacketSize> req{}, reply{};
        const auto source = reinterpret_cast<sockaddr*>(&from);
        assert(recvfrom(server.fd, req.data(), req.size(), 0, source, &length) == kPacketSize);
        const auto server_received = unix_now() + .75;
        assert(req[0] == 0x23);
        reply[0] = 0x24;
        reply[1] = 2;
        std::copy_n(req.begin() + 40, 8, reply.begin() + 24);
        write_stamp(reply.data() + 32, server_received);
        write_stamp(reply.data() + 40, unix_now() + .75);
        assert(sendto(server.fd, reply.data(), reply.size(), 0, source, length) == kPacketSize);
    });
    addrinfo addr{};
    addr.ai_family = AF_INET;
    addr.ai_socktype = SOCK_DGRAM;
    addr.ai_protocol = IPPROTO_UDP;
    addr.ai_addr = reinterpret_cast<sockaddr*>(&loop);
    addr.ai_addrlen = size;
    double offset = 0;
    assert(query_once(addr, offset) == Reply::sample);
    assert(std::abs(offset - .75) < .1);
    t.join();
}
#endif

static void test_server_list() {
    // Limpieza: separadores, espacios, inválidos y duplicados, sin máximo.
    auto hosts = clean_hosts(" uno.example ;mal host!;uno.example;dos.example;;");
    assert((hosts == std::vector<std::string>{"uno.example", "dos.example"}));
    assert(clean_hosts(";;;").empty());
    assert(clean_hosts("a;b;c;d;e;f;g;h;i;j").size() == 10);

    // Con el primero caído se usa el segundo y pasa a ser el activo.
    const std::vector<std::string> pool{"caído.example", "vivo.example", "tercero.example"};
    int intentos = 0;
    auto round = first_responding(pool, 0,
        [&](const std::string& host) {
            ++intentos;
            return host == "vivo.example" ? std::vector<double>{.25} : std::vector<double>{};
        },
        [] { return false; });
    assert(round.second == 1 && round.first.size() == 1 && intentos == 2);
    // Rondas siguientes: empieza por el activo, sin martillear el caído.
    intentos = 0;
    round = first_responding(pool, round.second,
        [&](const std::string&) { ++intentos; return std::vector<double>{.25}; },
        [] { return false; });
    assert(round.second == 1 && intentos == 1);
    // Todos caídos: fallo sin elegir ninguno.
    round = first_responding(pool, 0, [](const std::string&) { return std::vector<double>{}; }, [] { return false; });
    assert(round.second == pool.size() && round.first.empty());
    // Parada a mitad de ronda.
    round = first_responding(pool, 0, [](const std::string&) { return std::vector<double>{}; }, [] { return true; });
    assert(round.second == pool.size());

    // Configuración por lista y servidor activo visible fuera.
    assert(!srb_clock_ntp_configure_servers(1, ";;;", "", 900, 0));
    assert(srb_clock_ntp_configure_servers(1, "127.0.0.2;127.0.0.3", "127.0.0.3", 900, 0));
    char name[256];
    assert(srb_clock_ntp_active_server(name, sizeof name) > 0 && std::string(name) == "127.0.0.3");
    assert(srb_clock_ntp_configure_servers(0, "", "", 900, 0));
}

int main() {
    std::array<uint8_t, kPacketSize> req{}, reply{};
    double offset = 0;
    const double sent = 2100000000.0; // Después del cambio de era NTP
    write_stamp(req.data() + 40, sent);
    reply[0] = 0x24;
    reply[1] = 2;
    std::memcpy(reply.data()+24, req.data()+40, 8);
    write_stamp(reply.data()+32, sent+1.020);
    write_stamp(reply.data()+40, sent+1.030);
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::sample);
    assert(std::abs(offset-1) < .00001);
    assert(sample_offset(req.data(), reply.data(), 47, sent, sent+.050, offset) == Reply::invalid);
    ++reply[24];
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::invalid);
    --reply[24];
    reply[1]=0;
    assert(sample_offset(req.data(), reply.data(), 48, sent, sent+.050, offset) == Reply::stop_server);
    assert(srb_clock_offset_us()==0);
    int64_t offset_us=-1, age=0;
    assert(srb_clock_ntp_status(&offset_us, &age)==kIdle && offset_us==0 && age==-1);
    assert(srb_clock_ntp_configure(0, "", 900, 0));
    assert(!srb_clock_ntp_configure(1, "", 900, 0));
    assert(srb_clock_offset_us()==0);
#ifndef _WIN32
    test_udp_loopback();
#endif
    test_server_list();
}
