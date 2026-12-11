// Pruebas del saludo del servidor directo: extracción JSON tolerante,
// incluida la marca "srb_clock_v1" de la cadena de hora.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../direct_server.cpp"
#include <cassert>
#include <string>

static void test_json_bool_present() {
    bool out = false;
    assert(ds_json_bool(
               "{\"user\":\"una\",\"password\":\"x\",\"bitrate\":128000,"
               "\"srb_clock_v1\":true}",
               "srb_clock_v1", &out) &&
           out);
    assert(ds_json_bool("{\"srb_clock_v1\": false}", "srb_clock_v1", &out) &&
           !out);
    // Con espacios tras los dos puntos, como tolera JSON.
    assert(ds_json_bool("{ \"srb_clock_v1\" :  true }", "srb_clock_v1",
                        &out) &&
           out);
}

static void test_json_bool_absent_or_invalid() {
    bool out = true;
    // Ausencia: no es error; el servidor simplemente no envía hora.
    assert(!ds_json_bool("{\"user\":\"una\"}", "srb_clock_v1", &out));
    // Una clave con prefijo común no casa (la comilla de cierre protege).
    assert(!ds_json_bool("{\"srb_clock_v1x\":true}", "srb_clock_v1", &out));
    // Valores que no son true/false literales no valen.
    assert(!ds_json_bool("{\"srb_clock_v1\":1}", "srb_clock_v1", &out));
    assert(!ds_json_bool("{\"srb_clock_v1\":\"true\"}", "srb_clock_v1", &out));
    assert(!ds_json_bool("{\"srb_clock_v1\":tru}", "srb_clock_v1", &out));
}

static void test_byte_transport_fragments() {
    struct Carrier {
        std::string received = "second";
        std::string sent;
    } carrier;
    const srb_direct::ByteTransport io{
        &carrier,
        +[](void* state, char* data, std::size_t size) -> int {
            auto& c = *static_cast<Carrier*>(state);
            if (size < c.received.size() || c.received.empty()) return 0;
            std::memcpy(data, c.received.data(), c.received.size());
            const auto count = static_cast<int>(c.received.size());
            c.received.clear();
            return count;
        },
        +[](void* state, const char* data, std::size_t size) -> int {
            const std::size_t part = size >= 2 ? 2 : size;
            static_cast<Carrier*>(state)->sent.append(data, part);
            return static_cast<int>(part);
        },
    };
    assert(io.write_all("012345678", 9) && carrier.sent == "012345678");
    std::vector<char> buffer{'f','i','r','s','t'};
    assert(io.read_more(buffer));
    assert(std::string(buffer.begin(), buffer.end()) == "firstsecond");
    assert(!io.read_more(buffer) && buffer.size() == 11);
    auto stopped = io;
    stopped.write = +[](void*, const char*, std::size_t) -> int { return -1; };
    assert(!stopped.write_all("data", 4));
}

int main() {
    test_byte_transport_fragments();
    test_json_bool_present();
    test_json_bool_absent_or_invalid();
    return 0;
}
