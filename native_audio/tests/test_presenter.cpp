// Pruebas del Presentador automático: horarios (también los que cruzan
// medianoche) y eventos por reloj, con los mismos casos que
// tests/test_presentador.py de la app actual. Todo local.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../presenter.cpp"
#include <cassert>
#include <cstring>

namespace {

SrbPresenterSlot slot(unsigned days_mask, const char* start, const char* end) {
    SrbPresenterSlot s;
    s.days_mask = days_mask;
    s.start_min = srb_presenter_parse_hhmm(start);
    s.end_min = srb_presenter_parse_hhmm(end);
    return s;
}

void test_parse_hhmm() {
    assert(srb_presenter_parse_hhmm("00:00") == 0);
    assert(srb_presenter_parse_hhmm("8:05") == 485);
    assert(srb_presenter_parse_hhmm("23:59") == 1439);
    assert(srb_presenter_parse_hhmm(" 12:30 ") == 750);
    assert(srb_presenter_parse_hhmm("24:00") == -1);
    assert(srb_presenter_parse_hhmm("12:60") == -1);
    assert(srb_presenter_parse_hhmm("123:45") == -1);
    assert(srb_presenter_parse_hhmm("12:5") == -1);
    assert(srb_presenter_parse_hhmm("ab:cd") == -1);
    assert(srb_presenter_parse_hhmm("") == -1);
    assert(srb_presenter_parse_hhmm(nullptr) == -1);
}

void test_schedule_inside_and_outside() {
    // Lunes a viernes (bits 0..4) de 08:00 a 12:00.
    const SrbPresenterSlot s[1] = {slot(0x1F, "08:00", "12:00")};
    assert(srb_presenter_schedule_active(s, 1, 0, 8 * 60) == 1);
    assert(srb_presenter_schedule_active(s, 1, 4, 11 * 60 + 59) == 1);
    assert(srb_presenter_schedule_active(s, 1, 4, 12 * 60) == 0);
    assert(srb_presenter_schedule_active(s, 1, 5, 9 * 60) == 0);
}

void test_overnight_schedule() {
    // Viernes (bit 4) de 22:00 a 02:00.
    const SrbPresenterSlot s[1] = {slot(1u << 4, "22:00", "02:00")};
    assert(srb_presenter_schedule_active(s, 1, 4, 23 * 60) == 1);
    assert(srb_presenter_schedule_active(s, 1, 5, 60) == 1);
    assert(srb_presenter_schedule_active(s, 1, 4, 60) == 0);
    // La madrugada pertenece al día siguiente: el sábado a la 01:00 está
    // activa, el jueves no.
    assert(srb_presenter_schedule_active(s, 1, 6, 60) == 0);
}

void test_no_schedule_means_inactive() {
    assert(srb_presenter_schedule_active(nullptr, 0, 0, 600) == 0);
    const SrbPresenterSlot s[1] = {slot(0, "08:00", "12:00")};
    assert(srb_presenter_schedule_active(s, 1, 0, 600) == 0);
    // start == end no actúa.
    const SrbPresenterSlot z[1] = {slot(0x7F, "08:00", "08:00")};
    assert(srb_presenter_schedule_active(z, 1, 0, 8 * 60) == 0);
}

void test_end_of_day() {
    // "23:59" cubre hasta el final del día (23:59 incluido).
    const SrbPresenterSlot s[1] = {slot(0x7F, "20:00", "23:59")};
    assert(srb_presenter_schedule_active(s, 1, 2, 1439) == 1);
    assert(srb_presenter_schedule_remaining(s, 1, 2, 1439) == 1);
}

void test_schedule_remaining() {
    const SrbPresenterSlot s[1] = {slot(0x1F, "08:00", "12:00")};
    assert(srb_presenter_schedule_remaining(s, 1, 0, 9 * 60) == 180);
    assert(srb_presenter_schedule_remaining(s, 1, 6, 9 * 60) == -1);
    // Cruza medianoche: viernes 22:00-02:00, a las 23:00 quedan 180 minutos.
    const SrbPresenterSlot o[1] = {slot(1u << 4, "22:00", "02:00")};
    assert(srb_presenter_schedule_remaining(o, 1, 4, 23 * 60) == 180);
    // De madrugada (día siguiente) queda lo que falta hasta las 02:00.
    assert(srb_presenter_schedule_remaining(o, 1, 5, 60) == 60);
}

void test_clock_events() {
    // Espejo de test_clock_events de tests/test_presentador.py: lunes,
    // 08:00-12:00, pausa al minuto 20 (aviso a las :18).
    const SrbPresenterSlot s[1] = {slot(0x1F, "08:00", "12:00")};
    const char* day = "2026-12-07";
    void* clock = srb_presenter_clock_new();
    auto tick = [&](int hour, int minute) {
        srb_presenter_clock_begin(clock, day);
        return srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, day, hour,
                                        minute, 20);
    };
    assert(tick(7, 59) == 0);  // fuera de horario
    // Entra en horario: intro de turno; la vuelta de las :00 no suena.
    assert(tick(8, 0) == SRB_PRESENTER_SHIFT_INTRO);
    assert(tick(8, 0) == 0);  // una sola vez
    assert(tick(8, 18) == SRB_PRESENTER_PAUSE_CALL);
    assert(tick(8, 30) == SRB_PRESENTER_PAUSE_RETURN);
    assert(tick(9, 0) == SRB_PRESENTER_PAUSE_RETURN);
    assert(tick(9, 0) == 0);
    // Último aviso antes de las 12:00: despedida en lugar de aviso.
    assert(tick(11, 18) == SRB_PRESENTER_FAREWELL);
    // A las 10:18 quedaban 102 minutos: aviso normal, no despedida (la
    // clave es por hora, así que suena aunque ya hubiera avisado a las 11:18).
    assert(tick(10, 18) == SRB_PRESENTER_PAUSE_CALL);
    srb_presenter_clock_free(clock);
}

void test_clock_no_saluda_al_arrancar() {
    // La primera pasada solo toma nota: arrancar a mitad de turno no
    // dispara la intro de turno.
    const SrbPresenterSlot s[1] = {slot(0x1F, "08:00", "12:00")};
    void* clock = srb_presenter_clock_new();
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    9, 10, 20) == 0);
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    9, 11, 20) == 0);
    srb_presenter_clock_free(clock);
}

void test_clock_disabled_rule_and_day_rollover() {
    // Regla desactivada: nunca. Y al cambiar de día vuelve a saludar al
    // entrar en horario.
    const SrbPresenterSlot s[1] = {slot(0x7F, "08:00", "12:00")};
    void* clock = srb_presenter_clock_new();
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 0, s, 1, 0, "2026-12-07",
                                    8, 0, 20) == 0);
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    8, 1, 20) == SRB_PRESENTER_SHIFT_INTRO);
    // Otro día, otro saludo.
    srb_presenter_clock_begin(clock, "2026-12-08");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 1, "2026-12-08",
                                    7, 0, 20) == 0);
    srb_presenter_clock_begin(clock, "2026-12-08");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 1, "2026-12-08",
                                    8, 0, 20) == SRB_PRESENTER_SHIFT_INTRO);
    srb_presenter_clock_free(clock);
}

void test_clock_pause_call_minute_wraps() {
    // Pausa al minuto 0 o 1: el aviso (dos minutos antes) cae en :58 o :59.
    const SrbPresenterSlot s[1] = {slot(0x7F, "00:00", "23:59")};
    void* clock = srb_presenter_clock_new();
    // La primera pasada no saluda, pero la vuelta de las :00/:30 sí suena
    // (como clock_events de presentador.py: solo la intro de turno se
    // suprime en la primera pasada).
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    10, 0, 0) == SRB_PRESENTER_PAUSE_RETURN);
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    10, 58, 0) == SRB_PRESENTER_PAUSE_CALL);
    // Una sola vez por hora.
    srb_presenter_clock_begin(clock, "2026-12-07");
    assert(srb_presenter_clock_tick(clock, "Ana", 1, s, 1, 0, "2026-12-07",
                                    10, 58, 0) == 0);
    srb_presenter_clock_free(clock);
}

}  // namespace

int main() {
    test_parse_hhmm();
    test_schedule_inside_and_outside();
    test_overnight_schedule();
    test_no_schedule_means_inactive();
    test_end_of_day();
    test_schedule_remaining();
    test_clock_events();
    test_clock_no_saluda_al_arrancar();
    test_clock_disabled_rule_and_day_rollover();
    test_clock_pause_call_minute_wraps();
    return 0;
}
