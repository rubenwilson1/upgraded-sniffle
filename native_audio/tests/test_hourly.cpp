// Pruebas de los nombres candidatos de la locución horaria: formato 12/24
// horas, orden (primero el configurado), sin repetidos y las 8 extensiones
// de la app actual. Todo local.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../hourly.cpp"
#include <cassert>
#include <cstring>
#include <string>
#include <vector>

static std::vector<std::string> names(int hour, int minute, int format24) {
    char buf[24 * 16] = {0};
    const int n = srb_hourly_names(hour, minute, format24, buf, 16, 24);
    assert(n > 0);
    std::vector<std::string> out;
    for (int i = 0; i < n; ++i) out.emplace_back(buf + i * 16);
    return out;
}

static void test_formato_24_primero() {
    const auto n = names(11, 30, 1);
    assert(n.size() == 8);  // horas 11 y 11 (12h) coinciden: una sola
    assert(n.front() == "h11m30.mp3");
    assert(n[7] == "h11m30.opus");  // las 8 extensiones de la primera hora
}

static void test_formato_24_distinto_12() {
    const auto n = names(23, 5, 1);
    assert(n.size() == 16);
    assert(n.front() == "h23m05.mp3");   // primero el formato configurado
    assert(n[8] == "h11m05.mp3");        // luego el nombre en 12 horas
}

static void test_formato_12_primero() {
    const auto n = names(23, 5, 0);
    assert(n.size() == 16);
    assert(n.front() == "h11m05.mp3");   // primero el formato configurado
    assert(n[8] == "h23m05.mp3");
}

static void test_medianoche_24_incluye_12() {
    const auto n = names(0, 0, 1);
    assert(n.size() == 16);  // horas 0 y 12 (0 % 12 == 0 deduplica)
    assert(n.front() == "h00m00.mp3");
    assert(n[8] == "h12m00.mp3");
}

static void test_medianoche_12_incluye_00() {
    const auto n = names(0, 0, 0);
    assert(n.size() == 16);
    assert(n.front() == "h00m00.mp3");   // 0 % 12 = 0, como la app actual
    assert(n[8] == "h12m00.mp3");
}

static void test_mediodia_12() {
    const auto n = names(12, 59, 0);
    assert(n.size() == 16);
    assert(n.front() == "h00m59.mp3");   // 12 % 12 = 0, como la app actual
    assert(n[8] == "h12m59.mp3");
}

static void test_invalidos() {
    char buf[16] = {0};
    assert(srb_hourly_names(-1, 0, 1, buf, 16, 24) == -1);
    assert(srb_hourly_names(24, 0, 1, buf, 16, 24) == -1);
    assert(srb_hourly_names(0, 60, 1, buf, 16, 24) == -1);
    assert(srb_hourly_names(0, 0, 1, nullptr, 16, 24) == -1);
    assert(srb_hourly_names(0, 0, 1, buf, 8, 24) == -1);
}

int main() {
    test_formato_24_primero();
    test_formato_24_distinto_12();
    test_formato_12_primero();
    test_medianoche_24_incluye_12();
    test_medianoche_12_incluye_00();
    test_mediodia_12();
    test_invalidos();
    return 0;
}
