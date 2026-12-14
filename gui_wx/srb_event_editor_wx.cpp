// Prueba de concepto del editor de eventos con wxWidgets (dirección del
// 10-12-2026, recomendación de Jesús Loncón: interfaz nativa con wxWidgets
// en vez de controles a mano). Programa independiente: no sustituye a la app
// actual ni al prototipo Qt, que queda como referencia.
//
// Objetivo de la prueba: comprobar con NVDA en Windows que el editor de
// eventos se puede usar solo con teclado (Tab, mnemónicos, combos, casillas)
// antes de decidir el toolkit de la interfaz completa. wxWidgets usa los
// controles nativos de Windows, así que NVDA debería anunciar etiquetas y
// estados sin capas de accesibilidad propias: cada wxStaticText con
// mnemónico (&) precede a su control para que Windows lo trate como su
// etiqueta.
//
// Alcance: campos básicos del editor (nombre, categoría, acción, parámetro,
// descarga de podcast, tipo, activado, inmediato, prioridad y grabación),
// con la misma regla ya acordada: al marcar «Inmediato» la prioridad se
// oculta; los eventos inmediatos no llevan prioridad. El resto de campos
// avanzados del editor completo (horarios, bloqueo, tonos, etc.) queda
// fuera de esta prueba.
//
// Modo prueba: `srb_wx_event_editor --selftest` crea el diálogo con un
// evento de ejemplo, vuelca un resumen en srb_wx_event_editor_selftest.txt
// y sale con código 0, para que CI o una sesión sin pantalla verifiquen la
// construcción. Sin pantalla en Linux puede requerir Xvfb; la prueba real
// con NVDA es en Windows.

#include <wx/wx.h>
#include <wx/ffile.h>
#include <wx/file.h>
#include <wx/filename.h>

#include "json_internal.h"
#include "scheduler_internal.h"

#include <memory>

#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

extern "C" {
void* srb_session_create();
void srb_session_destroy(void*);
int srb_session_events_set_json(void*, const char*, size_t, char*, size_t);
int32_t srb_session_events_due(void*, const void*, int32_t, int32_t*, int32_t);
}

namespace {
using srbjson::JValue;

wxString to_wx(const std::string& v) { return wxString::FromUTF8(v.c_str()); }
std::string from_wx(const wxString& v) { return v.ToUTF8().data(); }

struct EventData {
    std::string name;
    std::string category = "General";
    std::string action;
    std::string param;
    bool podcast_download = false;
    std::string kind = "Normal";
    bool disabled = false;
    bool immediate = false;
    bool record_event = false;
    // Prioridad del evento: 0 = Baja (por defecto), 1 = Alta. Sin efecto en
    // eventos inmediatos y no se muestra entonces en el editor.
    int priority = 0;
    std::string time = "08:30";
};

const JValue* field(const JValue& obj, const char* key) {
    for (const auto& pair : obj.members) if (pair.first == key) return &pair.second;
    return nullptr;
}
void put(JValue& obj, const char* key, JValue value) {
    for (auto& pair : obj.members) if (pair.first == key) { pair.second = std::move(value); return; }
    obj.members.emplace_back(key, std::move(value));
}
JValue str(const std::string& value) { JValue v; v.type = JValue::Str; v.s = value; return v; }
JValue flag(bool value) { JValue v; v.type = JValue::Bool; v.b = value; return v; }
std::string text(const JValue& obj, const char* key, std::string fallback = {}) {
    const auto* v = field(obj, key); return v && v->type == JValue::Str ? v->s : fallback;
}
bool checked(const JValue& obj, const char* key) {
    const auto* v = field(obj, key); return v && v->type == JValue::Bool && v->b;
}
EventData read_event(const JValue& obj) {
    EventData e;
    e.name = text(obj, "name"); e.category = text(obj, "category", e.category);
    e.action = text(obj, "action"); e.param = text(obj, "param");
    e.kind = text(obj, "kind", e.kind); e.time = text(obj, "time", e.time);
    e.disabled = checked(obj, "disabled"); e.immediate = checked(obj, "immediate");
    e.record_event = checked(obj, "record_event"); e.podcast_download = checked(obj, "podcast_download");
    e.priority = text(obj, "priority") == "Alta" ? 1 : 0;
    return e;
}
void store_event(JValue& obj, const EventData& e) {
    put(obj, "name", str(e.name)); put(obj, "category", str(e.category));
    put(obj, "action", str(e.action)); put(obj, "param", str(e.param));
    put(obj, "kind", str(e.kind)); put(obj, "time", str(e.time));
    put(obj, "disabled", flag(e.disabled)); put(obj, "immediate", flag(e.immediate));
    put(obj, "record_event", flag(e.record_event)); put(obj, "podcast_download", flag(e.podcast_download));
    put(obj, "priority", str(e.priority && !e.immediate ? "Alta" : "Baja"));
}
bool valid_time(const std::string& t) {
    return t.size() == 5 && t[2] == ':' && t[0] >= '0' && t[0] <= '2' && t[1] >= '0' && t[1] <= '9'
        && (t[0] != '2' || t[1] <= '3') && t[3] >= '0' && t[3] <= '5' && t[4] >= '0' && t[4] <= '9';
}

// Intentionally only an internally-created temporary file. No supplied profile,
// arbitrary schedule path, timers, audio, network or action execution.
class TrialSchedule {
public:
    TrialSchedule() : path_(wxFileName::CreateTempFileName("srb-wx-parrilla-")) {}
    ~TrialSchedule() { if (!path_.empty()) wxRemoveFile(path_); }
    bool save(const JValue& obj) const {
        if (path_.empty()) return false;
        JValue arr; arr.type = JValue::Arr; arr.items.push_back(obj);
        std::string raw; srbjson::serialize_into(raw, arr, 2, 0);
        wxTempFile file(path_);
        return file.IsOpened() && file.Write(raw.data(), raw.size()) && file.Commit();
    }
    bool reopen(JValue& out, std::string& raw) const {
        wxFFile file(path_, "rb");
        wxString decoded;
        if (!file.IsOpened() || !file.ReadAll(&decoded, wxConvUTF8)) return false;
        raw = from_wx(decoded);
        srbjson::Parser parser{raw.data(), raw.data()+raw.size(), raw.data(), {}};
        JValue arr;
        if (!parser.parse(arr) || arr.type != JValue::Arr || arr.items.size() != 1 || arr.items[0].type != JValue::Obj) return false;
        parser.ws();
        if (parser.p != parser.end) return false;
        out = std::move(arr.items[0]);
        return true;
    }
private:
    wxString path_;
};
int due_at(const std::string& raw, int hour, int minute) {
    std::unique_ptr<void, decltype(&srb_session_destroy)> session(srb_session_create(), srb_session_destroy);
    char err[256]{};
    if (!session || !srb_session_events_set_json(session.get(), raw.data(), raw.size(), err, sizeof(err))) return -1;
    const srbsession::SrbStampC stamp{hour, minute, 0, 0, 20261214};
    int32_t index = -1;
    const int n = srb_session_events_due(session.get(), &stamp, 1, &index, 1);
    return n == 1 && index != 0 ? -1 : n;
}

std::vector<std::string> event_actions() {
    return {"Reproducir Archivo de Audio...",
            "Reproducir podcast (RSS)",
            "Insertar / Reproducir Locución Horaria",
            "Emitir secuencia DTMF",
            "Iniciar retransmisión",
            "Detener retransmisión",
            "Activar recepción remota",
            "Desactivar recepción remota",
            "Activar y desactivar línea de entrada"};
}

class EventEditorDialog : public wxDialog {
public:
    EventEditorDialog(wxWindow* parent, EventData& ev, bool is_new)
        : wxDialog(parent, wxID_ANY,
                   is_new ? wxString("Nuevo evento programado")
                          : wxString("Editar evento")),
          ev_(ev) {
        auto* outer = new wxBoxSizer(wxVERTICAL);
        auto* form = new wxFlexGridSizer(2, 8, 16);
        form->AddGrowableCol(1, 1);

        name_ = new wxTextCtrl(this, wxID_ANY, to_wx(ev.name));
        add_row(form, "&Nombre:", name_);
        time_ = new wxTextCtrl(this, wxID_ANY, to_wx(ev.time));
        add_row(form, wxString::FromUTF8("&Hora, HH:MM (todos los días en esta prueba):"), time_);

        wxArrayString categories;
        categories.Add("General");
        category_ = new wxComboBox(this, wxID_ANY, to_wx(ev.category),
                                   wxDefaultPosition, wxDefaultSize, categories);
        add_row(form, wxString::FromUTF8("&Categoría:"), category_);

        wxArrayString actions;
        for (const auto& a : event_actions()) actions.Add(to_wx(a));
        action_ = new wxComboBox(this, wxID_ANY, to_wx(ev.action),
                                 wxDefaultPosition, wxDefaultSize, actions,
                                 wxCB_READONLY);
        if (action_->GetSelection() == wxNOT_FOUND && !ev.action.empty()) {
            // Acción desconocida (p. ej. rotaciones antiguas): se conserva.
            action_->Append(to_wx(ev.action));
            action_->SetStringSelection(to_wx(ev.action));
        }
        if (action_->GetSelection() == wxNOT_FOUND)
            action_->SetSelection(0);
        add_row(form, wxString::FromUTF8("&Acción:"), action_);

        param_ = new wxTextCtrl(this, wxID_ANY, to_wx(ev.param));
        add_row(form, wxString::FromUTF8("&Parámetro (archivo, carpeta o URL):"), param_);

        podcast_download_ = new wxCheckBox(this, wxID_ANY,
            "Descargar el episodio en vez de escucharlo en streaming");
        podcast_download_->SetValue(ev.podcast_download);
        form->AddSpacer(1);
        form->Add(podcast_download_, 0, wxEXPAND);

        wxArrayString kinds;
        kinds.Add("Normal");
        kinds.Add("Superpuesto");
        kind_ = new wxComboBox(this, wxID_ANY, to_wx(ev.kind),
                               wxDefaultPosition, wxDefaultSize, kinds,
                               wxCB_READONLY);
        add_row(form, "&Tipo:", kind_);

        enabled_ = new wxCheckBox(this, wxID_ANY, "Evento activado");
        enabled_->SetValue(!ev.disabled);
        form->AddSpacer(1);
        form->Add(enabled_, 0, wxEXPAND);

        immediate_ = new wxCheckBox(this, wxID_ANY,
            "Inmediato (se ejecuta al activarse la parrilla)");
        immediate_->SetValue(ev.immediate);
        form->AddSpacer(1);
        form->Add(immediate_, 0, wxEXPAND);

        priority_label_ = new wxStaticText(this, wxID_ANY, "Prioridad del evento:");
        wxArrayString priorities;
        priorities.Add("Baja");
        priorities.Add("Alta");
        priority_ = new wxComboBox(this, wxID_ANY, priorities[(size_t)ev.priority],
                                   wxDefaultPosition, wxDefaultSize, priorities,
                                   wxCB_READONLY);
        priority_->SetSelection(ev.priority == 1 ? 1 : 0);
        form->Add(priority_label_);
        form->Add(priority_, 0, wxEXPAND);

        record_event_ = new wxCheckBox(this, wxID_ANY,
            wxString::FromUTF8("Iniciar grabación al ejecutar el evento"));
        record_event_->SetValue(ev.record_event);
        form->AddSpacer(1);
        form->Add(record_event_, 0, wxEXPAND);

        outer->Add(form, 1, wxALL | wxEXPAND, 16);
        outer->Add(CreateStdDialogButtonSizer(wxOK | wxCANCEL), 0,
                   wxALL | wxEXPAND, 8);
        if (auto* ok = FindWindow(wxID_OK)) ok->SetLabel("Guardar");
        if (auto* cancel = FindWindow(wxID_CANCEL)) cancel->SetLabel("Cancelar");
        SetSizerAndFit(outer);

        action_->Bind(wxEVT_COMBOBOX, &EventEditorDialog::sync_podcast, this);
        immediate_->Bind(wxEVT_CHECKBOX, &EventEditorDialog::sync_priority, this);
        sync_podcast_now();
        sync_priority_now();
        name_->SetFocus();
        Bind(wxEVT_BUTTON, [this](wxCommandEvent& e) {
            if (name_->GetValue().Strip(wxString::both).empty() || !valid_time(from_wx(time_->GetValue()))) {
                wxMessageBox(wxString::FromUTF8("Escribe un nombre y una hora válida en formato HH:MM."), "Evento", wxOK | wxICON_WARNING, this);
                return;
            }
            e.Skip();
        }, wxID_OK);
    }

    void apply() {
        ev_.name = from_wx(name_->GetValue());
        ev_.time = from_wx(time_->GetValue());
        ev_.category = from_wx(category_->GetValue());
        ev_.action = from_wx(action_->GetValue());
        ev_.param = from_wx(param_->GetValue());
        ev_.podcast_download = podcast_download_->GetValue();
        ev_.kind = from_wx(kind_->GetValue());
        ev_.disabled = !enabled_->GetValue();
        ev_.immediate = immediate_->GetValue();
        ev_.priority = priority_->GetSelection() == 1 ? 1 : 0;
        ev_.record_event = record_event_->GetValue();
    }

    void protect_schedule() {
        SetTitle(wxString::FromUTF8("Editar nombre y categoría (ensayo)"));
        time_->Disable(); action_->Disable(); param_->Disable();
        kind_->Disable(); enabled_->Disable(); immediate_->Disable();
        priority_->Disable(); record_event_->Disable(); podcast_download_->Disable();
    }

    void test_edit(const wxString& name, const wxString& time) {
        name_->SetValue(name); time_->SetValue(time);
    }

    // Resumen legible para el modo --selftest y para revisar qué vería un
    // usuario de teclado: orden de campos, estados y visibilidad.
    std::string describe() const {
        std::string out;
        out += "titulo=" + from_wx(GetTitle()) + "\n";
        out += "nombre=" + from_wx(name_->GetValue()) + "\n";
        out += "categoria=" + from_wx(category_->GetValue()) + "\n";
        out += "accion=" + from_wx(action_->GetValue()) + "\n";
        out += std::string("podcast_descarga=") +
               (podcast_download_->IsEnabled() ? "habilitada" : "deshabilitada") +
               (podcast_download_->GetValue() ? "/marcada" : "/desmarcada") + "\n";
        out += "tipo=" + from_wx(kind_->GetValue()) + "\n";
        out += std::string("activado=") + (enabled_->GetValue() ? "si" : "no") + "\n";
        out += std::string("inmediato=") + (immediate_->GetValue() ? "si" : "no") + "\n";
        out += std::string("prioridad=") +
               (priority_->IsShown() ? "visible/" : "oculta/") +
               from_wx(priority_->GetValue()) + "\n";
        out += std::string("grabar=") + (record_event_->GetValue() ? "si" : "no") + "\n";
        return out;
    }

private:
    void add_row(wxFlexGridSizer* form, const wxString& label, wxWindow* control) {
        // El wxStaticText inmediatamente anterior en el orden de tabulación
        // es la etiqueta que Windows y NVDA asocian al control.
        form->Add(new wxStaticText(this, wxID_ANY, label), 0,
                  wxALIGN_CENTER_VERTICAL);
        form->Add(control, 1, wxEXPAND);
    }

    void sync_podcast(wxCommandEvent&) { sync_podcast_now(); }
    void sync_priority(wxCommandEvent&) { sync_priority_now(); }

    void sync_podcast_now() {
        podcast_download_->Enable(action_->GetValue() == "Reproducir podcast (RSS)");
    }

    void sync_priority_now() {
        // Regla acordada: los inmediatos no llevan prioridad; se oculta.
        const bool show = !immediate_->GetValue();
        priority_label_->Show(show);
        priority_->Show(show);
        Layout();
    }

    EventData& ev_;
    wxTextCtrl* name_ = nullptr;
    wxTextCtrl* time_ = nullptr;
    wxComboBox* category_ = nullptr;
    wxComboBox* action_ = nullptr;
    wxTextCtrl* param_ = nullptr;
    wxCheckBox* podcast_download_ = nullptr;
    wxComboBox* kind_ = nullptr;
    wxCheckBox* enabled_ = nullptr;
    wxCheckBox* immediate_ = nullptr;
    wxStaticText* priority_label_ = nullptr;
    wxComboBox* priority_ = nullptr;
    wxCheckBox* record_event_ = nullptr;
};

class EventEditorApp : public wxApp {
public:
    bool OnInit() override {
        if (argc == 4 && (argv[1] == "--broadcaster-trial" || argv[1] == "--broadcaster-bridge-selftest")) {
            const int result = exchange(argv[2], argv[3], argv[1] == "--broadcaster-bridge-selftest");
            std::exit(result);
        }
        for (int i = 1; i < argc; ++i) {
            if (argv[i] == "--selftest") selftest_ = true;
            if (argv[i] == "--roundtrip-test") roundtrip_ = true;
        }
        EventData sample;
        sample.name = "Boletín de prueba";
        sample.action = event_actions().front();
        sample.immediate = false;
        sample.priority = 1;
        if (roundtrip_) {
            const int rc = test_roundtrip();
            std::exit(rc);
        }
        if (selftest_) {
            FILE* f = std::fopen("srb_wx_event_editor_selftest.txt", "w");
            if (!f) std::exit(1);
            {
                EventEditorDialog dialog(nullptr, sample, false);
                std::fputs(dialog.describe().c_str(), f);
            }
            sample.immediate = true;
            {
                EventEditorDialog dialog(nullptr, sample, false);
                std::fputs("---\n", f);
                std::fputs(dialog.describe().c_str(), f);
            }
            std::fclose(f);
            std::exit(0);  // código 0 sin bucle de eventos
        }
        TrialSchedule schedule;
        JValue event; event.type = JValue::Obj;
        EventData entry;
        entry.action = event_actions().front();
        for (bool first = true;; first = false) {
            EventEditorDialog dialog(nullptr, entry, first);
            if (dialog.ShowModal() != wxID_OK) break;
            dialog.apply();
            store_event(event, entry);
            std::string raw;
            if (!schedule.save(event) || !schedule.reopen(event, raw)) {
                wxMessageBox(wxString::FromUTF8("No se pudo guardar o volver a abrir la parrilla de prueba."), "Prueba", wxOK | wxICON_ERROR);
                break;
            }
            entry = read_event(event);
            const auto hour = std::stoi(entry.time.substr(0,2)), minute = std::stoi(entry.time.substr(3));
            const int due = due_at(raw, hour, minute);
            const auto summary = due == 1 ? "El planificador nativo reconoce el evento a la hora guardada." :
                due == 0 ? "El planificador nativo no lo activa (comprueba la casilla Evento activado)." : "No se pudo consultar el planificador.";
            wxMessageBox(wxString::FromUTF8(summary) + wxString::FromUTF8("\nSe abrirá de nuevo el evento de prueba. Cancelar cierra la prueba. No se reproduce audio."), "Parrilla de prueba", wxOK);
        }
        return false;
    }

private:
    int exchange(const wxString& input, const wxString& output, bool scripted) {
        wxFFile source(input, "rb");
        wxString bytes;
        if (!source.IsOpened() || source.Length() < 2 || source.Length() > 262144 || !source.ReadAll(&bytes, wxConvUTF8)) return 5;
        std::string raw = from_wx(bytes);
        srbjson::Parser parser{raw.data(), raw.data()+raw.size(), raw.data(), {}};
        JValue event;
        if (!parser.parse(event) || event.type != JValue::Obj) return 6;
        parser.ws();
        if (parser.p != parser.end) return 6;
        auto entry = read_event(event);
        if (entry.time.size() == 8) entry.time.resize(5);
        if (!valid_time(entry.time)) entry.time = "00:00";
        EventEditorDialog dialog(nullptr, entry, false);
        dialog.protect_schedule();
        if (scripted) dialog.test_edit(wxString::FromUTF8("Edición wx verificada"), to_wx(entry.time));
        else if (dialog.ShowModal() != wxID_OK) return 2;
        dialog.apply();
        JValue patch; patch.type = JValue::Obj;
        put(patch, "name", str(entry.name)); put(patch, "category", str(entry.category));
        std::string result; srbjson::serialize_into(result, patch, 2, 0);
        wxTempFile file(output);
        return file.IsOpened() && file.Write(result.data(), result.size()) && file.Commit() ? 0 : 7;
    }

    int test_roundtrip() {
        TrialSchedule schedule;
        EventData entry; entry.action = event_actions().front();
        JValue obj; obj.type = JValue::Obj;
        put(obj, "unknown_field", str("conservar"));
        { EventEditorDialog dialog(nullptr, entry, true); dialog.test_edit(wxString::FromUTF8("Boletín de prueba"), "08:30"); dialog.apply(); }
        store_event(obj, entry);
        std::string raw;
        if (!schedule.save(obj) || !schedule.reopen(obj, raw)) return 11;
        entry = read_event(obj);
        if (entry.name != "Boletín de prueba" || entry.time != "08:30" || due_at(raw, 8, 30) != 1 || due_at(raw, 8, 29) != 0) return 12;
        { EventEditorDialog dialog(nullptr, entry, false); dialog.test_edit(wxString::FromUTF8("Edición guardada"), "14:25"); dialog.apply(); }
        store_event(obj, entry);
        if (!schedule.save(obj) || !schedule.reopen(obj, raw)) return 13;
        entry = read_event(obj);
        if (entry.name != "Edición guardada" || entry.time != "14:25" || text(obj, "unknown_field") != "conservar" || due_at(raw, 8, 30) != 0 || due_at(raw, 14, 25) != 1) return 14;
        { EventEditorDialog dialog(nullptr, entry, false); dialog.test_edit("Cambio cancelado", "15:25"); }
        if (!schedule.reopen(obj, raw) || read_event(obj).name != "Edición guardada" || due_at(raw, 15, 25) != 0) return 15;
        entry.disabled = true;
        store_event(obj, entry);
        if (!schedule.save(obj) || !schedule.reopen(obj, raw) || due_at(raw, 14, 25) != 0) return 16;
        std::puts("OK: wx create/save/reopen, edit/reschedule, cancel, unknown field, disabled; verified by native C++ scheduler.");
        return 0;
    }
    bool selftest_ = false;
    bool roundtrip_ = false;
};

}  // namespace

wxIMPLEMENT_APP(EventEditorApp);
