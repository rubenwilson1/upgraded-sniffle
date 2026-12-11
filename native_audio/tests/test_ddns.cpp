// Pruebas del gestor de DNS dinámico: URLs, autenticación y lectura de
// respuestas. Todo local; ninguna prueba toca la red ni registros reales.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../ddns.cpp"
#include <cassert>
#include <cstring>
#include <string>

static std::string build(const char* kind, const char* host, const char* zone,
                         const char* user, const char* pass, const char* url,
                         const char* ip, std::string* auth = nullptr,
                         std::string* err = nullptr) {
    char u[1024] = {0}, a[512] = {0}, e[256] = {0};
    const int ok = srb_ddns_build_request(kind, host, zone, user, pass, url,
                                          ip, u, sizeof(u), a, sizeof(a), e,
                                          sizeof(e));
    if (auth) *auth = a;
    if (err) *err = e;
    return ok ? std::string(u) : std::string();
}

static void test_dyndns2_providers() {
    std::string auth;
    const std::string noip =
        build("noip", "casa.example.com", nullptr, "ruben", "secreta",
              nullptr, "203.0.113.7", &auth);
    assert(noip ==
           "https://dynupdate.no-ip.com/nic/update?hostname=casa.example.com&"
           "myip=203.0.113.7");
    // "ruben:secreta" en base64.
    assert(auth == "Basic cnViZW46c2VjcmV0YQ==");

    const std::string dyn =
        build("dyndns", "radio.example.net", nullptr, "u", "p", nullptr,
              "198.51.100.2", &auth);
    assert(dyn ==
           "https://members.dyndns.org/nic/update?hostname=radio.example.net&"
           "myip=198.51.100.2");
    assert(auth == "Basic dTpw");  // "u:p"

    const std::string ovh =
        build("ovh", "fm.example.eu", nullptr, "u", "p", nullptr,
              "192.0.2.9", &auth);
    assert(ovh ==
           "https://www.ovh.com/nic/update?hostname=fm.example.eu&system="
           "dyndns&myip=192.0.2.9");

    // Faltan credenciales: error claro, sin petición.
    std::string err;
    assert(build("noip", "casa.example.com", nullptr, "", "", nullptr,
                 "203.0.113.7", nullptr, &err)
               .empty() &&
           !err.empty());
}

static void test_url_modes() {
    std::string auth;
    // La webcall de cPanel va tal cual (la clave vive en la URL).
    const std::string cpanel =
        build("cpanel_url", nullptr, nullptr, nullptr, nullptr,
              "https://hosting.example:2083/cpanelwebcall/CLAVEDEPRUEBA",
              "203.0.113.7", &auth);
    assert(cpanel == "https://hosting.example:2083/cpanelwebcall/CLAVEDEPRUEBA");
    assert(auth.empty());

    // URL personalizada con marcador {ip}.
    const std::string custom =
        build("custom_url", nullptr, nullptr, nullptr, nullptr,
              "https://dns.example/update?token=T&ip={ip}", "203.0.113.7",
              &auth);
    assert(custom == "https://dns.example/update?token=T&ip=203.0.113.7");

    std::string err;
    assert(build("cpanel_url", nullptr, nullptr, nullptr, nullptr, "",
                 "203.0.113.7", nullptr, &err)
               .empty() &&
           !err.empty());
}

static void test_cpanel_api() {
    std::string auth;
    const std::string api =
        build("cpanel_api", "radio.example.com", "example.com", "ruben",
              "TOKENAPI", nullptr, "203.0.113.7", &auth);
    assert(api ==
           "https://radio.example.com:2083/json-api/cpanel?cpanel_jsonapi_"
           "apiversion=2&cpanel_jsonapi_module=ZoneEdit&cpanel_jsonapi_func="
           "edit_zone_record&domain=example.com&name=radio.example.com.&type="
           "A&address=203.0.113.7");
    assert(auth == "cpanel ruben:TOKENAPI");

    std::string err;
    assert(build("cpanel_api", "radio.example.com", "", "ruben", "TOKENAPI",
                 nullptr, "203.0.113.7", nullptr, &err)
               .empty() &&
           !err.empty());
}

static void test_results() {
    char d[128] = {0};
    assert(srb_ddns_result("noip", 200, "good 203.0.113.7", d, sizeof(d)) == 0);
    assert(srb_ddns_result("noip", 200, "nochg 203.0.113.7", d, sizeof(d)) ==
           1);
    assert(srb_ddns_result("ovh", 200, "badauth", d, sizeof(d)) == 2);
    assert(std::strcmp(d, "badauth") == 0);
    assert(srb_ddns_result("dyndns", 200, "911", d, sizeof(d)) == 2);
    // Modos por URL: manda el código HTTP.
    assert(srb_ddns_result("cpanel_url", 200, "<html>ok</html>", d,
                           sizeof(d)) == 0);
    assert(srb_ddns_result("custom_url", 403, "", d, sizeof(d)) == 2);
    assert(std::strcmp(d, "HTTP 403") == 0);
    assert(srb_ddns_result("cpanel_api", 200, "{}", d, sizeof(d)) == 0);
}

int main() {
    test_dyndns2_providers();
    test_url_modes();
    test_cpanel_api();
    test_results();
    return 0;
}
