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

#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

namespace {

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
};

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

        name_ = new wxTextCtrl(this, wxID_ANY, ev.name);
        add_row(form, "&Nombre:", name_);

        wxArrayString categories;
        categories.Add("General");
        category_ = new wxComboBox(this, wxID_ANY, ev.category, categories);
        add_row(form, "&Categoría:", category_);

        wxArrayString actions;
        for (const auto& a : event_actions()) actions.Add(a);
        action_ = new wxComboBox(this, wxID_ANY, ev.action, actions,
                                 wxDefaultPosition, wxDefaultSize,
                                 wxCB_READONLY);
        if (action_->GetSelection() == wxNOT_FOUND && !ev.action.empty()) {
            // Acción desconocida (p. ej. rotaciones antiguas): se conserva.
            action_->Append(ev.action);
            action_->SetStringSelection(ev.action);
        }
        if (action_->GetSelection() == wxNOT_FOUND)
            action_->SetSelection(0);
        add_row(form, "&Acción:", action_);

        param_ = new wxTextCtrl(this, wxID_ANY, ev.param);
        add_row(form, "&Parámetro (archivo, carpeta o URL):", param_);

        podcast_download_ = new wxCheckBox(this, wxID_ANY,
            "Descargar el episodio en vez de escucharlo en streaming");
        podcast_download_->SetValue(ev.podcast_download);
        form->AddSpacer(1);
        form->Add(podcast_download_, 0, wxEXPAND);

        wxArrayString kinds;
        kinds.Add("Normal");
        kinds.Add("Superpuesto");
        kind_ = new wxComboBox(this, wxID_ANY, ev.kind, kinds,
                               wxDefaultPosition, wxDefaultSize,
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
                                   priorities, wxDefaultPosition, wxDefaultSize,
                                   wxCB_READONLY);
        priority_->SetSelection(ev.priority == 1 ? 1 : 0);
        form->Add(priority_label_);
        form->Add(priority_, 0, wxEXPAND);

        record_event_ = new wxCheckBox(this, wxID_ANY,
            "Iniciar grabación al ejecutar el evento");
        record_event_->SetValue(ev.record_event);
        form->AddSpacer(1);
        form->Add(record_event_, 0, wxEXPAND);

        outer->Add(form, 1, wxALL | wxEXPAND, 16);
        outer->Add(CreateStdDialogButtonSizer(wxOK | wxCANCEL), 0,
                   wxALL | wxEXPAND, 8);
        SetSizerAndFit(outer);

        action_->Bind(wxEVT_COMBOBOX, &EventEditorDialog::sync_podcast, this);
        immediate_->Bind(wxEVT_CHECKBOX, &EventEditorDialog::sync_priority, this);
        sync_podcast();
        sync_priority();
        name_->SetFocus();
    }

    void apply() {
        ev_.name = name_->GetValue().ToStdString();
        ev_.category = category_->GetValue().ToStdString();
        ev_.action = action_->GetValue().ToStdString();
        ev_.param = param_->GetValue().ToStdString();
        ev_.podcast_download = podcast_download_->GetValue();
        ev_.kind = kind_->GetValue().ToStdString();
        ev_.disabled = !enabled_->GetValue();
        ev_.immediate = immediate_->GetValue();
        ev_.priority = priority_->GetSelection() == 1 ? 1 : 0;
        ev_.record_event = record_event_->GetValue();
    }

    // Resumen legible para el modo --selftest y para revisar qué vería un
    // usuario de teclado: orden de campos, estados y visibilidad.
    std::string describe() const {
        std::string out;
        out += "titulo=" + GetTitle().ToStdString() + "\n";
        out += "nombre=" + name_->GetValue().ToStdString() + "\n";
        out += "categoria=" + category_->GetValue().ToStdString() + "\n";
        out += "accion=" + action_->GetValue().ToStdString() + "\n";
        out += std::string("podcast_descarga=") +
               (podcast_download_->IsEnabled() ? "habilitada" : "deshabilitada") +
               (podcast_download_->GetValue() ? "/marcada" : "/desmarcada") + "\n";
        out += "tipo=" + kind_->GetValue().ToStdString() + "\n";
        out += std::string("activado=") + (enabled_->GetValue() ? "si" : "no") + "\n";
        out += std::string("inmediato=") + (immediate_->GetValue() ? "si" : "no") + "\n";
        out += std::string("prioridad=") +
               (priority_->IsShown() ? "visible/" : "oculta/") +
               priority_->GetValue().ToStdString() + "\n";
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

    void sync_podcast(wxCommandEvent& = wxCommandEvent(wxEVT_NULL)) {
        podcast_download_->Enable(action_->GetValue() == "Reproducir podcast (RSS)");
    }

    void sync_priority(wxCommandEvent& = wxCommandEvent(wxEVT_NULL)) {
        // Regla acordada: los inmediatos no llevan prioridad; se oculta.
        const bool show = !immediate_->GetValue();
        priority_label_->Show(show);
        priority_->Show(show);
        Layout();
    }

    EventData& ev_;
    wxTextCtrl* name_ = nullptr;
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
        for (int i = 1; i < argc; ++i) {
            if (std::strcmp(argv[i], "--selftest") == 0) selftest_ = true;
        }
        EventData sample;
        sample.name = "Boletín de prueba";
        sample.action = event_actions().front();
        sample.immediate = false;
        sample.priority = 1;
        if (selftest_) {
            EventEditorDialog dialog(nullptr, sample, false);
            FILE* f = std::fopen("srb_wx_event_editor_selftest.txt", "w");
            if (!f) return false;
            std::fputs(dialog.describe().c_str(), f);
            std::fclose(f);
            return false;  // salir con código 0 sin bucle de eventos
        }
        EventEditorDialog dialog(nullptr, sample, true);
        if (dialog.ShowModal() == wxID_OK) dialog.apply();
        return false;
    }

private:
    bool selftest_ = false;
};

}  // namespace

wxIMPLEMENT_APP(EventEditorApp);
