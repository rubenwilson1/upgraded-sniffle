// DNS dinámico (gestor de la pestaña Red): construcción de peticiones e
// interpretación de respuestas, sin E/S. La ventana hace el HTTPS con
// QNetworkAccessManager; aquí solo vive la lógica comprobable con pruebas.
//
// Modos acordados con Rubén (8 dic 2026):
//  - No-IP, DynDNS y OVH: protocolo estándar dyndns2 (host, usuario y
//    contraseña, auth Basic).
//  - cPanel: URL de actualización propia (la clave va dentro), modo
//    "cpanel_url", y modo API con usuario y token ("cpanel_api").
//  - "custom_url": URL personalizada para otros hostings; si contiene
//    "{ip}" se sustituye por la IP pública.
#include <cstdint>
#include <cstring>
#include <string>

#ifdef _WIN32
#define SRB_EXPORT __declspec(dllexport)
#else
#define SRB_EXPORT __attribute__((visibility("default")))
#endif

namespace {

std::string ddns_base64(const std::string& in) {
    static const char tbl[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    unsigned val = 0;
    int bits = -6;
    for (const unsigned char c : in) {
        val = (val << 8) + c;
        bits += 8;
        while (bits >= 0) {
            out.push_back(tbl[(val >> bits) & 0x3F]);
            bits -= 6;
        }
    }
    if (bits > -6) out.push_back(tbl[((val << 8) >> (bits + 8)) & 0x3F]);
    while (out.size() % 4) out.push_back('=');
    return out;
}

void ddns_copy(char* out, int cap, const std::string& text) {
    if (!out || cap <= 0) return;
    const std::size_t n = text.size() < static_cast<std::size_t>(cap - 1)
                              ? text.size()
                              : static_cast<std::size_t>(cap - 1);
    std::memcpy(out, text.data(), n);
    out[n] = '\0';
}

bool ddns_empty(const char* s) { return !s || !s[0]; }

// Sustituye {ip} si aparece; si no, devuelve la URL tal cual (la webcall de
// cPanel fija el registro a la IP de quien la llama).
std::string ddns_expand_url(const std::string& url, const std::string& ip) {
    const std::string needle = "{ip}";
    const std::size_t p = url.find(needle);
    if (p == std::string::npos) return url;
    return url.substr(0, p) + ip + url.substr(p + needle.size());
}

std::string ddns_host(const char* host) {
    std::string h = ddns_empty(host) ? std::string() : host;
    while (!h.empty() && (h.back() == '.' || h.back() == ' ')) h.pop_back();
    return h;
}

}  // namespace

// kind: "noip", "dyndns", "ovh", "cpanel_url", "cpanel_api", "custom_url".
// Rellena out_url y, si el modo lo usa, out_auth (cabecera Authorization).
// Devuelve 1 si la petición se pudo construir; 0 con mensaje en err si no.
extern "C" SRB_EXPORT int srb_ddns_build_request(
    const char* kind, const char* host, const char* zone, const char* user,
    const char* password, const char* url, const char* ip, char* out_url,
    int url_cap, char* out_auth, int auth_cap, char* err, int err_cap) {
    const std::string k = ddns_empty(kind) ? "" : kind;
    const std::string h = ddns_host(host);
    const std::string z = ddns_empty(zone) ? "" : zone;
    const std::string u = ddns_empty(user) ? "" : user;
    const std::string p = ddns_empty(password) ? "" : password;
    const std::string ip_s = ddns_empty(ip) ? "" : ip;
    if (ip_s.empty()) {
        ddns_copy(err, err_cap, "sin IP pública");
        return 0;
    }
    if (k == "noip" || k == "dyndns" || k == "ovh") {
        if (h.empty() || u.empty() || p.empty()) {
            ddns_copy(err, err_cap, "faltan host, usuario o contraseña");
            return 0;
        }
        const char* base =
            k == "noip"    ? "https://dynupdate.no-ip.com/nic/update"
            : k == "dyndns" ? "https://members.dyndns.org/nic/update"
                           : "https://www.ovh.com/nic/update";
        std::string full = std::string(base) + "?hostname=" + h;
        if (k == "ovh") full += "&system=dyndns";
        full += "&myip=" + ip_s;
        ddns_copy(out_url, url_cap, full);
        ddns_copy(out_auth, auth_cap,
                  "Basic " + ddns_base64(u + ":" + p));
        return 1;
    }
    if (k == "cpanel_url" || k == "custom_url") {
        const std::string raw = ddns_empty(url) ? "" : url;
        if (raw.empty()) {
            ddns_copy(err, err_cap, "falta la URL de actualización");
            return 0;
        }
        ddns_copy(out_url, url_cap, ddns_expand_url(raw, ip_s));
        if (out_auth && auth_cap > 0) out_auth[0] = '\0';
        return 1;
    }
    if (k == "cpanel_api") {
        if (h.empty() || z.empty() || u.empty() || p.empty()) {
            ddns_copy(err, err_cap,
                      "faltan host, zona, usuario o token");
            return 0;
        }
        const std::string full =
            "https://" + h +
            ":2083/json-api/cpanel?cpanel_jsonapi_apiversion=2"
            "&cpanel_jsonapi_module=ZoneEdit&cpanel_jsonapi_func="
            "edit_zone_record&domain=" +
            z + "&name=" + h + ".&type=A&address=" + ip_s;
        ddns_copy(out_url, url_cap, full);
        ddns_copy(out_auth, auth_cap, "cpanel " + u + ":" + p);
        return 1;
    }
    ddns_copy(err, err_cap, "tipo de proveedor desconocido");
    return 0;
}

// Resultado de una actualización: 0 actualizado, 1 sin cambios, 2 error.
// detail recibe el motivo corto (token del proveedor o código HTTP).
extern "C" SRB_EXPORT int srb_ddns_result(const char* kind, int http_status,
                                          const char* body, char* detail,
                                          int detail_cap) {
    const std::string k = ddns_empty(kind) ? "" : kind;
    const std::string b = ddns_empty(body) ? "" : body;
    const bool dyndns2 = k == "noip" || k == "dyndns" || k == "ovh";
    if (dyndns2) {
        // Respuestas del protocolo: "good <ip>", "nochg <ip>", "badauth",
        // "nohost", "notfqdn", "abuse", "911"...
        const std::string first = b.substr(0, b.find_first_of(" \r\n"));
        ddns_copy(detail, detail_cap, first);
        if (first == "good") return 0;
        if (first == "nochg") return 1;
        return 2;
    }
    // URL de cPanel, URL personalizada y API: manda el estado HTTP.
    ddns_copy(detail, detail_cap,
              "HTTP " + std::to_string(http_status));
    return http_status >= 200 && http_status < 300 ? 0 : 2;
}
