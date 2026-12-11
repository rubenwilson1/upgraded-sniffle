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

int main() {
    test_json_bool_present();
    test_json_bool_absent_or_invalid();
    return 0;
}
