// FASE 5b — Esqueleto de la ventana principal en C++ con Qt Widgets.
//
// Replica la estructura de la ventana actual (menús, reproductores, cartuchera,
// planificador) como base accesible con NVDA sobre la que se migrarán los
// diálogos. La sesión (configuración y parrilla) vive en srb_audio
// (srb_session.cpp). Este programa es opcional y no sustituye aún a la app.
//
// Modo prueba: `srb_shell --selftest [ruta_config]` crea la ventana con la
// plataforma offscreen, vuelca un resumen en srb_shell_selftest_result.txt
// (junto al directorio de trabajo) y sale con código 0. Lo usa el CI para
// verificar el esqueleto sin pantalla ni Windows interactivo.
#include <QAction>
#include <QApplication>
#include <QCloseEvent>
#include <QDialog>
#include <QDialogButtonBox>
#include <QFile>
#include <QGroupBox>
#include <QKeySequence>
#include <QMenu>
#include <QHBoxLayout>
#include <QLabel>
#include <QListWidget>
#include <QMainWindow>
#include <QMenuBar>
#include <QMessageBox>
#include <QPlainTextEdit>
#include <QStatusBar>
#include <QStringList>
#include <QTextStream>
#include <QVBoxLayout>
#include <QVector>

#include <QCoreApplication>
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
int64_t srb_session_config_json(const void*, char*, int64_t);
int srb_session_events_set_json(void*, const char*, size_t, char*, size_t);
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

// Devuelve "lunes, miércoles" o "todos los días" para el array de días
// (0 = lunes, como en la app actual).
QString format_days(const QJsonArray& days) {
    static const char* kNames[] = {"lunes", "martes", "miércoles", "jueves",
                                   "viernes", "sábado", "domingo"};
    if (days.size() >= 7) return QStringLiteral("todos los días");
    QStringList names;
    for (const QJsonValue& v : days) {
        const int d = v.toInt(-1);
        if (d >= 0 && d < 7) {
            names << QString::fromUtf8(kNames[d]);
        }
    }
    return names.join(QStringLiteral(", "));
}

// Resume los horarios de un evento: "09:05 todos los días; 18:30 lunes".
QString format_schedules(const QJsonObject& ev) {
    QStringList parts;
    const QJsonArray sched = ev.value(QStringLiteral("schedules")).toArray();
    for (const QJsonValue& v : sched) {
        const QJsonObject s = v.toObject();
        const QString time = s.value(QStringLiteral("time")).toString();
        const QString days = format_days(s.value(QStringLiteral("days")).toArray());
        parts << (days.isEmpty() ? time : time + QStringLiteral(" ") + days);
    }
    const QJsonArray dates = ev.value(QStringLiteral("emission_dates")).toArray();
    if (!dates.isEmpty()) {
        QStringList ds;
        for (const QJsonValue& v : dates) ds << v.toString();
        parts << QObject::tr("fechas: %1").arg(ds.join(QStringLiteral(", ")));
    }
    return parts.join(QStringLiteral("; "));
}

QString event_label(const QJsonObject& ev, int index) {
    QString label = ev.value(QStringLiteral("name")).toString();
    if (label.isEmpty()) label = ev.value(QStringLiteral("action")).toString();
    if (label.isEmpty()) label = QObject::tr("Evento %1").arg(index + 1);
    const QString sched = format_schedules(ev);
    if (!sched.isEmpty()) label += QStringLiteral(" - ") + sched;
    const QString action = ev.value(QStringLiteral("action")).toString();
    if (!action.isEmpty() && action != ev.value(QStringLiteral("name")).toString()) {
        label += QStringLiteral(" - ") + action;
    }
    if (ev.value(QStringLiteral("disabled")).toBool()) {
        label += QObject::tr(" (desactivado)");
    }
    return label;
}

// Detalle completo de un evento, una línea por dato (lectura cómoda con NVDA).
QString event_detail(const QJsonObject& ev) {
    QStringList lines;
    const auto add = [&lines](const QString& key, const QString& value) {
        if (!value.isEmpty()) lines << key + QStringLiteral(": ") + value;
    };
    add(QObject::tr("Nombre"), ev.value(QStringLiteral("name")).toString());
    add(QObject::tr("Categoría"), ev.value(QStringLiteral("category")).toString());
    add(QObject::tr("Acción"), ev.value(QStringLiteral("action")).toString());
    add(QObject::tr("Parámetro"), ev.value(QStringLiteral("param")).toString());
    add(QObject::tr("Tipo"), ev.value(QStringLiteral("kind")).toString());
    add(QObject::tr("Horarios"), format_schedules(ev));
    QStringList flags;
    if (ev.value(QStringLiteral("disabled")).toBool()) flags << QObject::tr("desactivado");
    if (ev.value(QStringLiteral("immediate")).toBool()) flags << QObject::tr("inmediato");
    if (flags.isEmpty()) flags << QObject::tr("activado");
    add(QObject::tr("Estado"), flags.join(QStringLiteral(", ")));
    const int wait_min = ev.value(QStringLiteral("wait_minutes")).toInt();
    const int wait_sec = ev.value(QStringLiteral("wait_seconds")).toInt();
    if (wait_min > 0 || wait_sec > 0) {
        add(QObject::tr("Espera tras la hora"),
            QObject::tr("%1 min %2 s").arg(wait_min).arg(wait_sec));
    }
    return lines.join(QStringLiteral("\n"));
}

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
            if (!QFileInfo::exists(config_path)) {
                config_status_ = QStringLiteral("sin archivo");
            } else if (srb_session_config_load(session_, config_path.toUtf8().constData(),
                                               err, sizeof(err))) {
                config_status_ = QStringLiteral("cargada");
            } else {
                config_status_ = QStringLiteral("error: %1").arg(QString::fromUtf8(err));
                announce(tr("No se pudo leer la configuración: %1")
                         .arg(QString::fromUtf8(err)));
            }
            sync_events_from_config();
            load_events();
        }
    }

    ~ShellWindow() override {
        if (session_) srb_session_destroy(session_);
    }

    int events_count_for_test() const { return events_list_ ? events_list_->count() : 0; }

    QString config_status_for_test() const { return config_status_; }

    QString first_event_text_for_test() const {
        if (events_list_ && events_list_->count() > 0) {
            return events_list_->item(0)->text();
        }
        return QString();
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
        events_list_->setAccessibleDescription(
            tr("Pulsa Enter sobre un evento para ver su detalle."));
        connect(events_list_, &QListWidget::itemActivated, this,
                [this](QListWidgetItem* item) {
                    show_event_detail(events_list_->row(item));
                });
        event_layout->addWidget(events_list_);
        main_layout->addWidget(event_group);

        setCentralWidget(central);
    }

    // La parrilla vive dentro de la configuración: config.scheduler.events.
    // srb_session los guarda por separado, así que se extraen y se registran.
    void sync_events_from_config() {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) return;  // configuración vacía
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) return;
        // Ojo: usar el largo devuelto; buf.size() es mayor y el byte extra
        // (NUL) hace fallar QJsonDocument::fromJson.
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) return;
        const QJsonArray events = doc.object()
            .value(QStringLiteral("scheduler")).toObject()
            .value(QStringLiteral("events")).toArray();
        const QByteArray raw = QJsonDocument(events).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_events_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            announce(tr("No se pudo registrar la parrilla: %1")
                     .arg(QString::fromUtf8(err)));
        }
    }

    void load_events() {
        int64_t needed = srb_session_events_json(session_, nullptr, 0);
        if (needed >= 0) {
            announce(tr("No hay eventos programados"));
            return;  // parrilla vacía
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_events_json(session_, buf.data(), -needed);
        if (wrote < 0) return;
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isArray()) return;
        const QJsonArray events = doc.array();
        int count = 0;
        for (const QJsonValue& v : events) {
            const QJsonObject ev = v.toObject();
            events_.append(ev);
            events_list_->addItem(event_label(ev, count));
            ++count;
        }
        if (count == 0) {
            auto* item = new QListWidgetItem(tr("No hay eventos programados"));
            item->setFlags(Qt::NoItemFlags);
            events_list_->addItem(item);
        } else {
            announce(tr("%1 eventos cargados").arg(count));
        }
    }

    void show_event_detail(int row) {
        if (row < 0 || row >= events_.size()) return;
        const QJsonObject& ev = events_.at(row);
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Detalle del evento"));
        auto* layout = new QVBoxLayout(&dialog);
        auto* text = new QPlainTextEdit(event_detail(ev), &dialog);
        text->setReadOnly(true);
        text->setAccessibleName(tr("Detalle del evento"));
        layout->addWidget(text);
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Close, &dialog);
        buttons->setAccessibleName(tr("Cerrar detalle"));
        connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::accept);
        layout->addWidget(buttons);
        dialog.resize(480, 320);
        dialog.exec();
    }

    void* session_;
    NvdaSpeech nvda_;
    QString config_status_;
    QLabel* next_event_banner_ = nullptr;
    QListWidget* events_list_ = nullptr;
    QVector<QJsonObject> events_;
};

}  // namespace

int main(int argc, char** argv) {
    QStringList args;
    for (int i = 0; i < argc; ++i) args << QString::fromLocal8Bit(argv[i]);
    const int selftest_idx = args.indexOf(QStringLiteral("--selftest"));
    const bool selftest = selftest_idx >= 0;
    if (selftest) {
        // Antes de crear QApplication: sin pantalla en el CI.
        qputenv("QT_QPA_PLATFORM", "offscreen");
    }

    QApplication app(argc, argv);
    QApplication::setApplicationName(QStringLiteral("ServiciosRadioBroadcaster"));

    QString config_path =
        QDir(QCoreApplication::applicationDirPath()).filePath(QStringLiteral("radio_config.json"));
    if (selftest && selftest_idx + 1 < args.size()) {
        config_path = args.at(selftest_idx + 1);
    }

    ShellWindow window(config_path);

    if (selftest) {
        // Exe WIN32 sin consola: el resultado va a un archivo, no a stdout.
        QFile out(QStringLiteral("srb_shell_selftest_result.txt"));
        bool ok = out.open(QIODevice::WriteOnly | QIODevice::Text);
        if (ok) {
            QTextStream ts(&out);
            ts << "SRB_SHELL_SELFTEST\n";
            ts << "titulo=" << window.windowTitle() << "\n";
            ts << "config=" << window.config_status_for_test() << "\n";
            ts << "eventos=" << window.events_count_for_test() << "\n";
            const QString first = window.first_event_text_for_test();
            if (!first.isEmpty()) ts << "primero=" << first << "\n";
        }
        return ok ? 0 : 2;
    }

    window.show();
    return QApplication::exec();
}
