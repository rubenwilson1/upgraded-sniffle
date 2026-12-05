// FASE 5b — Esqueleto de la ventana principal en C++ con Qt Widgets.
//
// Replica la estructura de la ventana actual (menús, reproductores, cartuchera,
// planificador) como base accesible con NVDA sobre la que se migrarán los
// diálogos. La sesión (configuración y parrilla) vive en srb_audio
// (srb_session.cpp). Este programa es opcional y no sustituye aún a la app.
#include <QAction>
#include <QApplication>
#include <QCloseEvent>
#include <QGroupBox>
#include <QKeySequence>
#include <QMenu>
#include <QHBoxLayout>
#include <QLabel>
#include <QListWidget>
#include <QMainWindow>
#include <QMenuBar>
#include <QMessageBox>
#include <QStatusBar>
#include <QVBoxLayout>

#include <QLibrary>
#include <QFileInfo>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

#include <cstdint>
#include <cstring>
#include <vector>

extern "C" {
void* srb_session_create();
void srb_session_destroy(void*);
int srb_session_config_load(void*, const char*, char*, size_t);
int srb_session_config_save(void*, const char*, int32_t, char*, size_t);
int64_t srb_session_events_json(const void*, char*, int64_t);
}

namespace {

// Anuncios por NVDA a través de nvdaControllerClient, si está disponible
// junto al ejecutable (en la app actual lo aporta accessible_output2).
class NvdaSpeech {
public:
    NvdaSpeech() {
        const QString exe_dir = QCoreApplication::applicationDirPath();
        const wchar_t* names[] = {L"nvdaControllerClient64.dll",
                                  L"nvdaControllerClient.dll"};
        for (const wchar_t* name : names) {
            lib_.setFileName(exe_dir + "/" + QString::fromWCharArray(name));
            if (lib_.load()) {
                test_if_running_ = reinterpret_cast<TestIfRunning>(
                    lib_.resolve("nvdaController_testIfRunning"));
                speak_text_ = reinterpret_cast<SpeakText>(
                    lib_.resolve("nvdaController_speakText"));
                if (test_if_running_ && speak_text_ && test_if_running_() == 0) {
                    return;  // NVDA presente y listo
                }
                lib_.unload();
            }
        }
    }

    void speak(const QString& text) {
        if (lib_.isLoaded() && speak_text_) {
            speak_text_(text.toStdWString().c_str());
        }
    }

private:
    typedef int (*TestIfRunning)();
    typedef int (*SpeakText)(const wchar_t*);
    QLibrary lib_;
    TestIfRunning test_if_running_ = nullptr;
    SpeakText speak_text_ = nullptr;
};

class ShellWindow : public QMainWindow {
public:
    explicit ShellWindow(const QString& config_path) : session_(srb_session_create()) {
        setWindowTitle(tr("Servicios Radio Broadcaster - Nueva interfaz en pruebas"));
        resize(1180, 800);
        setAccessibleName(tr("Ventana principal de Servicios Radio Broadcaster"));
        setAccessibleDescription(tr(
            "Esqueleto de la nueva interfaz en C++. Los menús muestran la "
            "estructura definitiva; las funciones se irán activando por fases."));

        create_menus();
        create_central();
        statusBar()->showMessage(tr("Listo"));
        statusBar()->setAccessibleName(tr("Barra de estado"));

        if (session_) {
            char err[256] = {0};
            if (QFileInfo::exists(config_path)
                    && !srb_session_config_load(session_, config_path.toUtf8().constData(),
                                                err, sizeof(err))) {
                announce(tr("No se pudo leer la configuración: %1")
                         .arg(QString::fromUtf8(err)));
            }
            load_events();
        }
    }

    ~ShellWindow() override {
        if (session_) srb_session_destroy(session_);
    }

protected:
    void closeEvent(QCloseEvent* event) override {
        QMainWindow::closeEvent(event);
    }

private:
    void announce(const QString& text) {
        statusBar()->showMessage(text);
        nvda_.speak(text);
    }

    void not_available(const QString& feature) {
        announce(tr("%1: aún no disponible en la nueva interfaz.").arg(feature));
    }

    QAction* add_placeholder(QMenu* menu, const QString& text,
                             const QKeySequence& shortcut = QKeySequence()) {
        auto* action = new QAction(text, this);
        if (!shortcut.isEmpty()) action->setShortcut(shortcut);
        connect(action, &QAction::triggered, this,
                [this, text] { not_available(text); });
        menu->addAction(action);
        return action;
    }

    void create_menus() {
        QMenuBar* bar = menuBar();
        bar->setAccessibleName(tr("Barra de menús"));

        QMenu* menu_lista = bar->addMenu(tr("&Lista"));
        menu_lista->setAccessibleName(tr("Menú Lista"));
        add_placeholder(menu_lista, tr("Añadir archivos de audio al reproductor seleccionado..."),
                        QKeySequence(QStringLiteral("O")));
        add_placeholder(menu_lista, tr("Abrir URL de audio..."),
                        QKeySequence(QStringLiteral("Ctrl+U")));
        add_placeholder(menu_lista, tr("Insertar locución horaria"));
        add_placeholder(menu_lista, tr("Insertar silencio..."),
                        QKeySequence(QStringLiteral("F5")));
        add_placeholder(menu_lista, tr("Eliminar pista seleccionada"));
        add_placeholder(menu_lista, tr("Insertar pista aleatoria (carpeta)..."),
                        QKeySequence(QStringLiteral("Ctrl+L")));
        menu_lista->addSeparator();
        QAction* exit_action = new QAction(tr("Cerrar el programa"), this);
        connect(exit_action, &QAction::triggered, this, &QWidget::close);
        menu_lista->addAction(exit_action);

        QMenu* menu_config = bar->addMenu(tr("&Configuración"));
        menu_config->setAccessibleName(tr("Menú Configuración"));
        add_placeholder(menu_config, tr("Gestionar perfiles..."),
                        QKeySequence(QStringLiteral("Ctrl+N")));
        add_placeholder(menu_config, tr("Ajustes de audio, dispositivos y encoders..."),
                        QKeySequence(QStringLiteral("Ctrl+O")));

        QMenu* menu_tools = bar->addMenu(tr("&Herramientas"));
        menu_tools->setAccessibleName(tr("Menú Herramientas"));
        add_placeholder(menu_tools, tr("Recepciones de audio remoto..."));
        add_placeholder(menu_tools, tr("Gestor de pisadores..."),
                        QKeySequence(QStringLiteral("Ctrl+K")));
        add_placeholder(menu_tools, tr("Generador de tonos DTMF y MF..."));

        QMenu* menu_help = bar->addMenu(tr("&Ayuda"));
        menu_help->setAccessibleName(tr("Menú Ayuda"));
        add_placeholder(menu_help, tr("Buscar actualizaciones"),
                        QKeySequence(QStringLiteral("Ctrl+Alt+U")));
        QAction* about = new QAction(tr("Acerca de la nueva interfaz"), this);
        connect(about, &QAction::triggered, this, [this] {
            QMessageBox::information(this, tr("Nueva interfaz"),
                tr("Este es el esqueleto de la futura interfaz de Servicios "
                   "Radio Broadcaster, escrita en C++ con Qt. Por ahora solo "
                   "muestra la estructura de la ventana y la parrilla de "
                   "eventos; la app principal sigue siendo la de siempre."));
        });
        menu_help->addAction(about);
    }

    QListWidget* create_deck_list(const QString& deck_name) {
        auto* list = new QListWidget;
        list->setAccessibleName(tr("Lista del reproductor %1").arg(deck_name));
        list->setAccessibleDescription(tr("Vacío; la reproducción se activará en una fase posterior."));
        return list;
    }

    void create_central() {
        auto* central = new QWidget;
        auto* main_layout = new QVBoxLayout(central);

        next_event_banner_ = new QLabel;
        next_event_banner_->setWordWrap(true);
        next_event_banner_->setFocusPolicy(Qt::NoFocus);
        next_event_banner_->setAccessibleName(tr("Aviso del próximo evento"));
        next_event_banner_->hide();
        main_layout->addWidget(next_event_banner_);

        auto* decks_layout = new QHBoxLayout;
        const QStringList decks = {tr("Principal"), tr("Sintonías"), tr("Auxiliar")};
        for (const QString& name : decks) {
            auto* group = new QGroupBox(name);
            group->setAccessibleName(name);
            auto* layout = new QVBoxLayout(group);
            layout->addWidget(create_deck_list(name));
            decks_layout->addWidget(group);
        }
        main_layout->addLayout(decks_layout, 1);

        auto* cart = new QGroupBox(tr("Cartuchera de pisadores"));
        cart->setAccessibleName(tr("Cartuchera de pisadores"));
        auto* cart_layout = new QVBoxLayout(cart);
        auto* cart_list = new QListWidget;
        cart_list->setAccessibleName(tr("Pisadores"));
        cart_layout->addWidget(cart_list);
        main_layout->addWidget(cart);

        auto* event_group = new QGroupBox(tr("Planificador de eventos"));
        event_group->setAccessibleName(tr("Planificador de eventos"));
        auto* event_layout = new QVBoxLayout(event_group);
        events_list_ = new QListWidget;
        events_list_->setAccessibleName(tr("Eventos programados"));
        event_layout->addWidget(events_list_);
        main_layout->addWidget(event_group);

        setCentralWidget(central);
    }

    void load_events() {
        int64_t needed = srb_session_events_json(session_, nullptr, 0);
        if (needed >= 0) return;  // parrilla vacía
        std::vector<char> buf(static_cast<size_t>(-needed));
        if (srb_session_events_json(session_, buf.data(), -needed) < 0) return;
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(buf.size())));
        if (!doc.isArray()) return;
        const QJsonArray events = doc.array();
        int count = 0;
        for (const QJsonValue& v : events) {
            const QJsonObject ev = v.toObject();
            QString label = ev.value(QStringLiteral("name")).toString();
            if (label.isEmpty()) label = ev.value(QStringLiteral("title")).toString();
            if (label.isEmpty()) label = tr("Evento %1").arg(count + 1);
            if (ev.value(QStringLiteral("disabled")).toBool()) {
                label += tr(" (desactivado)");
            }
            events_list_->addItem(label);
            ++count;
        }
        if (count == 0) {
            auto* item = new QListWidgetItem(tr("No hay eventos programados"));
            item->setFlags(Qt::NoItemFlags);
            events_list_->addItem(item);
        }
    }

    void* session_;
    NvdaSpeech nvda_;
    QLabel* next_event_banner_ = nullptr;
    QListWidget* events_list_ = nullptr;
};

}  // namespace

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    QApplication::setApplicationName(QStringLiteral("ServiciosRadioBroadcaster"));
    const QString config_path =
        QDir(QCoreApplication::applicationDirPath()).filePath(QStringLiteral("radio_config.json"));
    ShellWindow window(config_path);
    window.show();
    return QApplication::exec();
}
