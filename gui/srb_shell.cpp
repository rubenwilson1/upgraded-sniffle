// FASE 5b — Esqueleto de la ventana principal en C++ con Qt Widgets.
//
// Replica la estructura de la ventana actual (menús, reproductores, cartuchera,
// planificador) como base accesible con NVDA sobre la que se migrarán los
// diálogos. El planificador ya permite ver, añadir, editar y eliminar eventos
// (los campos avanzados se conservan al editar). La sesión (configuración y
// parrilla) vive en srb_audio (srb_session.cpp). Este programa es opcional y
// no sustituye aún a la app.
//
// Modo prueba: `srb_shell --selftest [ruta_config]` crea la ventana con la
// plataforma offscreen, vuelca un resumen en srb_shell_selftest_result.txt
// (junto al directorio de trabajo) y sale con código 0. Lo usa el CI para
// verificar el esqueleto sin pantalla ni Windows interactivo.
#include "srb_bridge_sender.h"
#include "srb_hide_shortcut.h"
#include "srb_hourly_exclusions.h"
#include "srb_podcast_fetch.h"
#include "srb_podcast_input.h"

#include <QAction>
#include <QApplication>
#include <QAccessibleWidget>
#include <QCheckBox>
#include <QClipboard>
#include <QCloseEvent>
#include <QComboBox>
#include <QDateTime>
#include <QTimeZone>
#include <QDialog>
#include <QDesktopServices>
#include <QDialogButtonBox>
#include <QDoubleSpinBox>
#include <QFileDialog>
#include <QElapsedTimer>
#include <QFile>
#include <QFormLayout>
#include <QGroupBox>
#include <QHash>
#include <QInputDialog>
#include <QKeySequence>
#include <QLocalServer>
#include <QLocalSocket>
#include <QLineEdit>
#include <QLockFile>
#include <QMenu>
#include <QHBoxLayout>
#include <QLabel>
#include <QGridLayout>
#include <QListWidget>
#include <QMainWindow>
#include <QMenuBar>
#include <QMessageAuthenticationCode>
#include <QHostInfo>
#include <QMessageBox>
#include <QCryptographicHash>
#include <QNetworkAccessManager>
#include <QTemporaryDir>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPlainTextEdit>
#include <QProcess>
#include <QList>
#include <QPushButton>
#include <QScrollArea>
#include <QSlider>
#include <algorithm>
#include <functional>
#include <QKeyEvent>
#include <QPair>
#include <QTabBar>
#include <QTabWidget>
#include <memory>
#include <utility>
#include <QRegularExpression>
#include <QSaveFile>
#include <QPointer>
#include <QSet>
#include <QShortcut>
#include <QSpinBox>
#include <QSslConfiguration>
#include <QSslCertificate>
#include <QSslSocket>
#include <QRandomGenerator>
#include <QStandardPaths>
#include <QTextCursor>
#include <QTextEdit>
#include <QThread>
#include <QStatusBar>
#include <QStringDecoder>
#include <QStringList>
#include <QTextStream>
#include <QTime>
#include <QTimeEdit>
#include <QTimer>
#include <QUrl>
#include <QUuid>
#include <QVBoxLayout>
#include <QVector>
#include <atomic>
#include <chrono>
#include <deque>
#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <thread>
#include <vector>
#include <io.h>
#include <fcntl.h>

#include <QCoreApplication>
#include <QAbstractNativeEventFilter>
#include <QLibrary>
#include <QFileInfo>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>

#include <cstdint>
#include <cstring>
#include <string>

#ifdef Q_OS_WIN
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#define SECURITY_WIN32
#include <security.h>
#include <schannel.h>
#include <wincrypt.h>
#ifdef _MSC_VER
#pragma comment(lib, "crypt32.lib")
#pragma comment(lib, "secur32.lib")
#pragma comment(lib, "ws2_32.lib")
#endif
#endif
#include <algorithm>
#include <cmath>
#include <vector>

extern "C" {
int srb_media_duration(const char*, double*);
void* srb_session_create();
void srb_session_destroy(void*);
int srb_session_config_load(void*, const char*, char*, size_t);
int srb_session_config_save(void*, const char*, int32_t, char*, size_t);
int srb_session_config_set_json(void*, const char*, size_t, char*, size_t);
int64_t srb_session_config_json(const void*, char*, int64_t);
int srb_session_events_set_json(void*, const char*, size_t, char*, size_t);
int64_t srb_session_events_json(const void*, char*, int64_t);
// Vencimiento de la parrilla (scheduler.cpp / srb_session.cpp).
int32_t srb_session_events_due(void*, const void*, int32_t, int32_t*, int32_t);
int srb_clock_ntp_configure(int, const char*, int, int);
int64_t srb_clock_offset_us();
int64_t srb_clock_utc_us();
// Cadena de hora por la conexión remota (chain_clock.cpp), como
// native_clock.py en la app.
void srb_chain_clock_configure(int, int, int);
uint64_t srb_chain_clock_begin(int);
void srb_chain_clock_disconnect(int, uint64_t);
int srb_chain_clock_accept(int, uint64_t, const uint8_t*, int);
void srb_chain_clock_config(int*, int*, int*);
int srb_chain_clock_now(int64_t*, int64_t*, int64_t*);
int srb_chain_clock_utc_now(int64_t*, int64_t*);
// DNS dinámico (ddns.cpp): construye la petición de cada proveedor y
// clasifica la respuesta. Sin E/S; el HTTPS lo hace Qt.
int srb_ddns_build_request(const char*, const char*, const char*,
                           const char*, const char*, const char*,
                           const char*, char*, int, char*, int, char*, int);
int srb_ddns_result(const char*, int, const char*, char*, int);
// Locuciones horarias (hourly.cpp): nombres candidatos hXXmYY.<ext>.
int srb_hourly_names(int, int, int, char*, int, int);
// Presentador automático y horarios de AutoIntros (presenter.cpp): espejo
// de presentador.py. Sin E/S; la ventana recorre reglas y carpetas.
struct SrbPresenterSlot {
    uint32_t days_mask;
    int32_t start_min;
    int32_t end_min;
};
int srb_presenter_parse_hhmm(const char*);
int srb_presenter_schedule_active(const SrbPresenterSlot*, int32_t, int32_t,
                                  int32_t);
int srb_presenter_schedule_remaining(const SrbPresenterSlot*, int32_t,
                                     int32_t, int32_t);
void* srb_presenter_clock_new(void);
void srb_presenter_clock_free(void*);
void srb_presenter_clock_begin(void*, const char*);
int srb_presenter_clock_tick(void*, const char*, int, const SrbPresenterSlot*,
                             int32_t, int32_t, const char*, int32_t, int32_t,
                             int32_t);
// Eventos por reloj de srb_presenter_clock_tick (máscara de bits).
constexpr int SRB_PRESENTER_SHIFT_INTRO = 1;
constexpr int SRB_PRESENTER_PAUSE_CALL = 2;
constexpr int SRB_PRESENTER_PAUSE_RETURN = 4;
constexpr int SRB_PRESENTER_FAREWELL = 8;
// Tonos horarios (mixer.cpp): 5 pitidos cortos y uno largo, como
// VirtualAudio de la app actual.
void srb_time_pips(float*, size_t, size_t, double, size_t, size_t, size_t,
                   double, double, size_t);
// Reglas de exclusión (scheduler.cpp), como native_scheduler.rules_match.
int32_t srb_rules_match(const uint8_t*, const uint8_t*, const uint8_t*,
                        const int32_t*, const int32_t*, const int32_t*,
                        const int32_t*, const int32_t*, const int32_t*,
                        int32_t, const int32_t*, const int32_t*,
                        const int32_t*, int32_t, int32_t, int32_t, int32_t*,
                        int32_t);
// Reproductor de deck (deck_player.cpp) y tonos virtuales (mixer.cpp).
void* srb_deck_create();
void srb_deck_destroy(void*);
int64_t srb_deck_load(void*, const float*, int64_t);
int srb_deck_stream_load(void*, int64_t);
int64_t srb_deck_stream_write(void*, const float*, int64_t);
void srb_deck_stream_finish(void*, int);
int64_t srb_deck_frames(void*);
int64_t srb_deck_position(void*);
int srb_deck_state(void*);
int srb_deck_play(void*, int, double, char*, size_t);
int srb_deck_play2(void*, int, double, int, double, char*, size_t);
int srb_deck_playn(void*, const int*, const double*, int, char*, size_t);
void srb_deck_set_duck(void*, double, double, double);
void srb_deck_set_output_gain(void*, int, double);
void srb_deck_stop(void*);
// Fundidos del deck (deck_player.cpp): envolvente por pista, fundido
// solapado interno, parada con fundido y recorte de silencios.
void srb_deck_set_fade(void*, double, double, int);
int srb_deck_queue_next(void*, const float*, int64_t, double, double, double, int);
int srb_deck_next_armed(void*);
uint64_t srb_deck_generation(void*);
int srb_deck_fade_stop(void*, double, int);
int64_t srb_trim_silence(const float*, int64_t, double, int64_t*, int64_t*);
// Entradas en directo (presentador): colas nativas de captura y streams
// por callback (mixer.cpp / audio_io.cpp), como la app actual.
void* srb_capture_create(size_t, size_t);
void srb_capture_destroy(void*);
void srb_capture_clear(void*);
int srb_capture_append(void*, const float*, size_t);
size_t srb_capture_read(void*, float*, size_t);
// Retransmisión por URL: búfer nativo con marcas de tiempo, pacer,
// detector de silencio, fundido y escalado (mixer.cpp).
void* srb_relay_create(size_t, size_t);
void srb_relay_destroy(void*);
void srb_relay_close(void*);
int srb_relay_empty(void*);
int srb_relay_put(void*, const float*, unsigned);
int srb_relay_get(void*, float*, unsigned);
void* srb_relay_pacer_create();
void srb_relay_pacer_destroy(void*);
void srb_relay_pacer_reset(void*);
void srb_relay_pacer_stop(void*);
void srb_relay_pacer_wait(void*, size_t, int);
int srb_relay_silence(const float*, size_t, double, double, int, size_t*);
void srb_relay_fade(float*, size_t, double, double);
void srb_scale_float(float*, const float*, size_t, float);
// Detección de tonos (DTMF/MF) sobre PCM flotante (mixer.cpp).
size_t srb_tone_loudest_channel_f32(const float*, size_t, size_t);
double srb_tone_prepare_f32(const float*, const float*, float*, size_t);
double srb_tone_energy_f32(const float*, size_t);
void srb_tone_power_f32(double*, const float*, const double*, const double*,
                        size_t, size_t);
int srb_dtmf_key(const double*, double, double, double);
int srb_dtmf_debounce(int, int, int, int*);
void srb_dtmf_prefix_build(const int*, size_t*, size_t);
int srb_dtmf_sequence_step(const int*, const size_t*, size_t, size_t*, int,
                           int);
int srb_low_mf_key(const double*, size_t, double, double, double);
int srb_low_mf_step(double, const double*, size_t, double, double, double,
                    double, double*);
float srb_voice_rms(const float*, size_t);
int srb_audio_default_input();
void* srb_audio_stream_open_cb(int, int, int, int, double, unsigned long,
                               double, int, int, void*, char*, size_t);
int64_t srb_deck_error(void*, char*, int64_t);
// Encoders al aire (F6c): sesión nativa, cola de PCM, servidor integrado
// (integrated_server.cpp / encoder_session.cpp / mixer.cpp) y lectura
// mezclada de los decks para el bus de emisión (deck_player.cpp).
void* srb_enc_session_create();
void srb_enc_session_close(void*);
void srb_enc_session_destroy(void*);
int srb_enc_session_is_connected(void*);
int srb_enc_session_open(void*, const char*, int, int, const char*,
                         const char*, const char*, const char*, const char*,
                         int, int, int, unsigned, unsigned, int*, char*,
                         size_t);
int srb_enc_session_pump_fd(void*, intptr_t,
                            int (*)(const unsigned char*, size_t),
                            unsigned long*);
void* srb_encoder_queue_create(size_t);
void srb_encoder_queue_destroy(void*);
int srb_encoder_queue_push(void*, const char*, size_t);
void srb_encoder_queue_close(void*);
unsigned long srb_encoder_queue_feed(void*, void*);
void* srb_iserver_create(const char*, unsigned);
void srb_iserver_destroy(void*);
int srb_iserver_register_mount(void*, const char*, const char*, const char*,
                               const char*, int, int, int, const char*);
int srb_iserver_start(void*);
int srb_iserver_running(void*);
void srb_iserver_stop(void*);
int srb_iserver_listener_count(void*, const char*);
int srb_iserver_set_title(void*, const char*, const char*);
int srb_enc_metadata_update(int, const char*, int, const char*, const char*,
                            const char*, const char*, unsigned, char*, size_t);
void srb_pcm16le(unsigned char*, const float*, size_t);
int64_t srb_deck_mix_read(void*, float*, int64_t, int);
// Cola de grabación local (mixer.cpp): flotante estéreo, con cierre.
void* srb_recording_queue_create();
void srb_recording_queue_destroy(void*);
void srb_recording_queue_close(void*);
void srb_recording_queue_push(void*, const float*, size_t, size_t);
size_t srb_recording_queue_read(void*, float*, size_t, size_t*);
// Enumeración de dispositivos (audio_io.cpp), para los ajustes de audio.
int srb_audio_load(const char*, char*, size_t);
int srb_audio_default_output();
int srb_audio_device_count();
// Salidas de audio sueltas (audio_io.cpp): reproducción de las recepciones
// remotas por sus dispositivos de monitorización.
void* srb_audio_output_open(int, double, int, unsigned long, double, int,
                            char*, size_t);
int srb_audio_output_start(void*, char*, size_t);
int srb_audio_output_write(void*, const float*, unsigned long);
void srb_audio_output_close(void*, int);
int srb_audio_device_info(int, char*, size_t, int*, int*, double*, char*,
                          size_t);
void srb_virtual_tone(float*, size_t, size_t, size_t, size_t, const double*,
                      size_t, size_t, double, double, size_t);
// Servidor directo de audio remoto con TLS Schannel (direct_server.cpp),
// cola de bloques de mezcla y codificación Opus con remuestreo (mixer.cpp),
// para el servidor remoto nativo del shell (hito 4b).
typedef int (*SrbDsAuthFn)(const char*, const char*, int, void*);
void* srb_ds_create(SrbDsAuthFn, void*);
int srb_ds_serve_carrier(void*, void*, int (*)(void*, char*, std::size_t),
                         int (*)(void*, const char*, std::size_t), void (*)(void*), bool (*)(void*));
int srb_ds_listen(void*, const char*, int, const char*, const char*);
int srb_ds_active(void*, int*, int);
int srb_ds_publish(void*, int, const unsigned char*, int);
void srb_ds_stop(void*);
void srb_ds_destroy(void*);
void* srb_bus_queue_create(size_t, size_t);
void srb_bus_queue_destroy(void*);
void srb_bus_queue_close(void*);
int srb_bus_queue_push(void*, const float*);
int srb_bus_queue_take(void*, float*, unsigned);
void* srb_remote_opus_create(void* (*)(int, int, int, int*), void (*)(void*),
                             int (*)(void*, int, ...),
                             int (*)(void*, const float*, int, unsigned char*, int),
                             int, int);
void srb_remote_opus_destroy(void*);
int srb_remote_opus_encode(void*, const float*, unsigned char*, int);
void* srb_remote_resampler_create(void* (*)(), void (*)(void**), int (*)(void*),
                                  int (*)(void*, const char*, const char*, int),
                                  int (*)(void*, int),
                                  int (*)(void*, unsigned char**, int, const unsigned char**, int),
                                  const char*, const char*);
void srb_remote_resampler_destroy(void*);
int srb_remote_resampler_capacity(void*, int);
int srb_remote_resampler_convert(void*, float*, int, const float*, int);
}

namespace {

// Sello horario para srb_session_events_due: mismo layout que SrbStampC de
// scheduler_internal.h (weekday 0 = lunes, ymd = año*10000 + mes*100 + día).
struct SrbEventStamp {
    int32_t hour;
    int32_t minute;
    int32_t second;
    int32_t weekday;
    int32_t ymd;
};

SrbEventStamp stamp_from_epoch(qint64 secs) {
    const QDateTime dt = QDateTime::fromSecsSinceEpoch(secs);
    const QDate d = dt.date();
    const QTime t = dt.time();
    return {t.hour(), t.minute(), t.second(), d.dayOfWeek() - 1,
            d.year() * 10000 + d.month() * 100 + d.day()};
}

// Definida al final del archivo; la usa el selftest del botón oculto.
QAccessibleInterface* nvda_hidden_button_factory(const QString&, QObject*);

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

// Lista de selección múltiple para los gestores de horarios: cada fila lleva
// casilla, Espacio la marca o desmarca y Suprimir llama a on_delete.
class MarkableList : public QListWidget {
public:
    using QListWidget::QListWidget;
    std::function<void()> on_delete;
    QListWidgetItem* add_marked(const QString& text) {
        auto* item = new QListWidgetItem(text);
        item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
        item->setCheckState(Qt::Unchecked);
        addItem(item);
        return item;
    }
    // Filas marcadas; si no hay, las seleccionadas; si no, la actual.
    QList<int> rows_to_act_on() const {
        QList<int> rows;
        for (int i = 0; i < count(); ++i) {
            if (item(i)->checkState() == Qt::Checked) rows.append(i);
        }
        if (rows.isEmpty()) {
            for (auto* it : selectedItems()) rows.append(row(it));
        }
        if (rows.isEmpty() && currentRow() >= 0) rows.append(currentRow());
        std::sort(rows.begin(), rows.end());
        return rows;
    }
protected:
    void keyPressEvent(QKeyEvent* e) override {
        if (e->key() == Qt::Key_Delete && e->modifiers() == Qt::NoModifier) {
            if (on_delete) on_delete();
            e->accept();
            return;
        }
        if (e->key() == Qt::Key_Space && e->modifiers() == Qt::NoModifier) {
            if (auto* it = currentItem()) {
                it->setCheckState(it->checkState() == Qt::Checked
                                      ? Qt::Unchecked : Qt::Checked);
            }
            e->accept();
            return;
        }
        QListWidget::keyPressEvent(e);
    }
};

// Lista de pistas de un reproductor (Principal, Sintonías, Auxiliar):
// Espacio cambia la marca actual, Ctrl+A marca todas y Ctrl+Mayús+A las quita,
// como la TrackList de la app actual; la búsqueda incremental queda
// desactivada para que las teclas de atajo no muevan el cursor.
class DeckTrackList : public QListWidget {
public:
    using QListWidget::QListWidget;
    std::function<void(const QString&)> speak;
    void keyboardSearch(const QString&) override {}  // como la app actual
protected:
    void keyPressEvent(QKeyEvent* e) override {
        const bool clear_marks = e->key() == Qt::Key_A &&
            e->modifiers() == (Qt::ControlModifier | Qt::ShiftModifier);
        if (clear_marks || e->matches(QKeySequence::SelectAll)) {
            for (int i = 0; i < count(); ++i) {
                item(i)->setData(Qt::UserRole + 1, !clear_marks);
                item(i)->setCheckState(clear_marks ? Qt::Unchecked : Qt::Checked);
            }
            if (clear_marks) clearSelection();  // Keep the current row for keyboard navigation.
            if (speak) speak(clear_marks ? tr("Ninguna pista seleccionada")
                                         : tr("%1 pistas seleccionadas").arg(count()));
            e->accept();
            return;
        }
        if (e->key() == Qt::Key_Space) {
            if (auto* it = currentItem()) {
                const bool marked = !it->data(Qt::UserRole + 1).toBool();
                it->setData(Qt::UserRole + 1, marked);
                it->setCheckState(marked ? Qt::Checked : Qt::Unchecked);
                if (speak) {
                    speak(it->text() + (marked ? tr(", seleccionada")
                                               : tr(", deseleccionada")));
                }
            }
            e->accept();
            return;
        }
        QListWidget::keyPressEvent(e);
    }
};

bool playlist_keyboard_marks_selftest() {
    DeckTrackList list;
    list.addItems({QStringLiteral("Pista A"), QStringLiteral("Pista B")});
    list.setCurrentRow(1);
    QString spoken;
    list.speak = [&spoken](const QString& text) { spoken = text; };
    auto key = [&list](int key, Qt::KeyboardModifiers modifiers) {
        QKeyEvent event(QEvent::KeyPress, key, modifiers);
        QApplication::sendEvent(&list, &event);
    };
    key(Qt::Key_A, Qt::ControlModifier);
    for (int i = 0; i < list.count(); ++i) {
        if (!list.item(i)->data(Qt::UserRole + 1).toBool() ||
            list.item(i)->checkState() != Qt::Checked) return false;
    }
    key(Qt::Key_A, Qt::ControlModifier | Qt::ShiftModifier);
    for (int i = 0; i < list.count(); ++i) {
        if (list.item(i)->data(Qt::UserRole + 1).toBool() ||
            list.item(i)->checkState() != Qt::Unchecked) return false;
    }
    if (list.count() != 2 || list.currentRow() != 1 || !list.selectedItems().isEmpty() ||
        spoken != DeckTrackList::tr("Ninguna pista seleccionada")) return false;
    key(Qt::Key_Space, Qt::NoModifier);
    return list.item(1)->checkState() == Qt::Checked && list.item(0)->checkState() == Qt::Unchecked;
}

// Nombre del día (0 = lunes, como en la app actual).
QString day_name(int d) {
    static const char* kNames[] = {"lunes", "martes", "miércoles", "jueves",
                                   "viernes", "sábado", "domingo"};
    return (d >= 0 && d < 7) ? QString::fromUtf8(kNames[d]) : QString();
}

// Devuelve "lunes, miércoles" o "todos los días" para el array de días.
QString format_days(const QJsonArray& days) {
    if (days.size() >= 7) return QStringLiteral("todos los días");
    QStringList names;
    for (const QJsonValue& v : days) {
        const QString name = day_name(v.toInt(-1));
        if (!name.isEmpty()) names << name;
    }
    return names.join(QStringLiteral(", "));
}

// "12:00 - lunes, martes" para la lista de horarios del diálogo de evento.
// Lista de valores de 2 dígitos separados por coma (también ';'), ordenada y
// sin repetidos; vacía si algo no es válido. Igual que timelist.py.
QList<int> parse_two_digit_list(const QString& text, int low, int high,
                                const QSet<int>& allowed = QSet<int>()) {
    QList<int> values;
    const QStringList parts = QString(text).replace(QLatin1Char(';'), QLatin1Char(','))
                                  .split(QLatin1Char(','));
    for (const QString& raw : parts) {
        const QString part = raw.trimmed();
        if (part.isEmpty()) continue;  // coma al final o doble ("12,")
        if (part.size() != 2 || !part.at(0).isDigit() || !part.at(1).isDigit())
            return {};
        const int n = part.toInt();
        if (n < low || n > high || (!allowed.isEmpty() && !allowed.contains(n)))
            return {};
        if (!values.contains(n)) values.append(n);
    }
    std::sort(values.begin(), values.end());
    return values;  // vacía si solo había comas o espacios
}

QString schedule_label(const QJsonObject& sched) {
    QString time = sched.value(QStringLiteral("time")).toString();
    if (time.isEmpty()) time = QStringLiteral("12:00");
    const QJsonArray days = sched.value(QStringLiteral("days")).toArray();
    const QString names = format_days(days);
    if (names.isEmpty()) {
        return time + QObject::tr(" - sin días");
    }
    return time + QStringLiteral(" - ") + names;
}

// Lee la hora de un horario (HH:mm o HH:mm:ss); inválida si no cuadra.
QTime parse_schedule_time(const QString& text) {
    QTime t = QTime::fromString(text, QStringLiteral("HH:mm:ss"));
    if (!t.isValid()) t = QTime::fromString(text, QStringLiteral("HH:mm"));
    return t;
}

// Vuelca hora y días del editor sobre el horario row de scheds (conservando
// cualquier campo extra que tuviera) y refresca su texto en la lista.
void commit_schedule_editor(QJsonArray& scheds, int row, QListWidget* list,
                            const QTimeEdit* time,
                            QCheckBox* const day_boxes[7]) {
    if (row < 0 || row >= scheds.size()) return;
    QJsonObject sched = scheds.at(row).toObject();
    sched[QStringLiteral("time")] =
        time->time().toString(QStringLiteral("HH:mm"));
    QJsonArray days;
    for (int d = 0; d < 7; ++d) {
        if (day_boxes[d]->isChecked()) days.append(d);
    }
    sched[QStringLiteral("days")] = days;
    scheds.replace(row, sched);
    QListWidgetItem* item = list->item(row);
    if (item) item->setText(schedule_label(sched));
}

// ── Presentador automático y AutoIntros: utilidades ────────────────────
// Espejo de presentador.py / presentador_ui.py de la app actual. La lógica
// de horarios y eventos por reloj vive en native_audio/presenter.cpp.

// Extensiones de audio conocidas, como AUDIO_EXTENSIONS de presentador.py.
bool is_audio_name(const QString& name) {
    static const char* kExts[] = {".mp3", ".wav", ".ogg", ".flac",
                                  ".aac", ".m4a", ".wma", ".opus",
                                  ".alac", ".aiff", ".aif"};
    const QString lower = name.toLower();
    for (const char* ext : kExts) {
        if (lower.endsWith(QLatin1String(ext))) return true;
    }
    return false;
}

// Archivos de audio de una carpeta, ordenados por nombre (list_audio).
QStringList list_audio_files(const QString& folder) {
    QStringList out;
    if (folder.isEmpty()) return out;
    const QDir dir(folder);
    if (!dir.exists()) return out;
    const QStringList names =
        dir.entryList(QDir::Files | QDir::Readable, QDir::Name);
    for (const QString& name : names) {
        if (is_audio_name(name)) out.append(dir.filePath(name));
    }
    return out;
}

// "HH:MM" a minutos, o -1 (parse_hhmm de presentador.py, vía nativo).
int presenter_hhmm(const QString& text) {
    return srb_presenter_parse_hhmm(text.toUtf8().constData());
}

// Franjas de una regla (array de {"days":[0..6], "start", "end"}) al
// formato nativo.
QVector<SrbPresenterSlot> presenter_slots_of(const QJsonArray& schedules) {
    QVector<SrbPresenterSlot> out;
    for (const QJsonValue& v : schedules) {
        const QJsonObject item = v.toObject();
        SrbPresenterSlot s;
        s.days_mask = 0;
        for (const QJsonValue& d :
             item.value(QStringLiteral("days")).toArray()) {
            const int day = d.toInt(-1);
            if (day >= 0 && day <= 6) s.days_mask |= 1u << day;
        }
        s.start_min =
            presenter_hhmm(item.value(QStringLiteral("start")).toString());
        s.end_min =
            presenter_hhmm(item.value(QStringLiteral("end")).toString());
        out.append(s);
    }
    return out;
}

bool presenter_schedule_active_json(const QJsonArray& schedules, int weekday,
                                    int minutes) {
    const QVector<SrbPresenterSlot> franjas = presenter_slots_of(schedules);
    return srb_presenter_schedule_active(franjas.constData(), franjas.size(),
                                         weekday, minutes) != 0;
}

// La franja de la regla activa a esta hora, o un objeto vacío
// (active_schedule_item de presentador.py).
QJsonObject presenter_active_item(const QJsonObject& rule, int weekday,
                                  int minutes) {
    for (const QJsonValue& v :
         rule.value(QStringLiteral("schedules")).toArray()) {
        const QJsonObject item = v.toObject();
        if (presenter_schedule_active_json(QJsonArray{item}, weekday, minutes)) {
            return item;
        }
    }
    return {};
}

// Nombre del día en mayúscula inicial, como DAY_NAMES de presentador_ui.py.
QString presenter_day_name(int d) {
    static const char* kNames[] = {"Lunes", "Martes", "Miércoles",
                                   "Jueves", "Viernes", "Sábado",
                                   "Domingo"};
    return (d >= 0 && d < 7) ? QString::fromUtf8(kNames[d]) : QString();
}

// "todos los días, de 08:00 a 12:00" (schedule_label de presentador_ui.py).
QString presenter_schedule_label(const QJsonObject& item) {
    const QJsonArray days = item.value(QStringLiteral("days")).toArray();
    QString text;
    if (days.size() == 7) {
        text = QObject::tr("todos los días");
    } else {
        QStringList names;
        for (const QJsonValue& v : days) names << presenter_day_name(v.toInt(-1));
        text = names.join(QStringLiteral(", "));
    }
    return QObject::tr("%1, de %2 a %3")
        .arg(text, item.value(QStringLiteral("start")).toString(),
             item.value(QStringLiteral("end")).toString());
}

// "...: N carpetas" (slot_label de presentador_ui.py).
QString presenter_slot_label(const QJsonObject& item) {
    const int n = item.value(QStringLiteral("folders")).toArray().size();
    return QObject::tr("%1: %2 %3")
        .arg(presenter_schedule_label(item))
        .arg(n)
        .arg(n == 1 ? QObject::tr("carpeta") : QObject::tr("carpetas"));
}

// True si el array contiene el valor (QJsonArray no trae contains).
bool json_array_contains(const QJsonArray& array, const QJsonValue& value) {
    for (const QJsonValue& v : array) {
        if (v == value) return true;
    }
    return false;
}

// Horas de inicio de un campo que admite varias separadas por coma, en
// minutos; lista vacía si algo no es válido (_starts de presentador_ui.py).
QList<int> presenter_starts(const QString& text) {
    QList<int> values;
    const QStringList parts = QString(text)
        .replace(QLatin1Char(';'), QLatin1Char(',')).split(QLatin1Char(','));
    for (const QString& raw : parts) {
        if (raw.trimmed().isEmpty()) continue;  // coma al final o doble
        const int v = presenter_hhmm(raw);
        if (v < 0) return {};
        if (!values.contains(v)) values.append(v);
    }
    return values;
}

// Mezcla la voz sobre un fondo musical: fondo al 25 %, fundido de entrada
// de 0,3 s y de salida de 1 s, y cola de 1,5 s tras la voz. Espejo de
// render_with_background de presentador.py; ambos PCM llegan a 44100 Hz
// estéreo, que es lo que entrega el ffmpeg de la ventana.
std::vector<float> mix_voice_background(const std::vector<float>& voice,
                                        const std::vector<float>& bg) {
    const size_t voice_frames = voice.size() / 2;
    const size_t tail = size_t(1.5 * 44100);
    const size_t total = voice_frames + tail;
    std::vector<float> out(total * 2, 0.0f);
    const size_t bg_frames = std::min(bg.size() / 2, total);
    for (size_t i = 0; i < bg_frames * 2; ++i) out[i] += bg[i] * 0.25f;
    const size_t fade_in = std::min(bg_frames, size_t(0.3 * 44100));
    const size_t fade_out = std::min(bg_frames, size_t(1.0 * 44100));
    if (fade_in > 1) {
        for (size_t f = 0; f < fade_in; ++f) {
            const float g = float(f) / float(fade_in - 1);
            out[f * 2] *= g;
            out[f * 2 + 1] *= g;
        }
    }
    if (fade_out > 1) {
        for (size_t f = 0; f < fade_out; ++f) {
            const float g = 1.0f - float(f) / float(fade_out - 1);
            const size_t at = bg_frames - fade_out + f;
            out[at * 2] *= g;
            out[at * 2 + 1] *= g;
        }
    }
    for (size_t i = 0; i < voice.size(); ++i) out[i] += voice[i];
    for (float& s : out) s = std::clamp(s, -1.0f, 1.0f);
    return out;
}

// Carga el horario row en el editor de hora y días.
void load_schedule_editor(const QJsonArray& scheds, int row, QTimeEdit* time,
                          QCheckBox* const day_boxes[7]) {
    const QJsonObject sched = (row >= 0 && row < scheds.size())
        ? scheds.at(row).toObject() : QJsonObject();
    const QTime t =
        parse_schedule_time(sched.value(QStringLiteral("time")).toString());
    time->setTime(t.isValid() ? t : QTime(12, 0));
    bool checked[7] = {false, false, false, false, false, false, false};
    const QJsonArray days = sched.value(QStringLiteral("days")).toArray();
    for (const QJsonValue& v : days) {
        const int d = v.toInt(-1);
        if (d >= 0 && d < 7) checked[d] = true;
    }
    for (int d = 0; d < 7; ++d) day_boxes[d]->setChecked(checked[d]);
}

// Mantiene los campos antiguos time/days/times coherentes con schedules,
// como hace la app actual: time y days del primer horario, times con todas.
void sync_legacy_time_fields(QJsonObject& ev) {
    const QJsonArray scheds = ev.value(QStringLiteral("schedules")).toArray();
    if (!scheds.isEmpty()) {
        const QJsonObject first = scheds.at(0).toObject();
        ev[QStringLiteral("time")] =
            first.value(QStringLiteral("time")).toString();
        ev[QStringLiteral("days")] =
            first.value(QStringLiteral("days")).toArray();
    }
    QJsonArray times;
    for (const QJsonValue& v : scheds) {
        times.append(v.toObject().value(QStringLiteral("time")).toString());
    }
    ev[QStringLiteral("times")] = times;
}

// Etiqueta visible de una pista: nombre de archivo para rutas locales; la
// entrada literal para marcas ([SILENCIO: 10], [LOCUCIÓN HORARIA]) y URLs;
// "Pista aleatoria: carpeta" para [ALEATORIA], como en la app actual.
QString track_label(const QString& path) {
    if (path.startsWith(QStringLiteral("[ALEATORIA]"))) {
        return QObject::tr("Pista aleatoria: %1")
            .arg(path.mid(QStringLiteral("[ALEATORIA]").size()));
    }
    if (path.startsWith(QLatin1Char('[')) ||
        path.contains(QStringLiteral("://"))) {
        return path;
    }
    return QFileInfo(path).fileName();
}

// Ítem de lista de pistas: etiqueta visible, ruta en UserRole y casilla
// de marca (Espacio la marca, Q la encola), como la app actual.
QListWidgetItem* make_track_item(const QString& label, const QString& raw) {
    auto* item = new QListWidgetItem(label);
    item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
    item->setCheckState(Qt::Unchecked);
    item->setData(Qt::UserRole, raw);
    item->setToolTip(raw);
    return item;
}

// Slot de pisador con sus valores por defecto, como en la app actual
// (music 30, volume 100). `slots` es macro de Qt: solo como cadena.
QJsonObject pisador_slot_at(const QJsonObject& page, int index) {
    const QJsonArray rows = page.value(QStringLiteral("slots")).toArray();
    QJsonObject slot =
        (index >= 0 && index < rows.size()) ? rows.at(index).toObject()
                                            : QJsonObject();
    if (!slot.contains(QStringLiteral("music"))) {
        slot[QStringLiteral("music")] = 30;
    }
    if (!slot.contains(QStringLiteral("volume"))) {
        slot[QStringLiteral("volume")] = 100;
    }
    return slot;
}

// Escribe un slot en la página (rellenando huecos si faltan filas).
void pisador_set_slot(QJsonObject& page, int index, const QJsonObject& slot) {
    QJsonArray rows = page.value(QStringLiteral("slots")).toArray();
    while (rows.size() <= index) rows.append(QJsonObject());
    rows.replace(index, slot);
    page[QStringLiteral("slots")] = rows;
}

// Guarda pisadores.json de forma atómica (archivo temporal + renombrado),
// con el formato de la app actual: {"pages": [...], "active": n}.
bool save_pisadores_file(const QString& path,
                         const QVector<QJsonObject>& pages, int active,
                         QString* error) {
    QJsonArray arr;
    for (const QJsonObject& p : pages) arr.append(p);
    QJsonObject root;
    root[QStringLiteral("pages")] = arr;
    root[QStringLiteral("active")] = active;
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) {
        *error = f.errorString();
        return false;
    }
    f.write(QJsonDocument(root).toJson(QJsonDocument::Indented));
    if (!f.commit()) {
        *error = f.errorString();
        return false;
    }
    return true;
}

// ===== Listas de reproducción (.m3u / .rot) =====

// Limpieza de entradas de lista, igual que _clean_playlist_entry de la app
// actual: randomdir:// y [ALEATORIA] se normalizan, y a las rutas locales
// (no file://) se les quita cualquier sufijo "?...".
QString clean_playlist_entry(const QString& entry) {
    const QString lower = entry.toLower();
    if (lower.startsWith(QStringLiteral("randomdir://"))) {
        return QStringLiteral("[ALEATORIA]") +
            entry.mid(12).section(QLatin1Char('?'), 0, 0).trimmed();
    }
    if (entry.toUpper().startsWith(QStringLiteral("[ALEATORIA]"))) {
        return QStringLiteral("[ALEATORIA]") +
            entry.mid(11).section(QLatin1Char('?'), 0, 0).trimmed();
    }
    if (!entry.startsWith(QLatin1Char('[')) &&
        (!entry.contains(QStringLiteral("://")) ||
         lower.startsWith(QStringLiteral("file://")))) {
        if (!lower.startsWith(QStringLiteral("file://"))) {
            return entry.section(QLatin1Char('?'), 0, 0);
        }
        return entry;
    }
    return entry;
}

// Decodifica el texto de una lista con la misma cascada de la app actual:
// BOM UTF-32/16, UTF-16 por NULs, UTF-8 y, si falla, la página local.
QString decode_playlist_bytes(const QByteArray& raw) {
    // Ojo: los BOM como const char* no sirven (los NUL cortan el literal);
    // comparar con QByteArrayView de tamaño explícito.
    static const char kBom32LE[] = {'\xff', '\xfe', '\x00', '\x00'};
    static const char kBom32BE[] = {'\x00', '\x00', '\xfe', '\xff'};
    static const char kBom16LE[] = {'\xff', '\xfe'};
    static const char kBom16BE[] = {'\xfe', '\xff'};
    if (raw.startsWith(QByteArrayView(kBom32LE, 4)) ||
        raw.startsWith(QByteArrayView(kBom32BE, 4))) {
        QStringDecoder dec(QStringDecoder::Utf32);
        return dec(raw);
    }
    if (raw.startsWith(QByteArrayView(kBom16LE, 2)) ||
        raw.startsWith(QByteArrayView(kBom16BE, 2))) {
        QStringDecoder dec(QStringDecoder::Utf16);
        return dec(raw);
    }
    const int probe = qMin(static_cast<int>(raw.size()), 256);
    bool has_nul = false;
    int odd_nuls = 0;
    int even_nuls = 0;
    for (int i = 0; i < probe; ++i) {
        if (raw.at(i) == '\0') {
            has_nul = true;
            if (i % 2) ++odd_nuls; else ++even_nuls;
        }
    }
    if (has_nul) {
        QStringDecoder dec(odd_nuls >= even_nuls ? QStringDecoder::Utf16LE
                                                 : QStringDecoder::Utf16BE);
        return dec(raw);
    }
    const QString text = QString::fromUtf8(raw);
    if (!text.contains(QChar::ReplacementCharacter)) {
        return text;
    }
    return QString::fromLocal8Bit(raw);
}

// Normaliza una carpeta [ALEATORIA] respecto al directorio de la lista.
QString normalize_random_folder(QString folder, const QString& base_dir) {
    folder = folder.trimmed();
    folder.remove(QLatin1Char('"'));
    folder = QDir::fromNativeSeparators(folder);
    if (!QDir::isAbsolutePath(folder)) {
        folder = QDir(base_dir).filePath(folder);
    }
    return QDir::cleanPath(folder);
}

// Expande un .m3u (con recursión en listas anidadas, máximo 16) como la app
// actual. Las marcas #SRB-TONE se omiten: el shell aún no gestiona tonos.
// Tonos DTMF/MF: espejo de virtual_spec de player.py y del diálogo
// DTMFGeneratorDialog de main_app.py. La entrada en lista es
// [SRB-TONE:{json compacto}] y en un m3u se guarda como comentario
// #SRB-TONE:{json}.

// Valida una entrada [SRB-TONE:...] y, si freqs no es nulo, devuelve las
// frecuencias de cada tono (1 por MF, 2 por DTMF), como virtual_spec.
bool tone_spec_freqs(const QString& entry, QVector<QVector<double>>* freqs) {
    if (!entry.startsWith(QStringLiteral("[SRB-TONE:")) ||
        !entry.endsWith(QLatin1Char(']'))) return false;
    const QJsonDocument doc = QJsonDocument::fromJson(
        entry.mid(10, entry.size() - 11).toUtf8());
    if (!doc.isObject()) return false;
    const QJsonObject spec = doc.object();
    const QString kind = spec.value(QStringLiteral("kind")).toString();
    if (kind != QStringLiteral("MF") && kind != QStringLiteral("DTMF")) {
        return false;
    }
    const double duration =
        spec.value(QStringLiteral("duration")).toDouble(-1);
    const double pause = spec.value(QStringLiteral("pause")).toDouble(-1);
    const double volume = spec.value(QStringLiteral("volume")).toDouble(-1);
    if (duration < 0.001 || duration > 60 || pause < 0 || pause > 60 ||
        volume < 0 || volume > 100) return false;
    const QString seq =
        spec.value(QStringLiteral("sequence")).toString().toUpper();
    QVector<QVector<double>> out;
    if (kind == QStringLiteral("MF")) {
        const QStringList parts =
            seq.split(QLatin1Char(';'), Qt::SkipEmptyParts);
        if (parts.isEmpty() || parts.size() > 128) return false;
        for (const QString& part : parts) {
            bool ok = false;
            QString cleaned = part.trimmed();
            cleaned.replace(QLatin1Char(','), QLatin1Char('.'));
            const double f = cleaned.toDouble(&ok);
            if (!ok || f < 5 || f > 100) return false;
            out.append({f});
        }
    } else {
        static const char* kGrid[4] = {"123A", "456B", "789C", "*0#D"};
        static const double kRows[4] = {697, 770, 852, 941};
        static const double kCols[4] = {1209, 1336, 1477, 1633};
        if (seq.isEmpty() || seq.size() > 128) return false;
        for (const QChar ch : seq) {
            bool found = false;
            for (int r = 0; r < 4 && !found; ++r) {
                for (int c = 0; c < 4; ++c) {
                    if (ch == QLatin1Char(kGrid[r][c])) {
                        out.append({kRows[r], kCols[c]});
                        found = true;
                        break;
                    }
                }
            }
            if (!found) return false;
        }
    }
    if (out.isEmpty()) return false;
    if (freqs) *freqs = out;
    return true;
}

// Localiza ffmpeg.exe: junto al ejecutable (viaja en el instalador) o en
// PATH, como find_ffmpeg de la app actual.
QString find_ffmpeg() {
    const QString local = QCoreApplication::applicationDirPath() +
                          QStringLiteral("/ffmpeg.exe");
    if (QFileInfo::exists(local)) return local;
    return QStandardPaths::findExecutable(QStringLiteral("ffmpeg"));
}

// Duración MM:SS o HH:MM:SS, como format_duration de player.py.
QString format_duration(double seconds) {
    if (seconds <= 0) return QStringLiteral("00:00");
    const long long total = llround(seconds);
    const long long hours = total / 3600;
    const long long mins = (total % 3600) / 60;
    const long long secs = total % 60;
    if (hours > 0) {
        return QStringLiteral("%1:%2:%3")
            .arg(hours, 2, 10, QLatin1Char('0'))
            .arg(mins, 2, 10, QLatin1Char('0'))
            .arg(secs, 2, 10, QLatin1Char('0'));
    }
    return QStringLiteral("%1:%2")
        .arg(mins, 2, 10, QLatin1Char('0'))
        .arg(secs, 2, 10, QLatin1Char('0'));
}

// Archivo de audio al azar de una carpeta (sin subcarpetas), como
// pick_random_audio_from_folder de player.py.
QString pick_random_audio(const QString& folder) {
    static const char* kExts[] = {".mp3", ".wav", ".ogg", ".flac",
                                  ".aac", ".m4a", ".alac", ".aiff",
                                  ".aif", ".wma", ".opus"};
    const QDir dir(folder);
    if (!dir.exists()) return QString();
    QStringList candidates;
    const QStringList names = dir.entryList(QDir::Files | QDir::Readable);
    for (const QString& name : names) {
        const QString lower = name.toLower();
        for (const char* ext : kExts) {
            if (lower.endsWith(QLatin1String(ext))) {
                candidates.append(dir.filePath(name));
                break;
            }
        }
    }
    if (candidates.isEmpty()) return QString();
    return candidates.at(
        int(QRandomGenerator::global()->bounded(quint32(candidates.size()))));
}

// Sintetiza una entrada [SRB-TONE:...] a PCM estéreo 44100 Hz con
// srb_virtual_tone (el mismo núcleo que virtual_tone de la app actual) y
// devuelve una etiqueta amable para el anuncio. Rampa y volumen como
// VirtualAudio de player.py.
bool synth_tone(const QString& entry, std::vector<float>* out,
                QString* label) {
    QVector<QVector<double>> freqs;
    if (!tone_spec_freqs(entry, &freqs) || freqs.isEmpty()) return false;
    const QJsonObject spec = QJsonDocument::fromJson(
        entry.mid(10, entry.size() - 11).toUtf8()).object();
    const double duration = spec.value(QStringLiteral("duration")).toDouble();
    const double pause = spec.value(QStringLiteral("pause")).toDouble();
    const double volume = spec.value(QStringLiteral("volume")).toDouble(100);
    const bool zero = spec.value(QStringLiteral("zero")).toBool(true);
    const QString kind = spec.value(QStringLiteral("kind")).toString();
    const QString seq = spec.value(QStringLiteral("sequence")).toString();
    const size_t tone_frames = size_t(llround(duration * 44100.0));
    const size_t pause_frames = size_t(llround(pause * 44100.0));
    const size_t total = freqs.size() * tone_frames +
                         size_t(freqs.size() - 1) * pause_frames;
    if (!total || total > size_t(44100) * 3600) return false;
    out->assign(total * 2, 0.0f);
    QVector<double> flat;
    for (const QVector<double>& f : freqs) {
        for (const double v : f) flat.append(v);
    }
    const size_t ramp = zero ? size_t(0)
        : size_t(std::max<long long>(
              1, std::min<long long>(long long(tone_frames / 2),
                                     llround(44100.0 * 0.01))));
    srb_virtual_tone(out->data(), total, 0, tone_frames, pause_frames,
                     flat.constData(), size_t(freqs.size()),
                     size_t(freqs.first().size()), 44100.0, volume, ramp);
    if (label) {
        *label = kind == QStringLiteral("MF")
            ? QObject::tr("Tono MF")
            : QObject::tr("Tono DTMF %1").arg(seq);
    }
    return true;
}

// Construye la entrada [SRB-TONE:{json}] con JSON compacto, como
// _restore_m3u_tone de la app actual.
QString tone_entry(const QString& kind, const QString& sequence,
                   double duration_s, double pause_s, int volume, bool zero) {
    QJsonObject spec;
    spec[QStringLiteral("kind")] = kind;
    spec[QStringLiteral("sequence")] = sequence.trimmed().toUpper();
    spec[QStringLiteral("duration")] = duration_s;
    spec[QStringLiteral("pause")] = pause_s;
    spec[QStringLiteral("volume")] = volume;
    spec[QStringLiteral("zero")] = zero;
    const QByteArray raw = QJsonDocument(spec).toJson(QJsonDocument::Compact);
    return QStringLiteral("[SRB-TONE:") + QString::fromUtf8(raw) +
           QStringLiteral("]");
}

void expand_m3u_into(const QString& path, QSet<QString>& active,
                     QStringList* result, QString* error) {
    const QString key = QDir(path).absolutePath();
    if (active.contains(key) || active.size() >= 16) return;
    active.insert(key);
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) {
        *error = QObject::tr("no se pudo abrir %1").arg(path);
        return;
    }
    const QString content = decode_playlist_bytes(f.readAll());
    const QString base_dir = QFileInfo(path).absolutePath();
    QStringList entries;
    const QStringList lines = content.split(QLatin1Char('\n'));
    for (QString line : lines) {
        line = line.trimmed();
        if (line.startsWith(QStringLiteral("#SRB-TONE:"))) {
            // Restaurar el tono con JSON compacto, como _restore_m3u_tone;
            // las entradas inválidas se omiten.
            const QJsonDocument doc =
                QJsonDocument::fromJson(line.mid(10).toUtf8());
            if (doc.isObject()) {
                const QByteArray raw =
                    QJsonDocument(doc.object()).toJson(QJsonDocument::Compact);
                const QString entry = QStringLiteral("[SRB-TONE:") +
                    QString::fromUtf8(raw) + QStringLiteral("]");
                if (tone_spec_freqs(entry, nullptr)) entries.append(entry);
            }
            continue;
        }
        if (line.isEmpty() || line.startsWith(QLatin1Char('#'))) continue;
        while (line.size() > 1 && line.startsWith(QLatin1Char('"')) &&
               line.endsWith(QLatin1Char('"'))) {
            line = line.mid(1, line.size() - 2);
        }
        if (line.toLower().startsWith(QStringLiteral("randomdir://"))) {
            line = QStringLiteral("[ALEATORIA]") +
                line.mid(12).section(QLatin1Char('?'), 0, 0).trimmed();
        }
        if (line.toUpper().startsWith(QStringLiteral("[ALEATORIA]"))) {
            line = QStringLiteral("[ALEATORIA]") +
                normalize_random_folder(line.mid(11), base_dir);
        }
        if (line.toLower().startsWith(QStringLiteral("file://"))) {
            line = QUrl(line).toLocalFile();
        }
        if (!line.startsWith(QLatin1Char('[')) &&
            !line.contains(QStringLiteral("://"))) {
            line = QDir::fromNativeSeparators(line);
            if (!QDir::isAbsolutePath(line)) {
                line = QDir::cleanPath(QDir(base_dir).filePath(line));
            }
        }
        entries.append(clean_playlist_entry(line));
    }
    for (const QString& e : entries) {
        if (e.toLower().endsWith(QStringLiteral(".m3u")) &&
            !e.startsWith(QLatin1Char('[')) &&
            !e.contains(QStringLiteral("://"))) {
            expand_m3u_into(e, active, result, error);
            if (!error->isEmpty()) return;
        } else {
            result->append(e);
        }
    }
}

// Lee una lista .m3u o .rot. En .rot las líneas son relativas al directorio
// del archivo y se omiten comentarios (#), como en la app actual.
QStringList read_playlist_file(const QString& path, QString* error) {
    error->clear();
    if (path.toLower().endsWith(QStringLiteral(".rot"))) {
        QFile f(path);
        if (!f.open(QIODevice::ReadOnly)) {
            *error = QObject::tr("no se pudo abrir %1").arg(path);
            return {};
        }
        const QString text = decode_playlist_bytes(f.readAll());
        const QString base_dir = QFileInfo(path).absolutePath();
        QStringList entries;
        const QStringList lines = text.split(QLatin1Char('\n'));
        for (QString line : lines) {
            line = line.trimmed();
            if (line.isEmpty() || line.startsWith(QLatin1Char('#'))) continue;
            entries.append(QDir(base_dir).filePath(line));
        }
        return entries;
    }
    QStringList result;
    QSet<QString> active;
    expand_m3u_into(path, active, &result, error);
    return result;
}

// Escribe una lista .m3u o .rot (atómico). La .rot solo admite archivos de
// audio locales existentes (sin .rot anidadas), como en la app actual.
bool write_playlist_file(const QString& path, const QStringList& entries,
                         QString* error) {
    QByteArray out;
    if (path.toLower().endsWith(QStringLiteral(".rot"))) {
        static const char* kExts[] = {
            ".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a",
            ".wma", ".opus", ".alac", ".aiff", ".aif"};
        QStringList tracks;
        for (const QString& entry : entries) {
            QString p = clean_playlist_entry(entry);
            if (p.toLower().startsWith(QStringLiteral("file://"))) {
                p = QUrl(p).toLocalFile();
            }
            bool audio = false;
            const QString p_lower = p.toLower();
            for (const char* ext : kExts) {
                if (p_lower.endsWith(QLatin1String(ext))) {
                    audio = true;
                    break;
                }
            }
            if (audio && QFileInfo::exists(p)) {
                tracks.append(QDir(p).absolutePath());
            }
        }
        if (tracks.isEmpty()) {
            *error = QObject::tr(
                "No hay pistas de audio válidas en el reproductor seleccionado.");
            return false;
        }
        if (tracks.size() != entries.size()) {
            *error = QObject::tr(
                "La rotación contiene entradas especiales o archivos no "
                "disponibles. Elimina esas entradas antes de guardar como "
                "ROT.");
            return false;
        }
        for (const QString& t : tracks) out += t.toUtf8() + '\n';
    } else {
        out += "#EXTM3U\n";
        for (const QString& entry : entries) {
            QString cleaned = clean_playlist_entry(entry);
            if (cleaned.startsWith(QStringLiteral("[SRB-TONE:")) &&
                cleaned.endsWith(QLatin1Char(']'))) {
                // En disco los tonos van como comentario #SRB-TONE:,
                // como en la app actual.
                cleaned = QStringLiteral("#SRB-TONE:") +
                    cleaned.mid(10, cleaned.size() - 11);
            }
            out += cleaned.toUtf8() + '\n';
        }
    }
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) {
        *error = f.errorString();
        return false;
    }
    f.write(out);
    if (!f.commit()) {
        *error = f.errorString();
        return false;
    }
    return true;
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

// En la lista del planificador NVDA lee solo el nombre del evento, como
// en la app actual; horarios, acción y demás datos están en el detalle y
// en el diálogo de edición.
QString event_label(const QJsonObject& ev, int index) {
    QString label = ev.value(QStringLiteral("name")).toString();
    if (label.isEmpty()) label = ev.value(QStringLiteral("action")).toString();
    if (label.isEmpty()) label = QObject::tr("Evento %1").arg(index + 1);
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

// Catálogo de acciones de evento, igual que en la app actual (main_app.py).
QStringList event_actions() {
    return {QStringLiteral("Reproducir Archivo de Audio..."),
            QStringLiteral("Reproducir podcast (RSS)"),
            QStringLiteral("Insertar / Reproducir Locución Horaria"),
            QStringLiteral("Emitir secuencia DTMF"),
            QStringLiteral("Iniciar retransmisión"),
            QStringLiteral("Detener retransmisión"),
            QStringLiteral("Activar recepción remota"),
            QStringLiteral("Desactivar recepción remota"),
            QStringLiteral("Activar y desactivar línea de entrada")};
}

// Diálogo de alta/edición de evento. Solo edita los campos básicos; el resto
// del evento (tonos DTMF, fundidos remotos, silencios, bloqueo...) se
// conserva tal cual al editar. Devuelve true si el usuario aceptó y deja el
// resultado en ev. Los horarios se editan todos: lista con alta y baja, y el
// editor de hora y días trabaja sobre el horario seleccionado. Las fechas de
// emisión puntuales se conservan sin cambios.
bool edit_event_dialog(QWidget* parent, QJsonObject& ev,
                       const QStringList& categories) {
    const bool is_new = ev.isEmpty();
    QDialog dialog(parent);
    dialog.setWindowTitle(is_new ? QObject::tr("Nuevo evento programado")
                                 : QObject::tr("Editar evento"));
    dialog.setAccessibleName(dialog.windowTitle());
    auto* outer = new QVBoxLayout(&dialog);
    auto* form = new QFormLayout;
    outer->addLayout(form);

    auto* name = new QLineEdit(ev.value(QStringLiteral("name")).toString(), &dialog);
    name->setAccessibleName(QObject::tr("Nombre del evento"));
    form->addRow(QObject::tr("Nombre:"), name);

    auto* category = new QComboBox(&dialog);
    category->setEditable(true);
    category->addItems(categories);
    category->setCurrentText(
        ev.value(QStringLiteral("category")).toString(QStringLiteral("General")));
    category->setAccessibleName(QObject::tr("Categoría del evento"));
    form->addRow(QObject::tr("Categoría:"), category);

    auto* action = new QComboBox(&dialog);
    action->addItems(event_actions());
    QString current_action =
        ev.value(QStringLiteral("action")).toString(event_actions().first());
    // Rotaciones antiguas se muestran como reproducción de archivo (igual que
    // la app actual); una acción desconocida se añade al combo para no
    // cambiarla al guardar.
    if (current_action == QLatin1String("Insertar rotación (.rot)") ||
        current_action == QLatin1String("Reproducir rotación (.rot)")) {
        current_action = QStringLiteral("Reproducir Archivo de Audio...");
    } else if (!current_action.isEmpty() &&
               action->findText(current_action) < 0) {
        action->addItem(current_action);
    }
    action->setCurrentText(current_action);
    action->setAccessibleName(QObject::tr("Acción del evento"));
    form->addRow(QObject::tr("Acción:"), action);

    auto* param = new QLineEdit(ev.value(QStringLiteral("param")).toString(), &dialog);
    param->setAccessibleName(
        QObject::tr("Parámetro de la acción (archivo, carpeta o URL)"));
    form->addRow(QObject::tr("Parámetro:"), param);

    auto* podcast_download = new QCheckBox(
        QObject::tr("Descargar el episodio en vez de escucharlo en streaming"),
        &dialog);
    podcast_download->setChecked(
        ev.value(QStringLiteral("podcast_download")).toBool(false));
    form->addRow(podcast_download);
    const auto sync_podcast = [action, podcast_download] {
        podcast_download->setEnabled(action->currentText() ==
                                     QStringLiteral("Reproducir podcast (RSS)"));
    };
    QObject::connect(action, &QComboBox::currentTextChanged, &dialog,
                     sync_podcast);
    sync_podcast();

    auto* kind = new QComboBox(&dialog);
    kind->addItems({QStringLiteral("Normal"), QStringLiteral("Superpuesto")});
    kind->setCurrentText(
        ev.value(QStringLiteral("kind")).toString(QStringLiteral("Normal")));
    kind->setAccessibleName(QObject::tr("Tipo de evento"));
    form->addRow(QObject::tr("Tipo:"), kind);

    auto* overlay_volume = new QSpinBox(&dialog);
    overlay_volume->setRange(0, 100);
    overlay_volume->setValue(
        ev.value(QStringLiteral("overlay_volume")).toInt(80));
    overlay_volume->setAccessibleName(
        QObject::tr("Volumen del evento superpuesto en porcentaje"));
    form->addRow(QObject::tr("Volumen superpuesto (%):"), overlay_volume);

    // Retransmisión por URL (acción "Iniciar retransmisión"): latencia y
    // detector de silencio por evento, como la app actual.
    auto* relay_latency = new QComboBox(&dialog);
    relay_latency->addItems({QStringLiteral("300"), QStringLiteral("600"),
                             QStringLiteral("2000")});
    {
        const int lat =
            ev.value(QStringLiteral("relay_latency_ms")).toInt(600);
        relay_latency->setCurrentText(QString::number(
            (lat == 300 || lat == 2000) ? lat : 600));
    }
    relay_latency->setAccessibleName(
        QObject::tr("Latencia de la retransmisión en milisegundos"));
    form->addRow(QObject::tr("Latencia retransmisión (ms):"), relay_latency);

    auto* relay_silence = new QCheckBox(
        QObject::tr("Detectar silencio en la retransmisión"), &dialog);
    relay_silence->setChecked(
        ev.value(QStringLiteral("silence_enabled")).toBool(false));
    form->addRow(relay_silence);

    auto* relay_threshold = new QSpinBox(&dialog);
    relay_threshold->setRange(-80, -10);
    relay_threshold->setValue(qBound(
        -80, ev.value(QStringLiteral("silence_threshold")).toInt(-45), -10));
    relay_threshold->setAccessibleName(
        QObject::tr("Umbral de silencio de la retransmisión en decibelios"));
    form->addRow(QObject::tr("Umbral de silencio (dB):"), relay_threshold);

    auto* relay_seconds = new QSpinBox(&dialog);
    relay_seconds->setRange(1, 300);
    relay_seconds->setValue(qBound(
        1, ev.value(QStringLiteral("silence_seconds")).toInt(5), 300));
    relay_seconds->setAccessibleName(
        QObject::tr("Segundos de silencio antes de pasar a la lista de "
                    "respaldo"));
    form->addRow(QObject::tr("Segundos de silencio:"), relay_seconds);

    // Tonos de desconexión y conexión de la retransmisión, por evento, como
    // la app actual.
    auto* tone_enabled = new QCheckBox(
        QObject::tr("Detectar tono de desconexión"), &dialog);
    tone_enabled->setChecked(
        ev.value(QStringLiteral("dtmf_enabled")).toBool(false));
    form->addRow(tone_enabled);
    auto* tone_type = new QComboBox(&dialog);
    tone_type->addItems({QStringLiteral("DTMF"), QStringLiteral("MF")});
    tone_type->setCurrentText(
        ev.value(QStringLiteral("tone_type")).toString(QStringLiteral("DTMF")));
    tone_type->setAccessibleName(
        QObject::tr("Tipo del tono de desconexión"));
    form->addRow(QObject::tr("Tipo de tono:"), tone_type);
    auto* tone_code = new QLineEdit(
        ev.value(QStringLiteral("dtmf_code")).toString(QStringLiteral("*")),
        &dialog);
    tone_code->setAccessibleName(
        QObject::tr("Secuencia DTMF de desconexión"));
    form->addRow(QObject::tr("Secuencia DTMF:"), tone_code);
    auto* tone_mf_hz = new QSpinBox(&dialog);
    tone_mf_hz->setRange(5, 100);
    tone_mf_hz->setValue(
        qBound(5, ev.value(QStringLiteral("mf_d_hz")).toInt(50), 100));
    tone_mf_hz->setAccessibleName(
        QObject::tr("Frecuencia MF de desconexión en hercios"));
    form->addRow(QObject::tr("Frecuencia MF (Hz):"), tone_mf_hz);
    auto* tone_mf_secs = new QSpinBox(&dialog);
    tone_mf_secs->setRange(1, 60);
    tone_mf_secs->setValue(
        std::max(1, ev.value(QStringLiteral("mf_d_seconds")).toInt(2)));
    tone_mf_secs->setAccessibleName(
        QObject::tr("Duración del tono MF de desconexión en segundos"));
    form->addRow(QObject::tr("Duración MF (s):"), tone_mf_secs);
    auto* tone_action = new QComboBox(&dialog);
    tone_action->addItems({QStringLiteral("Ejecutar eventos pendientes"),
                           QStringLiteral("Sin acción")});
    {
        QString act = ev.value(QStringLiteral("tone_action"))
            .toString(QStringLiteral("Ejecutar eventos pendientes"));
        if (act == QStringLiteral("Detener retransmisión") ||
            act == QStringLiteral("Activar línea de entrada") ||
            act == QStringLiteral("Desactivar línea de entrada")) {
            act = QStringLiteral("Sin acción");
        }
        tone_action->setCurrentText(act);
    }
    tone_action->setAccessibleName(
        QObject::tr("Acción al detectar el tono de desconexión"));
    form->addRow(QObject::tr("Acción del tono:"), tone_action);
    auto* conn_enabled = new QCheckBox(
        QObject::tr("Esperar tono de conexión antes de emitir"), &dialog);
    conn_enabled->setChecked(
        ev.value(QStringLiteral("connection_enabled")).toBool(false));
    form->addRow(conn_enabled);
    auto* conn_type = new QComboBox(&dialog);
    conn_type->addItems({QStringLiteral("DTMF"), QStringLiteral("MF")});
    conn_type->setCurrentText(
        ev.value(QStringLiteral("connection_type"))
            .toString(ev.value(QStringLiteral("tone_type"))
                          .toString(QStringLiteral("DTMF"))));
    conn_type->setAccessibleName(
        QObject::tr("Tipo del tono de conexión"));
    form->addRow(QObject::tr("Tipo de conexión:"), conn_type);
    auto* conn_code = new QLineEdit(
        ev.value(QStringLiteral("connection_code"))
            .toString(QStringLiteral("#")),
        &dialog);
    conn_code->setAccessibleName(
        QObject::tr("Secuencia DTMF de conexión"));
    form->addRow(QObject::tr("Secuencia de conexión:"), conn_code);
    auto* conn_mf_hz = new QSpinBox(&dialog);
    conn_mf_hz->setRange(5, 100);
    conn_mf_hz->setValue(
        qBound(5, ev.value(QStringLiteral("mf_c_hz")).toInt(25), 100));
    conn_mf_hz->setAccessibleName(
        QObject::tr("Frecuencia MF de conexión en hercios"));
    form->addRow(QObject::tr("Frecuencia MF conexión (Hz):"), conn_mf_hz);
    auto* conn_mf_secs = new QSpinBox(&dialog);
    conn_mf_secs->setRange(1, 60);
    conn_mf_secs->setValue(
        std::max(1, ev.value(QStringLiteral("mf_c_seconds")).toInt(2)));
    conn_mf_secs->setAccessibleName(
        QObject::tr("Duración del tono MF de conexión en segundos"));
    form->addRow(QObject::tr("Duración MF conexión (s):"), conn_mf_secs);
    auto* conn_wait = new QSpinBox(&dialog);
    conn_wait->setRange(1, 1440);
    conn_wait->setValue(
        qBound(1, ev.value(QStringLiteral("connection_wait")).toInt(5),
               1440));
    conn_wait->setAccessibleName(
        QObject::tr("Minutos máximos de espera del tono de conexión"));
    form->addRow(QObject::tr("Espera de conexión (min):"), conn_wait);

    auto* enabled = new QCheckBox(QObject::tr("Evento activado"), &dialog);
    enabled->setChecked(!ev.value(QStringLiteral("disabled")).toBool());
    form->addRow(enabled);

    auto* immediate = new QCheckBox(QObject::tr("Inmediato (se ejecuta al activarse la parrilla)"), &dialog);
    immediate->setChecked(ev.value(QStringLiteral("immediate")).toBool());
    form->addRow(immediate);

    auto* record_event = new QCheckBox(
        QObject::tr("Iniciar grabación al ejecutar el evento"), &dialog);
    record_event->setChecked(
        ev.value(QStringLiteral("record_event")).toBool(false));
    form->addRow(record_event);

    auto* event_metadata = new QCheckBox(
        QObject::tr("Enviar el nombre del evento a los metadatos del "
                    "encoder"),
        &dialog);
    event_metadata->setChecked(
        ev.value(QStringLiteral("event_metadata")).toBool(false));
    form->addRow(event_metadata);

    // Bloqueo de eventos (solo eventos normales), como el editor de la app
    // actual: bloquea los demás eventos hasta que este termina o vence el
    // plazo dado (vacío/cero = sin límite).
    auto* block = new QCheckBox(
        QObject::tr("Bloquear otros eventos normales"), &dialog);
    block->setChecked(ev.value(QStringLiteral("block")).toBool(false));
    block->setAccessibleName(
        QObject::tr("Bloquear otros eventos normales mientras dure este"));
    form->addRow(block);
    qint64 block_secs =
        ev.value(QStringLiteral("block_duration_seconds")).toInteger(0);
    if (block_secs <= 0) {
        block_secs = qint64(ev.value(QStringLiteral("block_minutes"))
                                .toInt(0)) * 60;
    }
    auto* block_days = new QSpinBox(&dialog);
    block_days->setRange(0, 36500);
    block_days->setValue(int(block_secs / 86400));
    block_days->setAccessibleName(QObject::tr("Días de bloqueo"));
    form->addRow(QObject::tr("Bloqueo, días:"), block_days);
    auto* block_hours = new QSpinBox(&dialog);
    block_hours->setRange(0, 23);
    block_hours->setValue(int((block_secs % 86400) / 3600));
    block_hours->setAccessibleName(QObject::tr("Horas de bloqueo"));
    form->addRow(QObject::tr("Bloqueo, horas:"), block_hours);
    auto* block_min = new QSpinBox(&dialog);
    block_min->setRange(0, 59);
    block_min->setValue(int((block_secs % 3600) / 60));
    block_min->setAccessibleName(QObject::tr("Minutos de bloqueo"));
    form->addRow(QObject::tr("Bloqueo, minutos:"), block_min);
    auto* block_sec = new QSpinBox(&dialog);
    block_sec->setRange(0, 59);
    block_sec->setValue(int(block_secs % 60));
    block_sec->setAccessibleName(QObject::tr("Segundos de bloqueo"));
    form->addRow(QObject::tr("Bloqueo, segundos:"), block_sec);
    {
        QWidget* block_fields[] = {block, block_days, block_hours,
                                   block_min, block_sec};
        auto sync_block = [kind, block_fields, overlay_volume] {
            const bool normal =
                kind->currentText() == QStringLiteral("Normal");
            for (QWidget* w : block_fields) w->setEnabled(normal);
            overlay_volume->setEnabled(!normal);
        };
        QObject::connect(kind, &QComboBox::currentTextChanged, &dialog,
                         sync_block);
        sync_block();
    }

    // Los campos de retransmisión solo aplican a "Iniciar retransmisión".
    {
        QWidget* relay_fields[] = {relay_latency, relay_silence,
                                   relay_threshold, relay_seconds,
                                   tone_enabled, tone_type, tone_code,
                                   tone_mf_hz, tone_mf_secs, tone_action,
                                   conn_enabled, conn_type, conn_code,
                                   conn_mf_hz, conn_mf_secs, conn_wait};
        auto sync_relay = [action, relay_fields] {
            const bool on = action->currentText() ==
                            QStringLiteral("Iniciar retransmisión");
            for (QWidget* w : relay_fields) w->setEnabled(on);
        };
        QObject::connect(action, &QComboBox::currentTextChanged, &dialog,
                         sync_relay);
        sync_relay();
    }

    // Horarios: lista editable. El editor de hora y días trabaja sobre el
    // horario seleccionado en la lista; los botones añaden o quitan. Al
    // cambiar la selección se vuelca primero el horario que se deja.
    QJsonArray scheds = ev.value(QStringLiteral("schedules")).toArray();
    if (scheds.isEmpty()) {
        QJsonObject s;
        s[QStringLiteral("time")] = QStringLiteral("12:00");
        QJsonArray days;
        for (int d = 0; d < 7; ++d) days.append(d);  // todos por defecto
        s[QStringLiteral("days")] = days;
        scheds.append(s);
    }

    auto* sched_list = new MarkableList(&dialog);
    sched_list->setSelectionMode(QAbstractItemView::ExtendedSelection);
    sched_list->setAccessibleName(QObject::tr("Horarios del evento"));
    for (const QJsonValue& v : scheds) {
        sched_list->add_marked(schedule_label(v.toObject()));
    }
    form->addRow(QObject::tr("Horarios:"), sched_list);

    auto* sched_buttons = new QHBoxLayout;
    auto* add_sched = new QPushButton(QObject::tr("Añadir horario"), &dialog);
    add_sched->setAccessibleName(
        QObject::tr("Añadir un horario con la hora y los días actuales"));
    auto* remove_sched = new QPushButton(QObject::tr("Quitar horario"), &dialog);
    remove_sched->setAccessibleName(
        QObject::tr("Quitar los horarios marcados, o el seleccionado si no hay ninguno marcado"));
    auto* add_list = new QPushButton(QObject::tr("Añadir horarios por lista"), &dialog);
    add_list->setAccessibleName(
        QObject::tr("Añadir varios horarios escribiendo horas y minutos separados por coma"));
    sched_buttons->addWidget(add_sched);
    sched_buttons->addWidget(add_list);
    sched_buttons->addWidget(remove_sched);
    form->addRow(sched_buttons);

    auto* time = new QTimeEdit(QTime(12, 0), &dialog);
    time->setDisplayFormat(QStringLiteral("HH:mm"));
    time->setAccessibleName(QObject::tr("Hora del horario seleccionado"));
    form->addRow(QObject::tr("Hora:"), time);

    auto* days_group =
        new QGroupBox(QObject::tr("Días del horario seleccionado"), &dialog);
    days_group->setAccessibleName(
        QObject::tr("Días del horario seleccionado"));
    auto* days_layout = new QVBoxLayout(days_group);
    QCheckBox* day_boxes[7];
    for (int d = 0; d < 7; ++d) {
        day_boxes[d] = new QCheckBox(day_name(d), days_group);
        day_boxes[d]->setAccessibleName(day_name(d));
        days_layout->addWidget(day_boxes[d]);
    }
    form->addRow(days_group);

    int editing_row = -1;
    QObject::connect(sched_list, &QListWidget::currentRowChanged, &dialog,
        [&](int row) {
            commit_schedule_editor(scheds, editing_row, sched_list, time,
                                   day_boxes);
            load_schedule_editor(scheds, row, time, day_boxes);
            editing_row = row;
        });
    QObject::connect(add_sched, &QPushButton::clicked, &dialog, [&] {
        commit_schedule_editor(scheds, editing_row, sched_list, time,
                               day_boxes);
        // El horario nuevo parte de la hora y los días del editor.
        QJsonObject sched;
        sched[QStringLiteral("time")] =
            time->time().toString(QStringLiteral("HH:mm"));
        QJsonArray days;
        for (int d = 0; d < 7; ++d) {
            if (day_boxes[d]->isChecked()) days.append(d);
        }
        sched[QStringLiteral("days")] = days;
        scheds.append(sched);
        sched_list->add_marked(schedule_label(sched));
        sched_list->setCurrentRow(static_cast<int>(scheds.size()) - 1);
    });
    QObject::connect(add_list, &QPushButton::clicked, &dialog, [&] {
        commit_schedule_editor(scheds, editing_row, sched_list, time,
                               day_boxes);
        QDialog sub(&dialog);
        sub.setWindowTitle(QObject::tr("Añadir horarios por lista"));
        auto* sub_form = new QFormLayout(&sub);
        auto* hour = new QLineEdit(&sub);
        hour->setAccessibleName(QObject::tr(
            "Hora, 2 dígitos, de 00 a 23; varias separadas por coma, por ejemplo 08,09,10"));
        auto* minute = new QLineEdit(&sub);
        minute->setAccessibleName(QObject::tr(
            "Minuto, 2 dígitos, de 00 a 59; varios separados por coma, por ejemplo 15,45"));
        sub_form->addRow(QObject::tr("Hora (00 a 23; varias separadas por coma, ej. 08,09,10):"), hour);
        sub_form->addRow(QObject::tr("Minuto (2 dígitos; varios separados por coma, ej. 15,45):"), minute);
        QCheckBox* sub_days[7];
        for (int d = 0; d < 7; ++d) {
            sub_days[d] = new QCheckBox(day_name(d), &sub);
            sub_days[d]->setAccessibleName(day_name(d));
            sub_days[d]->setChecked(day_boxes[d]->isChecked());
            sub_form->addRow(sub_days[d]);
        }
        auto* sub_buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &sub);
        QObject::connect(sub_buttons, &QDialogButtonBox::rejected, &sub, &QDialog::reject);
        QObject::connect(sub_buttons, &QDialogButtonBox::accepted, &sub, [&] {
            if (parse_two_digit_list(hour->text(), 0, 23).isEmpty()) {
                QMessageBox::warning(&sub, QObject::tr("Hora"),
                    QObject::tr("Escriba la hora con 2 dígitos, de 00 a 23, o varias separadas por coma. Ejemplo: 08 o 08,09,10."));
                hour->setFocus();
                return;
            }
            if (parse_two_digit_list(minute->text(), 0, 59).isEmpty()) {
                QMessageBox::warning(&sub, QObject::tr("Minuto"),
                    QObject::tr("Escriba el minuto con 2 dígitos, o varios separados por coma. Ejemplo: 15,45."));
                minute->setFocus();
                return;
            }
            bool any_day = false;
            for (int d = 0; d < 7; ++d) any_day = any_day || sub_days[d]->isChecked();
            if (!any_day) {
                QMessageBox::warning(&sub, QObject::tr("Horarios"),
                    QObject::tr("Seleccione al menos un día."));
                return;
            }
            sub.accept();
        });
        sub_form->addRow(sub_buttons);
        if (sub.exec() != QDialog::Accepted) return;
        QJsonArray days;
        for (int d = 0; d < 7; ++d)
            if (sub_days[d]->isChecked()) days.append(d);
        int added = 0;
        int first_new = -1;
        for (int h : parse_two_digit_list(hour->text(), 0, 23)) {
            for (int m : parse_two_digit_list(minute->text(), 0, 59)) {
                const QString t = QStringLiteral("%1:%2")
                    .arg(h, 2, 10, QLatin1Char('0')).arg(m, 2, 10, QLatin1Char('0'));
                bool dup = false;
                for (const QJsonValue& v : scheds) {
                    const QJsonObject o = v.toObject();
                    if (o.value(QStringLiteral("time")).toString() == t &&
                        o.value(QStringLiteral("days")).toArray() == days) dup = true;
                }
                if (dup) continue;
                QJsonObject sched;
                sched[QStringLiteral("time")] = t;
                sched[QStringLiteral("days")] = days;
                scheds.append(sched);
                sched_list->add_marked(schedule_label(sched));
                if (first_new < 0) first_new = static_cast<int>(scheds.size()) - 1;
                ++added;
            }
        }
        if (added == 0) {
            QMessageBox::information(&dialog, QObject::tr("Horarios"),
                QObject::tr("Todos estos horarios ya existen."));
            return;
        }
        sched_list->setCurrentRow(first_new);
        static NvdaSpeech list_speech;
        list_speech.speak(added == 1 ? QObject::tr("Horario añadido")
                                     : QObject::tr("%1 horarios añadidos").arg(added));
    });
    auto remove_marked = [&] {
        QList<int> rows = sched_list->rows_to_act_on();
        if (rows.isEmpty()) return;
        // Que el cambio de selección no vuelque el editor sobre otro horario.
        editing_row = -1;
        const int first = rows.first();
        for (int k = rows.size() - 1; k >= 0; --k) {
            const int row = rows[k];
            if (row < 0 || row >= scheds.size()) continue;
            scheds.removeAt(row);
            delete sched_list->takeItem(row);
        }
        if (sched_list->count() > 0) {
            const int next = first < sched_list->count()
                ? first : sched_list->count() - 1;
            sched_list->setCurrentRow(next);
        }
    };
    QObject::connect(remove_sched, &QPushButton::clicked, &dialog, remove_marked);
    sched_list->on_delete = remove_marked;
    sched_list->setCurrentRow(0);  // carga el primer horario en el editor

    auto* wait_min = new QSpinBox(&dialog);
    wait_min->setRange(0, 999);
    wait_min->setValue(ev.value(QStringLiteral("wait_minutes")).toInt());
    wait_min->setAccessibleName(QObject::tr("Espera tras la hora, en minutos"));
    form->addRow(QObject::tr("Espera tras la hora (minutos):"), wait_min);

    auto* wait_sec = new QSpinBox(&dialog);
    wait_sec->setRange(0, 59);
    wait_sec->setValue(ev.value(QStringLiteral("wait_seconds")).toInt());
    wait_sec->setAccessibleName(QObject::tr("Espera tras la hora, en segundos"));
    form->addRow(QObject::tr("Espera tras la hora (segundos):"), wait_sec);

    if (!ev.value(QStringLiteral("emission_dates")).toArray().isEmpty()) {
        auto* note = new QLabel(
            QObject::tr("Este evento tiene fechas de emisión puntuales; "
                        "se conservarán sin cambios."), &dialog);
        note->setWordWrap(true);
        form->addRow(note);
    }

    auto* buttons = new QDialogButtonBox(
        QDialogButtonBox::Save | QDialogButtonBox::Cancel, &dialog);
    buttons->button(QDialogButtonBox::Save)->setText(QObject::tr("Guardar"));
    buttons->button(QDialogButtonBox::Cancel)->setText(QObject::tr("Cancelar"));
    QObject::connect(buttons, &QDialogButtonBox::rejected,
                     &dialog, &QDialog::reject);
    QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, [&] {
        commit_schedule_editor(scheds, editing_row, sched_list, time,
                               day_boxes);
        if (action->currentText() == QStringLiteral("Reproducir podcast (RSS)") &&
            !srb_podcast::http_url(QUrl(param->text().trimmed()))) {
            QMessageBox::warning(&dialog, QObject::tr("Podcast RSS"),
                QObject::tr("La URL del feed debe ser HTTP o HTTPS."));
            param->setFocus();
            return;
        }
        const bool has_dates =
            !ev.value(QStringLiteral("emission_dates")).toArray().isEmpty();
        if (!has_dates) {
            if (scheds.isEmpty()) {
                QMessageBox::warning(&dialog, QObject::tr("Faltan horarios"),
                    QObject::tr("Añade al menos un horario al evento."));
                return;
            }
            for (const QJsonValue& v : scheds) {
                if (v.toObject().value(QStringLiteral("days")).toArray().isEmpty()) {
                    QMessageBox::warning(&dialog, QObject::tr("Faltan días"),
                        QObject::tr("Cada horario necesita al menos un día de "
                                    "la semana."));
                    return;
                }
            }
        }
        dialog.accept();
    });
    outer->addWidget(buttons);
    dialog.resize(520, 560);
    if (dialog.exec() != QDialog::Accepted) return false;

    QJsonObject result = ev;
    if (result.value(QStringLiteral("id")).toString().isEmpty()) {
        result[QStringLiteral("id")] =
            QUuid::createUuid().toString(QUuid::WithoutBraces).remove(QLatin1Char('-'));
    }
    result[QStringLiteral("name")] = name->text().trimmed();
    result[QStringLiteral("category")] = category->currentText().trimmed();
    result[QStringLiteral("action")] = action->currentText();
    result[QStringLiteral("param")] = param->text().trimmed();
    if (action->currentText() == QStringLiteral("Reproducir podcast (RSS)")) {
        result[QStringLiteral("podcast_download")] = podcast_download->isChecked();
    }
    result[QStringLiteral("kind")] = kind->currentText();
    result[QStringLiteral("disabled")] = !enabled->isChecked();
    result[QStringLiteral("immediate")] = immediate->isChecked();
    result[QStringLiteral("record_event")] = record_event->isChecked();
    result[QStringLiteral("event_metadata")] = event_metadata->isChecked();
    result[QStringLiteral("overlay_volume")] = overlay_volume->value();
    result[QStringLiteral("relay_latency_ms")] =
        relay_latency->currentText().toInt();
    result[QStringLiteral("silence_enabled")] = relay_silence->isChecked();
    result[QStringLiteral("silence_threshold")] = relay_threshold->value();
    result[QStringLiteral("silence_seconds")] = relay_seconds->value();
    result[QStringLiteral("dtmf_enabled")] = tone_enabled->isChecked();
    result[QStringLiteral("tone_type")] = tone_type->currentText();
    result[QStringLiteral("dtmf_code")] = tone_code->text().trimmed();
    result[QStringLiteral("mf_d_hz")] = tone_mf_hz->value();
    result[QStringLiteral("mf_d_seconds")] = tone_mf_secs->value();
    if (ev.value(QStringLiteral("tone_action")).toString() ==
            QStringLiteral("Activar línea de entrada") &&
        !ev.contains(QStringLiteral("connection_open_line"))) {
        result[QStringLiteral("connection_open_line")] = true;
    }
    if (ev.value(QStringLiteral("tone_action")).toString() ==
            QStringLiteral("Desactivar línea de entrada") &&
        !ev.contains(QStringLiteral("disconnect_close_line"))) {
        result[QStringLiteral("disconnect_close_line")] = true;
    }
    result[QStringLiteral("tone_action")] = tone_action->currentText();
    result[QStringLiteral("connection_enabled")] = conn_enabled->isChecked();
    result[QStringLiteral("connection_type")] = conn_type->currentText();
    result[QStringLiteral("connection_code")] = conn_code->text().trimmed();
    result[QStringLiteral("mf_c_hz")] = conn_mf_hz->value();
    result[QStringLiteral("mf_c_seconds")] = conn_mf_secs->value();
    result[QStringLiteral("connection_wait")] = conn_wait->value();
    result[QStringLiteral("block")] = block->isChecked();
    const qint64 total_block_secs =
        qint64(block_days->value()) * 86400 +
        qint64(block_hours->value()) * 3600 +
        qint64(block_min->value()) * 60 + block_sec->value();
    result[QStringLiteral("block_duration_seconds")] =
        int(total_block_secs);
    result[QStringLiteral("block_minutes")] = int(total_block_secs / 60);
    result[QStringLiteral("wait_minutes")] = wait_min->value();
    result[QStringLiteral("wait_seconds")] = wait_sec->value();

    commit_schedule_editor(scheds, editing_row, sched_list, time, day_boxes);
    result[QStringLiteral("schedules")] = scheds;
    // Campos históricos que la app actual también mantiene.
    sync_legacy_time_fields(result);
    ev = result;
    return true;
}

// Próxima ocurrencia de un evento después de now (inválida si no tiene).
// Replica la lógica de la app actual (_check_next_event_warning): horarios
// con días (0 = lunes), fechas de emisión puntuales y formato antiguo
// (times/time + days sueltos). Días 0-6 con 0 = lunes, como Qt dayOfWeek()-1.
QDateTime next_occurrence(const QJsonObject& ev, const QDateTime& now) {
    if (ev.value(QStringLiteral("disabled")).toBool()) return QDateTime();
    const QJsonArray dates = ev.value(QStringLiteral("emission_dates")).toArray();
    // La app actual descarta el evento entero si su days de primer nivel está
    // vacío (cuando existe) y no hay fechas de emisión.
    if (ev.contains(QStringLiteral("days")) &&
        ev.value(QStringLiteral("days")).toArray().isEmpty() && dates.isEmpty()) {
        return QDateTime();
    }
    QJsonArray scheds;
    if (ev.contains(QStringLiteral("schedules"))) {
        scheds = ev.value(QStringLiteral("schedules")).toArray();
    } else {
        // Formato antiguo: times/time + days sueltos; si falta days, todos.
        QJsonArray days;
        if (ev.contains(QStringLiteral("days"))) {
            days = ev.value(QStringLiteral("days")).toArray();
        } else {
            for (int d = 0; d < 7; ++d) days.append(d);
        }
        QStringList times;
        for (const QJsonValue& v : ev.value(QStringLiteral("times")).toArray()) {
            times << v.toString();
        }
        const QString single = ev.value(QStringLiteral("time")).toString();
        if (times.isEmpty() && !single.isEmpty()) times << single;
        for (const QString& t : times) {
            QJsonObject s;
            s[QStringLiteral("time")] = t;
            s[QStringLiteral("days")] = days;
            scheds.append(s);
        }
    }
    QDateTime best;
    // Ojo: la app actual procesa los horarios dentro de un solo try por
    // evento, así que un horario mal formado (hora inválida, sin days, fecha
    // inválida) aborta el RESTO de horarios del evento conservando lo ya
    // calculado. Se replica ese comportamiento con abort_event.
    bool abort_event = false;
    for (const QJsonValue& sv : scheds) {
        if (abort_event) break;
        const QJsonObject s = sv.toObject();
        QString value = s.value(QStringLiteral("time")).toString();
        if (value.size() == 5) value += QStringLiteral(":00");
        const QStringList parts = value.split(QLatin1Char(':'));
        if (parts.size() != 3) { abort_event = true; break; }
        bool ok = false;
        const int h = parts.at(0).toInt(&ok);
        if (!ok) { abort_event = true; break; }
        const int m = parts.at(1).toInt(&ok);
        if (!ok) { abort_event = true; break; }
        const int sec = parts.at(2).toInt(&ok);
        if (!ok) { abort_event = true; break; }
        const QTime tm(h, m, sec);
        if (!tm.isValid()) { abort_event = true; break; }
        if (!s.contains(QStringLiteral("days"))) { abort_event = true; break; }
        const QJsonArray days = s.value(QStringLiteral("days")).toArray();
        if (days.isEmpty() && dates.isEmpty()) continue;
        if (!dates.isEmpty()) {
            for (const QJsonValue& dv : dates) {
                const QDate d = QDate::fromString(dv.toString(), Qt::ISODate);
                if (!d.isValid()) { abort_event = true; break; }
                const QDateTime when(d, tm);
                if (when > now && (!best.isValid() || when < best)) best = when;
            }
            continue;
        }
        bool day_set[7] = {false, false, false, false, false, false, false};
        for (const QJsonValue& v : days) {
            const int d = v.toInt(-1);
            if (d >= 0 && d < 7) day_set[d] = true;
        }
        QDateTime when(now.date(), tm);
        if (when <= now) when = when.addDays(1);
        for (int i = 0; i < 7 && !day_set[when.date().dayOfWeek() - 1]; ++i) {
            when = when.addDays(1);
        }
        if (!day_set[when.date().dayOfWeek() - 1]) continue;  // sin día válido
        if (!best.isValid() || when < best) best = when;
    }
    return best;
}

// "2 minutos y 5 segundos", con el mismo formato que la app actual.
QString spoken_duration(qint64 total_seconds) {
    const qint64 total = total_seconds > 0 ? total_seconds : 0;
    const qint64 minutes = total / 60;
    const qint64 secs = total % 60;
    QString out;
    if (minutes) {
        out = QStringLiteral("%1 %2 y ")
            .arg(minutes)
            .arg(minutes == 1 ? QStringLiteral("minuto") : QStringLiteral("minutos"));
    }
    out += QStringLiteral("%1 %2")
        .arg(secs)
        .arg(secs == 1 ? QStringLiteral("segundo") : QStringLiteral("segundos"));
    return out;
}

// Perfiles: espejo de _manage_profiles de main_app.py. La raíz es
// %LOCALAPPDATA%/ServiciosRadioBroadcaster/perfiles (SRB_PROFILES_ROOT la
// cambia en pruebas); cada perfil es una carpeta con su configuración.

QString profiles_root() {
    const QByteArray over = qgetenv("SRB_PROFILES_ROOT");
    if (!over.isEmpty()) return QString::fromUtf8(over);
#ifdef Q_OS_WIN
    const QByteArray base = qgetenv("LOCALAPPDATA");
    if (!base.isEmpty()) {
        return QDir(QString::fromLocal8Bit(base))
            .filePath(QStringLiteral("ServiciosRadioBroadcaster/perfiles"));
    }
#endif
    return QDir::home().filePath(
        QStringLiteral("ServiciosRadioBroadcaster/perfiles"));
}

// Misma regla que la app actual: letras sin acentos, números, espacios,
// guiones o guiones bajos; sin nombres reservados de Windows.
bool valid_profile_name(const QString& name) {
    static const QRegularExpression re(
        QStringLiteral("^[A-Za-z0-9][A-Za-z0-9 _-]{0,47}$"));
    if (!re.match(name).hasMatch()) return false;
    static const QSet<QString> reserved = {
        QStringLiteral("CON"), QStringLiteral("PRN"), QStringLiteral("AUX"),
        QStringLiteral("NUL"), QStringLiteral("COM1"), QStringLiteral("COM2"),
        QStringLiteral("COM3"), QStringLiteral("COM4"), QStringLiteral("COM5"),
        QStringLiteral("COM6"), QStringLiteral("COM7"), QStringLiteral("COM8"),
        QStringLiteral("COM9"), QStringLiteral("LPT1"), QStringLiteral("LPT2"),
        QStringLiteral("LPT3"), QStringLiteral("LPT4"), QStringLiteral("LPT5"),
        QStringLiteral("LPT6"), QStringLiteral("LPT7"), QStringLiteral("LPT8"),
        QStringLiteral("LPT9"),
    };
    return !reserved.contains(name.toUpper());
}

QStringList list_profiles(const QString& root) {
    const QDir dir(root);
    QStringList out = dir.entryList(QDir::Dirs | QDir::NoDotAndDotDot,
                                    QDir::Name | QDir::IgnoreCase);
    out.erase(std::remove_if(out.begin(), out.end(),
                             [](const QString& n) {
                                 return n.startsWith(QLatin1Char('.'));
                             }),
              out.end());
    return out;
}

bool create_profile_dir(const QString& root, const QString& name,
                        QString* error) {
    if (!valid_profile_name(name)) {
        *error = QStringLiteral("nombre no válido");
        return false;
    }
    QDir dir(root);
    if (!dir.mkpath(QStringLiteral("."))) {
        *error = QStringLiteral("no se pudo crear la raíz de perfiles");
        return false;
    }
    if (dir.exists(name)) {
        *error = QStringLiteral("ese perfil ya existe");
        return false;
    }
    if (!dir.mkdir(name)) {
        *error = QStringLiteral("no se pudo crear la carpeta del perfil");
        return false;
    }
    return true;
}

// current es el perfil en uso (vacío en la instancia principal): un perfil
// no puede eliminarse a sí mismo. El bloqueo instance.lock evita eliminar
// un perfil abierto en otra instancia, como en la app actual.
bool delete_profile_dir(const QString& root, const QString& name,
                        const QString& current, QString* error) {
    if (!valid_profile_name(name)) {
        *error = QStringLiteral("ruta de perfil no válida");
        return false;
    }
    if (!current.isEmpty() &&
        name.compare(current, Qt::CaseInsensitive) == 0) {
        *error = QStringLiteral("en uso");
        return false;
    }
    QDir dir(root);  // rename() no es const
    const QString folder = dir.filePath(name);
    const QFileInfo info(folder);
    if (!info.isDir() || info.isSymLink() ||
        info.canonicalFilePath() !=
            QDir(dir.canonicalPath()).filePath(name)) {
        *error = QStringLiteral("ruta de perfil no válida");
        return false;
    }
    QLockFile lock(
        QDir(folder).filePath(QStringLiteral("instance.lock")));
    if (!lock.tryLock(0)) {
        *error = QStringLiteral("en uso");
        return false;
    }
    // tryLock ya demuestra que ninguna instancia usa el perfil. Windows
    // no deja renombrar la carpeta con el archivo del candado abierto
    // dentro, asi que se suelta antes de renombrar (ventana de
    // milisegundos).
    lock.unlock();
    const QString tomb = QStringLiteral(".deleted-%1")
        .arg(QUuid::createUuid().toString(QUuid::WithoutBraces));
    if (!dir.rename(name, tomb)) {
        *error = QStringLiteral("no se pudo eliminar el perfil");
        return false;
    }
    QDir(dir.filePath(tomb)).removeRecursively();
    return true;
}

// Actualizaciones: espejo de _check_updates de main_app.py. Clave de
// versión "1.70.208-dev": (mayor, menor, parche, estable); una -dev vale
// menos que la estable con los mismos números.
bool version_key(const QString& tag, qint64 out[4]) {
    static const QRegularExpression re(
        QStringLiteral("^v?(\\d+)\\.(\\d+)\\.(\\d+)(-dev)?$"));
    const QRegularExpressionMatch m = re.match(tag);
    if (!m.hasMatch()) return false;
    out[0] = m.captured(1).toLongLong();
    out[1] = m.captured(2).toLongLong();
    out[2] = m.captured(3).toLongLong();
    out[3] = m.captured(4).isEmpty() ? 1 : 0;
    return true;
}

// -1/0/1; una versión que no se puede interpretar es la más antigua.
int version_compare(const QString& a, const QString& b) {
    qint64 ka[4] = {-1, -1, -1, -1};
    qint64 kb[4] = {-1, -1, -1, -1};
    version_key(a, ka);
    version_key(b, kb);
    for (int i = 0; i < 4; ++i) {
        if (ka[i] != kb[i]) return ka[i] < kb[i] ? -1 : 1;
    }
    return 0;
}

// La mejor release candidata del repo de actualizaciones, con el mismo
// filtro que la app actual: sin borradores, prerelease solo si es -dev,
// estables solo en modo estable y con el instalador entre sus assets.
QJsonObject pick_update_release(const QJsonArray& releases,
                                bool development) {
    QJsonObject best;
    QString best_tag;
    for (const QJsonValue& v : releases) {
        const QJsonObject rel = v.toObject();
        if (rel.value(QStringLiteral("draft")).toBool()) continue;
        const QString tag =
            rel.value(QStringLiteral("tag_name")).toString();
        const bool prerelease =
            rel.value(QStringLiteral("prerelease")).toBool();
        if (prerelease && !tag.endsWith(QStringLiteral("-dev"))) continue;
        if (!development && prerelease) continue;
        qint64 key[4];
        if (!version_key(tag, key)) continue;
        bool asset = false;
        const QJsonArray assets =
            rel.value(QStringLiteral("assets")).toArray();
        for (const QJsonValue& av : assets) {
            const QString name =
                av.toObject().value(QStringLiteral("name")).toString();
            if (name == QStringLiteral("ServiciosRadioBroadcaster_Setup.exe") ||
                name == QStringLiteral(
                    "ServiciosRadioBroadcaster_Setup_DEV.exe")) {
                asset = true;
                break;
            }
        }
        if (!asset) continue;
        if (best_tag.isEmpty() || version_compare(tag, best_tag) > 0) {
            best = rel;
            best_tag = tag;
        }
    }
    return best;
}

// Encoders: espejo de la pestaña y del diálogo de la app actual
// (stream_encoder.py). Edita encoders_config.json en la misma ruta que la
// app Python. No conecta: la conexión sigue en la app actual.

QString encoders_json_path(const QString& config_path,
                           const QString& profile_name) {
    const QByteArray over = qgetenv("SRB_PROFILE_DIR");
    if (!over.isEmpty()) {
        return QDir(QString::fromUtf8(over))
            .filePath(QStringLiteral("encoders_config.json"));
    }
    if (!profile_name.isEmpty()) {
        return QDir(QFileInfo(config_path).absolutePath())
            .filePath(QStringLiteral("encoders_config.json"));
    }
#ifdef Q_OS_WIN
    const QByteArray base = qgetenv("LOCALAPPDATA");
    if (!base.isEmpty()) {
        return QDir(QString::fromLocal8Bit(base))
            .filePath(QStringLiteral(
                "ServiciosRadioBroadcaster/encoders/encoders_config.json"));
    }
#endif
    return QDir::home().filePath(QStringLiteral(
        "ServiciosRadioBroadcaster/encoders/encoders_config.json"));
}


// --- Servidor de audio remoto (usuarios e identidad) ---------------------
// Directorio de datos del perfil activo: misma precedencia que DATA_DIR en
// la app actual (SRB_PROFILE_DIR; si no, la carpeta del config del perfil).
QString remote_data_dir(const QString& config_path) {
    const QByteArray over = qgetenv("SRB_PROFILE_DIR");
    if (!over.isEmpty()) return QString::fromUtf8(over);
    return QFileInfo(config_path).absolutePath();
}

// Formatos PCM heredados (remote_pcm.py): sus códigos se migran a Opus.
QSet<int> pcm_format_codes() {
    QSet<int> codes;
    for (int rate : {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000}) {
        for (int ch : {1, 2}) {
            const int bits = rate * ch * 16;
            codes.insert(ch == 2 && (rate == 44100 || rate == 48000) ? bits : bits + ch);
        }
    }
    return codes;
}

int wire_bitrate_cpp(int code) {
    static const QSet<int> pcm = pcm_format_codes();
    if (!pcm.contains(code)) return code;
    // wire_bitrate: rate * channels * 16; el código lo contiene salvo en
    // estéreo 44.1/48 kHz, donde coincide con el propio bits.
    for (int rate : {8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000}) {
        for (int ch : {1, 2}) {
            const int bits = rate * ch * 16;
            const int c = (ch == 2 && (rate == 44100 || rate == 48000)) ? bits : bits + ch;
            if (c == code) return bits;
        }
    }
    return code;
}

int migrate_opus_bitrate_cpp(int code, int fallback = 256000) {
    static const QSet<int> pcm = pcm_format_codes();
    if (pcm.contains(code)) return 512000;
    if (code >= 6000 && code <= 512000 && code % 1000 == 0) return code;
    return fallback;
}

// PBKDF2-HMAC-SHA256 (dkLen 32), igual que RemoteUsers.digest de la app.
QByteArray remote_user_digest(const QString& password, const QByteArray& salt,
                              int iterations = 600000) {
    const QByteArray pw = password.toUtf8();
    QByteArray block = salt;
    block.append(char(0)); block.append(char(0));
    block.append(char(0)); block.append(char(1));
    QMessageAuthenticationCode mac(QCryptographicHash::Sha256, pw);
    mac.addData(block);
    QByteArray u = mac.result();
    QByteArray out = u;
    for (int i = 1; i < iterations; ++i) {
        QMessageAuthenticationCode m(QCryptographicHash::Sha256, pw);
        m.addData(u);
        u = m.result();
        for (int j = 0; j < out.size() && j < u.size(); ++j)
            out[j] = out[j] ^ u[j];
    }
    return out;
}

// remote_users.json del perfil: {nombre: {salt, digest, enabled, maximum}}.
QJsonObject remote_users_read(const QString& path) {
    QJsonObject users;
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return users;
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isObject()) return users;
    users = doc.object();
    for (auto it = users.begin(); it != users.end(); ++it) {
        QJsonObject entry = it.value().toObject();
        entry[QStringLiteral("maximum")] = migrate_opus_bitrate_cpp(
            entry.value(QStringLiteral("maximum")).toInt(256000));
        it.value() = entry;
    }
    return users;
}

bool remote_users_save(const QString& path, const QJsonObject& users) {
    QDir().mkpath(QFileInfo(path).absolutePath());
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) return false;
    f.write(QJsonDocument(users).toJson(QJsonDocument::Compact));
    return f.commit();
}

QJsonArray load_encoders_file(const QString& path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return QJsonArray();
    const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
    if (!doc.isArray()) return QJsonArray();
    QJsonArray out;
    for (const QJsonValue& v : doc.array()) {
        if (!v.isObject()) return QJsonArray();
        QJsonObject o = v.toObject();
        // Shoutcast v1 guardado antes del marcador: el puerto llevaba +1.
        if (o.value(QStringLiteral("server_type")).toString() ==
                QStringLiteral("Shoutcast v1") &&
            !o.value(QStringLiteral("sc_listen_port")).toBool(false) &&
            o.value(QStringLiteral("port")).toInt(8000) > 1) {
            o[QStringLiteral("port")] =
                o.value(QStringLiteral("port")).toInt(8000) - 1;
            o[QStringLiteral("sc_listen_port")] = true;
        }
        out.append(o);
    }
    return out;
}

bool save_encoders_file(const QString& path, const QJsonArray& arr) {
    QDir().mkpath(QFileInfo(path).absolutePath());
    QSaveFile f(path);
    if (!f.open(QIODevice::WriteOnly)) return false;
    f.write(QJsonDocument(arr).toJson(QJsonDocument::Indented));
    return f.commit();
}

QString encoder_label(const QJsonObject& e, bool connected) {
    const QString type = e.value(QStringLiteral("server_type"))
                             .toString(QStringLiteral("Servidor Integrado"));
    const QString host = e.value(QStringLiteral("host")).toString();
    const int port = e.value(QStringLiteral("port")).toInt(8000);
    const QString mount = e.value(QStringLiteral("mount")).toString();
    QString info;
    if (type == QStringLiteral("Servidor Integrado")) {
        info = QStringLiteral("Servidor Integrado :%1%2 | Máx: %3 | %4")
            .arg(port).arg(mount)
            .arg(e.value(QStringLiteral("integrated_max_listeners"))
                     .toInt(100))
            .arg(e.value(QStringLiteral("http_auth_enabled")).toBool(false)
                     ? QStringLiteral("HTTP Auth: SÍ")
                     : QStringLiteral("Pública"));
    } else if (type == QStringLiteral("Shoutcast v1")) {
        info = QStringLiteral("Shoutcast v1 %1:%2").arg(host).arg(port);
    } else {
        info = QStringLiteral("%1 %2:%3%4").arg(type, host).arg(port, 0, 10)
                   .arg(mount);
    }
    // Formato idéntico a la app actual: "[EN LÍNEA] [Autoconectar] Nombre -
    // MP3 128 kbps (servidor)".
    const QString status = connected ? QStringLiteral("[EN LÍNEA]")
                                     : QStringLiteral("[DESCONECTADO]");
    const QString auto_txt = e.value(QStringLiteral("auto_connect")).toBool(false)
                                 ? QStringLiteral(" [Autoconectar]") : QString();
    return QStringLiteral("%1%2 %3 - %4 %5 kbps (%6)")
        .arg(status, auto_txt,
             e.value(QStringLiteral("name")).toString(),
             e.value(QStringLiteral("codec")).toString(QStringLiteral("MP3")))
        .arg(e.value(QStringLiteral("bitrate")).toInt(128))
        .arg(info);
}

// Usuario de autenticación HTTP de los oyentes.
bool edit_listener_user_dialog(QWidget* parent, QString& user,
                               QString& password) {
    QDialog dlg(parent);
    dlg.setWindowTitle(QObject::tr("Usuario de Autenticación HTTP"));
    dlg.setAccessibleName(dlg.windowTitle());
    auto* form = new QFormLayout(&dlg);
    auto* u = new QLineEdit(user, &dlg);
    u->setAccessibleName(QObject::tr("Usuario"));
    auto* p = new QLineEdit(password, &dlg);
    p->setEchoMode(QLineEdit::PasswordEchoOnEdit);
    p->setAccessibleName(QObject::tr("Contraseña"));
    form->addRow(QObject::tr("Usuario:"), u);
    form->addRow(QObject::tr("Contraseña:"), p);
    auto* box = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dlg);
    QObject::connect(box, &QDialogButtonBox::accepted, &dlg, [&] {
        if (u->text().trimmed().isEmpty()) {
            QMessageBox::warning(&dlg, QObject::tr("Campo Obligatorio"),
                                 QObject::tr("Introduce un nombre de usuario."));
            return;
        }
        dlg.accept();
    });
    QObject::connect(box, &QDialogButtonBox::rejected, &dlg, &QDialog::reject);
    form->addRow(box);
    if (dlg.exec() != QDialog::Accepted) return false;
    user = u->text().trimmed();
    password = p->text();
    return true;
}

// Diálogo "Configurar Encoder". Devuelve false si se cancela.
bool edit_encoder_dialog(QWidget* parent, QJsonObject& enc) {
    QDialog dlg(parent);
    dlg.setWindowTitle(QObject::tr("Configurar Encoder"));
    dlg.setAccessibleName(dlg.windowTitle());
    auto* outer = new QVBoxLayout(&dlg);
    auto* form = new QFormLayout;

    auto* name = new QLineEdit(
        enc.value(QStringLiteral("name")).toString(QStringLiteral("Nuevo Encoder")),
        &dlg);
    name->setAccessibleName(QObject::tr("Nombre del Encoder"));
    auto* server = new QComboBox(&dlg);
    server->setAccessibleName(QObject::tr("Tipo de Servidor"));
    server->addItems({QStringLiteral("Servidor Integrado"),
                      QStringLiteral("Icecast Externo"),
                      QStringLiteral("Shoutcast v1")});
    {
        QString srv = enc.value(QStringLiteral("server_type"))
                          .toString(QStringLiteral("Servidor Integrado"));
        if (server->findText(srv) < 0) {
            srv = srv.contains(QStringLiteral("icecast"), Qt::CaseInsensitive)
                      ? QStringLiteral("Icecast Externo")
                  : srv.contains(QStringLiteral("shoutcast"),
                                 Qt::CaseInsensitive)
                      ? QStringLiteral("Shoutcast v1")
                      : QStringLiteral("Servidor Integrado");
        }
        server->setCurrentText(srv);
    }
    auto* host = new QLineEdit(
        enc.value(QStringLiteral("host")).toString(QStringLiteral("127.0.0.1")),
        &dlg);
    host->setAccessibleName(QObject::tr("Host o dirección IP"));
    auto* port = new QSpinBox(&dlg);
    port->setRange(1, 65535);
    port->setValue(enc.value(QStringLiteral("port")).toInt(8000));
    port->setAccessibleName(QObject::tr("Puerto"));
    auto* mount = new QLineEdit(
        enc.value(QStringLiteral("mount")).toString(QStringLiteral("/live")),
        &dlg);
    mount->setAccessibleName(QObject::tr("Punto de montaje"));
    auto* user = new QLineEdit(
        enc.value(QStringLiteral("user")).toString(QStringLiteral("source")),
        &dlg);
    user->setAccessibleName(QObject::tr("Usuario de emisión"));
    auto* pass = new QLineEdit(
        enc.value(QStringLiteral("password")).toString(QStringLiteral("hackme")),
        &dlg);
    pass->setEchoMode(QLineEdit::PasswordEchoOnEdit);
    pass->setAccessibleName(QObject::tr("Contraseña de emisión"));
    auto* codec = new QComboBox(&dlg);
    codec->setAccessibleName(QObject::tr("Códec de audio"));
    codec->addItems({QStringLiteral("MP3"), QStringLiteral("AAC+")});
    codec->setCurrentText(
        enc.value(QStringLiteral("codec")).toString(QStringLiteral("MP3")));
    auto* bitrate = new QComboBox(&dlg);
    bitrate->setAccessibleName(QObject::tr("Bitrate"));
    for (int b : {32, 48, 64, 96, 128, 160, 192, 256, 320}) {
        bitrate->addItem(QStringLiteral("%1 kbps").arg(b), b);
    }
    {
        const int idx = bitrate->findData(
            enc.value(QStringLiteral("bitrate")).toInt(128));
        bitrate->setCurrentIndex(idx >= 0 ? idx : 4);
    }
    auto* channels = new QComboBox(&dlg);
    channels->setAccessibleName(QObject::tr("Canales de emisión"));
    channels->addItem(QObject::tr("Estéreo (2 canales)"), 2);
    channels->addItem(QObject::tr("Mono (1 canal)"), 1);
    channels->setCurrentIndex(
        enc.value(QStringLiteral("channels")).toInt(2) == 1 ? 1 : 0);
    auto* auto_connect = new QCheckBox(QObject::tr(
        "Autoconectar al iniciar el programa y reconectar si se desconecta"),
        &dlg);
    auto_connect->setAccessibleName(QObject::tr(
        "Autoconectar encoder al iniciar y reconectar automáticamente"));
    auto_connect->setChecked(
        enc.value(QStringLiteral("auto_connect")).toBool(false));
    auto* processed = new QCheckBox(
        QObject::tr("Aplicar procesamiento DSP y VST de emisión"), &dlg);
    processed->setChecked(enc.value(QStringLiteral("processed")).toBool(true));
    auto* volume = new QSlider(Qt::Horizontal, &dlg);
    volume->setRange(0, 200);
    volume->setValue(enc.value(QStringLiteral("volume")).toInt(100));
    volume->setAccessibleName(
        QObject::tr("Volumen independiente del encoder, porcentaje"));
    volume->setEnabled(!processed->isChecked());
    QObject::connect(processed, &QCheckBox::toggled, &dlg,
                     [volume](bool on) { volume->setEnabled(!on); });
    auto* metadata = new QCheckBox(
        QObject::tr("Enviar metadatos de emisión"), &dlg);
    metadata->setAccessibleName(QObject::tr("Enviar metadatos de emisión"));
    metadata->setChecked(
        enc.value(QStringLiteral("send_metadata")).toBool(true));

    form->addRow(QObject::tr("Nombre del Encoder:"), name);
    form->addRow(QObject::tr("Tipo de Servidor:"), server);
    form->addRow(QObject::tr("Host / Dirección IP:"), host);
    form->addRow(QObject::tr("Puerto:"), port);
    form->addRow(QObject::tr("Punto de Montaje (Mount):"), mount);
    form->addRow(QObject::tr("Usuario Emisión (Source):"), user);
    form->addRow(QObject::tr("Contraseña Emisión:"), pass);
    form->addRow(QObject::tr("Códec de Audio:"), codec);
    form->addRow(QObject::tr("Bitrate:"), bitrate);
    form->addRow(QObject::tr("Canales de emisión:"), channels);
    form->addRow(auto_connect);
    form->addRow(processed);
    form->addRow(QObject::tr("Volumen independiente (0 a 200 %):"), volume);
    form->addRow(metadata);
    outer->addLayout(form);

    auto* integrated = new QGroupBox(
        QObject::tr("Opciones del Servidor Integrado"), &dlg);
    auto* ilay = new QVBoxLayout(integrated);
    auto* iform = new QFormLayout;
    auto* max_listeners = new QSpinBox(&dlg);
    max_listeners->setRange(1, 100000);
    max_listeners->setValue(std::max(
        1, enc.value(QStringLiteral("integrated_max_listeners")).toInt(100)));
    max_listeners->setAccessibleName(QObject::tr(
        "Cantidad máxima de oyentes permitidos (mínimo 1)"));
    iform->addRow(QObject::tr("Máximo de oyentes permitidos (mín. 1):"),
                  max_listeners);
    ilay->addLayout(iform);
    auto* http_auth = new QCheckBox(QObject::tr(
        "Exigir Autenticación Básica HTTP (usuario y contraseña) a los "
        "oyentes"), &dlg);
    http_auth->setChecked(
        enc.value(QStringLiteral("http_auth_enabled")).toBool(false));
    ilay->addWidget(http_auth);
    QJsonObject users = enc.value(QStringLiteral("http_auth_users")).toObject();
    auto* user_list = new QListWidget(&dlg);
    user_list->setAccessibleName(QObject::tr("Usuarios HTTP de los oyentes"));
    ilay->addWidget(user_list);
    auto refresh_users = [&users, user_list] {
        const int row = user_list->currentRow();
        user_list->clear();
        QStringList keys = users.keys();
        keys.sort();
        for (const QString& k : keys) {
            const int n = std::max<int>(4, users.value(k).toString().size());
            user_list->addItem(QObject::tr("%1  (contraseña: %2)")
                .arg(k, QString(n, QLatin1Char('*'))));
        }
        if (user_list->count() > 0) {
            user_list->setCurrentRow(
                std::max(0, std::min(row, user_list->count() - 1)));
        }
    };
    auto selected_user = [&users, user_list]() -> QString {
        QStringList keys = users.keys();
        keys.sort();
        const int row = user_list->currentRow();
        return (row >= 0 && row < keys.size()) ? keys.at(row) : QString();
    };
    auto* ubox = new QHBoxLayout;
    auto* uadd = new QPushButton(QObject::tr("Añadir Usuario..."), &dlg);
    auto* uedit = new QPushButton(QObject::tr("Editar..."), &dlg);
    uedit->setAccessibleName(QObject::tr("Editar usuario"));
    auto* udel = new QPushButton(QObject::tr("Eliminar"), &dlg);
    udel->setAccessibleName(QObject::tr("Eliminar usuario"));
    QObject::connect(uadd, &QPushButton::clicked, &dlg, [&] {
        QString u, p;
        if (edit_listener_user_dialog(&dlg, u, p)) {
            users[u] = p;
            refresh_users();
        }
    });
    QObject::connect(uedit, &QPushButton::clicked, &dlg, [&] {
        const QString old = selected_user();
        if (old.isEmpty()) return;
        QString u = old, p = users.value(old).toString();
        if (edit_listener_user_dialog(&dlg, u, p)) {
            if (u != old) users.remove(old);
            users[u] = p;
            refresh_users();
        }
    });
    QObject::connect(udel, &QPushButton::clicked, &dlg, [&] {
        const QString old = selected_user();
        if (old.isEmpty()) return;
        users.remove(old);
        refresh_users();
    });
    ubox->addWidget(uadd);
    ubox->addWidget(uedit);
    ubox->addWidget(udel);
    ilay->addLayout(ubox);
    outer->addWidget(integrated);
    refresh_users();

    auto set_row_visible = [form](QWidget* w, bool vis) {
        w->setVisible(vis);
        if (QWidget* lbl = form->labelForField(w)) lbl->setVisible(vis);
    };
    auto update_visibility = [=](const QString& type) {
        const bool is_int = type == QStringLiteral("Servidor Integrado");
        const bool is_ice = type == QStringLiteral("Icecast Externo");
        const bool is_sc = type == QStringLiteral("Shoutcast v1");
        set_row_visible(host, !is_int);
        set_row_visible(mount, is_int || is_ice);
        set_row_visible(user, is_ice);
        set_row_visible(pass, is_ice || is_sc);
        integrated->setVisible(is_int);
    };
    QObject::connect(server, &QComboBox::currentTextChanged, &dlg,
                     update_visibility);
    update_visibility(server->currentText());

    auto* box = new QDialogButtonBox(
        QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dlg);
    QObject::connect(box, &QDialogButtonBox::accepted, &dlg, [&] {
        if (name->text().trimmed().isEmpty()) {
            QMessageBox::warning(&dlg, QObject::tr("Campo Obligatorio"),
                                 QObject::tr("Ingresa un nombre para el encoder."));
            return;
        }
        if (server->currentText() != QStringLiteral("Servidor Integrado") &&
            host->text().trimmed().isEmpty()) {
            QMessageBox::warning(&dlg, QObject::tr("Campo Obligatorio"),
                QObject::tr("Ingresa la dirección o IP del servidor."));
            return;
        }
        dlg.accept();
    });
    QObject::connect(box, &QDialogButtonBox::rejected, &dlg, &QDialog::reject);
    outer->addWidget(box);

    if (dlg.exec() != QDialog::Accepted) return false;

    const QString type = server->currentText();
    const bool is_int = type == QStringLiteral("Servidor Integrado");
    if (enc.value(QStringLiteral("id")).toString().isEmpty()) {
        enc[QStringLiteral("id")] =
            QUuid::createUuid().toString(QUuid::WithoutBraces);
    }
    enc[QStringLiteral("name")] = name->text().trimmed();
    enc[QStringLiteral("server_type")] = type;
    enc[QStringLiteral("host")] =
        is_int ? QStringLiteral("127.0.0.1") : host->text().trimmed();
    enc[QStringLiteral("port")] = port->value();
    enc[QStringLiteral("sc_listen_port")] = true;
    QString mt = mount->text().trimmed();
    if (mt.isEmpty()) mt = QStringLiteral("/live");
    if (!mt.startsWith(QLatin1Char('/'))) mt.prepend(QLatin1Char('/'));
    enc[QStringLiteral("mount")] = mt;
    if (is_int) {
        enc[QStringLiteral("user")] = QStringLiteral("source");
        enc[QStringLiteral("password")] = QString();
        enc[QStringLiteral("integrated_server_enabled")] = true;
        enc[QStringLiteral("integrated_port")] = port->value();
        enc[QStringLiteral("integrated_mount")] = mt;
        enc[QStringLiteral("integrated_max_listeners")] =
            std::max(1, max_listeners->value());
        enc[QStringLiteral("http_auth_enabled")] = http_auth->isChecked();
        enc[QStringLiteral("http_auth_users")] = users;
        if (!enc.contains(QStringLiteral("integrated_bind_host"))) {
            enc[QStringLiteral("integrated_bind_host")] =
                QStringLiteral("0.0.0.0");
        }
    } else {
        enc[QStringLiteral("user")] = user->text().trimmed();
        enc[QStringLiteral("password")] = pass->text().trimmed();
        enc[QStringLiteral("integrated_server_enabled")] = false;
    }
    enc[QStringLiteral("codec")] = codec->currentText();
    enc[QStringLiteral("bitrate")] = bitrate->currentData().toInt();
    enc[QStringLiteral("channels")] = channels->currentData().toInt();
    enc[QStringLiteral("auto_connect")] = auto_connect->isChecked();
    enc[QStringLiteral("processed")] = processed->isChecked();
    enc[QStringLiteral("volume")] = volume->value();
    enc[QStringLiteral("send_metadata")] = metadata->isChecked();
    if (!enc.contains(QStringLiteral("sample_rate"))) {
        enc[QStringLiteral("sample_rate")] = 44100;
    }
    return true;
}

// "Servidores / Oyentes...": puntos de montaje de los encoders con servidor
// integrado, tal como están configurados. El estado en línea y el número de
// oyentes se ven en la aplicación actual (esta ventana no emite audio).
// --- Distribución mediante puente (server_config.json, sección "distribution")
// Como IntegratedServerDialog._configure_distribution de la app actual. La
// contraseña se guarda protegida con DPAPI de Windows, en el mismo formato
// que distribution_secrets.py (password_dpapi, base64). Solo edita ajustes;
// la conexión real sigue en la app actual.

QJsonObject read_server_config_file(const QString& path) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) return QJsonObject();
    return QJsonDocument::fromJson(f.readAll()).object();
}

// DPAPI: protege con el usuario actual y sin interfaz (flag 1), igual que
// win32crypt.CryptProtectData(..., 1). Devuelve vacío si falla.
QByteArray dpapi_protect(const QByteArray& plain) {
#ifdef Q_OS_WIN
    DATA_BLOB in;
    in.pbData = reinterpret_cast<BYTE*>(const_cast<char*>(plain.constData()));
    in.cbData = static_cast<DWORD>(plain.size());
    DATA_BLOB out = {0, nullptr};
    if (!CryptProtectData(&in, L"SRB distribution", nullptr, nullptr, nullptr,
                          CRYPTPROTECT_UI_FORBIDDEN, &out)) {
        return QByteArray();
    }
    QByteArray r(reinterpret_cast<const char*>(out.pbData),
                 static_cast<int>(out.cbData));
    LocalFree(out.pbData);
    return r;
#else
    Q_UNUSED(plain);
    return QByteArray();
#endif
}

bool dpapi_recover(const QByteArray& blob, QByteArray* plain) {
#ifdef Q_OS_WIN
    DATA_BLOB in;
    in.pbData = reinterpret_cast<BYTE*>(const_cast<char*>(blob.constData()));
    in.cbData = static_cast<DWORD>(blob.size());
    DATA_BLOB out = {0, nullptr};
    if (!CryptUnprotectData(&in, nullptr, nullptr, nullptr, nullptr,
                            CRYPTPROTECT_UI_FORBIDDEN, &out)) {
        return false;
    }
    *plain = QByteArray(reinterpret_cast<const char*>(out.pbData),
                        static_cast<int>(out.cbData));
    LocalFree(out.pbData);
    return true;
#else
    Q_UNUSED(blob);
    Q_UNUSED(plain);
    return false;
#endif
}

// Como public_tls_available: TLS normal con los certificados del sistema.
bool distribution_public_tls_available(const QString& host, int port) {
    QSslSocket s;
    s.connectToHostEncrypted(host, static_cast<quint16>(port));
    return s.waitForEncrypted(5000);
}

// Como discover_internal_certificate: preámbulo SRB-TLS/1, luego TLS sin
// verificar solo para leer el certificado. Nunca envía credenciales.
bool distribution_discover_certificate(const QString& host, int port,
                                       QString* pem, QString* fingerprint,
                                       QString* error) {
    QSslSocket s;
    QSslConfiguration conf = QSslConfiguration::defaultConfiguration();
    conf.setPeerVerifyMode(QSslSocket::VerifyNone);
    conf.setProtocol(QSsl::TlsV1_2OrLater);
    s.setSslConfiguration(conf);
    s.setPeerVerifyName(QStringLiteral("srb-distribution.internal"));
    s.connectToHost(host, static_cast<quint16>(port));
    if (!s.waitForConnected(5000)) {
        *error = s.errorString();
        return false;
    }
    s.write("SRB-TLS/1\n");
    s.flush();
    s.waitForBytesWritten(5000);
    s.ignoreSslErrors();
    s.startClientEncryption();
    if (!s.waitForEncrypted(5000)) {
        *error = s.errorString();
        return false;
    }
    const QSslCertificate cert = s.peerCertificate();
    if (cert.isNull()) {
        *error = QObject::tr("El puente no presentó certificado.");
        return false;
    }
    *pem = QString::fromLatin1(cert.toPem());
    *fingerprint = QString::fromLatin1(
        QCryptographicHash::hash(cert.toDer(), QCryptographicHash::Sha256)
            .toHex());
    return true;
}

void configure_distribution_dialog(QWidget* parent,
                                   const QString& server_config_path) {
    QJsonObject root = read_server_config_file(server_config_path);
    QJsonObject cfg = root.value(QStringLiteral("distribution")).toObject();
    QString saved_password = cfg.value(QStringLiteral("password")).toString();
    if (cfg.contains(QStringLiteral("password_dpapi"))) {
        QByteArray plain;
        if (dpapi_recover(QByteArray::fromBase64(
                cfg.value(QStringLiteral("password_dpapi")).toString().toLatin1()),
                &plain)) {
            saved_password = QString::fromUtf8(plain);
        }
    }
    QDialog dlg(parent);
    dlg.setWindowTitle(QObject::tr("Distribución mediante puente"));
    auto* form = new QFormLayout(&dlg);
    auto* enabled = new QCheckBox(
        QObject::tr("Activar distribución mediante puente"), &dlg);
    enabled->setChecked(cfg.value(QStringLiteral("enabled")).toBool(false));
    form->addRow(enabled);
    auto* host = new QLineEdit(cfg.value(QStringLiteral("host")).toString(), &dlg);
    auto* port = new QSpinBox(&dlg);
    port->setRange(1, 65535);
    port->setValue(cfg.value(QStringLiteral("port")).toInt(8000));
    auto* username = new QLineEdit(cfg.value(QStringLiteral("username")).toString(), &dlg);
    auto* password = new QLineEdit(saved_password, &dlg);
    password->setEchoMode(QLineEdit::Password);
    auto* ca = new QLineEdit(cfg.value(QStringLiteral("cafile")).toString(), &dlg);
    struct F { QString label; QWidget* w; };
    const QVector<F> fields = {
        {QObject::tr("Servidor del puente"), host},
        {QObject::tr("Puerto de distribución"), port},
        {QObject::tr("Usuario"), username},
        {QObject::tr("Contraseña"), password},
        {QObject::tr("Certificado de confianza opcional"), ca}};
    for (const F& f : fields) {
        f.w->setAccessibleName(f.label);
        form->addRow(f.label + QStringLiteral(":"), f.w);
    }
    auto* browse = new QPushButton(
        QObject::tr("Examinar certificado de confianza"), &dlg);
    QObject::connect(browse, &QPushButton::clicked, &dlg, [&] {
        const QString p = QFileDialog::getOpenFileName(
            &dlg, QObject::tr("Certificado de confianza"), QString(),
            QObject::tr("Certificados (*.pem *.crt);;Todos (*)"));
        if (!p.isEmpty()) ca->setText(p);
    });
    form->addRow(browse);
    auto* renew = new QPushButton(
        QObject::tr("Comprobar o renovar confianza del puente"), &dlg);
    form->addRow(renew);
    auto* buttons = new QDialogButtonBox(
        QDialogButtonBox::Save | QDialogButtonBox::Cancel, &dlg);
    buttons->button(QDialogButtonBox::Save)->setText(QObject::tr("Guardar"));
    buttons->button(QDialogButtonBox::Cancel)->setText(QObject::tr("Cancelar"));
    form->addRow(buttons);

    auto save = [&](bool force) {
        const QString endpoint = host->text().trimmed();
        if (enabled->isChecked()) {
            if (endpoint.isEmpty()) {
                QMessageBox::warning(&dlg, QObject::tr("Distribución"),
                                     QObject::tr("Indique el servidor del puente"));
                return;
            }
            if (!force && distribution_public_tls_available(endpoint, port->value())) {
                ca->clear();
            } else {
                QString pem, fp, err;
                if (!distribution_discover_certificate(endpoint, port->value(),
                                                       &pem, &fp, &err)) {
                    QMessageBox::warning(&dlg, QObject::tr("Distribución"), err);
                    return;
                }
                const QString folder = QDir(QFileInfo(server_config_path)
                    .absolutePath()).filePath(QStringLiteral("distribution-trust"));
                const QString key = QStringLiteral("%1:%2")
                    .arg(endpoint.toLower()).arg(port->value());
                const QString target = QDir(folder).filePath(
                    QString::fromLatin1(QCryptographicHash::hash(
                        key.toUtf8(), QCryptographicHash::Sha256).toHex()) +
                    QStringLiteral(".crt"));
                bool trusted = false;
                QStringList candidates = {target};
                if (!ca->text().trimmed().isEmpty()) candidates << ca->text().trimmed();
                for (const QString& c : candidates) {
                    QFile cf(c);
                    if (!cf.open(QIODevice::ReadOnly)) continue;
                    const QList<QSslCertificate> certs =
                        QSslCertificate::fromData(cf.readAll(), QSsl::Pem);
                    if (certs.isEmpty()) continue;
                    const QString h = QString::fromLatin1(
                        QCryptographicHash::hash(certs.first().toDer(),
                            QCryptographicHash::Sha256).toHex());
                    if (h == fp) { trusted = true; break; }
                }
                if (!trusted) {
                    const auto answer = QMessageBox::question(&dlg,
                        QObject::tr("Confirmar identidad del puente"),
                        QObject::tr("Certificado interno recibido de %1.\nSHA-256: %2\n"
                                    "Compruebe esta huella con el administrador del puente antes de confiar. ¿Guardar certificado?")
                            .arg(endpoint, fp),
                        QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
                    if (answer != QMessageBox::Yes) return;
                }
                QDir().mkpath(folder);
                QSaveFile out(target);
                if (!out.open(QIODevice::WriteOnly) ||
                    out.write(pem.toLatin1()) < 0 || !out.commit()) {
                    QMessageBox::warning(&dlg, QObject::tr("Distribución"),
                        QObject::tr("No se pudo guardar el certificado."));
                    return;
                }
                ca->setText(QDir::toNativeSeparators(target));
            }
        }
        const QString user = username->text().trimmed();
        if (enabled->isChecked() &&
            (endpoint.isEmpty() || user.isEmpty() || password->text().isEmpty())) {
            QMessageBox::warning(&dlg, QObject::tr("Distribución"),
                QObject::tr("Indique servidor, usuario y contraseña"));
            return;
        }
        QJsonObject d;
        d[QStringLiteral("enabled")] = enabled->isChecked();
        d[QStringLiteral("host")] = host->text().trimmed();
        d[QStringLiteral("port")] = port->value();
        d[QStringLiteral("username")] = user;
        d[QStringLiteral("cafile")] = ca->text().trimmed();
        if (!password->text().isEmpty()) {
            const QByteArray blob = dpapi_protect(password->text().toUtf8());
            if (blob.isEmpty()) {
                QMessageBox::warning(&dlg, QObject::tr("Distribución"),
                    QObject::tr("No se pudo proteger la contraseña con Windows."));
                return;
            }
            d[QStringLiteral("password_dpapi")] =
                QString::fromLatin1(blob.toBase64());
        }
        root[QStringLiteral("distribution")] = d;
        QSaveFile out(server_config_path);
        if (!out.open(QIODevice::WriteOnly) ||
            out.write(QJsonDocument(root).toJson(QJsonDocument::Indented)) < 0 ||
            !out.commit()) {
            QMessageBox::warning(&dlg, QObject::tr("Distribución"),
                QObject::tr("No se pudo guardar server_config.json."));
            return;
        }
        dlg.accept();
    };
    QObject::connect(renew, &QPushButton::clicked, &dlg, [&] { save(true); });
    QObject::connect(buttons, &QDialogButtonBox::accepted, &dlg, [&] { save(false); });
    QObject::connect(buttons, &QDialogButtonBox::rejected, &dlg, &QDialog::reject);
    enabled->setFocus();
    dlg.exec();
}

void show_servers_dialog(QWidget* parent, const QJsonArray& encoders,
                         const QString& server_config_path) {
    QDialog dlg(parent);
    dlg.setWindowTitle(QObject::tr("Servidores integrados configurados"));
    dlg.resize(680, 420);
    auto* lay = new QVBoxLayout(&dlg);
    lay->addWidget(new QLabel(QObject::tr(
        "Puntos de montaje configurados (uno por cada encoder con servidor "
        "integrado). El estado en línea y los oyentes se ven en la "
        "aplicación actual."), &dlg));
    auto* list = new QListWidget(&dlg);
    list->setAccessibleName(QObject::tr("Puntos de montaje configurados"));
    lay->addWidget(list);
    QStringList urls;
    for (const QJsonValue& v : encoders) {
        const QJsonObject e = v.toObject();
        if (e.value(QStringLiteral("server_type")).toString(
                QStringLiteral("Servidor Integrado")) !=
            QStringLiteral("Servidor Integrado")) {
            continue;
        }
        QString mount = e.value(QStringLiteral("mount")).toString();
        if (!mount.isEmpty() && !mount.startsWith(QLatin1Char('/'))) {
            mount.prepend(QLatin1Char('/'));
        }
        const QString url = QStringLiteral("http://127.0.0.1:%1%2")
            .arg(e.value(QStringLiteral("port")).toInt(8000)).arg(mount);
        urls << url;
        list->addItem(QStringLiteral("%1 | %2 | Oyentes máximos: %3 | %4")
            .arg(url, e.value(QStringLiteral("name")).toString())
            .arg(e.value(QStringLiteral("integrated_max_listeners"))
                     .toInt(100))
            .arg(e.value(QStringLiteral("http_auth_enabled")).toBool(false)
                     ? QStringLiteral("HTTP Auth: SÍ")
                     : QStringLiteral("Pública")));
    }
    if (urls.isEmpty()) {
        list->addItem(QObject::tr("(No hay encoders con servidor integrado)"));
    } else {
        list->setCurrentRow(0);
    }
    auto* row = new QHBoxLayout;
    auto* copy = new QPushButton(QObject::tr("Copiar URL seleccionada"), &dlg);
    QObject::connect(copy, &QPushButton::clicked, &dlg, [&] {
        const int r = list->currentRow();
        if (r < 0 || r >= urls.size()) {
            QMessageBox::information(&dlg, QObject::tr("Servidores"),
                QObject::tr("Selecciona un punto de montaje."));
            return;
        }
        QApplication::clipboard()->setText(urls.at(r));
    });
    auto* dist = new QPushButton(
        QObject::tr("Distribución mediante puente..."), &dlg);
    QObject::connect(dist, &QPushButton::clicked, &dlg, [&] {
        configure_distribution_dialog(&dlg, server_config_path);
    });
    auto* close = new QPushButton(QObject::tr("Cerrar"), &dlg);
    QObject::connect(close, &QPushButton::clicked, &dlg, &QDialog::accept);
    row->addWidget(copy);
    row->addWidget(dist);
    row->addWidget(close);
    lay->addLayout(row);
    dlg.exec();
}

// Pestaña Encoders: lista, Añadir, Editar y Eliminar sobre el archivo.
QWidget* make_encoders_page(QWidget* parent, const QString& json_path,
                            const QString& server_config_path,
                            const std::function<void()>& on_config_changed,
                            const std::function<void(int)>& toggle_connect,
                            const std::function<bool(int)>& is_connected) {
    auto* page = new QWidget;
    auto* lay = new QVBoxLayout(page);
    auto* list = new QListWidget(page);
    list->setAccessibleName(QObject::tr("Encoders"));
    list->setAccessibleDescription(QObject::tr(
        "Casilla marcada: encoder en línea. Pulsa espacio para conectar o "
        "desconectar el encoder seleccionado"));
    lay->addWidget(list);
    auto* state = new QJsonArray(load_encoders_file(json_path));
    QObject::connect(page, &QObject::destroyed, [state] { delete state; });
    auto refresh = [list, state, is_connected] {
        const int row = list->currentRow();
        const QSignalBlocker blocker(list);
        list->clear();
        for (int i = 0; i < state->size(); ++i) {
            // Casilla nativa: marcada = EN LÍNEA, como la app actual. Espacio
            // o un clic conectan o desconectan el encoder.
            auto* it = new QListWidgetItem(
                encoder_label(state->at(i).toObject(), is_connected(i)), list);
            it->setFlags(it->flags() | Qt::ItemIsUserCheckable);
            it->setCheckState(is_connected(i) ? Qt::Checked : Qt::Unchecked);
        }
        if (list->count() > 0) {
            list->setCurrentRow(std::max(0, std::min(row, list->count() - 1)));
        }
    };
    auto persist = [json_path, state, parent, on_config_changed]() -> bool {
        if (!save_encoders_file(json_path, *state)) {
            QMessageBox::warning(parent, QObject::tr("Encoders"),
                QObject::tr("No se pudo guardar encoders_config.json."));
            return false;
        }
        on_config_changed();
        return true;
    };
    // Casilla o espacio: conectar o desconectar. La casilla vuelve en
    // seguida al estado real (si la conexión falla queda desmarcada).
    QObject::connect(list, &QListWidget::itemChanged, page,
                     [list, state, toggle_connect, is_connected](QListWidgetItem* it) {
        const int r = list->row(it);
        if (r < 0 || r >= state->size()) return;
        const bool checked = it->checkState() == Qt::Checked;
        if (checked == is_connected(r)) return;
        toggle_connect(r);
        const QSignalBlocker blocker(list);
        it->setCheckState(is_connected(r) ? Qt::Checked : Qt::Unchecked);
    });
    auto* row = new QHBoxLayout;
    auto* add = new QPushButton(QObject::tr("Añadir Encoder..."), page);
    auto* edit = new QPushButton(QObject::tr("Editar..."), page);
    edit->setAccessibleName(QObject::tr("Editar encoder"));
    auto* del = new QPushButton(QObject::tr("Eliminar"), page);
    del->setAccessibleName(QObject::tr("Eliminar encoder"));
    QObject::connect(add, &QPushButton::clicked, page, [=] {
        QJsonObject e;
        if (!edit_encoder_dialog(page, e)) return;
        state->append(e);
        if (persist()) refresh();
    });
    QObject::connect(edit, &QPushButton::clicked, page, [=] {
        const int r = list->currentRow();
        if (r < 0 || r >= state->size()) return;
        QJsonObject e = state->at(r).toObject();
        if (!edit_encoder_dialog(page, e)) return;
        state->replace(r, e);
        if (persist()) refresh();
    });
    QObject::connect(del, &QPushButton::clicked, page, [=] {
        const int r = list->currentRow();
        if (r < 0 || r >= state->size()) return;
        state->removeAt(r);
        if (persist()) refresh();
    });
    auto* servers = new QPushButton(QObject::tr("Servidores / Oyentes..."), page);
    servers->setAccessibleName(QObject::tr("Servidores y oyentes"));
    QObject::connect(servers, &QPushButton::clicked, page, [=] {
        show_servers_dialog(page, *state, server_config_path);
    });
    row->addWidget(add);
    row->addWidget(edit);
    row->addWidget(del);
    row->addWidget(servers);
    lay->addLayout(row);
    refresh();
    // El estado puede cambiar fuera de esta página (autoconexión al
    // arrancar, caída de ffmpeg o del servidor): refresco cada segundo.
    auto* poll = new QTimer(page);
    QObject::connect(poll, &QTimer::timeout, page,
                     [list, state, is_connected] {
        if (list->count() != state->size()) return;
        const QSignalBlocker blocker(list);
        for (int i = 0; i < state->size(); ++i) {
            auto* it = list->item(i);
            if (!it) continue;
            const bool conn = is_connected(i);
            const QString label = encoder_label(state->at(i).toObject(), conn);
            if (it->text() != label) it->setText(label);
            const Qt::CheckState want = conn ? Qt::Checked : Qt::Unchecked;
            if (it->checkState() != want) it->setCheckState(want);
        }
    });
    poll->start(1000);
    return page;
}

// Plugins VST: arquitectura del DLL (cabecera PE). 32, 64 o 0 con el motivo.
int vst_pe_bits(const QString& path, QString* error) {
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly)) {
        *error = QObject::tr("No se puede abrir el archivo.");
        return 0;
    }
    const QByteArray head = f.read(64);
    if (head.size() < 64 || head[0] != 'M' || head[1] != 'Z') {
        *error = QObject::tr("No es un ejecutable PE de Windows");
        return 0;
    }
    uint32_t offset = 0;
    std::memcpy(&offset, head.constData() + 60, 4);
    if (!f.seek(offset)) {
        *error = QObject::tr("Cabecera PE inválida");
        return 0;
    }
    const QByteArray pe = f.read(6);
    if (pe.size() < 6 || pe[0] != 'P' || pe[1] != 'E' || pe[2] != 0 ||
        pe[3] != 0) {
        *error = QObject::tr("Cabecera PE inválida");
        return 0;
    }
    uint16_t machine = 0;
    std::memcpy(&machine, pe.constData() + 4, 2);
    if (machine == 0x14c) return 32;
    if (machine == 0x8664) return 64;
    *error = QObject::tr("Arquitectura no compatible");
    return 0;
}

// Subpestaña "Plugins" de Plugins VST: lista marcable, Añadir, Eliminar,
// Subir y Bajar sobre el arreglo "plugins". Los parámetros del plugin, el
// estado real y los medidores se ven en la aplicación actual (necesitan el
// puente VST en marcha).
QWidget* make_vst_plugins_page(QWidget* parent, QJsonArray* plugins) {
    auto* page = new QWidget;
    auto* lay = new QVBoxLayout(page);
    auto* list = new QListWidget(page);
    list->setAccessibleName(QObject::tr("Plugins VST registrados"));
    lay->addWidget(list);
    auto refresh = [list, plugins] {
        const int row = list->currentRow();
        const QSignalBlocker blocker(list);
        list->clear();
        for (const QJsonValue& v : *plugins) {
            const QJsonObject p = v.toObject();
            auto* item = new QListWidgetItem(
                QStringLiteral("%1, %2 bits")
                    .arg(QFileInfo(p.value(QStringLiteral("path")).toString())
                             .fileName())
                    .arg(p.value(QStringLiteral("bits")).toInt()));
            item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
            item->setCheckState(p.value(QStringLiteral("enabled")).toBool(false)
                                    ? Qt::Checked : Qt::Unchecked);
            list->addItem(item);
        }
        if (list->count() > 0) {
            list->setCurrentRow(std::max(0, std::min(row, list->count() - 1)));
        }
    };
    QObject::connect(list, &QListWidget::itemChanged, page,
                     [list, plugins](QListWidgetItem* item) {
        const int i = list->row(item);
        if (i < 0 || i >= plugins->size()) return;
        QJsonObject p = plugins->at(i).toObject();
        p[QStringLiteral("enabled")] = item->checkState() == Qt::Checked;
        plugins->replace(i, p);
    });
    auto* row = new QHBoxLayout;
    auto* add = new QPushButton(QObject::tr("Añadir plugin"), page);
    auto* del = new QPushButton(QObject::tr("Eliminar plugin"), page);
    auto* up = new QPushButton(QObject::tr("Subir plugin"), page);
    auto* down = new QPushButton(QObject::tr("Bajar plugin"), page);
    row->addWidget(add);
    row->addWidget(del);
    row->addWidget(up);
    row->addWidget(down);
    QObject::connect(add, &QPushButton::clicked, page, [=] {
        const QString path = QFileDialog::getOpenFileName(
            parent, QObject::tr("Seleccionar plugin VST"), QString(),
            QObject::tr("Plugins (*.dll *.vst3)"));
        if (path.isEmpty()) return;
        QString err;
        const int bits = vst_pe_bits(path, &err);
        if (bits == 0) {
            QMessageBox::warning(parent, QObject::tr("Plugin VST"), err);
            return;
        }
        for (const QJsonValue& v : *plugins) {
            if (QDir::cleanPath(v.toObject().value(QStringLiteral("path"))
                                    .toString())
                    .compare(QDir::cleanPath(path), Qt::CaseInsensitive) == 0) {
                refresh();
                return;
            }
        }
        QJsonObject p;
        p[QStringLiteral("path")] = path;
        p[QStringLiteral("bits")] = bits;
        p[QStringLiteral("enabled")] = false;
        plugins->append(p);
        refresh();
        list->setCurrentRow(list->count() - 1);
    });
    QObject::connect(del, &QPushButton::clicked, page, [=] {
        const int i = list->currentRow();
        if (i < 0 || i >= plugins->size()) return;
        plugins->removeAt(i);
        refresh();
    });
    auto move = [=](int delta) {
        const int i = list->currentRow();
        const int j = i + delta;
        if (i < 0 || i >= plugins->size() || j < 0 || j >= plugins->size()) {
            return;
        }
        const QJsonValue a = plugins->at(i);
        const QJsonValue b = plugins->at(j);
        plugins->replace(i, b);
        plugins->replace(j, a);
        refresh();
        list->setCurrentRow(j);
    };
    QObject::connect(up, &QPushButton::clicked, page, [move] { move(-1); });
    QObject::connect(down, &QPushButton::clicked, page, [move] { move(1); });
    lay->addLayout(row);
    refresh();
    return page;
}

static QString help_manual_text() {
    return QString::fromUtf8(
    R"SRBX(SERVICIOS RADIO BROADCASTER

1.
Reproducción
Tab permite recorrer los controles.
Selecciona una pista en Principal o Auxiliar. Usa Ctrl+1 a Ctrl+0 para la cartuchera de Sintonías.
P reproduce y S detiene el reproductor enfocado.
N avanza en Principal.
Suprimir elimina la pista seleccionada de la lista, no del disco.
O añade archivos al reproductor enfocado.
Ctrl+L añade una pista aleatoria de una carpeta.
Mayús+J anuncia la duración de las pistas marcadas con Espacio.
F5 abre el generador de silencio.
Ctrl+Suprimir vacía la lista enfocada.
Espacio marca pistas.
Q y Mayús+Q gestionan únicamente la cola de prioridad de Principal.

2.
Listas
Lista > Gestionar listas: Ctrl+Mayús+N crea una lista nueva.
Ctrl+Mayús+O abre M3U.
Ctrl+S guarda.
Ctrl+Mayús+S guarda como.
Las acciones afectan al reproductor enfocado y Nuevo y Abrir solicitan guardar cambios pendientes.

Herramientas > Guardar rotaciones permite guardar las pistas de audio de Principal en un archivo ROT, sin cambiar la lista M3U.
Las entradas especiales y archivos no disponibles se omiten previa confirmación.

3.
Audio
Ctrl+O abre Configuración.
Activa los dispositivos de Master 1, Master 2, Monitor 1, Monitor 2 y preescucha según tus necesidades.
Ajusta sus volúmenes independientes.
En Salidas, Enrrutado, selecciona las entradas y efectos de cada salida.
Cada micrófono y línea dispone de volumen y preamplificación manual en dB.
Alt+RePág selecciona la zona de micrófonos y Alt+AvPág la zona de líneas.
Ctrl+Mayús+1 a 0 activa o desactiva la entrada de ese número en la zona elegida (0 es la entrada 10).
El menú Herramientas > Zona de entradas también permite cambiar de zona sin abrir ni cerrar ninguna entrada.
M alterna la atenuación manual.

4.
Emisión y grabación
En Configuración, Encoders, crea o edita una conexión y establece servidor, puerto, credenciales, códec y bitrate.
Elige si recibe procesamiento DSP y VST.
R inicia o detiene la grabación local.

5.
Procesamiento
Configura el DSP general y los efectos de entrada.
En VST añade plugins compatibles y activa el procesamiento.
Selecciona VST por salida en Audio, Salidas, Enrrutado.
Evita ganancias excesivas que produzcan saturación.

6.
Automatización
F2 abre el planificador.
Añade eventos con hora, acción y categoría; selecciona Reproducir Archivo de Audio para emitir audio, ROT o listas M3U; edita o ejecuta manualmente un evento seleccionado.
F3 alterna la pausa del planificador.
H reproduce una locución horaria en segundo plano.
La retransmisión por URL se inicia y detiene mediante eventos del planificador.
Los eventos de retransmisión admiten detección de tonos DTMF o MF.
F4 abre el generador DTMF.

7.
Comandos adicionales
Mayús+P: preescucha.
Ctrl+Mayús+P: ejecutar evento pendiente.
Mayús+T: anunciar pista actual.
Números 1 a 0: reproducir pisadores.
Ctrl+1 a Ctrl+0: ejecutar la sintonía de la página activa.
Ctrl+J abre el gestor de sintonías; Ctrl+K, el de pisadores.
Configuración > Sistema: búsqueda automática de actualizaciones cada 24 horas.
La búsqueda manual sigue disponible.

8.
Ayuda
Consulta el historial de cambios, busca actualizaciones o contacta con radio@serviciosderadio.com.
)SRBX");
}

static QString help_history_text() {
    return QString::fromUtf8(
    R"SRBX(Novedades incorporadas recientemente

- Volumen independiente de Master 1, Master 2, Monitor 1, Monitor 2 y preescucha.
- Selección de procesamiento DSP y VST por encoder.
- Preamplificación manual de micrófonos y líneas.
- Anuncios de estado de casillas de verificación.
- Ajustes de búfer de retransmisión.
- Planificador con edición, categorías y ejecución manual.
- Detección de tonos DTMF y MF.
- Puentes VST de 32 y 64 bits.
- Menú Ayuda al final, historial y contacto por correo.)SRBX");
}

// Estado en vivo de un encoder (F6c): sesión nativa, proceso ffmpeg y los
// dos hilos que mueven el PCM (mezclador -> ffmpeg -> servidor).
struct EncoderRuntime {
    QJsonObject config;
    void* session = nullptr;
    void* queue = nullptr;
    QProcess* ffmpeg = nullptr;
    std::thread feeder;
    std::thread sender;
    std::atomic<bool> connected{false};
    HANDLE stdin_write = nullptr;
    HANDLE stdout_read = nullptr;
    int stdout_fd = -1;
    // Cerrojo de operación (conectar/desconectar/limpiar), como _op_lock.
    std::mutex op_lock;
    // Verdadero si la última desconexión fue manual: la reconexión lo salta.
    std::atomic<bool> manual_disconnect{false};
    // Parámetros fijados al conectar, para los metadatos (títulos).
    bool meta_integrated = false;
    bool meta_shoutcast = false;
    int meta_port = 0;
    QByteArray meta_host, meta_user, meta_password, meta_mount;
    void* meta_iserver = nullptr;
};

// ===== Servidor directo de audio remoto (hito 4b) =====
// Arranque/parada en vivo desde la configuración del shell. Autenticación
// idéntica a la app (usuario habilitado, límite de bitrate y digest PBKDF2)
// y audio Opus a 48 kHz remuestreado desde el bus de mezcla de 44,1 kHz,
// usando las DLL de PyAV que ya trae el instalador (libopus / swresample /
// avutil), localizadas igual que en native_mixer.py.
// ===== Recepción de audio remoto (parte cliente) =====
// Dirección de recepción: "host[:puerto]" u otro esquema "tls://host[:puerto]".
// Puerto por defecto 8765, como en remote_audio.py.
static bool receiver_parse_address(const QString& address, QString* host,
                                   int* port) {
    QString a = address.trimmed();
    const int scheme = a.indexOf(QStringLiteral("://"));
    if (scheme >= 0) a = a.mid(scheme + 3);
    const int slash = a.indexOf(QLatin1Char('/'));
    if (slash >= 0) a = a.left(slash);
    if (a.isEmpty()) return false;
    const int colon = a.lastIndexOf(QLatin1Char(':'));
    if (colon >= 0) {
        bool ok = false;
        const int p = a.mid(colon + 1).toInt(&ok);
        if (!ok || p <= 0 || p > 65535) return false;
        *port = p;
        a = a.left(colon);
    } else {
        *port = 8765;
    }
    if (a.isEmpty()) return false;
    *host = a;
    return true;
}

// Huella SHA-256 configurada: hex con o sin ":", 64 caracteres. Vacío =
// validación normal de certificado.
static bool receiver_normalize_fingerprint(const QString& configured,
                                           QString* hex_out) {
    QString h;
    for (const QChar c : configured) {
        if (c == QLatin1Char(':') || c.isSpace()) continue;
        if (!c.isLetterOrNumber()) return false;
        h.append(c.toLower());
    }
    if (h.isEmpty()) { hex_out->clear(); return true; }
    if (h.size() != 64) return false;
    for (const QChar c : h) {
        if (!(c.isDigit() || (c >= QLatin1Char('a') && c <= QLatin1Char('f'))))
            return false;
    }
    *hex_out = h;
    return true;
}

struct RemoteServerRuntime {
    typedef void* (*OpusCreateFn)(int, int, int, int*);
    typedef void (*OpusDestroyFn)(void*);
    typedef int (*OpusControlFn)(void*, int, ...);
    typedef int (*OpusEncodeFn)(void*, const float*, int, unsigned char*, int);
    typedef void* (*SwrAllocFn)();
    typedef void (*SwrFreeFn)(void**);
    typedef int (*SwrInitFn)(void*);
    typedef int (*AvOptSetFn)(void*, const char*, const char*, int);
    typedef int (*SwrCapacityFn)(void*, int);
    typedef int (*SwrConvertFn)(void*, unsigned char**, int,
                                const unsigned char**, int);

    void* server = nullptr;
    void* queue = nullptr;      // bloques de 1024 frames estéreo float (44100)
    void* resampler = nullptr;  // 44100 -> 48000
    std::thread encode_thread;
    std::atomic<bool> stop{false};
    int port = 0;
    QString users_path;
    struct BridgeRuntime {
        QByteArray key;
        QJsonObject config;
        std::unique_ptr<srb_bridge_sender::Sender> sender;
    };
    std::vector<BridgeRuntime> bridges;

    QLibrary opus_lib, swr_lib, avutil_lib;
    OpusCreateFn opus_create = nullptr;
    OpusDestroyFn opus_destroy = nullptr;
    OpusControlFn opus_ctl = nullptr;
    OpusEncodeFn opus_encode_float = nullptr;
    SwrAllocFn swr_alloc = nullptr;
    SwrFreeFn swr_free = nullptr;
    SwrInitFn swr_init = nullptr;
    AvOptSetFn av_opt_set = nullptr;
    SwrCapacityFn swr_out_samples = nullptr;
    SwrConvertFn swr_convert = nullptr;

    std::mutex codecs_mutex;
    QHash<int, void*> codecs;   // bitrate -> codificador Opus nativo

    ~RemoteServerRuntime() { shutdown(); }

    static QString pyav_library(const QString& name) {
        const QDir app(QCoreApplication::applicationDirPath());
        const QStringList dirs = {app.filePath(QStringLiteral("_internal/av.libs")),
                                  app.filePath(QStringLiteral("av.libs")),
                                  app.filePath(QStringLiteral("_internal")),
                                  app.absolutePath()};
        for (const QString& d : dirs) {
            const QStringList hits = QDir(d).entryList(
                {name + QStringLiteral("-*.dll")}, QDir::Files, QDir::Name);
            if (!hits.isEmpty()) return QDir(d).filePath(hits.first());
        }
        return QString();
    }

    bool load_codecs(QString* error) {
        if (resampler) return true;
        const QString opus_path = pyav_library(QStringLiteral("libopus"));
        const QString swr_path = pyav_library(QStringLiteral("swresample"));
        const QString avutil_path = pyav_library(QStringLiteral("avutil"));
        if (opus_path.isEmpty() || swr_path.isEmpty() || avutil_path.isEmpty()) {
            if (error) *error = QStringLiteral("no se encuentran las bibliotecas libopus/swresample junto al programa");
            return false;
        }
        opus_lib.setFileName(opus_path);
        swr_lib.setFileName(swr_path);
        avutil_lib.setFileName(avutil_path);
        if (!opus_lib.load() || !swr_lib.load() || !avutil_lib.load()) {
            if (error) *error = QStringLiteral("no se pudieron cargar las bibliotecas de audio remoto");
            return false;
        }
        opus_create = (OpusCreateFn)opus_lib.resolve("opus_encoder_create");
        opus_destroy = (OpusDestroyFn)opus_lib.resolve("opus_encoder_destroy");
        opus_ctl = (OpusControlFn)opus_lib.resolve("opus_encoder_ctl");
        opus_encode_float = (OpusEncodeFn)opus_lib.resolve("opus_encode_float");
        swr_alloc = (SwrAllocFn)swr_lib.resolve("swr_alloc");
        swr_free = (SwrFreeFn)swr_lib.resolve("swr_free");
        swr_init = (SwrInitFn)swr_lib.resolve("swr_init");
        swr_out_samples = (SwrCapacityFn)swr_lib.resolve("swr_get_out_samples");
        swr_convert = (SwrConvertFn)swr_lib.resolve("swr_convert");
        av_opt_set = (AvOptSetFn)avutil_lib.resolve("av_opt_set");
        if (!opus_create || !opus_destroy || !opus_ctl || !opus_encode_float ||
            !swr_alloc || !swr_free || !swr_init || !swr_out_samples ||
            !swr_convert || !av_opt_set) {
            if (error) *error = QStringLiteral("las bibliotecas de audio remoto no tienen los símbolos esperados");
            return false;
        }
        resampler = srb_remote_resampler_create(swr_alloc, swr_free, swr_init, av_opt_set,
                                                swr_out_samples, swr_convert, "44100", "48000");
        if (!resampler) {
            if (error) *error = QStringLiteral("no se pudo crear el remuestreador de 44100 a 48000 Hz");
            return false;
        }
        return true;
    }

    // Misma política que RemoteUsers.authorize de la app.
    static int auth_cb(const char* user, const char* password, int bitrate, void* ud) {
        auto* rt = static_cast<RemoteServerRuntime*>(ud);
        const QJsonObject users = remote_users_read(rt->users_path);
        const QJsonObject entry = users.value(QString::fromUtf8(user ? user : "")).toObject();
        if (entry.isEmpty() || !entry.value(QStringLiteral("enabled")).toBool(false)) return 0;
        const int maximum = entry.value(QStringLiteral("maximum")).toInt(256000);
        if (wire_bitrate_cpp(bitrate) > wire_bitrate_cpp(maximum)) return 0;
        const QByteArray salt = QByteArray::fromHex(entry.value(QStringLiteral("salt")).toString().toUtf8());
        const QByteArray expected = QByteArray::fromHex(entry.value(QStringLiteral("digest")).toString().toUtf8());
        if (salt.isEmpty() || expected.isEmpty()) return 0;
        const QByteArray got = remote_user_digest(QString::fromUtf8(password ? password : ""), salt);
        return got == expected ? 1 : 0;
    }

    bool start(const QString& host, int listen_port, const QString& cert,
               const QString& key, const QString& users, QString* error) {
        if (!load_codecs(error)) return false;
        users_path = users;
        queue = srb_bus_queue_create(1024, 512);
        server = srb_ds_create(&RemoteServerRuntime::auth_cb, this);
        if (!queue || !server) {
            if (error) *error = QStringLiteral("no se pudo crear el servidor remoto");
            shutdown();
            return false;
        }
        if (!srb_ds_listen(server, host.toUtf8().constData(), listen_port,
                           cert.toUtf8().constData(), key.toUtf8().constData())) {
            if (error) *error = QStringLiteral("no se pudo abrir el puerto %1 o cargar la identidad TLS").arg(listen_port);
            shutdown();
            return false;
        }
        port = listen_port;
        stop.store(false);
        encode_thread = std::thread([this] { encode_loop(); });
        return true;
    }

    void encode_loop() {
        constexpr int kInFrames = 1024;
        constexpr int kOpusFrame = 960;  // 20 ms a 48000 Hz
        std::vector<float> block((size_t)kInFrames * 2);
        std::vector<float> pending;      // estéreo ya a 48000 Hz
        std::vector<float> conv(4096);
        unsigned char packet[4000];
        while (!stop.load()) {
            const int got = srb_bus_queue_take(queue, block.data(), 200);
            if (got != 1) continue;  // 0: timeout o cola cerrada (lo decide stop)
            const int cap = srb_remote_resampler_capacity(resampler, kInFrames);
            if (cap <= 0) continue;
            if ((int)conv.size() < cap * 2) conv.resize((size_t)cap * 2);
            const int out = srb_remote_resampler_convert(resampler, conv.data(), cap,
                                                         block.data(), kInFrames);
            if (out > 0)
                pending.insert(pending.end(), conv.begin(),
                               conv.begin() + (size_t)out * 2);
            while (pending.size() >= (size_t)kOpusFrame * 2) {
                int rates[64];
                const int n = srb_ds_active(server, rates, 64);
                if (n > 0) {
                    std::lock_guard<std::mutex> lock(codecs_mutex);
                    for (int i = 0; i < n; ++i) {
                        void*& enc = codecs[rates[i]];
                        if (!enc) {
                            enc = srb_remote_opus_create(opus_create, opus_destroy,
                                                         opus_ctl, opus_encode_float,
                                                         2, rates[i]);
                            if (!enc) { codecs.remove(rates[i]); continue; }
                        }
                        const int bytes = srb_remote_opus_encode(enc, pending.data(),
                                                                 packet, (int)sizeof(packet));
                        if (bytes > 0) srb_ds_publish(server, rates[i], packet, bytes);
                    }
                }
                pending.erase(pending.begin(), pending.begin() + (size_t)kOpusFrame * 2);
            }
        }
    }

    void shutdown() {
        stop.store(true);
        if (queue) srb_bus_queue_close(queue);
        // Native origin disconnect wakes bridge carriers before destruction.
        if (server) srb_ds_stop(server);
        bridges.clear();
        if (encode_thread.joinable()) encode_thread.join();
        if (server) { srb_ds_destroy(server); server = nullptr; }
        if (queue) { srb_bus_queue_destroy(queue); queue = nullptr; }
        {
            std::lock_guard<std::mutex> lock(codecs_mutex);
            for (auto it = codecs.begin(); it != codecs.end(); ++it)
                if (it.value()) srb_remote_opus_destroy(it.value());
            codecs.clear();
        }
        if (resampler) { srb_remote_resampler_destroy(resampler); resampler = nullptr; }
    }
};

// ===== Recepción de audio remoto, parte cliente (hito 6a) =====
// Puerto de DirectAudioReceiver (remote_transport.py) + decodificador Opus +
// remuestreador de la app: TLS Schannel contra el servidor remoto, paquetes
// con prefijo de longitud de 2 bytes, Opus 48000 -> 44100 con las DLL de
// PyAV y reproducción por las salidas de monitorización elegidas.
// Los destinos "encoder:<id>" y "recording" quedan fuera por ahora.

struct ReceiverCodecs {
    typedef void* (*OpusDecCreateFn)(int, int, int*);
    typedef int (*OpusDecDecodeFn)(void*, const unsigned char*, int, float*,
                                   int, int);
    typedef void (*OpusDecDestroyFn)(void*);
    typedef void* (*SwrAllocFn)();
    typedef void (*SwrFreeFn)(void**);
    typedef int (*SwrInitFn)(void*);
    typedef int (*AvOptSetFn)(void*, const char*, const char*, int);
    typedef int (*SwrCapacityFn)(void*, int);
    typedef int (*SwrConvertFn)(void*, unsigned char**, int,
                                const unsigned char**, int);

    QLibrary opus_lib, swr_lib, avutil_lib;
    OpusDecCreateFn dec_create = nullptr;
    OpusDecDecodeFn dec_decode = nullptr;
    OpusDecDestroyFn dec_destroy = nullptr;
    SwrAllocFn swr_alloc = nullptr;
    SwrFreeFn swr_free = nullptr;
    SwrInitFn swr_init = nullptr;
    AvOptSetFn av_opt_set = nullptr;
    SwrCapacityFn swr_out_samples = nullptr;
    SwrConvertFn swr_convert = nullptr;
    bool loaded = false;

    bool load(QString* error) {
        if (loaded) return true;
        const QString opus_path =
            RemoteServerRuntime::pyav_library(QStringLiteral("libopus"));
        const QString swr_path =
            RemoteServerRuntime::pyav_library(QStringLiteral("swresample"));
        const QString avutil_path =
            RemoteServerRuntime::pyav_library(QStringLiteral("avutil"));
        if (opus_path.isEmpty() || swr_path.isEmpty() || avutil_path.isEmpty()) {
            if (error) *error = QStringLiteral("no se encuentran las bibliotecas libopus/swresample junto al programa");
            return false;
        }
        opus_lib.setFileName(opus_path);
        swr_lib.setFileName(swr_path);
        avutil_lib.setFileName(avutil_path);
        if (!opus_lib.load() || !swr_lib.load() || !avutil_lib.load()) {
            if (error) *error = QStringLiteral("no se pudieron cargar las bibliotecas de audio remoto");
            return false;
        }
        dec_create = (OpusDecCreateFn)opus_lib.resolve("opus_decoder_create");
        dec_decode = (OpusDecDecodeFn)opus_lib.resolve("opus_decode_float");
        dec_destroy = (OpusDecDestroyFn)opus_lib.resolve("opus_decoder_destroy");
        swr_alloc = (SwrAllocFn)swr_lib.resolve("swr_alloc");
        swr_free = (SwrFreeFn)swr_lib.resolve("swr_free");
        swr_init = (SwrInitFn)swr_lib.resolve("swr_init");
        swr_out_samples = (SwrCapacityFn)swr_lib.resolve("swr_get_out_samples");
        swr_convert = (SwrConvertFn)swr_lib.resolve("swr_convert");
        av_opt_set = (AvOptSetFn)avutil_lib.resolve("av_opt_set");
        if (!dec_create || !dec_decode || !dec_destroy || !swr_alloc ||
            !swr_free || !swr_init || !swr_out_samples || !swr_convert ||
            !av_opt_set) {
            if (error) *error = QStringLiteral("las bibliotecas de audio remoto no tienen los símbolos esperados");
            return false;
        }
        loaded = true;
        return true;
    }

    void* new_resampler() {
        return srb_remote_resampler_create(swr_alloc, swr_free, swr_init,
                                           av_opt_set, swr_out_samples,
                                           swr_convert, "48000", "44100");
    }
};

#ifdef Q_OS_WIN
// Inicio de Winsock una vez por proceso (la DLL de audio ya lo hace al
// cargarse; esto es un seguro para cuando el receptor arranca solo).
static void receiver_wsa_init() {
    static const struct WsaOnce {
        WsaOnce() { WSADATA d; WSAStartup(MAKEWORD(2, 2), &d); }
    } once;
    (void)once;
}

// Socket TLS cliente con Schannel: InitializeSecurityContext en bucle,
// huella SHA-256 opcional y la misma lectura/escritura de paquetes que el
// servidor de direct_server.cpp.
struct ReceiverTls {
    static constexpr std::size_t kMaxPacket = 4000;
    SOCKET s = INVALID_SOCKET;
    CredHandle cred = {};
    bool have_cred = false;
    CtxtHandle ctx = {};
    bool have_ctx = false;
    SecPkgContext_StreamSizes sizes = {};
    std::vector<char> plain;
    std::size_t plain_pos = 0;
    std::vector<char> enc;

    bool send_all(const char* data, std::size_t len) {
        while (len) {
            const int n = send(s, data, static_cast<int>(len), 0);
            if (n <= 0) return false;
            data += n;
            len -= n;
        }
        return true;
    }

    bool recv_encrypted() {
        char buf[16384];
        const int n = recv(s, buf, sizeof(buf), 0);
        if (n <= 0) return false;
        enc.insert(enc.end(), buf, buf + n);
        return true;
    }

    // Conexión TCP con límite de 5 s (create_connection(timeout=5) de la app).
    bool connect_tcp(const QString& host, int port, QString* error) {
        addrinfo hints = {};
        hints.ai_family = AF_UNSPEC;
        hints.ai_socktype = SOCK_STREAM;
        addrinfo* res = nullptr;
        const QByteArray h = host.toUtf8();
        const QByteArray prt = QByteArray::number(port);
        if (getaddrinfo(h.constData(), prt.constData(), &hints, &res) != 0 ||
            !res) {
            if (error) *error = QStringLiteral("dirección no resuelta");
            return false;
        }
        for (addrinfo* ai = res; ai; ai = ai->ai_next) {
            s = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
            if (s == INVALID_SOCKET) continue;
            u_long nb = 1;
            ioctlsocket(s, FIONBIO, &nb);
            bool ok = ::connect(s, ai->ai_addr,
                                static_cast<int>(ai->ai_addrlen)) == 0;
            if (!ok && WSAGetLastError() == WSAEWOULDBLOCK) {
                fd_set wfd;
                FD_ZERO(&wfd);
                FD_SET(s, &wfd);
                timeval tv = {5, 0};
                if (select(0, nullptr, &wfd, nullptr, &tv) > 0) {
                    int soerr = 0;
                    int slen = sizeof(soerr);
                    ok = getsockopt(s, SOL_SOCKET, SO_ERROR,
                                    reinterpret_cast<char*>(&soerr),
                                    &slen) == 0 && soerr == 0;
                }
            }
            if (ok) break;
            closesocket(s);
            s = INVALID_SOCKET;
        }
        freeaddrinfo(res);
        if (s == INVALID_SOCKET) {
            if (error) *error = QStringLiteral("sin conexión con el servidor");
            return false;
        }
        u_long nb = 0;
        ioctlsocket(s, FIONBIO, &nb);
        int tmo = 5000;
        setsockopt(s, SOL_SOCKET, SO_RCVTIMEO,
                   reinterpret_cast<const char*>(&tmo), sizeof(tmo));
        const BOOL nd = TRUE;
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY,
                   reinterpret_cast<const char*>(&nd), sizeof(nd));
        return true;
    }

    bool handshake(const QString& host, bool manual_creds, QString* error) {
        if (AcquireCredentialsHandleA(nullptr, const_cast<LPSTR>(UNISP_NAME_A),
                                      SECPKG_CRED_OUTBOUND, nullptr, nullptr,
                                      nullptr, nullptr, &cred,
                                      nullptr) != 0) {
            if (error) *error = QStringLiteral("TLS no disponible");
            return false;
        }
        have_cred = true;
        DWORD flags = ISC_REQ_STREAM | ISC_REQ_SEQUENCE_DETECT |
                      ISC_REQ_REPLAY_DETECT | ISC_REQ_CONFIDENTIALITY |
                      ISC_REQ_ALLOCATE_MEMORY;
        if (manual_creds) flags |= ISC_REQ_MANUAL_CRED_VALIDATION;
        const QByteArray target = host.toUtf8();
        bool first = true;
        for (;;) {
            SecBuffer in_bufs[2] = {
                {static_cast<ULONG>(enc.size()), SECBUFFER_TOKEN, enc.data()},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc in_desc = {SECBUFFER_VERSION, 2, in_bufs};
            SecBuffer out_buf = {0, SECBUFFER_TOKEN, nullptr};
            SecBufferDesc out_desc = {SECBUFFER_VERSION, 1, &out_buf};
            DWORD attrs = 0;
            TimeStamp expiry;
            SECURITY_STATUS st = InitializeSecurityContextA(
                &cred, have_ctx ? &ctx : nullptr,
                first ? const_cast<char*>(target.constData()) : nullptr,
                flags, 0, SECURITY_NATIVE_DREP,
                first ? nullptr : &in_desc, 0, have_ctx ? nullptr : &ctx,
                &out_desc, &attrs, &expiry);
            have_ctx = true;
            first = false;
            if (in_bufs[1].BufferType == SECBUFFER_EXTRA) {
                enc.erase(enc.begin(),
                          enc.end() - static_cast<long>(in_bufs[1].cbBuffer));
            } else if (st != SEC_E_INCOMPLETE_MESSAGE) {
                enc.clear();
            }
            if (out_buf.pvBuffer) {
                bool ok = true;
                if (out_buf.cbBuffer)
                    ok = send_all(static_cast<const char*>(out_buf.pvBuffer),
                                  out_buf.cbBuffer);
                FreeContextBuffer(out_buf.pvBuffer);
                if (!ok) {
                    if (error) *error = QStringLiteral("conexión cortada en el saludo TLS");
                    return false;
                }
            }
            if (st == SEC_E_OK)
                return QueryContextAttributes(&ctx, SECPKG_ATTR_STREAM_SIZES,
                                              &sizes) == 0;
            if (st == SEC_I_CONTINUE_NEEDED ||
                st == SEC_E_INCOMPLETE_MESSAGE) {
                if (!recv_encrypted()) {
                    if (error) *error = QStringLiteral("conexión cortada en el saludo TLS");
                    return false;
                }
                continue;
            }
            if (error) *error = QStringLiteral("saludo TLS rechazado");
            return false;
        }
    }

    // Huella SHA-256 del certificado del servidor (hex en minúsculas), como
    // la rama CERT_NONE + sha256 de remote_transport.py.
    bool check_fingerprint(const QString& want_hex, QString* error) {
        PCCERT_CONTEXT cert = nullptr;
        if (QueryContextAttributes(&ctx, SECPKG_ATTR_REMOTE_CERT_CONTEXT,
                                   &cert) != 0 ||
            !cert) {
            if (error) *error = QStringLiteral("sin certificado del servidor");
            return false;
        }
        BYTE hash[32];
        DWORD hlen = sizeof(hash);
        const bool ok = CryptHashCertificate(0, CALG_SHA_256, 0,
                                             cert->pbCertEncoded,
                                             cert->cbCertEncoded, hash,
                                             &hlen) &&
                        hlen == sizeof(hash);
        CertFreeCertificateContext(cert);
        if (!ok) {
            if (error) *error = QStringLiteral("no se pudo calcular la huella");
            return false;
        }
        QString got;
        for (const BYTE b : hash)
            got += QStringLiteral("%1").arg(b, 2, 16, QLatin1Char('0'));
        if (got != want_hex) {
            if (error) *error = QStringLiteral("la huella del certificado no coincide");
            return false;
        }
        return true;
    }

    bool decrypt_more() {
        for (;;) {
            SecBuffer bufs[4] = {
                {static_cast<ULONG>(enc.size()), SECBUFFER_DATA, enc.data()},
                {0, SECBUFFER_EMPTY, nullptr},
                {0, SECBUFFER_EMPTY, nullptr},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc desc = {SECBUFFER_VERSION, 4, bufs};
            SECURITY_STATUS st = DecryptMessage(&ctx, &desc, 0, nullptr);
            if (st == SEC_E_INCOMPLETE_MESSAGE) {
                if (!recv_encrypted()) return false;
                continue;
            }
            if (st != SEC_E_OK) return false;
            plain.clear();
            plain_pos = 0;
            std::size_t extra = 0;
            for (const SecBuffer& b : bufs) {
                if (b.BufferType == SECBUFFER_DATA) {
                    const char* p = static_cast<const char*>(b.pvBuffer);
                    plain.insert(plain.end(), p, p + b.cbBuffer);
                } else if (b.BufferType == SECBUFFER_EXTRA) {
                    extra += b.cbBuffer;
                }
            }
            if (extra)
                enc.erase(enc.begin(), enc.end() - static_cast<long>(extra));
            else
                enc.clear();
            return true;
        }
    }

    bool read_exact(char* dst, std::size_t len) {
        while (len) {
            if (plain_pos >= plain.size()) {
                if (!decrypt_more()) return false;
                if (plain.empty()) continue;
            }
            const std::size_t avail = plain.size() - plain_pos;
            const std::size_t take = avail < len ? avail : len;
            std::memcpy(dst, plain.data() + plain_pos, take);
            plain_pos += take;
            dst += take;
            len -= take;
        }
        return true;
    }

    bool send_plain(const char* data, std::size_t len) {
        while (len) {
            const std::size_t chunk = len > sizes.cbMaximumMessage
                                          ? sizes.cbMaximumMessage
                                          : len;
            std::vector<char> buf(sizes.cbHeader + chunk + sizes.cbTrailer);
            std::memcpy(buf.data() + sizes.cbHeader, data, chunk);
            SecBuffer bufs[4] = {
                {sizes.cbHeader, SECBUFFER_STREAM_HEADER, buf.data()},
                {static_cast<ULONG>(chunk), SECBUFFER_DATA,
                 buf.data() + sizes.cbHeader},
                {sizes.cbTrailer, SECBUFFER_STREAM_TRAILER,
                 buf.data() + sizes.cbHeader + chunk},
                {0, SECBUFFER_EMPTY, nullptr},
            };
            SecBufferDesc desc = {SECBUFFER_VERSION, 4, bufs};
            if (EncryptMessage(&ctx, 0, &desc, 0) != 0) return false;
            const std::size_t total =
                bufs[0].cbBuffer + bufs[1].cbBuffer + bufs[2].cbBuffer;
            if (!send_all(buf.data(), total)) return false;
            data += chunk;
            len -= chunk;
        }
        return true;
    }

    bool write_packet(const void* packet, std::size_t len) {
        if (!len || len > kMaxPacket) return false;
        const char header[2] = {static_cast<char>((len >> 8) & 0xff),
                                static_cast<char>(len & 0xff)};
        return send_plain(header, 2) &&
               send_plain(static_cast<const char*>(packet), len);
    }

    bool read_packet(std::vector<char>* out) {
        char header[2];
        if (!read_exact(header, 2)) return false;
        const int len = (static_cast<unsigned char>(header[0]) << 8) |
                        static_cast<unsigned char>(header[1]);
        if (len <= 0 || static_cast<std::size_t>(len) > kMaxPacket)
            return false;
        out->resize(len);
        return read_exact(out->data(), len);
    }

    void close() {
        if (s != INVALID_SOCKET) {
            shutdown(s, SD_BOTH);
            closesocket(s);
            s = INVALID_SOCKET;
        }
        if (have_ctx) {
            DeleteSecurityContext(&ctx);
            have_ctx = false;
        }
        if (have_cred) {
            FreeCredentialsHandle(&cred);
            have_cred = false;
        }
    }
};
#endif  // Q_OS_WIN

struct RemoteReceiverRuntime {
    QString name, host, username, password, fingerprint_hex;
    int port = 8765;
    int bitrate = 128000;
    // Índice de esta recepción como fuente de la cadena de hora (-1: no).
    int clock_index = -1;
    double volume = 1.0;
    ReceiverCodecs* codecs = nullptr;
    // Aviso de estado hacia la ventana (se encola al hilo GUI).
    std::function<void(const QString&)> on_state;

    std::atomic<bool> stop{false};
    std::thread net_thread, play_thread;

    // Cola de jitter acotada: se descartan los bloques más antiguos al
    // superar el búfer configurado.
    std::mutex fifo_mutex;
    std::deque<std::vector<float>> fifo;
    std::size_t fifo_frames = 0;
    std::size_t fifo_cap_frames = 17640;  // 400 ms a 44100 Hz

    std::mutex outs_mutex;
    std::vector<void*> outs;

    // Destinos de monitorización no físicos (encoder:<id>, recording): la
    // ventana lo fija y lo llama push_pcm con el PCM recién llegado.
    std::mutex hook_mutex;
    std::function<void(const float*, std::size_t)> sink_hook;

    void set_sink_hook(std::function<void(const float*, std::size_t)> hook) {
        std::lock_guard<std::mutex> lock(hook_mutex);
        sink_hook = std::move(hook);
    }

    std::mutex session_mutex;
#ifdef Q_OS_WIN
    SOCKET session_socket = INVALID_SOCKET;
#endif

    ~RemoteReceiverRuntime() { shutdown(); }

    void start() {
        stop.store(false);
        net_thread = std::thread([this]() { net_loop(); });
        play_thread = std::thread([this]() { play_loop(); });
    }

    void shutdown() {
        stop.store(true);
        close_session_socket();
        if (net_thread.joinable()) net_thread.join();
        if (play_thread.joinable()) play_thread.join();
        {
            std::lock_guard<std::mutex> lock(outs_mutex);
            for (void* o : outs) srb_audio_output_close(o, 1);
            outs.clear();
        }
        std::lock_guard<std::mutex> lock(fifo_mutex);
        fifo.clear();
        fifo_frames = 0;
    }

    void close_session_socket() {
#ifdef Q_OS_WIN
        std::lock_guard<std::mutex> lock(session_mutex);
        if (session_socket != INVALID_SOCKET) {
            ::shutdown(session_socket, SD_BOTH);
        }
#endif
    }

    void set_state(const QString& state) {
        if (on_state) on_state(state);
    }

    // Bucle de conexión con reintento (RemoteRetryLoop: 1 s inicial, 30 s
    // máximo, como native_mixer.py).
    void net_loop() {
        int backoff_ms = 1000;
        while (!stop.load()) {
            set_state(QStringLiteral("conectando"));
            QString error;
            const bool connected = run_session(&error);
            if (stop.load()) break;
            if (connected) backoff_ms = 1000;
            set_state(error.isEmpty()
                          ? QStringLiteral("desconectada, reintentando")
                          : QStringLiteral("desconectada, %1, reintentando")
                                .arg(error));
            for (int waited = 0; waited < backoff_ms && !stop.load();
                 waited += 100)
                std::this_thread::sleep_for(std::chrono::milliseconds(100));
            backoff_ms = std::min(backoff_ms * 2, 30000);
        }
    }

    // Una conexión completa. Devuelve true si llegó a autenticar (aunque la
    // sesión se cayera después): sirve para reiniciar el reintento.
    bool run_session(QString* error) {
#ifdef Q_OS_WIN
        receiver_wsa_init();
        ReceiverTls tls;
        if (!tls.connect_tcp(host, port, error)) return false;
        {
            std::lock_guard<std::mutex> lock(session_mutex);
            session_socket = tls.s;
        }
        const bool manual = !fingerprint_hex.isEmpty();
        bool ok_step = tls.handshake(host, manual, error);
        if (ok_step && manual)
            ok_step = tls.check_fingerprint(fingerprint_hex, error);
        if (ok_step) {
            QJsonObject creds;
            creds[QStringLiteral("user")] = username;
            creds[QStringLiteral("password")] = password;
            creds[QStringLiteral("bitrate")] = bitrate;
            // Cadena de hora: si esta recepción es la fuente elegida, pedimos
            // los mensajes de hora del principal (request_token de
            // remote_transport.py).
            if (clock_index >= 0)
                creds[QStringLiteral("srb_clock_v1")] = true;
            const QByteArray json =
                QJsonDocument(creds).toJson(QJsonDocument::Compact);
            if (!tls.write_packet(json.constData(),
                                  static_cast<std::size_t>(json.size()))) {
                ok_step = false;
                if (error) *error = QStringLiteral("sin respuesta del servidor");
            }
        }
        std::vector<char> reply;
        if (ok_step &&
            (!tls.read_packet(&reply) ||
             std::string(reply.begin(), reply.end()) != "OK")) {
            ok_step = false;
            if (error) *error = QStringLiteral("autenticación rechazada");
        }
        if (!ok_step) {
            tls.close();
            std::lock_guard<std::mutex> lock(session_mutex);
            session_socket = INVALID_SOCKET;
            return false;
        }
        // Sesión establecida: lectura sin límite (settimeout(None) de la
        // app); stop() desbloquea con shutdown().
        int tmo = 0;
        setsockopt(tls.s, SOL_SOCKET, SO_RCVTIMEO,
                   reinterpret_cast<const char*>(&tmo), sizeof(tmo));
        int opus_err = 0;
        void* dec = codecs && codecs->loaded
                        ? codecs->dec_create(48000, 2, &opus_err)
                        : nullptr;
        void* rs = codecs && codecs->loaded ? codecs->new_resampler() : nullptr;
        if (!dec || !rs) {
            if (error) *error = QStringLiteral("audio remoto no disponible");
            if (dec) codecs->dec_destroy(dec);
            if (rs) srb_remote_resampler_destroy(rs);
            tls.close();
            std::lock_guard<std::mutex> lock(session_mutex);
            session_socket = INVALID_SOCKET;
            return false;
        }
        set_state(QStringLiteral("conectada"));
        // Sesión de la cadena de hora sobre esta conexión, como
        // _receive_audio de remote_transport.py.
        const uint64_t clock_session =
            clock_index >= 0 ? srb_chain_clock_begin(clock_index) : 0;
        std::vector<float> pcm(5760 * 2);
        std::vector<float> conv(8192 * 2);
        while (!stop.load()) {
            std::vector<char> packet;
            if (!tls.read_packet(&packet)) {
                if (!stop.load() && error)
                    *error = QStringLiteral("conexión perdida");
                break;
            }
            if (clock_session &&
                srb_chain_clock_accept(
                    clock_index, clock_session,
                    reinterpret_cast<const uint8_t*>(packet.data()),
                    static_cast<int>(packet.size())))
                continue;  // mensaje de hora: nunca llega al decodificador
            const int frames =
                codecs->dec_decode(dec,
                                   reinterpret_cast<const unsigned char*>(
                                       packet.data()),
                                   static_cast<int>(packet.size()),
                                   pcm.data(), 5760, 0);
            if (frames <= 0) continue;
            const int cap = srb_remote_resampler_capacity(rs, frames);
            if (cap > 0 && static_cast<int>(conv.size()) < cap * 2)
                conv.resize(static_cast<std::size_t>(cap) * 2);
            const int out =
                srb_remote_resampler_convert(rs, conv.data(), cap, pcm.data(),
                                             frames);
            if (out > 0) push_pcm(conv.data(), static_cast<std::size_t>(out));
        }
        if (clock_session)
            srb_chain_clock_disconnect(clock_index, clock_session);
        codecs->dec_destroy(dec);
        srb_remote_resampler_destroy(rs);
        tls.close();
        {
            std::lock_guard<std::mutex> lock(session_mutex);
            session_socket = INVALID_SOCKET;
        }
        return true;
#else
        if (error) *error = QStringLiteral("no disponible en esta plataforma");
        return false;
#endif
    }

    void push_pcm(const float* data, std::size_t frames) {
        {
            std::lock_guard<std::mutex> lock(fifo_mutex);
            while (fifo_frames + frames > fifo_cap_frames && !fifo.empty()) {
                fifo_frames -= fifo.front().size() / 2;
                fifo.pop_front();
            }
            fifo.emplace_back(data, data + frames * 2);
            fifo_frames += frames;
        }
        // Destinos de monitorización encoder:<id> / recording, como el
        // monitor remoto de la app actual (monitor_candidates).
        std::function<void(const float*, std::size_t)> hook;
        {
            std::lock_guard<std::mutex> lock(hook_mutex);
            hook = sink_hook;
        }
        if (hook) hook(data, frames);
    }

    // Hilo de reproducción: bloques de 1024 frames (o silencio) por cada
    // salida abierta; la escritura bloqueante marca el ritmo. Sin salidas,
    // se drena la cola al mismo ritmo para mantenerla acotada.
    void play_loop() {
        std::vector<float> block(1024 * 2, 0.0f);
        while (!stop.load()) {
            std::size_t got = 0;
            {
                std::lock_guard<std::mutex> lock(fifo_mutex);
                while (got < 1024 && !fifo.empty()) {
                    std::vector<float>& head = fifo.front();
                    const std::size_t avail = head.size() / 2;
                    const std::size_t take = std::min(avail, 1024 - got);
                    std::memcpy(block.data() + got * 2, head.data(),
                                take * 2 * sizeof(float));
                    if (take == avail) {
                        fifo.pop_front();
                    } else {
                        head.erase(head.begin(),
                                   head.begin() +
                                       static_cast<long>(take) * 2);
                    }
                    fifo_frames -= take;
                    got += take;
                }
            }
            if (got < 1024)
                std::fill(block.begin() + static_cast<long>(got) * 2,
                          block.end(), 0.0f);
            if (volume != 1.0)
                for (float& f : block) f *= static_cast<float>(volume);
            bool any = false;
            {
                std::lock_guard<std::mutex> lock(outs_mutex);
                for (void* o : outs) {
                    srb_audio_output_write(o, block.data(), 1024);
                    any = true;
                }
            }
            if (!any)
                std::this_thread::sleep_for(std::chrono::milliseconds(23));
        }
    }

    // Cambia las salidas de monitorización (ids PortAudio ya resueltos; -1
    // llega ya convertido al dispositivo por defecto).
    void set_outputs(const QVector<int>& devices) {
        std::lock_guard<std::mutex> lock(outs_mutex);
        for (void* o : outs) srb_audio_output_close(o, 1);
        outs.clear();
        for (const int dev : devices) {
            if (dev < 0) continue;
            char err[256] = {0};
            void* o = srb_audio_output_open(dev, 44100.0, 2, 1024, 0.05, 1,
                                            err, sizeof(err));
            if (!o) continue;
            if (srb_audio_output_start(o, err, sizeof(err)) != 0) {
                outs.push_back(o);
            } else {
                srb_audio_output_close(o, 1);
            }
        }
    }
};

// ── Presentador automático y AutoIntros: gestión ───────────────────────
// Diálogos espejo de presentador_ui.py y del gestor de AutoIntros de la
// app actual (main_app.py), sobre las mismas claves de configuración:
// presenters.rules, presenters.pisadores y autointros.rules.

// Fila "carpeta + botón Buscar carpeta...", como _folder_row de
// presentador_ui.py. Devuelve el campo de texto.
QLineEdit* presenter_folder_row(QWidget* parent, QFormLayout* form,
                                const QString& label,
                                const QString& accessible,
                                const QString& value) {
    auto* row = new QWidget(parent);
    auto* layout = new QHBoxLayout(row);
    layout->setContentsMargins(0, 0, 0, 0);
    auto* edit = new QLineEdit(value, row);
    edit->setAccessibleName(accessible);
    auto* button = new QPushButton(QObject::tr("Buscar carpeta..."), row);
    button->setAccessibleName(QObject::tr("Buscar carpeta: %1").arg(accessible));
    QObject::connect(button, &QPushButton::clicked, parent,
                     [parent, accessible, edit] {
        const QString folder =
            QFileDialog::getExistingDirectory(parent, accessible, edit->text());
        if (!folder.isEmpty()) edit->setText(folder);
    });
    layout->addWidget(edit);
    layout->addWidget(button);
    form->addRow(label, row);
    return edit;
}

// Deslizador de nivel 0-100 %, como _level_slider de presentador_ui.py.
QSlider* presenter_level_slider(QWidget* parent, QFormLayout* form,
                                const QString& accessible, int value) {
    auto* slider = new QSlider(Qt::Horizontal, parent);
    slider->setRange(0, 100);
    slider->setValue(value);
    slider->setAccessibleName(accessible + QObject::tr(", porcentaje"));
    slider->setPageStep(10);
    form->addRow(accessible + QStringLiteral(":"), slider);
    return slider;
}

// Marca las casillas de una lista sin emitir señales (set_check_states).
void presenter_set_check_states(QListWidget* listing,
                                const QVector<bool>& states) {
    listing->blockSignals(true);
    for (int i = 0; i < states.size() && i < listing->count(); ++i) {
        QListWidgetItem* item = listing->item(i);
        item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
        item->setCheckState(states[i] ? Qt::Checked : Qt::Unchecked);
    }
    listing->blockSignals(false);
}

// Una franja horaria: días, inicio (admite varias horas por coma) y fin,
// como _ScheduleDialog de presentador_ui.py.
// Editors use the same JSON as Python and leave the audio/timing rules alone.
QString hourly_exclusion_time(int value) {
    return QTime(value / 60, value % 60).toString(QStringLiteral("HH:mm"));
}

bool edit_hourly_exclusion_times(QWidget* parent, QList<int>& times,
                                 const QSet<int>& allowed) {
    QDialog dialog(parent);
    dialog.setWindowTitle(QObject::tr("Gestionar horarios de la regla"));
    dialog.setAccessibleName(dialog.windowTitle());
    auto working = times;
    auto* layout = new QVBoxLayout(&dialog);
    auto* list = new MarkableList(&dialog);
    list->setAccessibleName(QObject::tr("Horarios de la regla"));
    list->setSelectionMode(QAbstractItemView::ExtendedSelection);
    layout->addWidget(list);
    auto refresh = [&] {
        const int row = list->currentRow();
        list->clear();
        for (int time : working) list->add_marked(hourly_exclusion_time(time));
        if (!working.isEmpty()) list->setCurrentRow(qBound(0, row, int(working.size()) - 1));
    };
    auto edit = [&](int index) {
        if (allowed.isEmpty()) {
            QMessageBox::warning(&dialog, QObject::tr("Horarios"),
                QObject::tr("No hay minutos habilitados para esta regla."));
            return;
        }
        QDialog editor(&dialog);
        editor.setWindowTitle(index < 0 ? QObject::tr("Añadir horario") : QObject::tr("Editar horario"));
        editor.setAccessibleName(editor.windowTitle());
        auto* form = new QFormLayout(&editor);
        auto* hours = new QLineEdit(&editor);
        auto* minutes = new QLineEdit(&editor);
        hours->setAccessibleName(QObject::tr("Hora, de 00 a 23. Separe varias por coma."));
        minutes->setAccessibleName(QObject::tr("Minuto, de 00 a 59. Separe varios por coma."));
        if (index >= 0) {
            const auto current = hourly_exclusion_time(working[index]);
            hours->setText(current.left(2));
            minutes->setText(current.right(2));
        }
        form->addRow(QObject::tr("Hora (dos dígitos):"), hours);
        form->addRow(QObject::tr("Minuto (dos dígitos):"), minutes);
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &editor);
        form->addRow(buttons);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &editor, &QDialog::reject);
        QObject::connect(buttons, &QDialogButtonBox::accepted, &editor, [&] {
            const auto hs = parse_two_digit_list(hours->text(), 0, 23);
            const auto ms = parse_two_digit_list(minutes->text(), 0, 59, allowed);
            if (hs.isEmpty() || ms.isEmpty()) {
                auto valid = allowed.values();
                std::sort(valid.begin(), valid.end());
                QStringList labels;
                for (int m : valid) labels << QStringLiteral("%1").arg(m, 2, 10, QLatin1Char('0'));
                QMessageBox::warning(&editor, QObject::tr("Horarios"),
                    QObject::tr("Escriba horas y minutos con dos dígitos, separados por coma. Minutos habilitados: %1.")
                        .arg(labels.join(QStringLiteral(", "))));
                (hs.isEmpty() ? hours : minutes)->setFocus();
                return;
            }
            auto candidate = working;
            if (index >= 0) candidate.removeAt(index);
            const auto before = candidate.size();
            for (int h : hs) for (int m : ms)
                if (!candidate.contains(h * 60 + m)) candidate.append(h * 60 + m);
            if (candidate.size() == before) {
                QMessageBox::warning(&editor, QObject::tr("Horarios"), QObject::tr("Estos horarios ya existen."));
                return;
            }
            std::sort(candidate.begin(), candidate.end());
            working = candidate;
            editor.accept();
        });
        if (editor.exec() == QDialog::Accepted) refresh();
    };
    auto remove = [&] {
        const auto rows = list->rows_to_act_on();
        for (auto it = rows.crbegin(); it != rows.crend(); ++it) working.removeAt(*it);
        refresh();
    };
    list->on_delete = remove;
    auto* actions = new QHBoxLayout;
    auto button = [&](const QString& label, std::function<void()> fn) {
        auto* action = new QPushButton(label, &dialog);
        action->setAutoDefault(false);
        QObject::connect(action, &QPushButton::clicked, &dialog, std::move(fn));
        actions->addWidget(action);
    };
    button(QObject::tr("Añadir horario..."), [&] { edit(-1); });
    button(QObject::tr("Editar horario..."), [&] { if (list->currentRow() >= 0) edit(list->currentRow()); });
    button(QObject::tr("Eliminar horario"), remove);
    layout->addLayout(actions);
    auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
    layout->addWidget(buttons);
    refresh();
    if (dialog.exec() != QDialog::Accepted) return false;
    times = working;
    return true;
}

bool edit_hourly_exclusions(QWidget* parent, QJsonArray& rules, bool toks,
                            const QSet<int>& allowed) {
    QDialog dialog(parent);
    dialog.setWindowTitle(toks ? QObject::tr("Exclusiones de toks horarios")
                               : QObject::tr("Exclusiones de locuciones automáticas"));
    dialog.setAccessibleName(dialog.windowTitle());
    auto working = rules;
    auto* layout = new QVBoxLayout(&dialog);
    auto* list = new MarkableList(&dialog);
    list->setAccessibleName(QObject::tr("Reglas de exclusión"));
    list->setSelectionMode(QAbstractItemView::ExtendedSelection);
    layout->addWidget(list);
    auto refresh = [&] {
        const int row = list->currentRow();
        list->clear();
        for (const auto& v : working) {
            const auto rule = v.toObject();
            QStringList days, times;
            for (const auto& day : rule.value(QStringLiteral("days")).toArray())
                days << presenter_day_name(day.toInt(-1));
            const auto schedule = srb::exclusion_minutes_of_day(rule, toks);
            for (int t : schedule.mid(0, 8)) times << hourly_exclusion_time(t);
            if (schedule.size() > 8) times << QObject::tr("y %1 más").arg(schedule.size() - 8);
            list->add_marked(QObject::tr("%1, %2. Días: %3. Horarios: %4.")
                .arg(rule.value(QStringLiteral("name")).toString(QObject::tr("Exclusión")),
                     rule.value(QStringLiteral("enabled")).toBool(true) ? QObject::tr("activada") : QObject::tr("desactivada"),
                     days.join(QStringLiteral(", ")), times.join(QStringLiteral(", "))));
        }
        if (!working.isEmpty()) list->setCurrentRow(qBound(0, row, int(working.size()) - 1));
    };
    auto edit = [&](int index) {
        auto rule = index < 0 ? QJsonObject() : working.at(index).toObject();
        auto times = srb::exclusion_minutes_of_day(rule, toks);
        bool times_changed = false;
        QDialog editor(&dialog);
        editor.setWindowTitle(index < 0 ? QObject::tr("Añadir exclusión") : QObject::tr("Editar exclusión"));
        editor.setAccessibleName(editor.windowTitle());
        auto* form = new QFormLayout(&editor);
        auto* name = new QLineEdit(rule.value(QStringLiteral("name")).toString(), &editor);
        name->setAccessibleName(QObject::tr("Nombre de la exclusión"));
        form->addRow(QObject::tr("Nombre:"), name);
        auto* enabled = new QCheckBox(QObject::tr("Activar regla"), &editor);
        enabled->setChecked(rule.value(QStringLiteral("enabled")).toBool(true));
        form->addRow(enabled);
        const auto days = rule.value(QStringLiteral("days")).toArray();
        QList<QCheckBox*> day_boxes;
        for (int day = 0; day < 7; ++day) {
            auto* b = new QCheckBox(presenter_day_name(day), &editor);
            b->setChecked(json_array_contains(days, QJsonValue(day)));
            form->addRow(b);
            day_boxes.append(b);
        }
        auto* schedule = new QPushButton(QObject::tr("Gestionar horarios..."), &editor);
        schedule->setAutoDefault(false);
        QObject::connect(schedule, &QPushButton::clicked, &editor, [&] {
            const auto before = times;
            if (edit_hourly_exclusion_times(&editor, times, allowed) && times != before)
                times_changed = true;
        });
        form->addRow(schedule);
        auto* mode = new QComboBox(&editor);
        const auto superpose = QStringLiteral("Reproducir en superposición");
        const auto disable = QStringLiteral("Desactivar toks horarios");
        mode->addItem(QObject::tr("Reproducir en superposición"), superpose);
        mode->addItem(QObject::tr("Desactivar toks horarios"), disable);
        mode->setCurrentIndex(rule.value(QStringLiteral("mode")).toString() == superpose ? 0 : 1);
        mode->setAccessibleName(QObject::tr("Acción de la exclusión de toks"));
        if (toks) form->addRow(QObject::tr("Acción:"), mode); else mode->hide();
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &editor);
        QObject::connect(buttons, &QDialogButtonBox::accepted, &editor, &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &editor, &QDialog::reject);
        form->addRow(buttons);
        if (editor.exec() != QDialog::Accepted) return;
        const auto label = name->text().trimmed();
        rule[QStringLiteral("name")] = label.isEmpty() ? QObject::tr("Exclusión") : label;
        rule[QStringLiteral("enabled")] = enabled->isChecked();
        QJsonArray picked;
        for (int day = 0; day < day_boxes.size(); ++day) if (day_boxes[day]->isChecked()) picked.append(day);
        rule[QStringLiteral("days")] = picked;
        if (index < 0 || times_changed) {
            rule[QStringLiteral("schedules")] = srb::exclusion_schedules(times);
            rule.remove(QStringLiteral("hours"));
            rule.remove(QStringLiteral("minutes"));
        }
        if (toks) rule[QStringLiteral("mode")] = mode->currentData().toString();
        if (index >= 0) working.replace(index, rule); else working.append(rule);
        refresh();
    };
    auto remove = [&] {
        const auto rows = list->rows_to_act_on();
        for (auto it = rows.crbegin(); it != rows.crend(); ++it) working.removeAt(*it);
        refresh();
    };
    list->on_delete = remove;
    auto* actions = new QHBoxLayout;
    auto button = [&](const QString& label, std::function<void()> fn) {
        auto* action = new QPushButton(label, &dialog);
        action->setAutoDefault(false);
        QObject::connect(action, &QPushButton::clicked, &dialog, std::move(fn));
        actions->addWidget(action);
    };
    button(QObject::tr("Añadir regla..."), [&] { edit(-1); });
    button(QObject::tr("Editar regla..."), [&] { if (list->currentRow() >= 0) edit(list->currentRow()); });
    button(QObject::tr("Eliminar regla"), remove);
    layout->addLayout(actions);
    auto* buttons = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
    QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
    QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
    layout->addWidget(buttons);
    refresh();
    if (dialog.exec() != QDialog::Accepted) return false;
    rules = working;
    return true;
}

class SrbScheduleDialog : public QDialog {
public:
    SrbScheduleDialog(QWidget* parent, const QJsonObject& item)
        : QDialog(parent) {
        setWindowTitle(tr("Franja horaria del locutor"));
        auto* form = new QFormLayout(this);
        for (bool state : {true, false}) {
            auto* button = new QPushButton(
                state ? tr("Marcar todos los días")
                      : tr("Desmarcar todos los días"),
                this);
            connect(button, &QPushButton::clicked, this, [this, state] {
                for (auto* box : days_) box->setChecked(state);
            });
            form->addRow(button);
        }
        const QJsonArray days = item.value(QStringLiteral("days")).toArray();
        for (int i = 0; i < 7; ++i) {
            auto* box = new QCheckBox(presenter_day_name(i), this);
            box->setChecked(json_array_contains(days, QJsonValue(i)));
            form->addRow(box);
            days_.append(box);
        }
        start_ = new QLineEdit(item.value(QStringLiteral("start")).toString(),
                               this);
        start_->setAccessibleName(
            tr("Hora de inicio, formato horas dos puntos minutos. Puede "
               "escribir varias separadas por coma, por ejemplo 08:00,14:00; "
               "todas tendrán la misma duración que la primera"));
        end_ = new QLineEdit(item.value(QStringLiteral("end")).toString(),
                             this);
        end_->setAccessibleName(
            tr("Hora de fin, formato horas dos puntos minutos"));
        form->addRow(tr("Inicio (HH:MM):"), start_);
        form->addRow(tr("Fin (HH:MM):"), end_);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, [this] {
            bool any_day = false;
            for (auto* box : days_) any_day = any_day || box->isChecked();
            if (!any_day) {
                QMessageBox::warning(this, tr("Franja horaria"),
                                     tr("Marca al menos un día."));
                return;
            }
            const QList<int> starts = presenter_starts(start_->text());
            const int end = presenter_hhmm(end_->text());
            if (starts.isEmpty() || end < 0) {
                QMessageBox::warning(
                    this, tr("Franja horaria"),
                    tr("Escribe las horas como HH:MM, por ejemplo 08:30. En "
                       "el inicio puedes escribir varias separadas por coma, "
                       "por ejemplo 08:00,14:00."));
                return;
            }
            if (starts.first() == end) {
                QMessageBox::warning(
                    this, tr("Franja horaria"),
                    tr("El inicio y el fin no pueden ser iguales."));
                return;
            }
            accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        form->addRow(buttons);
    }

    // Una franja por cada inicio; todas con la duración de la primera.
    QJsonArray values() const {
        QJsonArray out;
        const QList<int> starts = presenter_starts(start_->text());
        const int e = presenter_hhmm(end_->text());
        if (starts.isEmpty() || e < 0) return out;
        const int duration = (e - starts.first() + 1440) % 1440;
        QJsonArray days;
        for (int i = 0; i < 7; ++i) {
            if (days_[i]->isChecked()) days.append(i);
        }
        for (const int s : starts) {
            const int end = (s + duration) % 1440;
            QJsonObject item;
            item[QStringLiteral("days")] = days;
            item[QStringLiteral("start")] =
                QStringLiteral("%1:%2")
                    .arg(s / 60, 2, 10, QLatin1Char('0'))
                    .arg(s % 60, 2, 10, QLatin1Char('0'));
            item[QStringLiteral("end")] =
                QStringLiteral("%1:%2")
                    .arg(end / 60, 2, 10, QLatin1Char('0'))
                    .arg(end % 60, 2, 10, QLatin1Char('0'));
            out.append(item);
        }
        return out;
    }

    QJsonObject value() const {
        const QJsonArray all = values();
        return all.isEmpty() ? QJsonObject() : all.first().toObject();
    }

private:
    QVector<QCheckBox*> days_;
    QLineEdit* start_ = nullptr;
    QLineEdit* end_ = nullptr;
};

// Gestor de franjas horarias con lista marcable: Espacio marca, Suprimir
// elimina las marcadas (ScheduleManagerWidget de presentador_ui.py).
class SrbScheduleManager : public QWidget {
public:
    SrbScheduleManager(QWidget* parent, const QJsonArray& schedules,
                       const QString& accessible = tr("Franjas horarias"))
        : QWidget(parent), schedules_(schedules) {
        auto* layout = new QVBoxLayout(this);
        list_ = new MarkableList(this);
        list_->setSelectionMode(QAbstractItemView::ExtendedSelection);
        list_->on_delete = [this] { del(); };
        list_->setAccessibleName(accessible);
        layout->addWidget(list_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      const QString& name,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(name);
            connect(b, &QPushButton::clicked, this,
                    [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir franja..."), tr("Añadir franja horaria"),
                   [this] { add(); });
        add_button(tr("Editar..."), tr("Editar franja horaria"),
                   [this] { edit(); });
        add_button(tr("Eliminar"), tr("Eliminar franja horaria"),
                   [this] { del(); });
        layout->addLayout(row);
        refresh();
    }

    QJsonArray value() const { return schedules_; }

    void refresh() {
        const int row = list_->currentRow();
        list_->clear();
        for (const QJsonValue& v : schedules_) {
            list_->add_marked(presenter_schedule_label(v.toObject()));
        }
        if (!schedules_.isEmpty()) {
            list_->setCurrentRow(
                qBound(0, row, int(schedules_.size()) - 1));
        }
    }

protected:
    QJsonArray schedules_;
    MarkableList* list_ = nullptr;

    virtual void add() {
        QJsonObject item;
        item[QStringLiteral("days")] = QJsonArray{0, 1, 2, 3, 4};
        SrbScheduleDialog dlg(this, item);
        if (dlg.exec() == QDialog::Accepted) {
            for (const QJsonValue& v : dlg.values()) {
                if (!json_array_contains(schedules_, v)) schedules_.append(v);
            }
            refresh();
        }
    }

    virtual void edit() {
        const int row = list_->currentRow();
        if (row < 0 || row >= schedules_.size()) return;
        SrbScheduleDialog dlg(this, schedules_.at(row).toObject());
        if (dlg.exec() == QDialog::Accepted) {
            schedules_.replace(row, dlg.value());
            refresh();
        }
    }

    void del() {
        const QList<int> rows = list_->rows_to_act_on();
        for (int i = rows.size() - 1; i >= 0; --i) {
            if (rows[i] >= 0 && rows[i] < schedules_.size()) {
                schedules_.removeAt(rows[i]);
            }
        }
        if (!rows.isEmpty()) refresh();
    }
};

// Una franja con sus carpetas: días, inicio (admite varias horas por
// coma), fin y la lista de carpetas (_FolderSlotDialog de
// presentador_ui.py).
class SrbFolderSlotDialog : public QDialog {
public:
    SrbFolderSlotDialog(QWidget* parent, const QJsonObject& item)
        : QDialog(parent) {
        setWindowTitle(tr("Franja horaria con carpetas"));
        for (const QJsonValue& v :
             item.value(QStringLiteral("folders")).toArray()) {
            folders_.append(v.toString());
        }
        auto* form = new QFormLayout(this);
        for (bool state : {true, false}) {
            auto* button = new QPushButton(
                state ? tr("Marcar todos los días")
                      : tr("Desmarcar todos los días"),
                this);
            connect(button, &QPushButton::clicked, this, [this, state] {
                for (auto* box : days_) box->setChecked(state);
            });
            form->addRow(button);
        }
        const QJsonArray days = item.value(QStringLiteral("days")).toArray();
        for (int i = 0; i < 7; ++i) {
            auto* box = new QCheckBox(presenter_day_name(i), this);
            box->setChecked(json_array_contains(days, QJsonValue(i)));
            form->addRow(box);
            days_.append(box);
        }
        start_ = new QLineEdit(item.value(QStringLiteral("start")).toString(),
                               this);
        start_->setAccessibleName(
            tr("Hora de inicio, formato horas dos puntos minutos. Puede "
               "escribir varias separadas por coma, por ejemplo 06:00,12:00; "
               "todas tendrán la misma duración y las mismas carpetas"));
        end_ = new QLineEdit(item.value(QStringLiteral("end")).toString(),
                             this);
        end_->setAccessibleName(
            tr("Hora de fin, formato horas dos puntos minutos"));
        form->addRow(tr("Inicio (HH:MM):"), start_);
        form->addRow(tr("Fin (HH:MM):"), end_);
        folder_list_ = new MarkableList(this);
        folder_list_->setAccessibleName(tr("Carpetas de la franja"));
        folder_list_->on_delete = [this] { del_folder(); };
        form->addRow(folder_list_);
        auto* row = new QHBoxLayout;
        auto* add = new QPushButton(tr("Añadir carpeta..."), this);
        add->setAccessibleName(tr("Añadir carpeta a la franja"));
        connect(add, &QPushButton::clicked, this, [this] {
            const QString folder = QFileDialog::getExistingDirectory(
                this, tr("Carpeta de la franja"),
                folders_.isEmpty() ? QString() : folders_.last());
            if (!folder.isEmpty() && !folders_.contains(folder)) {
                folders_.append(folder);
                refresh_folders();
            }
        });
        auto* del = new QPushButton(tr("Eliminar carpeta"), this);
        del->setAccessibleName(tr("Eliminar las carpetas marcadas"));
        connect(del, &QPushButton::clicked, this,
                [this] { del_folder(); });
        row->addWidget(add);
        row->addWidget(del);
        form->addRow(row);
        refresh_folders();
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, [this] {
            bool any_day = false;
            for (auto* box : days_) any_day = any_day || box->isChecked();
            if (!any_day) {
                QMessageBox::warning(this, tr("Franja horaria"),
                                     tr("Marca al menos un día."));
                return;
            }
            const QList<int> starts = presenter_starts(start_->text());
            const int end = presenter_hhmm(end_->text());
            if (starts.isEmpty() || end < 0) {
                QMessageBox::warning(
                    this, tr("Franja horaria"),
                    tr("Escribe las horas como HH:MM, por ejemplo 08:30. En "
                       "el inicio puedes escribir varias separadas por coma, "
                       "por ejemplo 06:00,12:00."));
                return;
            }
            if (starts.first() == end) {
                QMessageBox::warning(
                    this, tr("Franja horaria"),
                    tr("El inicio y el fin no pueden ser iguales."));
                return;
            }
            if (folders_.isEmpty()) {
                QMessageBox::warning(this, tr("Franja horaria"),
                                     tr("Añade al menos una carpeta."));
                return;
            }
            accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        form->addRow(buttons);
    }

    // Una franja por cada inicio; misma duración y mismas carpetas.
    QJsonArray values() const {
        QJsonArray out;
        const QList<int> starts = presenter_starts(start_->text());
        const int e = presenter_hhmm(end_->text());
        if (starts.isEmpty() || e < 0) return out;
        const int duration = (e - starts.first() + 1440) % 1440;
        QJsonArray days;
        for (int i = 0; i < 7; ++i) {
            if (days_[i]->isChecked()) days.append(i);
        }
        QJsonArray folders;
        for (const QString& f : folders_) folders.append(f);
        for (const int s : starts) {
            const int end = (s + duration) % 1440;
            QJsonObject item;
            item[QStringLiteral("days")] = days;
            item[QStringLiteral("start")] =
                QStringLiteral("%1:%2")
                    .arg(s / 60, 2, 10, QLatin1Char('0'))
                    .arg(s % 60, 2, 10, QLatin1Char('0'));
            item[QStringLiteral("end")] =
                QStringLiteral("%1:%2")
                    .arg(end / 60, 2, 10, QLatin1Char('0'))
                    .arg(end % 60, 2, 10, QLatin1Char('0'));
            item[QStringLiteral("folders")] = folders;
            out.append(item);
        }
        return out;
    }

    QJsonObject value() const {
        const QJsonArray all = values();
        return all.isEmpty() ? QJsonObject() : all.first().toObject();
    }

private:
    void refresh_folders() {
        folder_list_->clear();
        for (const QString& f : folders_) folder_list_->add_marked(f);
        if (!folders_.isEmpty()) folder_list_->setCurrentRow(0);
    }

    void del_folder() {
        const QList<int> rows = folder_list_->rows_to_act_on();
        for (int i = rows.size() - 1; i >= 0; --i) {
            if (rows[i] >= 0 && rows[i] < folders_.size()) {
                folders_.removeAt(rows[i]);
            }
        }
        if (!rows.isEmpty()) refresh_folders();
    }

    QVector<QCheckBox*> days_;
    QLineEdit* start_ = nullptr;
    QLineEdit* end_ = nullptr;
    MarkableList* folder_list_ = nullptr;
    QStringList folders_;
};

// Gestor de franjas con carpetas de un apartado de mensajes
// (FolderSlotsDialog de presentador_ui.py).
class SrbFolderSlotsDialog : public QDialog {
public:
    SrbFolderSlotsDialog(QWidget* parent, const QJsonArray& franjas,
                         const QString& title)
        : QDialog(parent), slots_(franjas) {
        setWindowTitle(title);
        resize(560, 360);
        auto* layout = new QVBoxLayout(this);
        auto* note = new QLabel(
            tr("Cuando el locutor actúa se usa la primera franja activa a "
               "esa hora y se elige un audio de sus carpetas. Si la franja "
               "no tiene audio, suena la carpeta principal del apartado."),
            this);
        note->setWordWrap(true);
        layout->addWidget(note);
        list_ = new MarkableList(this);
        list_->setSelectionMode(QAbstractItemView::ExtendedSelection);
        list_->on_delete = [this] { del(); };
        list_->setAccessibleName(tr("Franjas horarias con carpetas"));
        layout->addWidget(list_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      const QString& name,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(name);
            connect(b, &QPushButton::clicked, this, [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir franja..."),
                   tr("Añadir franja horaria con carpetas"), [this] { add(); });
        add_button(tr("Editar..."), tr("Editar franja horaria con carpetas"),
                   [this] { edit(); });
        add_button(tr("Eliminar"), tr("Eliminar franja horaria con carpetas"),
                   [this] { del(); });
        layout->addLayout(row);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
        refresh();
    }

    QJsonArray value() const { return slots_; }

private:
    void refresh() {
        const int row = list_->currentRow();
        list_->clear();
        for (const QJsonValue& v : slots_) {
            list_->add_marked(presenter_slot_label(v.toObject()));
        }
        if (!slots_.isEmpty()) {
            list_->setCurrentRow(qBound(0, row, int(slots_.size()) - 1));
        }
    }

    void add() {
        QJsonObject item;
        item[QStringLiteral("days")] = QJsonArray{0, 1, 2, 3, 4, 5, 6};
        item[QStringLiteral("start")] = QStringLiteral("06:00");
        item[QStringLiteral("end")] = QStringLiteral("12:00");
        item[QStringLiteral("folders")] = QJsonArray{};
        SrbFolderSlotDialog dlg(this, item);
        if (dlg.exec() == QDialog::Accepted) {
            for (const QJsonValue& v : dlg.values()) {
                if (!json_array_contains(slots_, v)) slots_.append(v);
            }
            refresh();
        }
    }

    void edit() {
        const int row = list_->currentRow();
        if (row < 0 || row >= slots_.size()) return;
        SrbFolderSlotDialog dlg(this, slots_.at(row).toObject());
        if (dlg.exec() == QDialog::Accepted) {
            slots_.replace(row, dlg.value());
            refresh();
        }
    }

    void del() {
        const QList<int> rows = list_->rows_to_act_on();
        for (int i = rows.size() - 1; i >= 0; --i) {
            if (rows[i] >= 0 && rows[i] < slots_.size()) {
                slots_.removeAt(rows[i]);
            }
        }
        if (!rows.isEmpty()) refresh();
    }

    QJsonArray slots_;
    MarkableList* list_ = nullptr;
};

// Una pestaña con una lista marcable de carpetas y sus botones
// (_FolderListPage de presentador_ui.py).
class SrbFolderListPage : public QWidget {
public:
    SrbFolderListPage(QWidget* parent, const QString& title,
                      const QStringList& folders)
        : QWidget(parent), folders_(folders), title_(title) {
        auto* layout = new QVBoxLayout(this);
        list_ = new MarkableList(this);
        list_->setAccessibleName(title);
        list_->on_delete = [this] { del(); };
        layout->addWidget(list_);
        auto* row = new QHBoxLayout;
        auto* add = new QPushButton(tr("Añadir carpeta..."), this);
        add->setAccessibleName(tr("Añadir carpeta: %1").arg(title));
        connect(add, &QPushButton::clicked, this, [this] {
            const QString folder = QFileDialog::getExistingDirectory(
                this, title_, folders_.isEmpty() ? QString() : folders_.last());
            if (!folder.isEmpty() && !folders_.contains(folder)) {
                folders_.append(folder);
                refresh();
            }
        });
        auto* del_btn = new QPushButton(tr("Eliminar carpeta"), this);
        del_btn->setAccessibleName(
            tr("Eliminar las carpetas marcadas: %1").arg(title));
        connect(del_btn, &QPushButton::clicked, this, [this] { del(); });
        row->addWidget(add);
        row->addWidget(del_btn);
        layout->addLayout(row);
        refresh();
    }

    QStringList folders() const { return folders_; }

private:
    void refresh() {
        list_->clear();
        for (const QString& f : folders_) list_->add_marked(f);
        if (!folders_.isEmpty()) list_->setCurrentRow(0);
    }

    void del() {
        const QList<int> rows = list_->rows_to_act_on();
        for (int i = rows.size() - 1; i >= 0; --i) {
            if (rows[i] >= 0 && rows[i] < folders_.size()) {
                folders_.removeAt(rows[i]);
            }
        }
        if (!rows.isEmpty()) refresh();
    }

    QStringList folders_;
    QString title_;
    MarkableList* list_ = nullptr;
};

// Perfil enlazado a una franja del locutor: carpetas propias por apartado
// de mensajes y carpetas de referencia para la música del tramo
// (_SlotProfileDialog de presentador_ui.py).
class SrbSlotProfileDialog : public QDialog {
public:
    SrbSlotProfileDialog(QWidget* parent, const QJsonObject& item)
        : QDialog(parent) {
        setWindowTitle(tr("Perfil de la franja %1")
                           .arg(presenter_schedule_label(item)));
        resize(560, 420);
        const QJsonObject profile =
            item.value(QStringLiteral("profile")).toObject();
        auto* layout = new QVBoxLayout(this);
        auto* note = new QLabel(
            tr("Lo que dejes vacío funciona como hasta ahora. Las carpetas "
               "de un apartado tienen prioridad sobre sus franjas propias; "
               "si tampoco tienen audio, suena la carpeta principal. "
               "La música de referencia se usa solo para comparar con la canción que eligió la lista."),
            this);
        note->setWordWrap(true);
        layout->addWidget(note);
        tabs_ = new QTabWidget(this);
        tabs_->setAccessibleName(tr("Apartados del perfil de la franja"));
        layout->addWidget(tabs_);
        const QJsonObject sections =
            profile.value(QStringLiteral("sections")).toObject();
        for (const auto& spec :
             {std::pair<const char*, const char*>{
                  "interactive", "Mensajes interactivos"},
              {"shift_intro", "Intro de turno"},
              {"pause_call", "Ida a pausa"},
              {"pause_return", "Vuelta de pausa"},
              {"farewell", "Despedida"}}) {
            QStringList folders;
            for (const QJsonValue& v :
                 sections.value(QLatin1String(spec.first))
                     .toObject()
                     .value(QStringLiteral("folders"))
                     .toArray()) {
                folders.append(v.toString());
            }
            auto* page = new SrbFolderListPage(
                tabs_, tr("Carpetas de %1 de esta franja")
                           .arg(QString::fromUtf8(spec.second).toLower()),
                folders);
            tabs_->addTab(page, QString::fromUtf8(spec.second));
            pages_.append({QLatin1String(spec.first), page});
        }
        QStringList music;
        for (const QJsonValue& f : profile.value(QStringLiteral("music_folders")).toArray()) {
            if (f.isString()) music.append(f.toString());
        }
        reference_music_ = new SrbFolderListPage(tabs_,
            tr("Carpetas de referencia musical de la franja"), music);
        tabs_->addTab(reference_music_, tr("Música de referencia"));
        if (profile.contains(QStringLiteral("music_shuffle"))) {
            legacy_music_.insert(QStringLiteral("music_shuffle"),
                                 profile.value(QStringLiteral("music_shuffle")));
        }
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
    }

    QJsonObject value() const {
        QJsonObject sections;
        for (const auto& p : pages_) {
            const QStringList folders = p.page->folders();
            if (!folders.isEmpty()) {
                QJsonArray array;
                for (const QString& f : folders) array.append(f);
                QJsonObject entry;
                entry[QStringLiteral("folders")] = array;
                sections[p.kind] = entry;
            }
        }
        QJsonObject profile = legacy_music_;
        profile[QStringLiteral("sections")] = sections;
        QJsonArray music;
        for (const QString& f : reference_music_->folders()) music.append(f);
        profile[QStringLiteral("music_folders")] = music;
        return profile;
    }

private:
    struct SectionPage {
        QString kind;
        SrbFolderListPage* page;
    };
    QTabWidget* tabs_ = nullptr;
    QVector<SectionPage> pages_;
    QJsonObject legacy_music_;
    SrbFolderListPage* reference_music_ = nullptr;
};

// Configuración de un locutor (PresenterRuleDialog de presentador_ui.py).
class SrbPresenterRuleDialog : public QDialog {
public:
    SrbPresenterRuleDialog(QWidget* parent, const QJsonObject& raw)
        : QDialog(parent), rule_(raw) {
        setWindowTitle(tr("Configurar locutor"));
        resize(560, 520);
        auto* layout = new QVBoxLayout(this);
        auto* top = new QFormLayout;
        name_ = new QLineEdit(rule_.value(QStringLiteral("name")).toString(),
                              this);
        name_->setAccessibleName(tr("Nombre del locutor"));
        top->addRow(tr("Nombre del locutor:"), name_);
        enabled_ = new QCheckBox(tr("Locutor activo"), this);
        enabled_->setChecked(
            rule_.value(QStringLiteral("enabled")).toBool(true));
        top->addRow(enabled_);
        layout->addLayout(top);
        tabs_ = new QTabWidget(this);
        tabs_->setAccessibleName(tr("Apartados del locutor"));
        layout->addWidget(tabs_);
        build_songs();
        build_schedules();
        build_message_page(&int_, tr("Mensajes interactivos"),
                           QStringLiteral("interactive"), true, true, false,
                           QString());
        build_message_page(&shift_, tr("Intro de turno"),
                           QStringLiteral("shift_intro"), true, false, false,
                           QString());
        build_message_page(&call_, tr("Vamos a la pausa comercial"),
                           QStringLiteral("pause_call"), false, false, true,
                           QString());
        build_message_page(
            &ret_, tr("Vuelta de la pausa"), QStringLiteral("pause_return"),
            false, false, false,
            tr("Suena al inicio de cada media hora (:00 y :30) dentro del "
               "horario, salvo si es inicio de turno."));
        build_message_page(
            &bye_, tr("Despedida"), QStringLiteral("farewell"), false, false,
            false,
            tr("Suena en la última pausa antes de desactivar al locutor."));
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, [this] {
            if (name_->text().trimmed().isEmpty()) {
                QMessageBox::warning(
                    this, tr("Locutor"),
                    tr("Escribe un nombre identificativo para el locutor."));
                return;
            }
            accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
    }

    QJsonObject value() const {
        QJsonObject r = rule_;
        r[QStringLiteral("name")] = name_->text().trimmed();
        r[QStringLiteral("enabled")] = enabled_->isChecked();
        r[QStringLiteral("schedules")] = schedules_;
        QJsonObject songs;
        songs[QStringLiteral("folder")] = songs_folder_->text().trimmed();
        songs[QStringLiteral("own_folder")] = songs_own_->text().trimmed();
        songs[QStringLiteral("level")] = songs_level_->value();
        songs[QStringLiteral("exclude_music_events")] =
            songs_exclude_->isChecked();
        songs[QStringLiteral("every")] = songs_every_->value();
        songs[QStringLiteral("down_ms")] = songs_down_->value();
        songs[QStringLiteral("up_ms")] = songs_up_->value();
        r[QStringLiteral("songs")] = songs;
        r[QStringLiteral("interactive")] = message_value(int_, true, true, false);
        r[QStringLiteral("shift_intro")] = message_value(shift_, true, false, false);
        r[QStringLiteral("pause_call")] = message_value(call_, false, false, true);
        r[QStringLiteral("pause_return")] = message_value(ret_, false, false, false);
        r[QStringLiteral("farewell")] = message_value(bye_, false, false, false);
        return r;
    }

private:
    // Un apartado de mensajes: carpeta, fondos, nivel y franjas con
    // carpetas; opcionalmente "al azar", "cada N canciones" o el minuto.
    struct MessagePage {
        QLineEdit* folder = nullptr;
        QLineEdit* backgrounds = nullptr;
        QCheckBox* random = nullptr;
        QSpinBox* every = nullptr;
        QSpinBox* minute = nullptr;
        QSlider* level = nullptr;
        QJsonArray franjas;
    };

    QJsonObject section(const QString& key) const {
        return rule_.value(key).toObject();
    }

    void build_songs() {
        auto* page = new QWidget;
        auto* form = new QFormLayout(page);
        tabs_->addTab(page, tr("Presentación de canciones"));
        const QJsonObject s = section(QStringLiteral("songs"));
        songs_folder_ = presenter_folder_row(
            page, form, tr("Carpeta de locuciones del locutor:"),
            tr("Carpeta de locuciones del locutor"),
            s.value(QStringLiteral("folder")).toString());
        songs_own_ = presenter_folder_row(
            page, form, tr("Carpeta de música:"), tr("Carpeta de música"),
            s.value(QStringLiteral("own_folder")).toString());
        songs_level_ = presenter_level_slider(
            page, form, tr("Nivel de la música mientras habla el locutor"),
            s.value(QStringLiteral("level")).toInt(30));
        songs_down_ = new QSpinBox(page);
        songs_down_->setRange(0, 10000);
        songs_down_->setSuffix(tr(" ms"));
        songs_down_->setValue(s.value(QStringLiteral("down_ms")).toInt(1000));
        songs_down_->setAccessibleName(
            tr("Duración de la bajada de la música al empezar la locución, "
               "en milisegundos"));
        form->addRow(tr("Duración de la bajada de la música:"), songs_down_);
        songs_up_ = new QSpinBox(page);
        songs_up_->setRange(0, 10000);
        songs_up_->setSuffix(tr(" ms"));
        songs_up_->setValue(s.value(QStringLiteral("up_ms")).toInt(2000));
        songs_up_->setAccessibleName(
            tr("Duración de la subida de la música al terminar la locución, "
               "en milisegundos"));
        form->addRow(tr("Duración de la subida de la música:"), songs_up_);
        songs_every_ = new QSpinBox(page);
        songs_every_->setRange(1, 100);
        songs_every_->setValue(s.value(QStringLiteral("every")).toInt(1));
        songs_every_->setAccessibleName(
            tr("Cada cuántas canciones presenta el locutor. 1 es todas, 2 "
               "una de cada dos"));
        form->addRow(tr("Cada cuántas canciones presenta (1 = todas):"),
                     songs_every_);
        songs_exclude_ = new QCheckBox(
            tr("No actuar cuando suena un evento con música, aunque "
               "coincida el nombre"),
            page);
        songs_exclude_->setChecked(
            s.value(QStringLiteral("exclude_music_events")).toBool(true));
        form->addRow(songs_exclude_);
        auto* note = new QLabel(
            tr("La locución debe llamarse igual que la canción. Si falta, "
               "suena la canción sola."),
            page);
        note->setWordWrap(true);
        form->addRow(note);
    }

    void build_schedules() {
        auto* page = new QWidget;
        auto* layout = new QVBoxLayout(page);
        tabs_->addTab(page, tr("Horarios"));
        schedules_ = rule_.value(QStringLiteral("schedules")).toArray();
        schedule_list_ = new MarkableList(page);
        schedule_list_->setSelectionMode(QAbstractItemView::ExtendedSelection);
        schedule_list_->on_delete = [this] { del_schedule(); };
        schedule_list_->setAccessibleName(tr("Franjas horarias del locutor"));
        layout->addWidget(schedule_list_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      const QString& name,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(name);
            connect(b, &QPushButton::clicked, this, [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir franja..."), tr("Añadir franja horaria"),
                   [this] {
                       QJsonObject item;
                       item[QStringLiteral("days")] =
                           QJsonArray{0, 1, 2, 3, 4};
                       SrbScheduleDialog dlg(this, item);
                       if (dlg.exec() == QDialog::Accepted) {
                           for (const QJsonValue& v : dlg.values()) {
                               if (!json_array_contains(schedules_, v)) {
                                   schedules_.append(v);
                               }
                           }
                           refresh_schedules();
                       }
                   });
        add_button(tr("Editar..."), tr("Editar franja horaria"), [this] {
            const int row = schedule_list_->currentRow();
            if (row < 0 || row >= schedules_.size()) return;
            SrbScheduleDialog dlg(this, schedules_.at(row).toObject());
            if (dlg.exec() == QDialog::Accepted) {
                schedules_.replace(row, dlg.value());
                refresh_schedules();
            }
        });
        add_button(tr("Perfil de la franja..."),
                   tr("Editar el perfil de la franja seleccionada: carpetas "
                      "de mensajes y música propias"),
                   [this] {
                       const int row = schedule_list_->currentRow();
                       if (row < 0 || row >= schedules_.size()) return;
                       QJsonObject item = schedules_.at(row).toObject();
                       SrbSlotProfileDialog dlg(this, item);
                       if (dlg.exec() == QDialog::Accepted) {
                           item[QStringLiteral("profile")] = dlg.value();
                           schedules_.replace(row, item);
                           refresh_schedules();
                       }
                   });
        add_button(tr("Eliminar"), tr("Eliminar franja horaria"),
                   [this] { del_schedule(); });
        layout->addLayout(row);
        refresh_schedules();
    }

    void refresh_schedules() {
        const int row = schedule_list_->currentRow();
        schedule_list_->clear();
        for (const QJsonValue& v : schedules_) {
            schedule_list_->add_marked(presenter_schedule_label(v.toObject()));
        }
        if (!schedules_.isEmpty()) {
            schedule_list_->setCurrentRow(
                qBound(0, row, int(schedules_.size()) - 1));
        }
    }

    void del_schedule() {
        const QList<int> rows = schedule_list_->rows_to_act_on();
        for (int i = rows.size() - 1; i >= 0; --i) {
            if (rows[i] >= 0 && rows[i] < schedules_.size()) {
                schedules_.removeAt(rows[i]);
            }
        }
        if (!rows.isEmpty()) refresh_schedules();
    }

    void build_message_page(MessagePage* page, const QString& title,
                            const QString& kind, bool with_random,
                            bool with_every, bool with_minute,
                            const QString& note_text) {
        auto* widget = new QWidget;
        auto* form = new QFormLayout(widget);
        tabs_->addTab(widget, title);
        const QJsonObject s = section(kind);
        if (with_minute) {
            page->minute = new QSpinBox(widget);
            page->minute->setRange(0, 59);
            page->minute->setValue(
                s.value(QStringLiteral("minute")).toInt(0));
            page->minute->setAccessibleName(
                tr("Minuto de la pausa publicitaria. El aviso suena dos "
                   "minutos antes"));
            form->addRow(
                tr("Minuto de la pausa (el aviso suena 2 minutos antes):"),
                page->minute);
        }
        page->folder = presenter_folder_row(
            widget, form, folder_label(kind),
            folder_accessible(kind),
            s.value(QStringLiteral("folder")).toString());
        page->backgrounds = presenter_folder_row(
            widget, form, tr("Carpeta de fondos musicales:"),
            backgrounds_accessible(kind),
            s.value(QStringLiteral("backgrounds")).toString());
        if (with_every) {
            page->every = new QSpinBox(widget);
            page->every->setRange(1, 100);
            page->every->setValue(
                s.value(QStringLiteral("every")).toInt(4));
            page->every->setAccessibleName(
                tr("Cada cuántas canciones suena un mensaje"));
            form->addRow(tr("Cada cuántas canciones:"), page->every);
        }
        if (with_random) {
            page->random = new QCheckBox(random_label(kind), widget);
            page->random->setChecked(
                s.value(QStringLiteral("random")).toBool(true));
            form->addRow(page->random);
        }
        page->level = presenter_level_slider(
            widget, form, level_accessible(kind),
            s.value(QStringLiteral("level")).toInt(30));
        page->franjas = s.value(QStringLiteral("slots")).toArray();
        auto* slots_button =
            new QPushButton(tr("Carpetas por franja horaria..."), widget);
        slots_button->setAccessibleName(
            tr("Gestionar carpetas por franja horaria de %1").arg(title));
        connect(slots_button, &QPushButton::clicked, this, [this, page, title] {
            SrbFolderSlotsDialog dlg(this, page->franjas,
                                     tr("Carpetas por franja horaria: %1")
                                         .arg(title));
            if (dlg.exec() == QDialog::Accepted) page->franjas = dlg.value();
        });
        form->addRow(slots_button);
        if (!note_text.isEmpty()) {
            auto* note = new QLabel(note_text, widget);
            note->setWordWrap(true);
            form->addRow(note);
        }
    }

    QJsonObject message_value(const MessagePage& page, bool with_random,
                              bool with_every, bool with_minute) const {
        QJsonObject out;
        if (with_minute && page.minute) {
            out[QStringLiteral("minute")] = page.minute->value();
        }
        out[QStringLiteral("folder")] = page.folder->text().trimmed();
        out[QStringLiteral("backgrounds")] =
            page.backgrounds->text().trimmed();
        if (with_every && page.every) {
            out[QStringLiteral("every")] = page.every->value();
        }
        if (with_random && page.random) {
            out[QStringLiteral("random")] = page.random->isChecked();
        }
        out[QStringLiteral("level")] = page.level->value();
        out[QStringLiteral("slots")] = page.franjas;
        return out;
    }

    static QString folder_label(const QString& kind) {
        if (kind == QLatin1String("interactive"))
            return tr("Carpeta de mensajes del locutor:");
        if (kind == QLatin1String("shift_intro"))
            return tr("Carpeta de saludos:");
        if (kind == QLatin1String("pause_call"))
            return tr("Carpeta de avisos:");
        if (kind == QLatin1String("pause_return"))
            return tr("Carpeta de mensajes de vuelta:");
        return tr("Carpeta de despedidas:");
    }

    static QString folder_accessible(const QString& kind) {
        if (kind == QLatin1String("interactive"))
            return tr("Carpeta de mensajes interactivos");
        if (kind == QLatin1String("shift_intro"))
            return tr("Carpeta de saludos de intro de turno");
        if (kind == QLatin1String("pause_call"))
            return tr("Carpeta de avisos de pausa comercial");
        if (kind == QLatin1String("pause_return"))
            return tr("Carpeta de mensajes de vuelta de la pausa");
        return tr("Carpeta de despedidas");
    }

    static QString backgrounds_accessible(const QString& kind) {
        if (kind == QLatin1String("interactive"))
            return tr("Carpeta de fondos musicales de los mensajes");
        if (kind == QLatin1String("shift_intro"))
            return tr("Carpeta de fondos musicales de la intro de turno");
        if (kind == QLatin1String("pause_call"))
            return tr("Carpeta de fondos musicales del aviso de pausa");
        if (kind == QLatin1String("pause_return"))
            return tr("Carpeta de fondos musicales de la vuelta de la pausa");
        return tr("Carpeta de fondos musicales de la despedida");
    }

    static QString random_label(const QString& kind) {
        if (kind == QLatin1String("shift_intro"))
            return tr("Elegir el fondo al azar");
        return tr("Elegir el mensaje al azar");
    }

    static QString level_accessible(const QString& kind) {
        if (kind == QLatin1String("interactive"))
            return tr("Nivel de la música durante el mensaje");
        if (kind == QLatin1String("shift_intro"))
            return tr("Nivel de la música durante la intro de turno");
        if (kind == QLatin1String("pause_call"))
            return tr("Nivel de la música durante el aviso de pausa");
        if (kind == QLatin1String("pause_return"))
            return tr("Nivel de la música durante la vuelta de la pausa");
        return tr("Nivel de la música durante la despedida");
    }

    QJsonObject rule_;
    QLineEdit* name_ = nullptr;
    QCheckBox* enabled_ = nullptr;
    QTabWidget* tabs_ = nullptr;
    QLineEdit* songs_folder_ = nullptr;
    QLineEdit* songs_own_ = nullptr;
    QSlider* songs_level_ = nullptr;
    QSpinBox* songs_down_ = nullptr;
    QSpinBox* songs_up_ = nullptr;
    QSpinBox* songs_every_ = nullptr;
    QCheckBox* songs_exclude_ = nullptr;
    MarkableList* schedule_list_ = nullptr;
    QJsonArray schedules_;
    MessagePage int_, shift_, call_, ret_, bye_;
};

// Gestor de locutores: Espacio activa o desactiva el seleccionado
// (PresenterManagerPanel de presentador_ui.py, como diálogo).
class SrbPresenterManagerDialog : public QDialog {
public:
    SrbPresenterManagerDialog(QWidget* parent, const QJsonArray& rules)
        : QDialog(parent), rules_(rules) {
        setWindowTitle(tr("Presentador automático"));
        resize(520, 380);
        auto* layout = new QVBoxLayout(this);
        listing_ = new QListWidget(this);
        listing_->setAccessibleName(tr("Locutores"));
        listing_->setAccessibleDescription(
            tr("Pulsa espacio para activar o desactivar el locutor "
               "seleccionado"));
        listing_->installEventFilter(this);
        connect(listing_, &QListWidget::itemChanged, this,
                [this](QListWidgetItem* item) {
                    const int row = listing_->row(item);
                    if (row < 0 || row >= rules_.size()) return;
                    const bool checked = item->checkState() == Qt::Checked;
                    QJsonObject r = rules_.at(row).toObject();
                    if (checked != r.value(QStringLiteral("enabled")).toBool(true)) {
                        listing_->setCurrentRow(row);
                        toggle();
                    }
                });
        layout->addWidget(listing_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      const QString& name,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(name);
            connect(b, &QPushButton::clicked, this, [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir locutor..."), tr("Añadir locutor"), [this] {
            SrbPresenterRuleDialog dlg(this, QJsonObject());
            if (dlg.exec() == QDialog::Accepted) {
                rules_.append(dlg.value());
                refresh();
                listing_->setCurrentRow(int(rules_.size()) - 1);
            }
        });
        add_button(tr("Editar..."), tr("Editar locutor"), [this] {
            const int row = listing_->currentRow();
            if (row < 0 || row >= rules_.size()) return;
            SrbPresenterRuleDialog dlg(this, rules_.at(row).toObject());
            if (dlg.exec() == QDialog::Accepted) {
                rules_.replace(row, dlg.value());
                refresh();
            }
        });
        add_button(tr("Eliminar"), tr("Eliminar locutor"), [this] {
            const int row = listing_->currentRow();
            if (row < 0 || row >= rules_.size()) return;
            const QString name = rules_.at(row).toObject()
                .value(QStringLiteral("name")).toString();
            if (QMessageBox::question(this, tr("Eliminar locutor"),
                                      tr("¿Eliminar %1?").arg(name),
                                      QMessageBox::Yes | QMessageBox::No,
                                      QMessageBox::No) == QMessageBox::Yes) {
                rules_.removeAt(row);
                refresh();
            }
        });
        layout->addLayout(row);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
        refresh();
    }

    QJsonArray value() const { return rules_; }

protected:
    bool eventFilter(QObject* obj, QEvent* event) override {
        if (obj == listing_ && event->type() == QEvent::KeyPress &&
            static_cast<QKeyEvent*>(event)->key() == Qt::Key_Space) {
            toggle();
            return true;
        }
        return QDialog::eventFilter(obj, event);
    }

private:
    static QString label(const QJsonObject& rule) {
        const bool on = rule.value(QStringLiteral("enabled")).toBool(true);
        return (on ? QStringLiteral("[ACTIVO] ")
                   : QStringLiteral("[DESACTIVADO] ")) +
               rule.value(QStringLiteral("name")).toString();
    }

    void refresh() {
        const int row = listing_->currentRow();
        listing_->clear();
        for (const QJsonValue& v : rules_) listing_->addItem(label(v.toObject()));
        QVector<bool> states;
        for (const QJsonValue& v : rules_) {
            states.append(v.toObject()
                              .value(QStringLiteral("enabled"))
                              .toBool(true));
        }
        presenter_set_check_states(listing_, states);
        if (!rules_.isEmpty()) {
            listing_->setCurrentRow(qBound(0, row, int(rules_.size()) - 1));
        }
    }

    void toggle() {
        const int row = listing_->currentRow();
        if (row < 0 || row >= rules_.size()) return;
        QJsonObject r = rules_.at(row).toObject();
        r[QStringLiteral("enabled")] =
            !r.value(QStringLiteral("enabled")).toBool(true);
        rules_.replace(row, r);
        refresh();
        listing_->setCurrentRow(row);
    }

    QJsonArray rules_;
    QListWidget* listing_ = nullptr;
};

// Pisador automático (_AutoPisadorDialog de presentador_ui.py).
class SrbAutoPisadorDialog : public QDialog {
public:
    SrbAutoPisadorDialog(QWidget* parent, const QJsonObject& raw)
        : QDialog(parent) {
        setWindowTitle(tr("Pisador automático"));
        resize(520, 520);
        auto* layout = new QVBoxLayout(this);
        auto* form = new QFormLayout;
        layout->addLayout(form);
        name_ = new QLineEdit(raw.value(QStringLiteral("name")).toString(),
                              this);
        name_->setAccessibleName(tr("Nombre del perfil de pisadores"));
        form->addRow(tr("Nombre:"), name_);
        enabled_ = new QCheckBox(tr("Perfil activo"), this);
        enabled_->setChecked(raw.value(QStringLiteral("enabled")).toBool(true));
        form->addRow(enabled_);
        folder_ = presenter_folder_row(
            this, form, tr("Carpeta de pisadores:"),
            tr("Carpeta de pisadores"),
            raw.value(QStringLiteral("folder")).toString());
        every_ = new QSpinBox(this);
        every_->setRange(1, 240);
        every_->setValue(raw.value(QStringLiteral("every_minutes")).toInt(10));
        every_->setAccessibleName(tr("Cada cuántos minutos suena un pisador"));
        form->addRow(tr("Cada cuántos minutos suena uno:"), every_);
        random_ = new QCheckBox(
            tr("Elegir el pisador al azar (si no, en orden)"), this);
        random_->setChecked(raw.value(QStringLiteral("random")).toBool(true));
        form->addRow(random_);
        volume_ = presenter_level_slider(this, form, tr("Volumen del pisador"),
                                         raw.value(QStringLiteral("volume"))
                                             .toInt(100));
        music_ = presenter_level_slider(
            this, form, tr("Nivel de la música mientras suena el pisador"),
            raw.value(QStringLiteral("music")).toInt(30));
        auto* note = new QLabel(
            tr("Suena sobre la música cuando hay algo sonando en el aire. "
               "Sin ninguna franja horaria, el perfil no actúa nunca."),
            this);
        note->setWordWrap(true);
        form->addRow(note);
        schedules_ = new SrbScheduleManager(
            this, raw.value(QStringLiteral("schedules")).toArray(),
            tr("Franjas horarias del perfil de pisadores"));
        layout->addWidget(schedules_);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, [this] {
            if (name_->text().trimmed().isEmpty()) {
                QMessageBox::warning(this, tr("Pisador automático"),
                                     tr("Escribe un nombre para el perfil."));
                return;
            }
            accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
    }

    QJsonObject value() const {
        QJsonObject item;
        item[QStringLiteral("name")] = name_->text().trimmed();
        item[QStringLiteral("enabled")] = enabled_->isChecked();
        item[QStringLiteral("folder")] = folder_->text().trimmed();
        item[QStringLiteral("schedules")] = schedules_->value();
        item[QStringLiteral("every_minutes")] = every_->value();
        item[QStringLiteral("random")] = random_->isChecked();
        item[QStringLiteral("volume")] = volume_->value();
        item[QStringLiteral("music")] = music_->value();
        return item;
    }

private:
    QLineEdit* name_ = nullptr;
    QCheckBox* enabled_ = nullptr;
    QLineEdit* folder_ = nullptr;
    QSpinBox* every_ = nullptr;
    QCheckBox* random_ = nullptr;
    QSlider* volume_ = nullptr;
    QSlider* music_ = nullptr;
    SrbScheduleManager* schedules_ = nullptr;
};

// Gestor de pisadores automáticos: Espacio activa o desactiva el perfil
// (AutoPisadoresPanel de presentador_ui.py, como diálogo).
class SrbAutoPisadoresDialog : public QDialog {
public:
    SrbAutoPisadoresDialog(QWidget* parent, const QJsonArray& profiles)
        : QDialog(parent), profiles_(profiles) {
        setWindowTitle(tr("Pisadores automáticos"));
        resize(520, 380);
        auto* layout = new QVBoxLayout(this);
        listing_ = new QListWidget(this);
        listing_->setAccessibleName(tr("Perfiles de pisadores automáticos"));
        listing_->setAccessibleDescription(
            tr("Pulsa espacio para activar o desactivar el perfil "
               "seleccionado"));
        listing_->installEventFilter(this);
        connect(listing_, &QListWidget::itemChanged, this,
                [this](QListWidgetItem* item) {
                    const int row = listing_->row(item);
                    if (row < 0 || row >= profiles_.size()) return;
                    const bool checked = item->checkState() == Qt::Checked;
                    QJsonObject p = profiles_.at(row).toObject();
                    if (checked != p.value(QStringLiteral("enabled")).toBool(true)) {
                        listing_->setCurrentRow(row);
                        toggle();
                    }
                });
        layout->addWidget(listing_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      const QString& name,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(name);
            connect(b, &QPushButton::clicked, this, [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir perfil..."), tr("Añadir perfil de pisadores"),
                   [this] {
                       SrbAutoPisadorDialog dlg(this, QJsonObject());
                       if (dlg.exec() == QDialog::Accepted) {
                           profiles_.append(dlg.value());
                           refresh();
                           listing_->setCurrentRow(int(profiles_.size()) - 1);
                       }
                   });
        add_button(tr("Editar..."), tr("Editar perfil de pisadores"), [this] {
            const int row = listing_->currentRow();
            if (row < 0 || row >= profiles_.size()) return;
            SrbAutoPisadorDialog dlg(this, profiles_.at(row).toObject());
            if (dlg.exec() == QDialog::Accepted) {
                profiles_.replace(row, dlg.value());
                refresh();
            }
        });
        add_button(tr("Eliminar"), tr("Eliminar perfil de pisadores"), [this] {
            const int row = listing_->currentRow();
            if (row < 0 || row >= profiles_.size()) return;
            const QString name = profiles_.at(row).toObject()
                .value(QStringLiteral("name")).toString();
            if (QMessageBox::question(this, tr("Eliminar perfil"),
                                      tr("¿Eliminar %1?").arg(name),
                                      QMessageBox::Yes | QMessageBox::No,
                                      QMessageBox::No) == QMessageBox::Yes) {
                profiles_.removeAt(row);
                refresh();
            }
        });
        layout->addLayout(row);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
        refresh();
    }

    QJsonArray value() const { return profiles_; }

protected:
    bool eventFilter(QObject* obj, QEvent* event) override {
        if (obj == listing_ && event->type() == QEvent::KeyPress &&
            static_cast<QKeyEvent*>(event)->key() == Qt::Key_Space) {
            toggle();
            return true;
        }
        return QDialog::eventFilter(obj, event);
    }

private:
    static QString label(const QJsonObject& item) {
        const bool on = item.value(QStringLiteral("enabled")).toBool(true);
        QString text = (on ? QStringLiteral("[ACTIVO] ")
                           : QStringLiteral("[DESACTIVADO] ")) +
                       item.value(QStringLiteral("name")).toString() +
                       QObject::tr(" - cada %1 min")
                           .arg(item.value(QStringLiteral("every_minutes"))
                                    .toInt(10));
        if (item.value(QStringLiteral("schedules")).toArray().isEmpty()) {
            text += QObject::tr(" - sin franjas, no actúa");
        }
        return text;
    }

    void refresh() {
        const int row = listing_->currentRow();
        listing_->clear();
        for (const QJsonValue& v : profiles_) listing_->addItem(label(v.toObject()));
        QVector<bool> states;
        for (const QJsonValue& v : profiles_) {
            states.append(v.toObject()
                              .value(QStringLiteral("enabled"))
                              .toBool(true));
        }
        presenter_set_check_states(listing_, states);
        if (!profiles_.isEmpty()) {
            listing_->setCurrentRow(qBound(0, row, int(profiles_.size()) - 1));
        }
    }

    void toggle() {
        const int row = listing_->currentRow();
        if (row < 0 || row >= profiles_.size()) return;
        QJsonObject p = profiles_.at(row).toObject();
        p[QStringLiteral("enabled")] =
            !p.value(QStringLiteral("enabled")).toBool(true);
        profiles_.replace(row, p);
        refresh();
        listing_->setCurrentRow(row);
    }

    QJsonArray profiles_;
    QListWidget* listing_ = nullptr;
};

// Gestor de AutoIntros (_intro_rules_dialog de main_app.py).
class SrbAutoIntroDialog : public QDialog {
public:
    SrbAutoIntroDialog(QWidget* parent, const QJsonArray& rules)
        : QDialog(parent), rules_(rules) {
        setWindowTitle(tr("Gestor de AutoIntros"));
        resize(560, 420);
        auto* layout = new QVBoxLayout(this);
        listing_ = new QListWidget(this);
        listing_->setAccessibleName(tr("Perfiles de AutoIntros"));
        layout->addWidget(listing_);
        auto* row = new QHBoxLayout;
        auto add_button = [this, row](const QString& text,
                                      std::function<void()> fn) {
            auto* b = new QPushButton(text, this);
            b->setAccessibleName(text);
            connect(b, &QPushButton::clicked, this, [fn](bool) { fn(); });
            row->addWidget(b);
        };
        add_button(tr("Añadir"), [this] { edit(-1); });
        add_button(tr("Editar"), [this] {
            if (listing_->currentRow() >= 0) edit(listing_->currentRow());
        });
        add_button(tr("Eliminar"), [this] {
            const int row = listing_->currentRow();
            if (row < 0 || row >= rules_.size()) return;
            if (QMessageBox::question(this, tr("Eliminar AutoIntro"),
                                      tr("¿Eliminar este perfil?"),
                                      QMessageBox::Yes | QMessageBox::No,
                                      QMessageBox::No) == QMessageBox::Yes) {
                rules_.removeAt(row);
                refresh();
            }
        });
        layout->addLayout(row);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            this);
        connect(buttons, &QDialogButtonBox::accepted, this, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, this, &QDialog::reject);
        layout->addWidget(buttons);
        refresh();
    }

    QJsonArray value() const { return rules_; }

private:
    static QString label(const QJsonObject& rule) {
        return rule.value(QStringLiteral("name")).toString() +
               QStringLiteral(" - ") +
               rule.value(QStringLiteral("music")).toString() +
               (rule.value(QStringLiteral("enabled")).toBool(true)
                    ? QStringLiteral(" - Activo")
                    : QStringLiteral(" - Inactivo"));
    }

    void refresh() {
        listing_->clear();
        for (const QJsonValue& v : rules_) listing_->addItem(label(v.toObject()));
    }

    // Subdiálogo de un perfil, como el interno de _intro_rules_dialog.
    void edit(int index) {
        const QJsonObject old =
            index >= 0 ? rules_.at(index).toObject() : QJsonObject();
        QDialog sub(this);
        sub.setWindowTitle(tr("Configuración de AutoIntro"));
        auto* form = new QFormLayout(&sub);
        auto* name = new QLineEdit(old.value(QStringLiteral("name")).toString(),
                                   &sub);
        name->setAccessibleName(tr("Nombre"));
        form->addRow(tr("Nombre"), name);
        auto* music = presenter_folder_row(
            &sub, form, tr("Carpeta musical"), tr("Carpeta musical"),
            old.value(QStringLiteral("music")).toString());
        auto* folder = presenter_folder_row(
            &sub, form, tr("Carpeta de AutoIntros"),
            tr("Carpeta de AutoIntros"),
            old.value(QStringLiteral("folder")).toString());
        auto* enabled = new QCheckBox(tr("Activar perfil"), &sub);
        enabled->setChecked(old.value(QStringLiteral("enabled")).toBool(true));
        form->addRow(enabled);
        form->addRow(new QLabel(
            tr("Horarios del perfil. Sin ninguna franja, el perfil no actúa "
               "nunca. Para todas las horas, una franja de todos los días de "
               "00:00 a 23:59."),
            &sub));
        auto* schedules = new SrbScheduleManager(
            &sub, old.value(QStringLiteral("schedules")).toArray(),
            tr("Franjas horarias del perfil de AutoIntro"));
        form->addRow(schedules);
        auto* recursive = new QCheckBox(tr("Incluir subcarpetas"), &sub);
        recursive->setChecked(
            old.value(QStringLiteral("recursive")).toBool(true));
        form->addRow(recursive);
        auto* volume = new QSpinBox(&sub);
        volume->setRange(0, 100);
        volume->setValue(old.value(QStringLiteral("volume")).toInt(80));
        volume->setAccessibleName(tr("Volumen (%)"));
        form->addRow(tr("Volumen (%)"), volume);
        auto* chance = new QSpinBox(&sub);
        chance->setRange(0, 100);
        chance->setValue(old.value(QStringLiteral("chance")).toInt(100));
        chance->setAccessibleName(tr("Probabilidad (%)"));
        form->addRow(tr("Probabilidad (%)"), chance);
        auto* delay = new QDoubleSpinBox(&sub);
        delay->setRange(0, 30);
        delay->setValue(old.value(QStringLiteral("delay")).toDouble(0));
        delay->setAccessibleName(tr("Retraso (segundos)"));
        form->addRow(tr("Retraso (segundos)"), delay);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal,
            &sub);
        connect(buttons, &QDialogButtonBox::accepted, &sub, [&] {
            if (name->text().trimmed().isEmpty() ||
                !QFileInfo(music->text().trimmed()).isDir() ||
                !QFileInfo(folder->text().trimmed()).isDir()) {
                QMessageBox::warning(
                    &sub, tr("AutoIntros"),
                    tr("Introduzca un nombre y dos carpetas válidas."));
                return;
            }
            sub.accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, &sub, &QDialog::reject);
        form->addRow(buttons);
        if (sub.exec() != QDialog::Accepted) return;
        QJsonObject rule;
        rule[QStringLiteral("name")] = name->text().trimmed();
        rule[QStringLiteral("music")] = music->text().trimmed();
        rule[QStringLiteral("folder")] = folder->text().trimmed();
        rule[QStringLiteral("enabled")] = enabled->isChecked();
        rule[QStringLiteral("schedules")] = schedules->value();
        rule[QStringLiteral("recursive")] = recursive->isChecked();
        rule[QStringLiteral("volume")] = volume->value();
        rule[QStringLiteral("chance")] = chance->value();
        rule[QStringLiteral("delay")] = delay->value();
        if (index < 0) {
            rules_.append(rule);
        } else {
            rules_.replace(index, rule);
        }
        refresh();
        listing_->setCurrentRow(index >= 0 ? index : int(rules_.size()) - 1);
    }

    QJsonArray rules_;
    QListWidget* listing_ = nullptr;
};

// Configuración de una retransmisión por URL tomada del evento, como la
// app actual (latencia y detector de silencio por evento).
struct RelayConfig {
    QString url;
    int latency_ms = 600;
    bool silence_enabled = false;
    int silence_threshold = -45;
    int silence_seconds = 5;
    int devs[4] = {-1, -1, -1, -1};
    double vols[4] = {1.0, 1.0, 1.0, 1.0};
    // Tonos de desconexión y conexión (DTMF o MF grave), como la app actual.
    bool dtmf_enabled = false;
    bool tone_mf = false;
    QString dtmf_code = QStringLiteral("*");
    int mf_d_hz = 50;
    int mf_d_seconds = 2;
    QString tone_action = QStringLiteral("Ejecutar eventos pendientes");
    bool connection_enabled = false;
    bool connection_mf = false;
    QString connection_code = QStringLiteral("#");
    int mf_c_hz = 25;
    int mf_c_seconds = 2;
    int connection_wait_min = 5;
};

// Detector de tonos en streaming para la retransmisión (DTMF o MF grave),
// como DTMFDetector y LowMFSequenceDetector de la app actual, sobre las
// primitivas nativas de mixer.cpp.
class RelayToneDetector {
public:
    static constexpr double kPi = 3.14159265358979323846;

    static std::unique_ptr<RelayToneDetector> dtmf(const QString& code) {
        auto det = std::unique_ptr<RelayToneDetector>(new RelayToneDetector);
        const double sr = 44100.0;
        det->n_ = int(sr * 0.04);
        det->hop_ = det->n_ / 2;
        det->make_window();
        static const double freqs[8] = {697, 770, 852, 941,
                                        1209, 1336, 1477, 1633};
        det->make_bank(std::vector<double>(freqs, freqs + 8));
        det->required_ = std::max(
            1, int(std::ceil((0.040 - det->n_ / sr) / (det->hop_ / sr))) + 1);
        det->max_gap_ = std::max(1, int(3.0 * sr / det->hop_));
        det->threshold_ = std::pow(10.0, -60.0 / 10.0);
        static const char* keys = "123A456B789C*0#D";
        const QString upper = code.toUpper();
        for (const QChar& c : upper) {
            const char* p = std::strchr(keys, c.toLatin1());
            if (p && *p) det->target_.push_back(int(p - keys));
        }
        det->prefix_.resize(det->target_.size());
        if (!det->target_.empty()) {
            srb_dtmf_prefix_build(det->target_.data(), det->prefix_.data(),
                                  det->target_.size());
        }
        return det;
    }
    static std::unique_ptr<RelayToneDetector> low_mf(double freq,
                                                     double duration_s) {
        auto det = std::unique_ptr<RelayToneDetector>(new RelayToneDetector);
        const double sr = 44100.0;
        det->mf_ = true;
        det->freqs_ = {freq};
        det->n_ = int(sr * std::min(duration_s, std::max(1.0, 5.0 / freq)));
        det->hop_ = std::max(1, int(sr) / 10);
        det->duration_ = std::max(duration_s, det->n_ / sr);
        det->threshold_ = std::pow(10.0, -50.0 / 10.0);
        det->dt_ = det->hop_ / sr;
        det->minimum_ = std::max(det->dt_, det->duration_ - det->n_ / sr);
        det->make_window();
        det->make_bank(det->freqs_);
        return det;
    }
    void reset() {
        acc_.clear();
        seq_pos_ = 0;
        debounce_[0] = -1; debounce_[1] = 0;
        debounce_[2] = -1; debounce_[3] = 0;
        for (int i = 0; i < 4; ++i) mf_state_[i] = 0;
        mf_state_[4] = -1;
    }
    // true al detectar la secuencia en el bloque estéreo dado.
    bool process(const float* stereo, std::size_t frames) {
        const std::size_t ch =
            srb_tone_loudest_channel_f32(stereo, frames, 2);
        const std::size_t old = acc_.size();
        acc_.resize(old + frames);
        for (std::size_t i = 0; i < frames; ++i) {
            acc_[old + i] = stereo[2 * i + ch];
        }
        bool matched = false;
        std::vector<float> w(static_cast<std::size_t>(n_));
        std::vector<double> p(bins_);
        while (acc_.size() >= std::size_t(n_)) {
            const double energy = srb_tone_prepare_f32(
                acc_.data(), window_.data(), w.data(), std::size_t(n_));
            const double total =
                srb_tone_energy_f32(w.data(), std::size_t(n_)) * n_;
            srb_tone_power_f32(p.data(), w.data(), real_.data(), imag_.data(),
                               std::size_t(n_), bins_);
            if (!mf_) {
                const int key =
                    srb_dtmf_key(p.data(), energy, threshold_, total);
                const int flags =
                    srb_dtmf_debounce(key, required_, max_gap_, debounce_);
                if (!target_.empty() &&
                    srb_dtmf_sequence_step(target_.data(), prefix_.data(),
                                           target_.size(), &seq_pos_, key,
                                           flags)) {
                    matched = true;
                }
            } else {
                const int index = srb_low_mf_key(p.data(), bins_, energy,
                                                 threshold_, total);
                const double key =
                    index >= 0 ? freqs_[std::size_t(index)] : -1.0;
                if (srb_low_mf_step(key, freqs_.data(), freqs_.size(), dt_,
                                    gap_, duration_, minimum_, mf_state_)) {
                    matched = true;
                }
            }
            acc_.erase(acc_.begin(), acc_.begin() + hop_);
        }
        return matched;
    }
private:
    void make_window() {
        window_.resize(std::size_t(n_));
        for (int i = 0; i < n_; ++i) {
            window_[std::size_t(i)] =
                float(0.5 - 0.5 * std::cos(2.0 * kPi * i / (n_ - 1)));
        }
    }
    void make_bank(const std::vector<double>& freqs) {
        bins_ = freqs.size();
        real_.resize(bins_ * std::size_t(n_));
        imag_.resize(bins_ * std::size_t(n_));
        for (std::size_t k = 0; k < bins_; ++k) {
            for (int t = 0; t < n_; ++t) {
                const double phase = 2.0 * kPi * freqs[k] * t / 44100.0;
                real_[k * std::size_t(n_) + std::size_t(t)] = std::cos(phase);
                imag_[k * std::size_t(n_) + std::size_t(t)] = -std::sin(phase);
            }
        }
    }
    int n_ = 0;
    int hop_ = 0;
    bool mf_ = false;
    double threshold_ = 0.0;
    std::vector<float> window_;
    std::vector<double> real_, imag_;
    std::size_t bins_ = 0;
    std::vector<float> acc_;
    // DTMF: secuencia objetivo, tabla de prefijos y antirrebote.
    std::vector<int> target_;
    std::vector<std::size_t> prefix_;
    std::size_t seq_pos_ = 0;
    int debounce_[4] = {-1, 0, -1, 0};
    int required_ = 1;
    int max_gap_ = 150;
    // MF grave: frecuencias con tiempos de duración y hueco.
    std::vector<double> freqs_;
    double mf_state_[5] = {0, 0, 0, 0, -1};
    double dt_ = 0.1;
    double gap_ = 5.0;
    double duration_ = 2.0;
    double minimum_ = 0.1;
};

class ShellWindow;

#ifdef Q_OS_WIN
// Filtro de mensajes Win32 para los menús nativos (hito 5); el cuerpo va
// tras ShellWindow porque usa su método privado.
class Win32MenuFilter : public QAbstractNativeEventFilter {
public:
    explicit Win32MenuFilter(ShellWindow* w) : w_(w) {}
    bool nativeEventFilter(const QByteArray& type, void* message,
                           qintptr* result) override;
private:
    ShellWindow* w_;
};
#endif  // Q_OS_WIN

class ShellWindow : public QMainWindow {
    friend class Win32MenuFilter;
public:
    explicit ShellWindow(const QString& config_path, bool isolated_trial = false)
        : session_(srb_session_create()), config_path_(config_path),
          isolated_trial_(isolated_trial) {
        net_ = new QNetworkAccessManager(this);
        setWindowFlag(Qt::WindowMinimizeButtonHint, false);
        setWindowTitle(isolated_trial_
            ? tr("Servicios Radio Broadcaster - Ensayo aislado")
            : tr("Servicios Radio Broadcaster - Nueva interfaz en pruebas"));
        resize(1180, 800);
        setAccessibleName(tr("Ventana principal de Servicios Radio Broadcaster"));
        setAccessibleDescription(tr(
            "Esqueleto de la nueva interfaz en C++. Los menús muestran la "
            "estructura definitiva; las funciones se irán activando por fases."));

        create_menus();
        create_central();
        statusBar()->showMessage(tr("Listo"));
        statusBar()->setAccessibleName(tr("Barra de estado"));

        // Reproducción (F6a): decks C++ y atajos como la app actual
        // (Intro/P reproduce el deck con foco, S detiene, N siguiente de
        // Principal), salvo al escribir.
        for (auto& slot : slots_) slot.player = srb_deck_create();
        deck_poll_ = new QTimer(this);
        connect(deck_poll_, &QTimer::timeout, this, [this] { poll_decks(); });
        // Reloj de la parrilla: cada latido comprueba los eventos que
        // vencen y los dispara, como el bucle de la app actual. En el modo
        // --selftest (offscreen) no arranca: la ventana se crea con la
        // configuración real y ningún evento debe sonar.
        clock_timer_ = new QTimer(this);
        connect(clock_timer_, &QTimer::timeout, this, [this] { clock_tick(); });
        // Reloj del Presentador y pisadores automáticos, cada 5 s como la
        // app actual.
        presenter_timer_ = new QTimer(this);
        connect(presenter_timer_, &QTimer::timeout, this,
                [this] { presenter_tick(); });
        if (QGuiApplication::platformName() != QStringLiteral("offscreen")) {
            clock_timer_->start(250);
            presenter_timer_->start(5000);
        }
        auto* play_sc = new QShortcut(QKeySequence(QStringLiteral("P")), this);
        connect(play_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) play_focused_deck();
        });
        auto* stop_sc = new QShortcut(QKeySequence(QStringLiteral("S")), this);
        connect(stop_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) stop_focused_deck();
        });
        auto* next_sc = new QShortcut(QKeySequence(QStringLiteral("N")), this);
        connect(next_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) next_track();
        });
        auto* hour_sc = new QShortcut(QKeySequence(QStringLiteral("H")), this);
        connect(hour_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) play_hour_background();
        });
        // Q / Mayús+Q: cola de prioridad de Principal, como
        // la app actual.
        auto* queue_sc = new QShortcut(QKeySequence(QStringLiteral("Q")), this);
        connect(queue_sc, &QShortcut::activated, this, [this] {
            queue_marked();
        });
        auto* unqueue_sc =
            new QShortcut(QKeySequence(QStringLiteral("Shift+Q")), this);
        connect(unqueue_sc, &QShortcut::activated, this, [this] {
            unqueue_marked();
        });
        pisador_player_ = srb_deck_create();
        intro_player_ = srb_deck_create();
        presenter_clock_ = srb_presenter_clock_new();
        preview_player_ = srb_deck_create();
        toks_player_ = srb_deck_create();
        hora_player_ = srb_deck_create();
        // Encoders al aire (F6c/F6d): estado en vivo y reconexión, que
        // además hace la autoconexión inicial en silencio, como la app.
        encoders_reload_runtime();
        if (QGuiApplication::platformName() != QStringLiteral("offscreen")) {
            ensure_reconnect();
            encoders_wake_reconnect();
            QString rt_error;
            remote_server_runtime_reload(&rt_error, true);
            refresh_bridge_senders();
            receivers_autostart();
        }
        // Shift+1..0: monitor remoto de las recepciones 1 a 10 (el dígito
        // 0 es la décima), como en la app actual.
        for (int i = 0; i < 10; ++i) {
            const QChar digit = QLatin1Char("1234567890"[i]);
            auto* mon_sc = new QShortcut(QKeySequence(QStringLiteral("Shift+%1").arg(digit)), this);
            connect(mon_sc, &QShortcut::activated, this,
                    [this, i] { toggle_remote_monitor(i); });
        }
        auto* duck_sc = new QShortcut(QKeySequence(QStringLiteral("M")), this);
        connect(duck_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) toggle_manual_ducking();
        });
        auto* preview_sc =
            new QShortcut(QKeySequence(QStringLiteral("Shift+P")), this);
        connect(preview_sc, &QShortcut::activated, this, [this] {
            if (!typing_focus()) toggle_preview();
        });
        // La zona solo selecciona el destino de las teclas, nunca los flujos abiertos.
        for (int bank = 0; bank < 2; ++bank) {
            for (int i = 0; i < kInputsPerBank; ++i) {
                auto input = std::make_unique<LiveInput>();
                input->kind = bank == 0 ? QStringLiteral("mic") : QStringLiteral("line");
                input->index = i + 1;
                inputs_.push_back(std::move(input));
            }
        }
        for (int bank = 0; bank < 2; ++bank) {
            auto* sc = new QShortcut(QKeySequence(bank == 0 ? QStringLiteral("Alt+PgUp")
                                                           : QStringLiteral("Alt+PgDown")), this);
            sc->setAutoRepeat(false);
            connect(sc, &QShortcut::activated, this, [this, bank] {
                if (!typing_focus() && !QApplication::activeModalWidget()) select_input_bank(bank);
            });
        }
        for (int i = 0; i < kInputsPerBank; ++i) {
            auto* sc = new QShortcut(QKeySequence(input_shortcut(i + 1)), this);
            sc->setAutoRepeat(false);
            connect(sc, &QShortcut::activated, this, [this, i] {
                if (!typing_focus() && !QApplication::activeModalWidget())
                    toggle_input(input_slot(input_bank_, i + 1));
            });
        }
        refresh_input_buttons();
        refresh_inputs_cfg();
        // Con el micro abierto, un latido lento reaplica "silenciar al
        // abrir el micrófono" a los decks que empiezan después.
        mute_timer_ = new QTimer(this);
        connect(mute_timer_, &QTimer::timeout, this,
                [this] { apply_mute_on_mic(); });

        // Cartuchera: 1..0 reproduce el pisador de la página activa,
        // Ctrl+1..0 ejecuta una sintonía y Escape detiene el pisador.
        for (int i = 0; i < 10; ++i) {
            const QString key(QLatin1Char("1234567890"[i]));
            auto* sc = new QShortcut(QKeySequence(key), this);
            sc->setAutoRepeat(false);
            connect(sc, &QShortcut::activated, this, [this, i] {
                if (!typing_focus()) play_pisador(i);
            });
            auto* psc = new QShortcut(
                QKeySequence(QStringLiteral("Ctrl+%1").arg(key)), this);
            psc->setAutoRepeat(false);
            connect(psc, &QShortcut::activated, this, [this, i] {
                if (!typing_focus()) play_sintonia(i);
            });
        }
        auto* duration_sc = new QShortcut(QKeySequence(QStringLiteral("Shift+J")), this);
        duration_sc->setAutoRepeat(false);
        connect(duration_sc, &QShortcut::activated, this, [this] { announce_marked_duration(); });
        auto* esc_sc =
            new QShortcut(QKeySequence(Qt::Key_Escape), this);
        connect(esc_sc, &QShortcut::activated, this,
                [this] { stop_pisador(); });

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
            if (QGuiApplication::platformName() != QStringLiteral("offscreen")) {
                const QJsonObject ntp = config_object().value(QStringLiteral("system")).toObject()
                                         .value(QStringLiteral("ntp")).toObject();
                const auto host = QUrl::toAce(ntp.value(QStringLiteral("server")).toString());
                const int interval = std::clamp(ntp.value(QStringLiteral("interval_minutes")).toInt(15), 1, 1440);
                if (ntp.value(QStringLiteral("enabled")).toBool()) {
                    srb_clock_ntp_configure(1, host.constData(), interval * 60, 0);
                }
                apply_clock_chain_config();
                ddns_start();
            }
            sync_events_from_config();
            update_pause_button();  // scheduler_paused_ ya viene de la config
            load_events(true);  // sin anuncio al arrancar, como la app actual
            load_playlist();
            // La lista restaurada de la configuración cuenta como guardada.
            playlist_saved_ = playlist_entries();
            restore_playlist_session();  // Sintonías y Auxiliar
            load_pisadores();
            load_sintonias_cart();
            banner_timer_ = new QTimer(this);
            connect(banner_timer_, &QTimer::timeout, this,
                    [this] { update_next_event_banner(); });
            banner_timer_->start(1000);
            update_next_event_banner();
        }
    }

    ~ShellWindow() override {
#ifdef Q_OS_WIN
        if (hide_hotkey_window_) UnregisterHotKey(hide_hotkey_window_, kHideHotkeyId);
        if (menu_filter_) {
            QCoreApplication::instance()->removeNativeEventFilter(menu_filter_);
            delete menu_filter_;
        }
#endif
        delete podcast_fetcher_;
        podcast_fetcher_ = nullptr;
        if (recording_.load()) stop_recording_local();
        encoders_shutdown();
        save_playlist_session();
        shutdown_relay();
        shutdown_inputs();
        if (pisador_player_) {
            srb_deck_stop(pisador_player_);
            srb_deck_destroy(pisador_player_);
        }
        if (intro_player_) {
            srb_deck_stop(intro_player_);
            srb_deck_destroy(intro_player_);
        }
        if (presenter_clock_) {
            srb_presenter_clock_free(presenter_clock_);
            presenter_clock_ = nullptr;
        }
        if (toks_player_) {
            srb_deck_stop(toks_player_);
            srb_deck_destroy(toks_player_);
        }
        if (hora_player_) {
            srb_deck_stop(hora_player_);
            srb_deck_destroy(hora_player_);
        }
        if (preview_player_) {
            srb_deck_stop(preview_player_);
            srb_deck_destroy(preview_player_);
        }
        while (!overlay_decks_.isEmpty()) {
            OverlayDeck* ov = overlay_decks_.takeFirst();
            ov->podcast_input.reset();
            if (ov->decode) ov->decode->kill();
            if (ov->player) {
                srb_deck_stop(ov->player);
                srb_deck_destroy(ov->player);
            }
            delete ov;
        }
        for (auto& slot : slots_) {
            slot.podcast_input.reset();
            if (slot.player) {
                srb_deck_stop(slot.player);
                srb_deck_destroy(slot.player);
            }
        }
        if (session_) srb_session_destroy(session_);
    }

    // ── Encoders al aire (F6c) ─────────────────────────────────────────────
    // Conexión y desconexión como la app actual: la lista marca EN LÍNEA y
    // espacio alterna. El bus de emisión mezcla Principal + sintonías +
    // auxiliar + pisadores (la preescucha nunca sale al aire).

    QJsonArray encoders_config() const {
        return load_encoders_file(encoders_json_path(config_path_, profile_name_));
    }

    bool encoder_is_connected(int row) const {
        return row >= 0 && row < encoders_rt_.size() && encoders_rt_.at(row)
               && encoders_rt_.at(row)->connected.load();
    }

    // Texto de rechazo idéntico al de la app actual.
    QString encoder_rejection_text(int code) const {
        QString reason;
        switch (code) {
        case 401: reason = tr("Autenticación requerida"); break;
        case 403: reason = tr("Acceso denegado"); break;
        case 405: reason = tr("Método no permitido"); break;
        case 409: reason = tr("Conflicto en el punto de montaje"); break;
        case 415: reason = tr("Formato de audio no admitido"); break;
        case 501: reason = tr("Método SOURCE no implementado por el servidor"); break;
        case 503: reason = tr("Servidor no disponible o límite de fuentes alcanzado"); break;
        default:
            reason = code == 0 ? tr("Respuesta HTTP no válida o vacía")
                               : tr("Solicitud rechazada");
            break;
        }
        return tr("Servidor rechazó la conexión (%1): %2")
            .arg(code > 0 ? QString::number(code) : tr("sin código"), reason);
    }

    // Crea (si hace falta) el servidor integrado del puerto del encoder,
    // registra el punto de montaje y lo arranca. Como ensure_server_for_encoder.
    bool ensure_integrated_server(const QJsonObject& e) {
        const unsigned port = (unsigned)e.value(QStringLiteral("port")).toInt(8000);
        void* srv = integrated_servers_.value(port, nullptr);
        if (!srv) {
            const QString bind = e.value(QStringLiteral("integrated_bind_host"))
                                     .toString(QStringLiteral("0.0.0.0"));
            srv = srb_iserver_create(bind.toUtf8().constData(), port);
            if (!srv) return false;
            integrated_servers_.insert(port, srv);
        }
        QString mount = e.value(QStringLiteral("mount")).toString(QStringLiteral("/live"));
        if (!mount.startsWith(QLatin1Char('/'))) mount.prepend(QLatin1Char('/'));
        const QString codec = e.value(QStringLiteral("codec")).toString(QStringLiteral("MP3"));
        const QString name = e.value(QStringLiteral("name")).toString();
        const int bitrate = e.value(QStringLiteral("bitrate")).toInt(128);
        const int max_l = std::max(1, e.value(QStringLiteral("integrated_max_listeners")).toInt(100));
        const bool auth = e.value(QStringLiteral("http_auth_enabled")).toBool(false);
        QString users;
        const QJsonObject uobj = e.value(QStringLiteral("http_auth_users")).toObject();
        for (auto it = uobj.begin(); it != uobj.end(); ++it) {
            users += it.key() + QLatin1Char('\t') + it.value().toString() + QLatin1Char('\n');
        }
        const QByteArray users8 = users.toUtf8();
        srb_iserver_register_mount(srv, mount.toUtf8().constData(),
            codec.toUtf8().constData(), name.toUtf8().constData(), "",
            bitrate, max_l, auth ? 1 : 0,
            users8.isEmpty() ? nullptr : users8.constData());
        if (!srb_iserver_running(srv)) return srb_iserver_start(srv) == 1;
        return true;
    }

    // Detiene hilos, ffmpeg, sesión y cola de un encoder. Sin anuncios.
    // El llamador debe tener tomado rt->op_lock.
    static void encoder_runtime_cleanup_locked(EncoderRuntime* rt) {
        if (!rt) return;
        rt->connected.store(false);
        if (rt->queue) srb_encoder_queue_close(rt->queue);
        if (rt->ffmpeg) {
            rt->ffmpeg->terminate();
            rt->ffmpeg->waitForFinished(3000);
        }
        if (rt->session) srb_enc_session_close(rt->session);
        if (rt->feeder.joinable()) rt->feeder.join();
        if (rt->sender.joinable()) rt->sender.join();
        if (rt->queue) { srb_encoder_queue_destroy(rt->queue); rt->queue = nullptr; }
        if (rt->session) { srb_enc_session_destroy(rt->session); rt->session = nullptr; }
        if (rt->stdout_fd >= 0) { _close(rt->stdout_fd); rt->stdout_fd = -1; }
        else if (rt->stdout_read) { CloseHandle(rt->stdout_read); }
        rt->stdout_read = nullptr;
        if (rt->stdin_write) { CloseHandle(rt->stdin_write); rt->stdin_write = nullptr; }
        if (rt->ffmpeg) { delete rt->ffmpeg; rt->ffmpeg = nullptr; }
    }

    // Recarga el estado en vivo desde encoders_config.json: conserva los
    // encoders conectados cuya configuración no cambió, crea los nuevos y
    // desconecta los que ya no están o cambiaron.
    void encoders_reload_runtime() {
        const QJsonArray list = encoders_config();
        QVector<std::shared_ptr<EncoderRuntime>> next;
        QVector<std::shared_ptr<EncoderRuntime>> stale;
        {
            std::lock_guard<std::mutex> lock(encoders_mutex_);
            for (const QJsonValue& v : list) {
                const QJsonObject e = v.toObject();
                const QString id = e.value(QStringLiteral("id")).toString();
                std::shared_ptr<EncoderRuntime> rt;
                for (const auto& old_rt : encoders_rt_) {
                    if (old_rt && !id.isEmpty()
                        && old_rt->config.value(QStringLiteral("id")).toString() == id
                        && old_rt->config == e) {
                        rt = old_rt;
                        break;
                    }
                }
                if (rt) encoders_rt_.removeAll(rt);
                else { rt = std::make_shared<EncoderRuntime>(); rt->config = e; }
                next.append(rt);
            }
            stale = encoders_rt_;
            encoders_rt_ = next;
        }
        // Fuera del cerrojo del mezclador: la limpieza toma op_lock y el
        // orden de cerrojos sería el contrario del de conexión. Al salir,
        // stale suelta las últimas referencias.
        for (const auto& old_rt : stale) {
            std::lock_guard<std::mutex> op_lock(old_rt->op_lock);
            encoder_runtime_cleanup_locked(old_rt.get());
        }
        // Despierta a la reconexión: puede haber encoders nuevos con
        // Autoconectar.
        encoders_wake_reconnect();
    }

    // Conecta el encoder de la fila: sesión nativa, ffmpeg con tuberías
    // heredadas, hilo alimentador (cola -> stdin) y hilo emisor
    // (stdout -> servidor). Devuelve false con el motivo en error.
    bool encoder_connect_row(int row, QString* error) {
        if (row < 0 || row >= encoders_rt_.size()) {
            if (error) *error = tr("encoder desconocido");
            return false;
        }
        std::shared_ptr<EncoderRuntime> rt;
        {
            std::lock_guard<std::mutex> enc_lock(encoders_mutex_);
            if (row < encoders_rt_.size()) rt = encoders_rt_.at(row);
        }
        if (!rt) return false;
        EncoderRuntime* rtp = rt.get();
        std::lock_guard<std::mutex> op_lock(rt->op_lock);
        if (rt->connected.load()) return true;
        {
            // Restos de una caída anterior; bajo el cerrojo del mezclador.
            std::lock_guard<std::mutex> lock(encoders_mutex_);
            encoder_runtime_cleanup_locked(rt.get());
        }
        const QJsonObject e = rt->config;
        const QString name = e.value(QStringLiteral("name")).toString();
        const QString type = e.value(QStringLiteral("server_type"))
                                 .toString(QStringLiteral("Servidor Integrado"));
        const bool integrated = type == QLatin1String("Servidor Integrado");
        const bool shoutcast = type == QLatin1String("Shoutcast v1");
        const QString codec = e.value(QStringLiteral("codec")).toString(QStringLiteral("MP3"));
        const int bitrate = e.value(QStringLiteral("bitrate")).toInt(128);
        const int sample_rate = 44100;
        const int channels = 2;
        QString host = e.value(QStringLiteral("host")).toString(QStringLiteral("127.0.0.1"));
        int port = e.value(QStringLiteral("port")).toInt(8000);
        QString mount = e.value(QStringLiteral("mount")).toString(QStringLiteral("/live"));
        if (!mount.startsWith(QLatin1Char('/'))) mount.prepend(QLatin1Char('/'));
        QString user = e.value(QStringLiteral("user")).toString(QStringLiteral("source"));
        QString password = e.value(QStringLiteral("password")).toString(QStringLiteral("hackme"));
        // Parámetros para los metadatos: los configurados, sin el +1 de
        // Shoutcast (admin.cgi vive en el puerto de escucha).
        rt->meta_integrated = integrated;
        rt->meta_shoutcast = shoutcast;
        rt->meta_port = port;
        rt->meta_host = host.toUtf8();
        rt->meta_user = user.toUtf8();
        rt->meta_password = password.toUtf8();
        rt->meta_mount = mount.toUtf8();
        rt->meta_iserver = nullptr;
        if (integrated) {
            if (!ensure_integrated_server(e)) {
                if (error) *error = tr("no se pudo iniciar el servidor integrado en el puerto %1").arg(port);
                return false;
            }
            rt->meta_iserver = integrated_servers_.value((unsigned)port, nullptr);
            host = QStringLiteral("127.0.0.1");
            user = QStringLiteral("source");
            password = QStringLiteral("local");
        }
        // Shoutcast v1: el usuario teclea el puerto de escucha y la
        // conexión se hace al siguiente.
        if (shoutcast) port += 1;
        void* session = srb_enc_session_create();
        if (!session) {
            if (error) *error = tr("sin memoria para la sesión");
            return false;
        }
        int http_code = 0;
        char err[512] = {0};
        const QByteArray host8 = host.toUtf8();
        const QByteArray user8 = user.toUtf8();
        const QByteArray pass8 = shoutcast ? password.toLatin1() : password.toUtf8();
        const QByteArray mount8 = mount.toLatin1();
        const QByteArray name8 = name.toLatin1();
        const QByteArray ct8 = codec == QLatin1String("MP3")
                                   ? QByteArray("audio/mpeg") : QByteArray("audio/aacp");
        const int rc = srb_enc_session_open(session, host8.constData(), port,
            shoutcast ? 1 : 0, user8.constData(), pass8.constData(),
            mount8.constData(), name8.constData(), ct8.constData(), bitrate,
            sample_rate, channels, 10000, 10000, &http_code, err, sizeof(err));
        if (rc != 0) {
            const QString msg = err[0] ? QString::fromUtf8(err)
                                       : encoder_rejection_text(http_code);
            srb_enc_session_destroy(session);
            if (error) *error = msg;
            return false;
        }
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) {
            srb_enc_session_close(session);
            srb_enc_session_destroy(session);
            if (error) *error = tr("no se encontró 'ffmpeg' en el sistema");
            return false;
        }
        SECURITY_ATTRIBUTES sa;
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        sa.lpSecurityDescriptor = nullptr;
        HANDLE in_read = nullptr, in_write = nullptr;
        HANDLE out_read = nullptr, out_write = nullptr;
        if (!CreatePipe(&in_read, &in_write, &sa, 0)
            || !CreatePipe(&out_read, &out_write, &sa, 0)) {
            if (in_read) CloseHandle(in_read);
            if (in_write) CloseHandle(in_write);
            if (out_read) CloseHandle(out_read);
            if (out_write) CloseHandle(out_write);
            srb_enc_session_close(session);
            srb_enc_session_destroy(session);
            if (error) *error = tr("no se pudieron crear las tuberías de ffmpeg");
            return false;
        }
        // Solo heredan los extremos del hijo.
        SetHandleInformation(in_write, HANDLE_FLAG_INHERIT, 0);
        SetHandleInformation(out_read, HANDLE_FLAG_INHERIT, 0);
        // Sin padre: la conexión automática lo crea desde el hilo de
        // reconexión y los QObject con padre deben vivir en su hilo.
        auto* proc = new QProcess();
        proc->setCreateProcessArgumentsModifier(
            [in_read, out_write](QProcess::CreateProcessArguments* args) {
                args->startupInfo->dwFlags |= STARTF_USESTDHANDLES;
                args->startupInfo->hStdInput = in_read;
                args->startupInfo->hStdOutput = out_write;
                args->startupInfo->hStdError = GetStdHandle(STD_ERROR_HANDLE);
                args->inheritHandles = true;
            });
        QStringList fargs;
        fargs << QStringLiteral("-hide_banner") << QStringLiteral("-loglevel")
              << QStringLiteral("error") << QStringLiteral("-f")
              << QStringLiteral("s16le") << QStringLiteral("-ar")
              << QString::number(sample_rate) << QStringLiteral("-ac")
              << QStringLiteral("2") << QStringLiteral("-i")
              << QStringLiteral("pipe:0") << QStringLiteral("-ac")
              << QString::number(channels);
        if (codec == QLatin1String("MP3")) {
            fargs << QStringLiteral("-c:a") << QStringLiteral("libmp3lame")
                  << QStringLiteral("-b:a") << QString::number(bitrate) + QLatin1String("k")
                  << QStringLiteral("-f") << QStringLiteral("mp3");
        } else {
            fargs << QStringLiteral("-c:a") << QStringLiteral("aac")
                  << QStringLiteral("-b:a") << QString::number(bitrate) + QLatin1String("k")
                  << QStringLiteral("-f") << QStringLiteral("adts");
        }
        fargs << QStringLiteral("pipe:1");
        proc->start(exe, fargs);
        if (!proc->waitForStarted(5000)) {
            const QString why = proc->errorString();
            CloseHandle(in_read); CloseHandle(in_write);
            CloseHandle(out_read); CloseHandle(out_write);
            delete proc;
            srb_enc_session_close(session);
            srb_enc_session_destroy(session);
            if (error) *error = tr("no se pudo lanzar ffmpeg: %1").arg(why);
            return false;
        }
        // Los extremos del hijo ya no hacen falta en este proceso.
        CloseHandle(in_read);
        CloseHandle(out_write);
        rt->session = session;
        rt->queue = srb_encoder_queue_create(64);
        rt->stdin_write = in_write;
        rt->stdout_read = out_read;
        rt->stdout_fd = -1;
        rt->ffmpeg = proc;
        rt->connected.store(true);
        rt->feeder = std::thread([rtp] {
            srb_encoder_queue_feed(rtp->queue, rtp->stdin_write);
        });
        rt->sender = std::thread([rtp] {
            const int fd = _open_osfhandle(reinterpret_cast<intptr_t>(rtp->stdout_read),
                                           _O_RDONLY | _O_BINARY);
            rtp->stdout_fd = fd;
            unsigned long pump_error = 0;
            srb_enc_session_pump_fd(rtp->session, (intptr_t)fd,
                +[](const unsigned char*, size_t) -> int { return 1; },
                &pump_error);
            rtp->connected.store(false);
        });
        ensure_mixer();
        // Como la app actual: al conectar recibe el título en curso.
        if (rt->config.value(QStringLiteral("send_metadata")).toBool(true)
            && !last_music_title_.isEmpty()) {
            queue_metadata(last_music_title_);
        }
        return true;
    }

    void encoder_disconnect_row(int row) {
        std::shared_ptr<EncoderRuntime> rt;
        {
            std::lock_guard<std::mutex> enc_lock(encoders_mutex_);
            if (row >= 0 && row < encoders_rt_.size()) rt = encoders_rt_.at(row);
        }
        if (!rt) return;
        std::lock_guard<std::mutex> op_lock(rt->op_lock);
        std::lock_guard<std::mutex> lock(encoders_mutex_);
        encoder_runtime_cleanup_locked(rt.get());
    }

    // Espacio o clic en la casilla: conectar o desconectar, con los mismos
    // anuncios que la app actual.
    void encoder_toggle_row(int row) {
        if (row < 0 || row >= encoders_rt_.size()) return;
        const QJsonObject e = encoders_rt_.at(row)->config;
        const QString name = e.value(QStringLiteral("name")).toString();
        if (encoder_is_connected(row)) {
            encoders_rt_.at(row)->manual_disconnect.store(true);
            encoder_disconnect_row(row);
            announce(tr("Encoder %1 desconectado").arg(name));
            return;
        }
        encoders_rt_.at(row)->manual_disconnect.store(false);
        QString error;
        if (encoder_connect_row(row, &error)) {
            announce(tr("Encoder '%1' conectado (%2 %3 kbps)")
                         .arg(name, e.value(QStringLiteral("codec"))
                                        .toString(QStringLiteral("MP3")))
                         .arg(e.value(QStringLiteral("bitrate")).toInt(128)));
        } else {
            announce(tr("Error conectando %1: %2").arg(name, error));
            QMessageBox::critical(this, tr("Encoder"),
                                  tr("Error conectando %1: %2").arg(name, error));
        }
    }

    // Reconexión automática: cada 10 segundos (o al guardar la
    // configuración) conecta en silencio los encoders con Autoconectar que
    // estén caídos y no se hayan desconectado a mano, como la app actual.
    void ensure_reconnect() {
        if (reconnect_thread_.joinable()) return;
        reconnect_stop_.store(false);
        reconnect_thread_ = std::thread([this] {
            std::unique_lock<std::mutex> lock(reconnect_mutex_);
            while (!reconnect_stop_.load()) {
                reconnect_cv_.wait_for(lock, std::chrono::seconds(10), [this] {
                    return reconnect_stop_.load() || reconnect_wake_.load();
                });
                if (reconnect_stop_.load()) return;
                reconnect_wake_.store(false);
                QVector<std::shared_ptr<EncoderRuntime>> snapshot;
                {
                    std::lock_guard<std::mutex> enc_lock(encoders_mutex_);
                    snapshot = encoders_rt_;
                }
                for (const auto& rt : snapshot) {
                    if (reconnect_stop_.load()) return;
                    if (!rt) continue;
                    if (!rt->config.value(QStringLiteral("auto_connect")).toBool(false)) continue;
                    if (rt->connected.load() || rt->manual_disconnect.load()) continue;
                    int row;
                    {
                        std::lock_guard<std::mutex> enc_lock(encoders_mutex_);
                        row = encoders_rt_.indexOf(rt);
                    }
                    if (row >= 0) encoder_connect_row(row, nullptr);
                }
            }
        });
    }

    void encoders_wake_reconnect() {
        reconnect_wake_.store(true);
        reconnect_cv_.notify_all();
    }

    void stop_reconnect() {
        if (!reconnect_thread_.joinable()) return;
        reconnect_stop_.store(true);
        reconnect_cv_.notify_all();
        reconnect_thread_.join();
    }

    // Título en emisión: lo fijan las pistas del programa (Principal y
    // Sintonías) y los eventos; se envía a los encoders conectados con
    // "Enviar metadatos", como update_music_metadata de la app actual.
    void set_emission_title(const QString& title) {
        const QString clean = title.trimmed();
        if (clean.isEmpty() || clean == last_music_title_) return;
        last_music_title_ = clean;
        queue_metadata(clean);
    }

    void queue_metadata(const QString& title) {
        {
            std::lock_guard<std::mutex> lock(metadata_mutex_);
            pending_title_ = title;
            ensure_metadata_thread();
        }
        metadata_cv_.notify_all();
    }

    void ensure_metadata_thread() {
        if (metadata_thread_.joinable()) return;
        metadata_stop_.store(false);
        metadata_thread_ = std::thread([this] {
            std::unique_lock<std::mutex> lock(metadata_mutex_);
            while (!metadata_stop_.load()) {
                metadata_cv_.wait(lock, [this] {
                    return metadata_stop_.load() || !pending_title_.isEmpty();
                });
                if (metadata_stop_.load()) return;
                const QString title = pending_title_;
                pending_title_.clear();
                lock.unlock();
                send_metadata_to_encoders(title);
                lock.lock();
            }
        });
    }

    void send_metadata_to_encoders(const QString& title) {
        QVector<std::shared_ptr<EncoderRuntime>> snapshot;
        {
            std::lock_guard<std::mutex> enc_lock(encoders_mutex_);
            snapshot = encoders_rt_;
        }
        const QByteArray title8 = title.toUtf8();
        for (const auto& rt : snapshot) {
            if (!rt || !rt->connected.load()) continue;
            if (!rt->config.value(QStringLiteral("send_metadata")).toBool(true)) continue;
            if (rt->meta_integrated) {
                if (rt->meta_iserver) {
                    srb_iserver_set_title(rt->meta_iserver,
                                          rt->meta_mount.constData(),
                                          title8.constData());
                }
                continue;
            }
            const QString type = rt->config.value(QStringLiteral("server_type")).toString();
            if (type != QLatin1String("Icecast Externo")
                && type != QLatin1String("Shoutcast v1")) continue;
            char err[256] = {0};
            srb_enc_metadata_update(rt->meta_shoutcast ? 1 : 0,
                rt->meta_host.constData(), rt->meta_port,
                rt->meta_user.constData(), rt->meta_password.constData(),
                rt->meta_mount.constData(), title8.constData(),
                4000, err, sizeof(err));
        }
    }

    void stop_metadata_thread() {
        if (!metadata_thread_.joinable()) return;
        metadata_stop_.store(true);
        metadata_cv_.notify_all();
        metadata_thread_.join();
    }

    // Mezclador del bus de emisión: bloques de 1024 frames a 44100 Hz en
    // tiempo de reloj; suma los decks que salen al aire y empuja a la cola
    // de cada encoder conectado, con su volumen independiente si es plano.
    void ensure_mixer() {
        if (mixer_thread_.joinable()) return;
        mixer_stop_.store(false);
        mixer_thread_ = std::thread([this] {
            constexpr std::size_t kFrames = 1024;
            std::vector<float> mix(kFrames * 2);
            std::vector<float> scaled(kFrames * 2);
            std::vector<unsigned char> pcm(kFrames * 4);
            auto tick = std::chrono::steady_clock::now();
            while (!mixer_stop_.load()) {
                tick += std::chrono::microseconds(1000000LL * (long long)kFrames / 44100);
                std::fill(mix.begin(), mix.end(), 0.0f);
                for (void* player : {slots_[0].player, slots_[1].player,
                                     slots_[2].player, pisador_player_,
                                     intro_player_, toks_player_,
                                     hora_player_}) {
                    if (player) {
                        srb_deck_mix_read(player, mix.data(), (int64_t)kFrames, 1);
                    }
                }
                {
                    std::lock_guard<std::mutex> lock(podcast_overlay_mutex_);
                    for (void* player : podcast_overlay_players_) {
                        srb_deck_mix_read(player, mix.data(), (int64_t)kFrames, 1);
                    }
                }
                // Entradas en directo (micrófonos/líneas marcadas para
                // encoders): su anillo entra en la mezcla de emisión.
                if (bus_ring_) {
                    std::vector<float> in(kFrames * 2);
                    const std::size_t got =
                        srb_capture_read(bus_ring_, in.data(), kFrames);
                    for (std::size_t i = 0; i < got * 2; ++i) mix[i] += in[i];
                }
                // Retransmisión por URL: su anillo entra en la mezcla de
                // emisión, como la fuente "relay" del bus de la app actual.
                if (relay_ring_) {
                    std::vector<float> in(kFrames * 2);
                    const std::size_t got =
                        srb_capture_read(relay_ring_, in.data(), kFrames);
                    for (std::size_t i = 0; i < got * 2; ++i) mix[i] += in[i];
                }
                {
                    std::lock_guard<std::mutex> lock(encoders_mutex_);
                    for (const auto& rt : encoders_rt_) {
                        if (!rt || !rt->connected.load() || !rt->queue) continue;
                        const bool processed = rt->config.value(QStringLiteral("processed"))
                                                   .toBool(true);
                        const int vol = processed ? 100
                            : rt->config.value(QStringLiteral("volume")).toInt(100);
                        const float* srcp = mix.data();
                        if (vol != 100) {
                            const float g = vol / 100.0f;
                            for (std::size_t i = 0; i < mix.size(); ++i)
                                scaled[i] = mix[i] * g;
                            srcp = scaled.data();
                        }
                        srb_pcm16le(pcm.data(), srcp, mix.size());
                        srb_encoder_queue_push(rt->queue,
                            reinterpret_cast<const char*>(pcm.data()), pcm.size());
                    }
                    // La grabación local toma la mezcla cruda de emisión,
                    // como la ruta sin procesar de la app actual.
                    if (recording_.load() && rec_queue_) {
                        srb_recording_queue_push(rec_queue_, mix.data(),
                                                 kFrames, (std::size_t)44100 * 5);
                    }
                    // El servidor remoto toma la misma mezcla cruda de
                    // emisión, como la ruta sin procesar de la app actual.
                    if (remote_server_ && remote_server_->queue) {
                        srb_bus_queue_push(remote_server_->queue, mix.data());
                    }
                }
                std::this_thread::sleep_until(tick);
            }
        });
    }

    void stop_mixer() {
        if (!mixer_thread_.joinable()) return;
        mixer_stop_.store(true);
        mixer_thread_.join();
    }

    // --- Grabación local (port de LocalRecorder de la app actual) ---
    // El mezclador empuja la mezcla de emisión (decks + pisador, sin
    // procesar) a la cola nativa; un hilo escritor la vuelca a WAV
    // (PCM 16 bits) o a MP3 vía ffmpeg, según los ajustes del Grabador
    // Local. Los archivos se guardan como emision_fecha_hora.ext en la
    // carpeta configurada (por defecto, RadioRecordings del perfil).

    static QString rec_timestamp() {
        return QDateTime::currentDateTime().toString(
            QStringLiteral("yyyyMMdd_HHmmss_zzz"));
    }

    static void wav_patch_u32(QFile* f, qint64 pos, quint32 v) {
        unsigned char b[4] = {(unsigned char)(v & 0xff),
                              (unsigned char)((v >> 8) & 0xff),
                              (unsigned char)((v >> 16) & 0xff),
                              (unsigned char)((v >> 24) & 0xff)};
        f->seek(pos);
        f->write(reinterpret_cast<const char*>(b), 4);
    }

    bool rec_open_wav(const QString& path) {
        rec_wav_file_.setFileName(path);
        if (!rec_wav_file_.open(QIODevice::WriteOnly | QIODevice::Truncate))
            return false;
        // Cabecera RIFF/WAVE PCM16 estéreo a 44100 Hz; los tamaños se
        // rellenan al cerrar el archivo.
        unsigned char h[44] = {};
        memcpy(h + 0, "RIFF", 4);
        memcpy(h + 8, "WAVE", 4);
        memcpy(h + 12, "fmt ", 4);
        h[16] = 16;                  // tamaño del bloque fmt
        h[20] = 1;                   // PCM
        h[22] = 2;                   // canales
        h[24] = 0x44; h[25] = 0xAC;  // 44100 Hz
        const quint32 byte_rate = 44100u * 4u;
        h[28] = (unsigned char)(byte_rate & 0xff);
        h[29] = (unsigned char)((byte_rate >> 8) & 0xff);
        h[30] = (unsigned char)((byte_rate >> 16) & 0xff);
        h[31] = (unsigned char)((byte_rate >> 24) & 0xff);
        h[32] = 4;                   // alineación de bloque
        h[34] = 16;                  // bits por muestra
        memcpy(h + 36, "data", 4);
        rec_wav_file_.write(reinterpret_cast<const char*>(h), 44);
        rec_wav_bytes_ = 0;
        return true;
    }

    bool rec_open_mp3(const QString& path, QString* error) {
        // Codifica a MP3 alimentando ffmpeg por su entrada estándar, como
        // hace el bus de emisión para los encoders.
        const QString exe = find_ffmpeg();
        SECURITY_ATTRIBUTES sa{};
        sa.nLength = sizeof(sa);
        sa.bInheritHandle = TRUE;
        HANDLE in_read = nullptr, in_write = nullptr;
        if (!CreatePipe(&in_read, &in_write, &sa, 0)) {
            if (error) *error = tr("no se pudieron crear las tuberías de ffmpeg");
            return false;
        }
        SetHandleInformation(in_write, HANDLE_FLAG_INHERIT, 0);
        auto* proc = new QProcess();
        proc->setCreateProcessArgumentsModifier(
            [in_read](QProcess::CreateProcessArguments* args) {
                args->startupInfo->dwFlags |= STARTF_USESTDHANDLES;
                args->startupInfo->hStdInput = in_read;
                args->startupInfo->hStdOutput = GetStdHandle(STD_ERROR_HANDLE);
                args->startupInfo->hStdError = GetStdHandle(STD_ERROR_HANDLE);
                args->inheritHandles = true;
            });
        QStringList fargs;
        fargs << QStringLiteral("-hide_banner") << QStringLiteral("-loglevel")
              << QStringLiteral("error") << QStringLiteral("-f")
              << QStringLiteral("s16le") << QStringLiteral("-ar")
              << QStringLiteral("44100") << QStringLiteral("-ac")
              << QStringLiteral("2") << QStringLiteral("-i")
              << QStringLiteral("pipe:0") << QStringLiteral("-c:a")
              << QStringLiteral("libmp3lame") << QStringLiteral("-b:a")
              << QStringLiteral("%1k").arg(rec_bitrate_)
              << QStringLiteral("-y") << QDir::toNativeSeparators(path);
        proc->start(exe, fargs);
        if (!proc->waitForStarted(5000)) {
            delete proc;
            CloseHandle(in_read);
            CloseHandle(in_write);
            if (error) *error = tr("no se pudo iniciar ffmpeg");
            return false;
        }
        CloseHandle(in_read);  // el hijo ya heredó su extremo
        rec_ffmpeg_ = proc;
        rec_mp3_stdin_ = in_write;
        return true;
    }

    bool rec_open_sink(QString* error) {
        rec_close_sink();
        // Si falta ffmpeg se cae a WAV en silencio, como la app actual.
        const bool mp3 = rec_format_ == QStringLiteral("MP3") &&
                         !find_ffmpeg().isEmpty();
        QString path;
        for (int i = 0; i < 10; ++i) {
            path = QDir(rec_dir_).filePath(
                QStringLiteral("emision_%1.%2")
                    .arg(rec_timestamp(),
                         mp3 ? QStringLiteral("mp3") : QStringLiteral("wav")));
            if (!QFile::exists(path)) break;
            if (i == 9) path.clear();
        }
        if (path.isEmpty()) {
            if (error) *error = tr("el nombre del archivo ya existe");
            return false;
        }
        if (mp3) {
            if (!rec_open_mp3(path, error)) return false;
        } else if (!rec_open_wav(path)) {
            if (error) *error = tr("no se pudo crear el archivo");
            return false;
        }
        rec_last_file_ = path;
        return true;
    }

    bool rec_sink_write(const unsigned char* pcm, qint64 bytes) {
        if (rec_mp3_stdin_) {
            qint64 done = 0;
            while (done < bytes) {
                DWORD wrote = 0;
                if (!WriteFile(rec_mp3_stdin_, pcm + done,
                               (DWORD)(bytes - done), &wrote, nullptr))
                    return false;
                done += wrote;
            }
            return true;
        }
        if (rec_wav_file_.isOpen()) {
            if (rec_wav_file_.write(reinterpret_cast<const char*>(pcm),
                                    bytes) != bytes)
                return false;
            rec_wav_bytes_ += bytes;
            return true;
        }
        return false;
    }

    void rec_close_sink() {
        if (rec_mp3_stdin_) {
            CloseHandle(rec_mp3_stdin_);
            rec_mp3_stdin_ = nullptr;
        }
        if (rec_ffmpeg_) {
            // Al cerrar la entrada, ffmpeg escribe el final del MP3 y sale.
            rec_ffmpeg_->waitForFinished(15000);
            delete rec_ffmpeg_;
            rec_ffmpeg_ = nullptr;
        }
        if (rec_wav_file_.isOpen()) {
            const quint32 data = (quint32)rec_wav_bytes_;
            wav_patch_u32(&rec_wav_file_, 4, 36 + data);
            wav_patch_u32(&rec_wav_file_, 40, data);
            rec_wav_file_.close();
        }
    }

    void rec_writer_loop() {
        constexpr std::size_t kFrames = 4096;
        std::vector<float> buf(kFrames * 2);
        std::vector<unsigned char> pcm(kFrames * 4);
        qint64 frames_in_file = 0;
        for (;;) {
            std::size_t dropped = 0;
            const std::size_t got =
                srb_recording_queue_read(rec_queue_, buf.data(), kFrames, &dropped);
            if (got == 0) break;  // cola cerrada y vacía
            srb_pcm16le(pcm.data(), buf.data(), got * 2);
            if (!rec_sink_write(pcm.data(), (qint64)got * 4)) break;
            frames_in_file += (qint64)got;
            // Corte por tiempo, como split_enabled/split_interval_minutes
            // de la app actual.
            if (rec_split_frames_limit_ > 0 &&
                frames_in_file >= rec_split_frames_limit_) {
                rec_close_sink();
                QString err;
                if (!rec_open_sink(&err)) break;
                frames_in_file = 0;
            }
        }
        rec_close_sink();
    }

    bool start_recording_local(QString* what) {
        const QJsonObject rec =
            config_object().value(QStringLiteral("recorder")).toObject();
        rec_dir_ = rec.value(QStringLiteral("output_dir")).toString().trimmed();
        if (rec_dir_.isEmpty()) {
            // Por defecto SRB_PROFILE_DIR/RadioRecordings o el hogar, como
            // la app actual.
            const QByteArray over = qgetenv("SRB_PROFILE_DIR");
            const QString base = !over.isEmpty() ? QString::fromUtf8(over)
                                                 : QDir::homePath();
            rec_dir_ = QDir(base).filePath(QStringLiteral("RadioRecordings"));
        }
        QDir().mkpath(rec_dir_);
        rec_format_ =
            rec.value(QStringLiteral("format")).toString(QStringLiteral("MP3"));
        rec_bitrate_ = rec.value(QStringLiteral("bitrate")).toInt(192);
        const bool split =
            rec.value(QStringLiteral("split_enabled")).toBool(false);
        const int mins =
            rec.value(QStringLiteral("split_interval_minutes")).toInt(60);
        rec_split_frames_limit_ = split ? (qint64)mins * 60 * 44100 : 0;
        rec_queue_ = srb_recording_queue_create();
        if (!rec_queue_) return false;
        QString err;
        if (!rec_open_sink(&err)) {
            srb_recording_queue_destroy(rec_queue_);
            rec_queue_ = nullptr;
            return false;
        }
        recording_.store(true);
        rec_writer_ = std::thread([this] { rec_writer_loop(); });
        ensure_mixer();
        if (what) {
            *what = (rec_format_ == QStringLiteral("MP3") && rec_mp3_stdin_)
                        ? tr("MP3 (bitrate automático)")
                        : tr("WAV (PCM 16-bit)");
        }
        return true;
    }

    QString stop_recording_local() {
        recording_.store(false);
        {
            std::lock_guard<std::mutex> lock(encoders_mutex_);
            if (rec_queue_) srb_recording_queue_close(rec_queue_);
        }
        if (rec_writer_.joinable()) rec_writer_.join();
        {
            std::lock_guard<std::mutex> lock(encoders_mutex_);
            if (rec_queue_) {
                srb_recording_queue_destroy(rec_queue_);
                rec_queue_ = nullptr;
            }
        }
        return rec_last_file_;
    }

    void toggle_recording() {
        if (recording_.load()) {
            rec_event_owned_ = false;
            const QString saved = stop_recording_local();
            announce(tr("Grabación local guardada: %1")
                         .arg(QFileInfo(saved).fileName()));
        } else {
            QString what;
            if (start_recording_local(&what)) {
                announce(tr("Grabación local iniciada: %1").arg(what));
            } else {
                announce(tr("Error al iniciar grabación local"));
            }
        }
        update_recording_ui();
    }

    void update_recording_ui() {
        const bool on = recording_.load();
        if (record_button_) {
            record_button_->setText(on ? tr("Detener grabación")
                                       : tr("Grabar"));
        }
        if (record_action_) {
            record_action_->setText(on ? tr("Detener grabación (R)")
                                       : tr("Iniciar grabación (R)"));
        }
    }

    void encoders_shutdown() {
        stop_reconnect();
        stop_metadata_thread();
        stop_mixer();
        for (const auto& rt : encoders_rt_) {
            std::lock_guard<std::mutex> op_lock(rt->op_lock);
            encoder_runtime_cleanup_locked(rt.get());
        }
        encoders_rt_.clear();
        for (void* srv : integrated_servers_) {
            if (!srv) continue;
            srb_iserver_stop(srv);
            srb_iserver_destroy(srv);
        }
        integrated_servers_.clear();
    }

    // Verdadero si el foco está en un campo de texto/numérico (atajos P/S/N
    // no se disparan al escribir), como _is_typing_in_input de la app actual.
    bool typing_focus() const {
        QWidget* fw = QApplication::focusWidget();
        return qobject_cast<QLineEdit*>(fw) ||
               qobject_cast<QTextEdit*>(fw) ||
               qobject_cast<QPlainTextEdit*>(fw) ||
               qobject_cast<QSpinBox*>(fw) ||
               qobject_cast<QDoubleSpinBox*>(fw) ||
               qobject_cast<QTimeEdit*>(fw);
    }

    // --- Reproducción (F6a: Principal, Sintonías y Auxiliar) ---
    // Espejo de _play_deck / _play_sintonias / _play_auxiliar_selection de
    // la app actual, simplificado: sin bus de emisión (Sintonías y Auxiliar
    // salen por el dispositivo predeterminado hasta F6c), sin fundidos ni
    // mezcla entre decks.

    // Nombre del reproductor tal como lo anuncia la app actual.
    QString deck_name(int deck) const {
        switch (deck) {
        case 1: return tr("Cartuchera de Sintonías");
        case 2: return tr("Reproductor Auxiliar");
        default: return tr("Reproductor Principal");
        }
    }

    // Aviso de elemento inválido según el deck, como la app actual.
    void announce_invalid(int deck) {
        if (deck == 1) {
            announce(tr("No se pudo reproducir la sintonía de la cartuchera"));
        } else if (deck == 2) {
            announce(tr("El elemento seleccionado no es un archivo de audio"));
        } else {
            announce(tr("Elemento de audio inválido"));
        }
    }

    // Deck con el foco: P y S actúan sobre él, como _play_focused_deck y
    // _stop_focused_deck de la app actual.
    int focused_deck() const {
        QWidget* fw = QApplication::focusWidget();
        if (fw == slots_[2].list) return 2;
        return 0;
    }

    void announce_marked_duration() {
        const int deck = focused_deck();
        auto* list = slots_[deck].list;
        if (!list || QApplication::focusWidget() != list) return;
        int count = 0, unknown = 0;
        double sum = 0;
        for (int i = 0; i < list->count(); ++i) {
            const auto* item = list->item(i);
            if (!item->data(Qt::UserRole + 1).toBool()) continue;
            ++count;
            const QString path = item->data(Qt::UserRole).toString();
            double seconds = 0;
            if (path.startsWith(QStringLiteral("[SILENCIO: ")) && path.endsWith(QLatin1Char(']'))) {
                seconds = path.mid(11, path.size() - 12).toDouble();
            } else if (QFileInfo(path).isFile()) {
                if (srb_media_duration(path.toUtf8().constData(), &seconds) != 1) seconds = 0;
            }
            if (seconds > 0 && std::isfinite(seconds)) sum += seconds;
            else ++unknown;
        }
        if (!count) {
            announce(tr("No hay pistas marcadas"));
            return;
        }
        QString message = unknown
            ? tr("%1 pistas marcadas. Duración conocida: %2. %3 pistas de duración indeterminada")
                .arg(count).arg(format_duration(sum)).arg(unknown)
            : tr("%1 pistas marcadas. Duración total: %2").arg(count).arg(format_duration(sum));
        announce(message);
    }

    void play_focused_deck() { play_selected(focused_deck()); }

    void stop_focused_deck() {
        if (focused_deck() == 2) {
            // Con el foco en el Auxiliar, S solo detiene el Auxiliar.
            stop_deck(2, true);
            return;
        }
        // Fuera del Auxiliar, S detiene los tres decks; el anuncio que se
        // oye es el del Principal (va último e interrumpe a los demás).
        // S también detiene la retransmisión, como _stop_focused_deck de la
        // app actual.
        if (relay_thread_.joinable() && !relay_stop_.load()) {
            stop_relay(false);
            relay_live_.store(false);
        }
        stop_deck(2, false);
        stop_deck(0, true);
    }

    void play_selected(int deck) {
        DeckSlot& slot = slots_[deck];
        if (!slot.list) return;
        if (!slot.list->count()) {
            if (deck == 0) {
                announce(tr("La Lista Principal está vacía"));
            } else if (deck == 1) {
                announce(tr("No hay audio cargado en el reproductor de "
                            "Sintonías"));
            } else {
                announce(tr("No hay ninguna pista seleccionada en el "
                            "Reproductor Auxiliar"));
            }
            return;
        }
        if (deck == 0 && relay_thread_.joinable() && !relay_stop_.load()) {
            // Reproducir Principal a mano corta la retransmisión, como
            // _play_manual_principal de la app actual.
            stop_relay(false);
            relay_live_.store(false);
        }
        int row = slot.list->currentRow();
        if (row < 0) {
            if (deck == 0) {
                row = 0;  // la app actual selecciona la primera
            } else if (deck == 1) {
                announce(tr("No hay audio cargado en el reproductor de "
                            "Sintonías"));
                return;
            } else {
                announce(tr("No hay ninguna pista seleccionada en el "
                            "Reproductor Auxiliar"));
                return;
            }
        }
        play_row(deck, row);
    }

    void play_row(int deck, int row, int hops = 0) {
        DeckSlot& slot = slots_[deck];
        if (!slot.list || row < 0 || row >= slot.list->count() ||
            !slot.player) {
            return;
        }
        const QString raw = slot.list->item(row)->data(Qt::UserRole).toString();
        // Cambio manual de pista sobre una que suena: la anterior baja con
        // el fundido global de salida en vez de cortar en seco (Rubén, dic
        // 2026), como _stop_decks_with_fade de la app actual.
        if (deck <= 1 && slot.player &&
            srb_deck_state(slot.player) == 1) {
            const QJsonObject f = fades_settings();
            const double fade_s =
                f.value(QStringLiteral("enabled")).toBool(false)
                    ? f.value(QStringLiteral("out")).toDouble(3.0) : 0.0;
            if (fade_s > 0.0 &&
                srb_deck_fade_stop(slot.player, fade_s,
                                   fade_curve_index(
                                       f.value(QStringLiteral("curve"))
                                           .toString())) == 1) {
                slot.after_fade = [this, deck, row, hops] {
                    play_row(deck, row, hops);
                };
                if (deck_poll_) deck_poll_->start(500);
                return;
            }
        }
        stop_deck(deck, false);
        slot.playing_row = row;
        slot.list->setCurrentRow(row);

        // Locución horaria: suena el archivo del minuto, como la app
        // actual; si no se encuentra, se anuncia y se salta a la siguiente
        // entrada (tope: una vuelta completa a la lista).
        if (deck == 0 && raw == QStringLiteral("[LOCUCIÓN HORARIA]")) {
            const QDateTime now = programme_now();
            const QString path = find_time_announcement(now);
            if (path.isEmpty()) {
                announce(tr("%1 no encontrado para locución horaria")
                             .arg(time_announcement_filename(now)));
                if (hops + 1 >= slot.list->count()) {
                    slot.playing_row = -1;
                    return;
                }
                advance_from(deck, row, hops + 1);
                return;
            }
            announce(tr("Locución horaria: %1 horas %2 minutos")
                         .arg(now.time().hour(), 2, 10, QLatin1Char('0'))
                         .arg(now.time().minute(), 2, 10, QLatin1Char('0')));
            const FadeOpts tf = time_fade_opts();
            decode_and_play(0, path, QFileInfo(path).fileName(), false, &tf);
            return;
        }
        // Silencios: ceros, sin anuncio, como la app actual.
        {
            std::vector<float> pcm;
            if (synth_silence(raw, &pcm)) {
                start_playback(deck, pcm, QString(), false, false);
                return;
            }
        }
        // Tonos DTMF/MF generados.
        {
            std::vector<float> pcm;
            QString label;
            if (synth_tone(raw, &pcm, &label)) {
                start_playback(deck, pcm, label, false, true);
                return;
            }
        }
        QString path = raw;
        bool is_random = false;
        QString folder;
        if (raw.startsWith(QStringLiteral("[ALEATORIA]"))) {
            folder = raw.mid(QStringLiteral("[ALEATORIA]").size());
        } else if (deck == 1 && QFileInfo(raw).isDir()) {
            // En Sintonías una carpeta suena como pista aleatoria de ella.
            folder = raw;
        }
        if (!folder.isEmpty()) {
            path = pick_random_audio(folder);
            is_random = true;
            // Como la app actual: evita repetir la última elección de la
            // carpeta (hasta 12 intentos).
            const QString key = QDir(folder).absolutePath().toLower();
            const QString previous = last_random_.value(key);
            for (int i = 0; i < 12 && !path.isEmpty() && path == previous;
                 ++i) {
                path = pick_random_audio(folder);
            }
            if (!path.isEmpty()) last_random_.insert(key, path);
        }
        const bool is_url = path.contains(QStringLiteral("://"));
        // El Auxiliar no reproduce URLs en la app actual.
        if (path.isEmpty() || (!is_url && !QFileInfo::exists(path)) ||
            (deck == 2 && is_url)) {
            if (deck == 0 && !is_random && !path.isEmpty()) {
                announce(tr("Archivo no encontrado: %1")
                             .arg(QFileInfo(path).fileName()));
            } else {
                announce_invalid(deck);
            }
            slot.playing_row = -1;
            return;
        }
        decode_and_play(deck, path, QFileInfo(path).fileName(), is_random);
    }

    // Silencio virtual: pcm de ceros; falso si la entrada no es un silencio.
    bool synth_silence(const QString& raw, std::vector<float>* pcm) {
        if (!raw.startsWith(QStringLiteral("[SILENCIO: ")) ||
            !raw.endsWith(QLatin1Char(']'))) {
            return false;
        }
        bool ok = false;
        const double secs = raw.mid(11, raw.size() - 12).toDouble(&ok);
        if (!ok || secs <= 0 || secs > 3600) return false;
        pcm->assign(size_t(secs * 44100.0) * 2, 0.0f);
        return true;
    }

    // ── Fundidos de música (config "fades" + "folder_fades") ─────────
    // Misma semántica que fades_for / folder_rule / should_trim_silence /
    // playback_fade_options de la app actual.

    struct FadeOpts {
        double in_s = 0.0;
        double out_s = 0.0;
        double overlap_s = 0.0;
        int curve = 0;  // 0 lineal, 1 potencia, 2 logarítmica, 3 rápida, 4 S
        bool trim = false;
        double silence_db = -50.0;
    };

    QJsonObject fades_settings() const {
        return config_object().value(QStringLiteral("fades")).toObject();
    }

    static int fade_curve_index(const QString& name) {
        if (name == QLatin1String("power")) return 1;
        if (name == QLatin1String("log")) return 2;
        if (name == QLatin1String("fast")) return 3;
        if (name == QLatin1String("smooth")) return 4;
        return 0;  // linear
    }

    // Ruta de carpeta normalizada, como os.path.normcase(os.path.realpath()).
    static QString norm_folder(const QString& p) {
        QString c = QFileInfo(p).canonicalFilePath();
        if (c.isEmpty()) c = QDir::cleanPath(QDir(p).absolutePath());
#ifdef Q_OS_WIN
        c = c.toLower();
#endif
        return c;
    }

    // Regla de carpeta aplicable a una pista: coincide por ruta normalizada,
    // gana la carpeta más larga y las reglas recursivas cubren subcarpetas,
    // como folder_rule de la app actual.
    QJsonObject folder_fade_rule(const QString& path) const {
        QString folder_path;
        if (path.startsWith(QStringLiteral("[ALEATORIA]"))) {
            folder_path = path.mid(QStringLiteral("[ALEATORIA]").size())
                              .split(QLatin1Char('?')).first().trimmed();
        } else if (QFileInfo(path).isDir()) {
            folder_path = path;
        } else {
            folder_path = QFileInfo(path).absolutePath();
        }
        const QString folder = norm_folder(folder_path);
        QJsonObject best;
        int best_len = -1;
        const QJsonArray rules = config_object()
            .value(QStringLiteral("folder_fades")).toArray();
        for (const QJsonValue& v : rules) {
            const QJsonObject rule = v.toObject();
            const QString root = norm_folder(
                rule.value(QStringLiteral("folder")).toString());
            if (root.isEmpty()) continue;
            bool match = folder == root;
            if (!match && rule.value(QStringLiteral("recursive")).toBool(true)) {
                const QString prefix = root.endsWith(QLatin1Char('/'))
                    ? root : root + QLatin1Char('/');
                match = folder.startsWith(prefix);
            }
            if (match && root.size() > best_len) {
                best_len = root.size();
                best = rule;
            }
        }
        return best;
    }

    // Fundidos que aplican a una pista: ajustes globales fusionados con la
    // regla de su carpeta, como fades_for de la app actual. Los elementos
    // especiales (tonos y silencios) nunca llevan fundido.
    QJsonObject fades_for(const QString& path) const {
        const QString base = QFileInfo(path).fileName();
        if (path.startsWith(QStringLiteral("[SRB-TONE:")) ||
            path.startsWith(QStringLiteral("[SILENCIO: ")) ||
            base.startsWith(QStringLiteral("SILENCIO_ZERO_")) ||
            ((base.startsWith(QStringLiteral("DTMF_ZERO_")) ||
              base.startsWith(QStringLiteral("MF_ZERO_"))) &&
             QFileInfo(path).dir().dirName() ==
                 QLatin1String("tonos_dtmf"))) {
            QJsonObject none;
            none[QStringLiteral("enabled")] = false;
            none[QStringLiteral("in")] = 0.0;
            none[QStringLiteral("out")] = 0.0;
            none[QStringLiteral("overlap")] = 0.0;
            return none;
        }
        // Valores por defecto, como fade_settings de la app actual.
        QJsonObject f;
        f[QStringLiteral("curve")] = QStringLiteral("fast");
        f[QStringLiteral("enabled")] = false;
        f[QStringLiteral("in")] = 2.0;
        f[QStringLiteral("out")] = 3.0;
        f[QStringLiteral("overlap")] = 3.0;
        f[QStringLiteral("trim_silence")] = true;
        f[QStringLiteral("silence_db")] = -50;
        const QJsonObject saved = fades_settings();
        for (auto it = saved.constBegin(); it != saved.constEnd(); ++it) {
            f.insert(it.key(), it.value());
        }
        const QJsonObject rule = folder_fade_rule(path);
        for (auto it = rule.constBegin(); it != rule.constEnd(); ++it) {
            f.insert(it.key(), it.value());
        }
        return f;
    }

    // Recorte de silencios: opción global activa y la carpeta no lo excluye,
    // como should_trim_silence de la app actual.
    bool should_trim_silence(const QString& path) const {
        if (!fades_settings().value(QStringLiteral("trim_silence"))
                 .toBool(true)) {
            return false;
        }
        return !fades_for(path)
            .value(QStringLiteral("exclude_silence")).toBool(false);
    }

    // Fundidos de reproducción de una pista, como playback_fade_options de
    // la app actual: entrada/salida y solape solo si están activados.
    FadeOpts playback_fade_opts(const QString& path) const {
        FadeOpts o;
        if (path.isEmpty()) return o;
        const QJsonObject f = fades_for(path);
        o.curve = fade_curve_index(
            f.value(QStringLiteral("curve")).toString());
        if (f.value(QStringLiteral("enabled")).toBool(false)) {
            o.in_s = f.value(QStringLiteral("in")).toDouble(2.0);
            o.out_s = f.value(QStringLiteral("out")).toDouble(3.0);
            o.overlap_s = f.value(QStringLiteral("overlap")).toDouble(3.0);
        }
        o.trim = should_trim_silence(path);
        o.silence_db = fades_settings()
            .value(QStringLiteral("silence_db")).toDouble(-50);
        return o;
    }

    // Fundidos de las locuciones horarias (time_announcement.fades), con los
    // mismos por defecto que time_fades de la app actual.
    FadeOpts time_fade_opts() const {
        FadeOpts o;
        const QJsonObject f = time_announcement_config()
            .value(QStringLiteral("fades")).toObject();
        o.curve = fade_curve_index(
            f.value(QStringLiteral("curve")).toString(QStringLiteral("linear")));
        if (f.value(QStringLiteral("enabled")).toBool(true)) {
            o.in_s = f.value(QStringLiteral("in")).toDouble(0.0);
            o.out_s = f.value(QStringLiteral("out")).toDouble(0.0);
        }
        // Adelanto de la siguiente pista (solape horario), como
        // time_fades["overlap"] de la app actual.
        o.overlap_s = f.value(QStringLiteral("overlap")).toDouble(0.0);
        return o;
    }

    // Fundidos de los toks (time_announcement.toks.fades, siempre lineales,
    // como la app actual).
    FadeOpts toks_fade_opts() const {
        FadeOpts o;
        const QJsonObject f = time_announcement_config()
            .value(QStringLiteral("toks")).toObject()
            .value(QStringLiteral("fades")).toObject();
        o.in_s = f.value(QStringLiteral("in")).toDouble(0.0);
        o.out_s = f.value(QStringLiteral("out")).toDouble(0.0);
        return o;
    }

    // Recorte de silencios del PCM decodificado, como player.py.
    static void trim_pcm(std::vector<float>* pcm, double silence_db) {
        if (!pcm || pcm->empty()) return;
        std::int64_t s = 0, e = 0;
        const std::int64_t len = srb_trim_silence(
            pcm->data(), std::int64_t(pcm->size() / 2), silence_db, &s, &e);
        if (len > 0 && (s > 0 || e < std::int64_t(pcm->size() / 2))) {
            pcm->erase(pcm->begin() + e * 2, pcm->end());
            pcm->erase(pcm->begin(), pcm->begin() + s * 2);
        }
    }

    void decode_and_play(int deck, const QString& path, const QString& name,
                         bool is_random, const FadeOpts* fades = nullptr) {
        DeckSlot& slot = slots_[deck];
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) {
            announce_invalid(deck);
            slot.playing_row = -1;
            return;
        }
        slot.pending_name = name;
        slot.pending_random = is_random;
        slot.pending_path = path;
        if (fades) {
            slot.pending_fades = *fades;
            slot.pending_fades_set = true;
        } else {
            slot.pending_fades_set = false;
        }
        auto* proc = new QProcess(this);
        slot.decode = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error");
        if (path.contains(QStringLiteral("://"))) {
            args << QStringLiteral("-rw_timeout")
                 << QStringLiteral("15000000");
        }
        args << QStringLiteral("-i") << path << QStringLiteral("-vn")
             << QStringLiteral("-ac") << QStringLiteral("2")
             << QStringLiteral("-ar") << QStringLiteral("44100")
             << QStringLiteral("-f") << QStringLiteral("f32le")
             << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, deck, proc](int code, QProcess::ExitStatus) {
                    on_decoded(deck, proc, code);
                });
        if (!slot.decode_timeout) {
            slot.decode_timeout = new QTimer(this);
            slot.decode_timeout->setSingleShot(true);
            connect(slot.decode_timeout, &QTimer::timeout, this,
                    [this, deck] {
                        if (slots_[deck].decode) slots_[deck].decode->kill();
                    });
        }
        slot.decode_timeout->start(120000);  // como la app actual: 120 s
        connect(proc, &QProcess::errorOccurred, this,
                [this, deck, proc](QProcess::ProcessError error) {
                    if (error == QProcess::FailedToStart && deck == 0 &&
                        event_playing_ && (relay_dtmf_active_ || event_podcast_playing_)) {
                        on_decoded(deck, proc, -1);
                    }
                });
        proc->start(exe, args);
    }

    void on_decoded(int deck, QProcess* proc, int code) {
        DeckSlot& slot = slots_[deck];
        if (proc != slot.decode) {
            proc->deleteLater();
            return;
        }
        slot.decode = nullptr;
        if (slot.decode_timeout) slot.decode_timeout->stop();
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;  // ~45 min estéreo
        if (code != 0 || out.size() < 8 || out.size() > kMaxBytes ||
            (out.size() % 8)) {
            announce_invalid(deck);
            slot.playing_row = -1;
            if (deck == 0 && event_playing_ &&
                (relay_dtmf_active_ || event_podcast_playing_)) {
                on_track_finished(deck, -1);
            }
            return;
        }
        std::vector<float> pcm(size_t(out.size() / 4));
        std::memcpy(pcm.data(), out.constData(), size_t(out.size()));
        const FadeOpts* fades =
            slot.pending_fades_set ? &slot.pending_fades : nullptr;
        start_playback(deck, pcm, slot.pending_name, slot.pending_random,
                       true, -1, slot.pending_path, fades);
        slot.pending_fades_set = false;
        if (deck == 0 && event_playing_ &&
            (relay_dtmf_active_ || event_podcast_playing_) &&
            (!slot.player || srb_deck_state(slot.player) != 1)) {
            on_track_finished(deck, -1);
        }
    }

    // volume_pct >= 0 fuerza el volumen (toks); < 0 usa el del deck.
    // fades == nullptr: los de la pista según la configuración de fundidos.
    void start_playback(int deck, std::vector<float>& pcm,
                        const QString& name, bool is_random,
                        bool announce_it, int volume_pct = -1,
                        const QString& path = QString(),
                        const FadeOpts* fades = nullptr) {
        DeckSlot& slot = slots_[deck];
        if (!slot.player) return;
        slot.playing_path = path;
        FadeOpts computed;
        if (!fades) {
            computed = playback_fade_opts(path);
            fades = &computed;
        }
        if (fades->trim) trim_pcm(&pcm, fades->silence_db);
        if (srb_deck_load(slot.player, pcm.data(),
                          int64_t(pcm.size() / 2)) < 0) {
            announce_invalid(deck);
            slot.playing_row = -1;
            return;
        }
        srb_deck_set_fade(slot.player, fades->in_s, fades->out_s,
                          fades->curve);
        const QJsonObject audio = config_object()
            .value(QStringLiteral("audio")).toObject();
        // Todos los reproductores salen por Master 1 (dispositivo y volumen
        // de salida configurados), como la app actual los manda al bus de
        // emisión; Master 2 y los monitores llegan con el bus (F6c).
        const QString track_key = deck == 0 ? QStringLiteral("principal_volume")
            : deck == 1 ? QStringLiteral("sintonias_volume")
                        : QStringLiteral("auxiliar_volume");
        const double volume =
            (volume_pct >= 0 ? qBound(0, volume_pct, 100)
                             : audio.value(track_key).toInt(100)) / 100.0;
        char err[256] = {0};
        apply_ducks(false);
        if (play_all_outputs(slot.player, audio, volume, err, sizeof(err)) != 0) {
            return;
        }
        if (announce_it && (deck != 1 || sintonias_announce_)) {
            const double secs = double(pcm.size() / 2) / 44100.0;
            // Sintonías anuncia siempre "Pista", incluso en aleatorias,
            // como la app actual.
            const QString kind =
                (deck != 1 && is_random) ? tr("Pista aleatoria")
                                         : tr("Pista");
            announce(tr("%1, duración %2, hora %3, %4, En emisión en %5")
                         .arg(name)
                         .arg(format_duration(secs))
                         .arg(QTime::currentTime().toString(
                             QStringLiteral("HH:mm:ss")))
                         .arg(kind)
                         .arg(deck_name(deck)));
        }
        // An independent cart does not replace Principal's metadata.
        if (deck == 0 && !name.isEmpty()) {
            set_emission_title(QFileInfo(name).completeBaseName());
        }
        if (deck_poll_) deck_poll_->start(500);
        // Al empezar una canción en Principal: música de la franja,
        // Presentador y AutoIntro, como intro_music_started de la app.
        if (deck == 0 && !path.isEmpty() && QFileInfo(path).isFile()) {
            on_music_started(path);
        }
    }

    void poll_decks() {
        bool any_playing = false;
        // Arranques diferidos al completarse una parada con fundido (cambio
        // manual de pista, entrada de evento), como _fade_out_decks_then.
        for (int deck = 0; deck < 3; ++deck) {
            DeckSlot& slot = slots_[deck];
            if (slot.after_fade && slot.player &&
                (srb_deck_state(slot.player) == 0 ||
                 (deck == 1 && srb_deck_state(slot.player) != 1))) {
                auto after = std::move(slot.after_fade);
                slot.after_fade = nullptr;
                after();
            }
            if (slot.after_fade) any_playing = true;
        }
        for (int deck = 0; deck < 3; ++deck) {
            DeckSlot& slot = slots_[deck];
            if (!slot.player) continue;
            const int state = srb_deck_state(slot.player);
            if (state == 1) {
                if (deck == 0 && slot.podcast_input && !podcast_pending_announcement_.isEmpty() &&
                    srb_deck_position(slot.player) > 0) {
                    announce(tr("%1, en emisión en Principal").arg(podcast_pending_announcement_));
                    podcast_pending_announcement_.clear();
                }
                any_playing = true;
                continue;
            }
            if (slot.playing_row == -1 &&
                !(deck == 0 && event_playing_ &&
                  (relay_dtmf_active_ || event_podcast_playing_))) {
                continue;  // ya gestionado
            }
            if (state == 3) {
                slot.podcast_input.reset();
                announce_invalid(deck);
                slot.playing_row = -1;
                slot.playing_path.clear();
                if (deck == 0 && event_playing_ &&
                    (relay_dtmf_active_ || event_podcast_playing_)) {
                    on_track_finished(deck, -1);
                }
                continue;
            }
            if (state == 2) {
                slot.podcast_input.reset();
                const int row = slot.playing_row;
                slot.playing_row = -1;
                slot.playing_path.clear();
                on_track_finished(deck, qMax(-1, row));
                if (srb_deck_state(slot.player) == 1) any_playing = true;
            }
        }
        if (slots_[0].player && srb_deck_state(slots_[0].player) != 1) {
            toks_on_principal_ = false;
        }
        if (pisador_player_) {
            const int state = srb_deck_state(pisador_player_);
            if (state == 1) {
                any_playing = true;
            } else if (state == 3) {
                char err[256] = {0};
                srb_deck_error(pisador_player_, err, sizeof(err));
                announce(tr("Error reproduciendo pisador %1: %2")
                             .arg(pisador_playing_label_)
                             .arg(QString::fromUtf8(err)));
                srb_deck_stop(pisador_player_);
            }
        }
        for (void* extra : {intro_player_, toks_player_, hora_player_}) {
            if (!extra) continue;
            const int state = srb_deck_state(extra);
            if (state == 1) {
                any_playing = true;
            } else if (state == 3) {
                char err[256] = {0};
                srb_deck_error(extra, err, sizeof(err));
                announce(tr("Error reproduciendo la locución o los tonos "
                            "horarios: %1").arg(QString::fromUtf8(err)));
                srb_deck_stop(extra);
            }
        }
        for (int i = overlay_decks_.size() - 1; i >= 0; --i) {
            OverlayDeck* ov = overlay_decks_.at(i);
            if (!ov->player) {
                any_playing = true;  // decodificando
                continue;
            }
            const int state = srb_deck_state(ov->player);
            if (state == 1) {
                any_playing = true;
                continue;
            }
            if (state == 3) {
                char err[256] = {0};
                srb_deck_error(ov->player, err, sizeof(err));
                announce(tr("Error en evento superpuesto: %1")
                             .arg(QString::fromUtf8(err)));
            }
            // Terminado o con error: fuera, como la poda de la app actual.
            cleanup_overlay(ov);
        }
        update_toks_prefade_gain();
        watch_crossfade_generation();
        maybe_crossfade_principal();
        if (!any_playing && deck_poll_) deck_poll_->stop();
    }

    // ── Fundido solapado de la cadena de Principal ────────────────────
    // Con el solape configurado y las guardas de la app actual (sin bloqueo
    // de eventos, sin evento u horario a punto, sin eventos en espera y
    // lista con al menos 2 pistas), la siguiente pista se decodifica con
    // antelación y el deck la mezcla él mismo al llegar al solape.

    void cancel_xfade() {
        ++xfade_ticket_;
        if (xfade_decode_) {
            xfade_decode_->kill();
            xfade_decode_->deleteLater();
            xfade_decode_ = nullptr;
        }
        if (xfade_timeout_) xfade_timeout_->stop();
        xfade_row_ = -1;
        xfade_pending_row_ = -1;
        xfade_path_.clear();
        xfade_failed_path_.clear();
        xfade_overlap_s_ = 0.0;
        xfade_queued_path_.clear();
    }

    // Siguiente fila de música real de Principal tras row (salta silencios,
    // tonos y la locución horaria, que no llevan fundido); -1 si no hay.
    int next_music_row(int row) const {
        const DeckSlot& slot = slots_[0];
        const int count = slot.list ? slot.list->count() : 0;
        for (int i = 1; i <= count; ++i) {
            const int r = (row + i) % count;
            const QString raw =
                slot.list->item(r)->data(Qt::UserRole).toString();
            if (raw == QStringLiteral("[LOCUCIÓN HORARIA]")) continue;
            if (raw.startsWith(QStringLiteral("[SILENCIO: "))) continue;
            if (raw.startsWith(QStringLiteral("[SRB-TONE:"))) continue;
            return r;
        }
        return -1;
    }

    // ¿Evento, toks o locución a punto de saltar en los próximos `secs`?
    // Guarda del solape, como _event_due_soon/_hourly_due_soon de la app.
    bool event_or_hourly_due_soon(int secs) {
        const QDateTime now = programme_now();
        const QDateTime limit = now.addSecs(secs);
        for (const QJsonObject& ev : events_) {
            if (ev.value(QStringLiteral("disabled")).toBool(false)) continue;
            if (ev.value(QStringLiteral("kind")).toString() ==
                QStringLiteral("Superpuesto")) {
                continue;
            }
            QJsonArray scheds = ev.value(QStringLiteral("schedules")).toArray();
            if (scheds.isEmpty()) {
                // Reglas sintetizadas, como event_programmed_this_minute.
                const QJsonValue times = ev.value(QStringLiteral("times"));
                if (times.isArray() && !times.toArray().isEmpty()) {
                    for (const QJsonValue& t : times.toArray()) {
                        QJsonObject rule;
                        rule[QStringLiteral("time")] = t;
                        rule[QStringLiteral("days")] =
                            ev.value(QStringLiteral("days"));
                        scheds.append(rule);
                    }
                } else {
                    QJsonObject rule;
                    rule[QStringLiteral("time")] =
                        ev.value(QStringLiteral("time"));
                    rule[QStringLiteral("days")] =
                        ev.value(QStringLiteral("days"));
                    scheds.append(rule);
                }
            }
            for (const QJsonValue& rv : scheds) {
                const QJsonObject rule = rv.toObject();
                const QStringList parts = rule.value(QStringLiteral("time"))
                    .toString().split(QLatin1Char(':'));
                if (parts.size() < 2) continue;
                bool ok_h = false, ok_m = false, ok_s = false;
                const int hour = parts.at(0).toInt(&ok_h);
                const int minute = parts.at(1).toInt(&ok_m);
                const int second =
                    parts.size() > 2 ? parts.at(2).toInt(&ok_s) : 0;
                if (!ok_h || !ok_m) continue;
                if (parts.size() > 2 && !ok_s) continue;
                QSet<int> days;
                for (const QJsonValue& d :
                     rule.value(QStringLiteral("days")).toArray()) {
                    days << d.toInt(-1);
                }
                for (int add = 0; add <= 1; ++add) {
                    const QDate day = now.date().addDays(add);
                    if (!days.contains(day.dayOfWeek() - 1)) continue;
                    const QDateTime t(day, QTime(hour, minute, second));
                    if (t > now && t <= limit) return true;
                }
            }
        }
        const QJsonObject ta = time_announcement_config();
        const QJsonObject toks =
            ta.value(QStringLiteral("toks")).toObject();
        if (toks.value(QStringLiteral("enabled")).toBool(false)) {
            const bool half = toks.value(QStringLiteral("half")).toBool(true);
            const bool whole = toks.value(QStringLiteral("hour")).toBool(true);
            for (int s = 1; s <= secs; ++s) {
                const QDateTime t = now.addSecs(s);
                if (t.time().second() != 55) continue;
                if (!((t.time().minute() == 29 && half) ||
                      (t.time().minute() == 59 && whole))) {
                    continue;
                }
                return true;
            }
        }
        if (ta.value(QStringLiteral("enabled")).toBool(true)) {
            QList<int> minutes;
            if (ta.contains(QStringLiteral("minutes"))) {
                for (const QJsonValue& v :
                     ta.value(QStringLiteral("minutes")).toArray()) {
                    minutes << v.toInt();
                }
            } else {
                minutes << 0;
            }
            for (int s = 1; s <= secs; ++s) {
                const QDateTime t = now.addSecs(s);
                if (t.time().second() == 0 &&
                    minutes.contains(t.time().minute())) {
                    return true;
                }
            }
        }
        return false;
    }

    void maybe_crossfade_principal() {
        // Sin solape mientras suena la retransmisión, como la app actual.
        if (relay_live_.load()) return;
        DeckSlot& slot = slots_[0];
        if (!slot.player || srb_deck_state(slot.player) != 1) return;
        if (slot.playing_row < 0 || slot.playing_path.isEmpty()) return;
        if (event_playing_ || !event_m3u_remaining_.isEmpty()) return;
        if (event_lock_active_ || toks_prefade_armed_) return;
        if (!pending_events_.isEmpty()) return;
        if (xfade_decode_ || xfade_pending_row_ >= 0) return;
        if (xfade_failed_path_ == slot.playing_path) return;  // ya falló
        if (srb_deck_next_armed(slot.player)) return;
        // Sonando la locución horaria, el solape es su adelanto
        // configurado (time_advance de la app actual), no el de carpeta.
        const bool hourly_playing =
            slot.list && slot.playing_row < slot.list->count() &&
            slot.list->item(slot.playing_row)
                    ->data(Qt::UserRole)
                    .toString() == QStringLiteral("[LOCUCIÓN HORARIA]");
        const FadeOpts o = hourly_playing
                               ? time_fade_opts()
                               : playback_fade_opts(slot.playing_path);
        if (o.overlap_s <= 0.0) return;
        const double remaining = double(srb_deck_frames(slot.player) -
                                        srb_deck_position(slot.player)) /
                                 44100.0;
        if (remaining > o.overlap_s + 3.0) return;  // margen para decodificar
        if (remaining <= 0.2) return;               // demasiado tarde
        if (event_or_hourly_due_soon(int(o.overlap_s) + 2)) return;
        // When the queue has a Principal track, overlap into that track.
        prune_priority_queue();
        int row = -1;
        QString raw;
        QString queued_path;
        if (!priority_queue_.isEmpty()) {
            raw = priority_queue_.first().second;
            if (raw.startsWith(QStringLiteral("[")) &&
                !raw.startsWith(QStringLiteral("[ALEATORIA]"))) {
                return;  // marcas y locución: entran por la cadena normal
            }
            row = find_path_row(slot.list, raw);
            if (row < 0) return;
            queued_path = raw;
        } else {
            if (!slot.list || slot.list->count() < 2) return;
            row = next_music_row(slot.playing_row);
            if (row < 0) return;
            // Resuelve la fila como play_row: [ALEATORIA] suena una pista
            // aleatoria de la carpeta.
            raw = slot.list->item(row)->data(Qt::UserRole).toString();
        }
        QString path = raw;
        bool is_random = false;
        if (raw.startsWith(QStringLiteral("[ALEATORIA]"))) {
            const QString folder =
                raw.mid(QStringLiteral("[ALEATORIA]").size());
            path = pick_random_audio(folder);
            is_random = true;
        }
        if (path.isEmpty() ||
            (!path.contains(QStringLiteral("://")) &&
             !QFileInfo::exists(path))) {
            return;
        }
        start_xfade_decode(row, path, QFileInfo(path).fileName(), is_random,
                           o.overlap_s, queued_path);
    }

    void start_xfade_decode(int row, const QString& path, const QString& name,
                            bool is_random, double overlap_s,
                            const QString& queued_path) {
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) return;
        cancel_xfade();
        xfade_queued_path_ = queued_path;
        xfade_row_ = row;
        xfade_path_ = path;
        xfade_name_ = name;
        xfade_random_ = is_random;
        xfade_fades_ = playback_fade_opts(path);
        xfade_overlap_s_ = overlap_s;
        const quint64 ticket = xfade_ticket_;
        auto* proc = new QProcess(this);
        xfade_decode_ = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error");
        if (path.contains(QStringLiteral("://"))) {
            args << QStringLiteral("-rw_timeout")
                 << QStringLiteral("15000000");
        }
        args << QStringLiteral("-i") << path << QStringLiteral("-vn")
             << QStringLiteral("-ac") << QStringLiteral("2")
             << QStringLiteral("-ar") << QStringLiteral("44100")
             << QStringLiteral("-f") << QStringLiteral("f32le")
             << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, proc, ticket](int code, QProcess::ExitStatus) {
                    on_xfade_decoded(proc, ticket, code);
                });
        if (!xfade_timeout_) {
            xfade_timeout_ = new QTimer(this);
            xfade_timeout_->setSingleShot(true);
            connect(xfade_timeout_, &QTimer::timeout, this, [this] {
                if (xfade_decode_) xfade_decode_->kill();
            });
        }
        xfade_timeout_->start(120000);  // como la app actual: 120 s
        proc->start(exe, args);
    }

    void on_xfade_decoded(QProcess* proc, quint64 ticket, int code) {
        if (proc != xfade_decode_) {
            proc->deleteLater();
            return;
        }
        xfade_decode_ = nullptr;
        if (xfade_timeout_) xfade_timeout_->stop();
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;
        if (ticket != xfade_ticket_ || code != 0 || out.size() < 8 ||
            out.size() > kMaxBytes || (out.size() % 8)) {
            // Inválido: la cadena normal sigue; no reintentar en esta pista.
            if (ticket == xfade_ticket_) {
                xfade_failed_path_ = slots_[0].playing_path;
                xfade_queued_path_.clear();
            }
            return;
        }
        DeckSlot& slot = slots_[0];
        if (!slot.player || srb_deck_state(slot.player) != 1) return;
        std::vector<float> pcm(size_t(out.size() / 4));
        std::memcpy(pcm.data(), out.constData(), size_t(out.size()));
        if (xfade_fades_.trim) trim_pcm(&pcm, xfade_fades_.silence_db);
        const int rc = srb_deck_queue_next(
            slot.player, pcm.data(), std::int64_t(pcm.size() / 2),
            xfade_overlap_s_, xfade_fades_.in_s, xfade_fades_.out_s,
            xfade_fades_.curve);
        if (rc == 1) {
            xfade_pending_row_ = xfade_row_;
            xfade_gen_seen_ = srb_deck_generation(slot.player);
            if (!xfade_queued_path_.isEmpty()) {
                // La entrada de la cola que entró por el solape sale de
                // ella, como el pop de _next_track_deck en la app actual.
                for (int i = 0; i < priority_queue_.size(); ++i) {
                    if (priority_queue_.at(i).first == 0 &&
                        priority_queue_.at(i).second == xfade_queued_path_) {
                        priority_queue_.removeAt(i);
                        break;
                    }
                }
            }
        }
        xfade_queued_path_.clear();
        // Si la pista terminó antes, la cadena normal (estado 2) avanza.
    }

    // Tras un solape interno del deck la pista nueva ya suena: refresca
    // fila, título y hooks, como el avance de la cadena de la app actual.
    void watch_crossfade_generation() {
        if (xfade_pending_row_ < 0 || !slots_[0].player) return;
        if (srb_deck_generation(slots_[0].player) == xfade_gen_seen_) return;
        DeckSlot& slot = slots_[0];
        const int row = xfade_pending_row_;
        xfade_pending_row_ = -1;
        slot.playing_row = row;
        slot.playing_path = xfade_path_;
        if (slot.list) slot.list->setCurrentRow(row);
        const double secs =
            double(srb_deck_frames(slot.player)) / 44100.0;
        const QString kind = xfade_random_ ? tr("Pista aleatoria")
                                           : tr("Pista");
        announce(tr("%1, duración %2, hora %3, %4, En emisión en %5")
                     .arg(xfade_name_)
                     .arg(format_duration(secs))
                     .arg(QTime::currentTime().toString(
                         QStringLiteral("HH:mm:ss")))
                     .arg(kind)
                     .arg(deck_name(0)));
        if (!xfade_name_.isEmpty()) {
            set_emission_title(QFileInfo(xfade_name_).completeBaseName());
        }
        if (QFileInfo(xfade_path_).isFile()) on_music_started(xfade_path_);
        save_playlist_session();
    }

    // Ganancia del pre-fundido de toks: baja linealmente hasta el segundo
    // 55, como la rampa del bus de la app actual.
    void update_toks_prefade_gain() {
        if (!toks_prefade_armed_) return;
        const double remain = std::chrono::duration<double>(
            toks_prefade_deadline_ - std::chrono::steady_clock::now()).count();
        double g = toks_prefade_duration_ > 0.0
            ? remain / toks_prefade_duration_ : 0.0;
        g = qBound(0.0, g, 1.0);
        if (std::abs(g - toks_prefade_gain_) > 0.005) {
            toks_prefade_gain_ = g;
            apply_ducks(false);
        }
    }

    void disarm_toks_prefade(bool restore) {
        if (!toks_prefade_armed_) return;
        toks_prefade_armed_ = false;
        toks_prefade_gain_ = 1.0;
        if (restore) apply_ducks(false);
    }

    // Al terminar una pista, como _on_deck_finished de la app actual.
    void on_track_finished(int deck, int row) {
        if (deck == 1) {
            const auto& cart = sintonias_active_slot_;
            const auto path = cart.value(QStringLiteral("path")).toString();
            if (cart.value(QStringLiteral("repeat")).toBool() && QFileInfo(path).isFile())
                start_sintonia_file(cart, false);
            else {
                sintonias_active_slot_ = {};
                sintonias_key_slot_ = {-1, -1};
            }
            return;
        }
        if (deck == 2) return;  // el Auxiliar no encadena
        // Un evento con lista .m3u encadena la siguiente entrada en
        // Principal, conservando el cursor de reanudación de la lista.
        if (deck == 0 && !event_m3u_remaining_.isEmpty()) {
            slots_[0].playing_row = row;
            if (play_event_entry(event_m3u_remaining_.takeFirst()) ||
                !relay_dtmf_active_) return;
        }
        // El evento que sonaba en Principal terminó: se detiene la
        // grabación que él mismo inició, si la hay.
        if (deck == 0 && event_playing_) {
            podcast_pending_announcement_.clear();
            const bool podcast_with_no_cursor = event_podcast_playing_ && row < 0;
            event_podcast_playing_ = false;
            event_playing_ = false;
            maybe_stop_event_recording();
            // La retransmisión pausada por el evento se reanuda (no durante
            // la cadena de eventos de un tono de desconexión).
            if (!relay_dtmf_active_) relay_local_break_.store(false);
            if (podcast_with_no_cursor && !relay_dtmf_active_) return;
        }
        if (relay_dtmf_active_) {
            QTimer::singleShot(0, this, [this] { dtmf_next(); });
            return;
        }
        // Al terminar una pista sale primero el evento en espera, como
        // _on_deck_finished de la app actual; la lista retoma su cursor
        // cuando el evento termina.
        if (deck == 0 && !scheduler_paused_ && !relay_holds_events() &&
            !pending_events_.isEmpty() &&
            (!event_lock_active_ || !is_podcast(pending_events_.first()))) {
            while (!pending_events_.isEmpty()) {
                const QJsonObject head = pending_events_.first();
                if (head.contains(QStringLiteral("_podcast_wait")) ||
                    (event_lock_active_ && is_podcast(head))) break;
                const QJsonObject ev = pending_events_.takeFirst();
                if (event_wait_expired(ev)) {
                    announce(tr("Evento %1: tiempo de espera agotado. Evento "
                                "descartado.")
                                 .arg(ev.value(QStringLiteral("name"))
                                          .toString()));
                    continue;
                }
                if (execute_audio_event(ev)) {
                    if (is_podcast(ev) && !ev.contains(QStringLiteral("_podcast_path"))) break;
                    slots_[0].playing_row = row;
                    return;
                }
            }
        }
        // Avance automático a la siguiente pista, como la app actual;
        // antes se consume la cola de prioridad, si la hay.
        if (!play_from_priority_queue(0)) advance_from(0, row);
    }

    void advance_from(int deck, int row, int hops = 0) {
        DeckSlot& slot = slots_[deck];
        const int count = slot.list ? slot.list->count() : 0;
        if (count > 0) play_row(deck, (row + 1) % count, hops);
    }

    // N: siguiente pista de la lista Principal, como la app actual.
    void next_track() {
        DeckSlot& slot = slots_[0];
        const int count = slot.list ? slot.list->count() : 0;
        if (!count) {
            announce(tr("La Lista Principal está vacía"));
            return;
        }
        const int base = slot.playing_row >= 0
            ? slot.playing_row : slot.list->currentRow();
        play_row(0, ((base < 0 ? 0 : base) + 1) % count);
    }

    // Fila de una ruta en una lista, o -1.
    int find_path_row(QListWidget* list, const QString& path) const {
        if (!list) return -1;
        for (int i = 0; i < list->count(); ++i) {
            if (list->item(i)->data(Qt::UserRole).toString() == path) {
                return i;
            }
        }
        return -1;
    }

    // Quita de la cola las entradas cuya pista ya no está en su lista,
    // como _prune_priority_queue de la app actual.
    void prune_priority_queue() {
        if (priority_queue_.isEmpty()) return;
        QSet<QString> principal_paths;
        if (principal_list_) {
            for (int i = 0; i < principal_list_->count(); ++i) {
                principal_paths.insert(
                    principal_list_->item(i)->data(Qt::UserRole).toString());
            }
        }
        for (int i = priority_queue_.size() - 1; i >= 0; --i) {
            const QPair<int, QString>& e = priority_queue_.at(i);
            const bool ok = e.first == 0 && principal_paths.contains(e.second);
            if (!ok) priority_queue_.removeAt(i);
        }
    }

    // Rutas marcadas de una lista; si no hay ninguna, la actual, como
    // _marked_paths de la app actual.
    QStringList marked_or_current_paths(QListWidget* list) const {
        QStringList paths;
        if (!list) return paths;
        for (int i = 0; i < list->count(); ++i) {
            if (list->item(i)->data(Qt::UserRole + 1).toBool()) {
                paths << list->item(i)->data(Qt::UserRole).toString();
            }
        }
        if (paths.isEmpty() && list->currentItem()) {
            paths << list->currentItem()->data(Qt::UserRole).toString();
        }
        return paths;
    }

    // Encola las rutas dadas con su origen y anuncia el total, como
    // _queue_marked de la app actual.
    void queue_paths(const QStringList& paths, int origin) {
        if (origin != 0 || paths.isEmpty()) return;
        for (const QString& p : paths) {
            if (!p.isEmpty()) priority_queue_.append({origin, p});
        }
        announce(tr("%1 pistas añadidas a la cola de Principal. "
                    "Total %2")
                     .arg(paths.size())
                     .arg(priority_queue_.size()));
    }

    // Saca de la cola las rutas dadas de un origen y anuncia cuántas,
    // como _unqueue_marked de la app actual.
    void unqueue_paths(const QStringList& paths, int origin) {
        const int before = priority_queue_.size();
        for (int i = priority_queue_.size() - 1; i >= 0; --i) {
            const QPair<int, QString>& e = priority_queue_.at(i);
            if (e.first == origin && paths.contains(e.second)) {
                priority_queue_.removeAt(i);
            }
        }
        announce(tr("%1 pistas retiradas de la cola de Principal")
                     .arg(before - priority_queue_.size()));
    }

    // Q / Mayús+Q sobre la lista con el foco, como _queue_for_focus de la
    // app actual: el Auxiliar no tiene cola.
    void queue_marked() {
        QWidget* fw = QApplication::focusWidget();
        if (fw == slots_[2].list) {
            announce(tr("El reproductor Auxiliar no tiene cola"));
            return;
        }
        if (fw == principal_list_) {
            queue_paths(marked_or_current_paths(principal_list_), 0);
        }
    }

    void unqueue_marked() {
        QWidget* fw = QApplication::focusWidget();
        if (fw == slots_[2].list) {
            announce(tr("El reproductor Auxiliar no tiene cola"));
            return;
        }
        if (fw == principal_list_) {
            unqueue_paths(marked_or_current_paths(principal_list_), 0);
        }
    }

    // Only Principal can consume the programme music queue.
    bool play_from_priority_queue(int consumer) {
        if (consumer != 0) return false;
        prune_priority_queue();
        while (!priority_queue_.isEmpty()) {
            const auto entry = priority_queue_.takeFirst();
            const int row = find_path_row(principal_list_, entry.second);
            if (row < 0) continue;
            principal_list_->setCurrentRow(row);
            play_row(0, row);
            return true;
        }
        return false;
    }

    void play_sintonia(int index) {
        if (sintonia_page_ < 0 || sintonia_page_ >= sintonia_pages_.size()) return;
        const QPair<int, int> key{sintonia_page_, index};
        auto& deck = slots_[1];
        const int state = deck.player ? srb_deck_state(deck.player) : 0;
        const bool repeating = sintonias_active_slot_.value(QStringLiteral("repeat")).toBool();
        if (sintonias_key_slot_ == key && (deck.decode || deck.after_fade || state == 1 ||
                                           (state == 2 && repeating))) {
            stop_deck(1, true);
            return;
        }
        play_sintonia_slot(pisador_slot_at(sintonia_pages_.at(sintonia_page_), index), key);
    }

    void start_sintonia_file(QJsonObject cart, bool replace = true,
                            QPair<int, int> key = {-1, -1}) {
        const QString path = cart.value(QStringLiteral("path")).toString();
        QString label = cart.value(QStringLiteral("name")).toString();
        if (label.isEmpty()) label = QFileInfo(path).fileName();
        if (replace) {
            stop_deck(1, false);
            sintonias_key_slot_ = key;
        }
        sintonias_active_slot_ = cart;
        sintonias_announce_ = replace;
        slots_[1].playing_row = -2;  // cart: no playlist selection
        decode_and_play(1, path, label, false);
    }

    void play_sintonia_slot(const QJsonObject& cart_slot, QPair<int, int> key = {-1, -1}) {
        const QString path = cart_slot.value(QStringLiteral("path")).toString();
        if (!QFileInfo(path).isFile()) {
            announce(tr("Sintonía sin asignar o archivo no disponible"));
            return;
        }
        auto& deck = slots_[1];
        if (!deck.player) return;
        const QJsonObject f = fades_settings();
        const double seconds = f.value(QStringLiteral("enabled")).toBool(false)
            ? f.value(QStringLiteral("out")).toDouble(3.0) : 0.0;
        if (srb_deck_state(deck.player) == 1 && seconds > 0.0 &&
            srb_deck_fade_stop(deck.player, seconds,
                fade_curve_index(f.value(QStringLiteral("curve")).toString())) == 1) {
            sintonias_key_slot_ = key;
            deck.after_fade = [this, cart_slot, key] { start_sintonia_file(cart_slot, true, key); };
            if (deck_poll_) deck_poll_->start(500);
        } else {
            start_sintonia_file(cart_slot, true, key);
        }
    }

    void play_pisador(int index) {
        const int page = cart_page_ ? cart_page_->currentIndex() : 0;
        if (page < 0 || page >= pisador_pages_.size()) return;
        play_pisador_slot(pisador_slot_at(pisador_pages_.at(page), index));
    }

    void play_pisador_slot(const QJsonObject& slot) {
        QString path = slot.value(QStringLiteral("path")).toString();
        if (QFileInfo(path).isDir()) path = pick_random_audio(path);
        if (path.isEmpty() || !QFileInfo(path).isFile()) {
            announce(tr("Pisador no configurado, archivo no disponible o "
                        "carpeta sin audios"));
            return;
        }
        stop_pisador();
        const QString name = slot.value(QStringLiteral("name")).toString();
        pisador_playing_label_ =
            name.isEmpty() ? QFileInfo(path).fileName() : name;
        pisador_pending_volume_ =
            slot.value(QStringLiteral("volume")).toInt(100) / 100.0;
        pisador_music_ = slot.value(QStringLiteral("music")).toInt(30);
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) {
            announce(tr("Error reproduciendo pisador %1: %2")
                         .arg(pisador_playing_label_)
                         .arg(tr("no se encontró ffmpeg")));
            return;
        }
        auto* proc = new QProcess(this);
        pisador_decode_ = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error") << QStringLiteral("-i") << path
             << QStringLiteral("-vn") << QStringLiteral("-ac")
             << QStringLiteral("2") << QStringLiteral("-ar")
             << QStringLiteral("44100") << QStringLiteral("-f")
             << QStringLiteral("f32le") << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, proc](int code, QProcess::ExitStatus) {
                    on_pisador_decoded(proc, code);
                });
        if (!pisador_timeout_) {
            pisador_timeout_ = new QTimer(this);
            pisador_timeout_->setSingleShot(true);
            connect(pisador_timeout_, &QTimer::timeout, this, [this] {
                if (pisador_decode_) pisador_decode_->kill();
            });
        }
        pisador_timeout_->start(120000);  // como la app actual: 120 s
        proc->start(exe, args);
    }

    void on_pisador_decoded(QProcess* proc, int code) {
        if (proc != pisador_decode_) {
            proc->deleteLater();
            return;
        }
        pisador_decode_ = nullptr;
        if (pisador_timeout_) pisador_timeout_->stop();
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;
        if (code != 0 || out.size() < 8 || out.size() > kMaxBytes ||
            (out.size() % 8) || !pisador_player_) {
            announce(tr("Error reproduciendo pisador %1: %2")
                         .arg(pisador_playing_label_)
                         .arg(tr("audio inválido")));
            return;
        }
        std::vector<float> pcm(size_t(out.size() / 4));
        std::memcpy(pcm.data(), out.constData(), size_t(out.size()));
        if (srb_deck_load(pisador_player_, pcm.data(),
                          int64_t(pcm.size() / 2)) < 0) {
            announce(tr("Error reproduciendo pisador %1: %2")
                         .arg(pisador_playing_label_)
                         .arg(tr("audio inválido")));
            return;
        }
        // Sale por Master 1, Master 2 y los monitores activos; mientras
        // suena, Principal y Sintonías bajan al "música %" del pisador.
        char err[256] = {0};
        if (play_all_outputs(pisador_player_,
                             config_object().value(QStringLiteral("audio")).toObject(),
                             pisador_pending_volume_, err, sizeof(err)) != 0) {
            announce(tr("Error reproduciendo pisador %1: %2")
                         .arg(pisador_playing_label_)
                         .arg(QString::fromUtf8(err)));
            return;
        }
        apply_ducks(false);
        ensure_duck_timer();
        announce(pisador_playing_label_);
        if (deck_poll_) deck_poll_->start(500);
    }

    void stop_pisador() {
        if (pisador_decode_) {
            pisador_decode_->kill();
            pisador_decode_->deleteLater();
            pisador_decode_ = nullptr;
        }
        if (pisador_timeout_) pisador_timeout_->stop();
        if (pisador_player_) srb_deck_stop(pisador_player_);
        apply_ducks(false);
    }

    // ── Presentador automático y AutoIntros ─────────────────────────────
    // Voz del locutor y AutoIntros por el reproductor de intros
    // (intro_player_), espejo de main_app.py: _intro_on_music_started,
    // _presenter_intro, _presenter_clip, _presenter_tick,
    // _auto_pisadores_tick, _schedule_intro, _start_intro,
    // y _start_presenter_voice. Las AutoIntros no
    // atenúan la música; las locuciones del Presentador la bajan al nivel
    // del apartado, con las rampas de la canción o las de la voz.

    struct IntroPending {
        QString path;           // voz
        QString background;     // fondo musical, o vacío
        double volume = 1.0;    // volumen del reproductor (0..1)
        int music_level = -1;   // % que conserva la música; <0 = sin duck
        int down_ms = -1;       // rampa de bajada; <0 = la de la voz
        int up_ms = -1;         // rampa de subida; <0 = la de la voz
        bool owner_deck0 = false;  // exige que la canción siga sonando
        QString track;          // canción dueña de la locución
    };

    QJsonObject autointro_settings() const {
        return config_object().value(QStringLiteral("autointros")).toObject();
    }

    QJsonObject presenter_settings() const {
        return config_object().value(QStringLiteral("presenters")).toObject();
    }

    // Elige un archivo del conjunto de carpetas (varias a la vez, sin
    // repetir el último si hay más de uno) o en orden
    // (pick_from_folders de presentador.py).
    QString presenter_pick_from_folders(const QStringList& folders,
                                        const QString& key, bool randomize) {
        QStringList files;
        for (const QString& folder : folders) {
            for (const QString& path : list_audio_files(folder)) {
                if (!files.contains(path)) files.append(path);
            }
        }
        files.sort();
        if (files.isEmpty()) return QString();
        const QString last = presenter_last_pick_.value(key);
        QString choice;
        if (randomize) {
            QStringList options;
            for (const QString& f : files) {
                if (f != last) options.append(f);
            }
            if (options.isEmpty()) options = files;
            choice = options.at(
                int(QRandomGenerator::global()->bounded(quint32(options.size()))));
        } else {
            const int index =
                (presenter_pick_index_.value(key, -1) + 1) % int(files.size());
            presenter_pick_index_.insert(key, index);
            choice = files.at(index);
        }
        presenter_last_pick_.insert(key, choice);
        return choice;
    }

    // Elige un archivo de la carpeta: al azar (sin repetir el último) o en
    // orden (pick_file de presentador.py).
    QString presenter_pick_file(const QString& folder, const QString& key,
                                bool randomize) {
        const QStringList files = list_audio_files(folder);
        if (files.isEmpty()) return QString();
        const QString last = presenter_last_pick_.value(key);
        QString choice;
        if (randomize) {
            QStringList options;
            for (const QString& f : files) {
                if (f != last) options.append(f);
            }
            if (options.isEmpty()) options = files;
            choice = options.at(
                int(QRandomGenerator::global()->bounded(quint32(options.size()))));
        } else {
            const int index =
                (presenter_pick_index_.value(key, -1) + 1) % int(files.size());
            presenter_pick_index_.insert(key, index);
            choice = files.at(index);
        }
        presenter_last_pick_.insert(key, choice);
        return choice;
    }

    // Carpetas de la franja activa del apartado; false si el apartado no
    // tiene franjas (se usa su carpeta de siempre). Lista vacía si hay
    // franjas pero ninguna activa a esta hora (slot_folders de
    // presentador.py).
    bool presenter_slot_folders(const QJsonObject& section, int weekday,
                                int minutes, QStringList* out) const {
        const QJsonArray franjas =
            section.value(QStringLiteral("slots")).toArray();
        if (franjas.isEmpty()) return false;
        out->clear();
        for (const QJsonValue& v : franjas) {
            const QJsonObject s = v.toObject();
            QJsonObject probe;
            probe[QStringLiteral("days")] = s.value(QStringLiteral("days"));
            probe[QStringLiteral("start")] = s.value(QStringLiteral("start"));
            probe[QStringLiteral("end")] = s.value(QStringLiteral("end"));
            if (presenter_schedule_active_json(QJsonArray{probe}, weekday,
                                               minutes)) {
                for (const QJsonValue& f :
                     s.value(QStringLiteral("folders")).toArray()) {
                    const QString folder = f.toString();
                    if (!folder.isEmpty()) out->append(folder);
                }
                return true;
            }
        }
        return true;
    }

    // Voz de un apartado de mensajes: la franja activa si tiene audio; si
    // no, la carpeta de siempre (pick_section_voice de presentador.py).
    QString presenter_pick_section_voice(const QJsonObject& section,
                                         const QString& key, int weekday,
                                         int minutes) {
        const bool randomize =
            section.value(QStringLiteral("random")).toBool(true);
        QStringList folders;
        if (presenter_slot_folders(section, weekday, minutes, &folders)) {
            const QString choice =
                presenter_pick_from_folders(folders, key, randomize);
            if (!choice.isEmpty()) return choice;
        }
        return presenter_pick_file(
            section.value(QStringLiteral("folder")).toString(), key,
            randomize);
    }

    // Voz con la parrilla enlazada: primero las carpetas del perfil de la
    // franja del locutor activa (pick_rule_voice de presentador.py).
    QString presenter_pick_rule_voice(const QJsonObject& rule,
                                      const QString& kind, const QString& key,
                                      int weekday, int minutes) {
        const QJsonObject section = rule.value(kind).toObject();
        const QJsonObject item = presenter_active_item(rule, weekday, minutes);
        if (!item.isEmpty()) {
            const QJsonArray folders =
                item.value(QStringLiteral("profile"))
                    .toObject()
                    .value(QStringLiteral("sections"))
                    .toObject()
                    .value(kind)
                    .toObject()
                    .value(QStringLiteral("folders"))
                    .toArray();
            if (!folders.isEmpty()) {
                QStringList list;
                for (const QJsonValue& f : folders) list.append(f.toString());
                const QString choice = presenter_pick_from_folders(
                    list, key,
                    section.value(QStringLiteral("random")).toBool(true));
                if (!choice.isEmpty()) return choice;
            }
        }
        return presenter_pick_section_voice(section, key, weekday, minutes);
    }

    // Locución con el mismo nombre que la canción: primero la carpeta
    // propia, luego la del locutor; nunca la propia canción ni una copia
    // (find_song_locution de presentador.py).
    QString presenter_find_song_locution(const QJsonObject& rule,
                                         const QString& track) const {
        const QString stem = QFileInfo(track).completeBaseName();
        const QJsonObject songs =
            rule.value(QStringLiteral("songs")).toObject();
        const QString me =
            QDir::cleanPath(QFileInfo(track).canonicalFilePath());
        for (const char* key : {"own_folder", "folder"}) {
            const QString folder =
                songs.value(QLatin1String(key)).toString();
            if (folder.isEmpty() || !QFileInfo(folder).isDir()) continue;
            const QDir dir(folder);
            const QStringList names =
                dir.entryList(QDir::Files | QDir::Readable, QDir::Name);
            for (const QString& name : names) {
                if (!is_audio_name(name)) continue;
                if (QFileInfo(name).completeBaseName().compare(
                        stem, Qt::CaseInsensitive) != 0) {
                    continue;
                }
                const QString path = dir.filePath(name);
                if (QDir::cleanPath(QFileInfo(path).canonicalFilePath()) ==
                    me) {
                    continue;  // es la propia canción
                }
                if (QFileInfo(path).fileName().compare(
                        QFileInfo(track).fileName(), Qt::CaseInsensitive) ==
                        0 &&
                    QFileInfo(path).size() == QFileInfo(track).size()) {
                    continue;  // una copia con el mismo nombre y tamaño
                }
                return path;
            }
        }
        return QString();
    }

    // Prepara el audio de un apartado: voz de su carpeta y, si hay fondos
    // musicales, el fondo para mezclar (_presenter_clip de main_app.py).
    bool presenter_clip(const QJsonObject& rule, const QString& kind,
                        IntroPending* out) {
        const QJsonObject section = rule.value(kind).toObject();
        const QString key = rule.value(QStringLiteral("name")).toString() +
                            QStringLiteral(":") + kind;
        const QDateTime now = QDateTime::currentDateTime();
        const QString voice = presenter_pick_rule_voice(
            rule, kind, key, now.date().dayOfWeek() - 1,
            now.time().hour() * 60 + now.time().minute());
        if (voice.isEmpty()) return false;
        out->path = voice;
        out->background = presenter_pick_file(
            section.value(QStringLiteral("backgrounds")).toString(),
            key + QStringLiteral(":fondo"), true);
        out->music_level =
            qBound(0, section.value(QStringLiteral("level")).toInt(30), 100);
        out->down_ms = section.value(QStringLiteral("down_ms")).toInt(-1);
        out->up_ms = section.value(QStringLiteral("up_ms")).toInt(-1);
        out->volume = 1.0;
        return true;
    }

    // Encola una locución del Presentador: suena un segundo después, como
    // la app actual (QTimer.singleShot(1000, _start_presenter_voice)).
    void presenter_voice_request(const IntroPending& clip) {
        intro_pending_ = clip;
        intro_pending_valid_ = true;
        QTimer::singleShot(1000, this, [this] { start_presenter_voice(); });
    }

    // _start_presenter_voice de la app actual: solo si la canción sigue
    // siendo la actual, y una sola vez por canción y clip.
    void start_presenter_voice() {
        if (!intro_pending_valid_) return;
        const IntroPending clip = intro_pending_;
        intro_pending_valid_ = false;
        if (clip.owner_deck0 &&
            !(slots_[0].player && srb_deck_state(slots_[0].player) == 1 &&
              slots_[0].playing_path == clip.track)) {
            return;  // la canción ya no es la actual
        }
        if (clip.owner_deck0) {
            const QString marker = clip.track + QLatin1Char('\n') + clip.path;
            if (presenter_last_voice_ == marker) return;
            presenter_last_voice_ = marker;
        }
        intro_play_voice(clip);
    }

    void stop_intro_voice() {
        if (intro_decode_) {
            intro_decode_->kill();
            intro_decode_->deleteLater();
            intro_decode_ = nullptr;
        }
        if (intro_timeout_) intro_timeout_->stop();
        if (intro_player_) srb_deck_stop(intro_player_);
        if (intro_ducking_) {
            intro_ducking_ = false;
            presenter_ramp_pending_ = true;  // la música vuelve con su rampa
            apply_ducks(false);
        }
    }

    // Decodifica la voz (y el fondo, si lo hay) con ffmpeg, la mezcla como
    // render_with_background de presentador.py y la echa al aire por
    // intro_player_ con su duck de la música.
    void intro_play_voice(const IntroPending& clip) {
        if (!intro_player_ || !QFileInfo(clip.path).isFile()) return;
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) return;
        stop_intro_voice();
        intro_voice_clip_ = clip;
        intro_decode_stage_ = 0;  // 0 = voz, 1 = fondo
        intro_start_decode(exe, clip.path);
    }

    void intro_start_decode(const QString& exe, const QString& path) {
        auto* proc = new QProcess(this);
        intro_decode_ = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error") << QStringLiteral("-i") << path
             << QStringLiteral("-vn") << QStringLiteral("-ac")
             << QStringLiteral("2") << QStringLiteral("-ar")
             << QStringLiteral("44100") << QStringLiteral("-f")
             << QStringLiteral("f32le") << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, proc](int code, QProcess::ExitStatus) {
                    on_intro_decoded(proc, code);
                });
        if (!intro_timeout_) {
            intro_timeout_ = new QTimer(this);
            intro_timeout_->setSingleShot(true);
            connect(intro_timeout_, &QTimer::timeout, this, [this] {
                if (intro_decode_) intro_decode_->kill();
            });
        }
        intro_timeout_->start(120000);  // como la app actual: 120 s
        proc->start(exe, args);
    }

    void on_intro_decoded(QProcess* proc, int code) {
        if (proc != intro_decode_) {
            proc->deleteLater();
            return;
        }
        intro_decode_ = nullptr;
        if (intro_timeout_) intro_timeout_->stop();
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;
        const bool bad = code != 0 || out.size() < 8 ||
                         out.size() > kMaxBytes || (out.size() % 8);
        if (intro_decode_stage_ == 0) {
            if (bad) return;  // sin voz no hay locución
            intro_voice_pcm_.assign(
                reinterpret_cast<const float*>(out.constData()),
                reinterpret_cast<const float*>(out.constData()) +
                    size_t(out.size() / 4));
            if (intro_voice_clip_.background.isEmpty()) {
                intro_play_mixed(intro_voice_pcm_);
                return;
            }
            const QString exe = find_ffmpeg();
            if (exe.isEmpty()) {
                intro_play_mixed(intro_voice_pcm_);
                return;
            }
            intro_decode_stage_ = 1;
            intro_start_decode(exe, intro_voice_clip_.background);
            return;
        }
        // Fondo: si no se puede leer, suena la voz sola, como la app.
        if (bad) {
            intro_play_mixed(intro_voice_pcm_);
            return;
        }
        std::vector<float> bg(
            reinterpret_cast<const float*>(out.constData()),
            reinterpret_cast<const float*>(out.constData()) +
                size_t(out.size() / 4));
        intro_play_mixed(mix_voice_background(intro_voice_pcm_, bg));
    }

    void intro_play_mixed(const std::vector<float>& pcm) {
        if (pcm.size() < 2 || !intro_player_) return;
        if (srb_deck_load(intro_player_, const_cast<float*>(pcm.data()),
                          int64_t(pcm.size() / 2)) < 0) {
            return;
        }
        // Duck de la música mientras habla el locutor (los AutoIntros no
        // atenúan: music_level < 0). Las rampas de la locución, o las de
        // la voz si no las trae.
        intro_ducking_ = intro_voice_clip_.music_level >= 0;
        if (intro_ducking_) {
            presenter_music_ = double(intro_voice_clip_.music_level);
            presenter_down_ms_ = intro_voice_clip_.down_ms;
            presenter_up_ms_ = intro_voice_clip_.up_ms;
            presenter_ramp_pending_ = true;
        }
        char err[256] = {0};
        if (play_all_outputs(
                intro_player_,
                config_object().value(QStringLiteral("audio")).toObject(),
                intro_voice_clip_.volume, err, sizeof(err)) != 0) {
            intro_ducking_ = false;
            return;
        }
        apply_ducks(false);
        ensure_duck_timer();
        if (deck_poll_) deck_poll_->start(500);
    }

    // Temporizador que vigila pisadores e intros: al terminar cualquiera,
    // la música recupera su nivel.
    void ensure_duck_timer() {
        if (!duck_timer_) {
            duck_timer_ = new QTimer(this);
            connect(duck_timer_, &QTimer::timeout, this, [this] {
                const bool pis =
                    pisador_player_ && srb_deck_state(pisador_player_) == 1;
                const bool intro =
                    intro_player_ && srb_deck_state(intro_player_) == 1;
                if (pis == duck_was_pis_ && intro == duck_was_intro_) return;
                if (intro_ducking_ && !intro) {
                    intro_ducking_ = false;
                    presenter_ramp_pending_ = true;
                }
                duck_was_pis_ = pis;
                duck_was_intro_ = intro;
                apply_ducks(false);
                if (!pis && !intro) duck_timer_->stop();
            });
        }
        duck_was_pis_ =
            pisador_player_ && srb_deck_state(pisador_player_) == 1;
        duck_was_intro_ =
            intro_player_ && srb_deck_state(intro_player_) == 1;
        duck_timer_->start(40);
    }

    bool presenter_track_in_reference(const QJsonObject& item, const QString& path) const {
        const QFileInfo track(path);
        if (!track.isFile() || !is_audio_name(track.fileName())) return false;
        QString canonical = QDir::fromNativeSeparators(track.canonicalFilePath());
        if (canonical.isEmpty()) return false;
        const QJsonArray folders = item.value(QStringLiteral("profile")).toObject()
            .value(QStringLiteral("music_folders")).toArray();
        for (const QJsonValue& f : folders) {
            if (f.toString().isEmpty()) continue;
            const QFileInfo ref(f.toString());
            if (!ref.isDir()) continue;
            QString root = QDir::fromNativeSeparators(ref.canonicalFilePath());
            if (root.isEmpty()) continue;
            if (!root.endsWith(QLatin1Char('/'))) root += QLatin1Char('/');
#ifdef _WIN32
            if (canonical.startsWith(root, Qt::CaseInsensitive)) return true;
#else
            if (canonical.startsWith(root)) return true;
#endif
        }
        return false;
    }

    // Presentador al empezar una canción: presentación de la canción o, si
    // toca, un mensaje interactivo. True si un locutor habla (entonces no
    // corre AutoIntro), como _presenter_intro de main_app.py.
    bool presenter_intro(const QString& track) {
        const QJsonArray rules =
            presenter_settings().value(QStringLiteral("rules")).toArray();
        if (rules.isEmpty()) return false;
        const QDateTime now = QDateTime::currentDateTime();
        const int weekday = now.date().dayOfWeek() - 1;  // Qt: lunes = 1
        const int minutes = now.time().hour() * 60 + now.time().minute();
        QJsonArray active;
        for (const QJsonValue& v : rules) {
            const QJsonObject r = v.toObject();
            if (r.value(QStringLiteral("enabled")).toBool(true) &&
                presenter_schedule_active_json(
                    r.value(QStringLiteral("schedules")).toArray(), weekday,
                    minutes)) {
                active.append(r);
            }
        }
        // Mensajes interactivos: cuenta una canción por locutor activo
        // (song_interactive_due de presentador.py).
        QJsonArray due;
        for (const QJsonValue& v : active) {
            const QJsonObject r = v.toObject();
            const QJsonObject interactive =
                r.value(QStringLiteral("interactive")).toObject();
            const QString name = r.value(QStringLiteral("name")).toString();
            const int every =
                qMax(1, interactive.value(QStringLiteral("every")).toInt(4));
            const int count = presenter_songs_since_.value(name, 0) + 1;
            if (count >= every &&
                !list_audio_files(
                     interactive.value(QStringLiteral("folder")).toString())
                     .isEmpty()) {
                presenter_songs_since_.insert(name, 0);
                due.append(r);
            } else {
                presenter_songs_since_.insert(name, count);
            }
        }
        // Presentación de la canción (pick_song_presenter).
        for (const QJsonValue& v : active) {
            const QJsonObject r = v.toObject();
            const QJsonObject songs =
                r.value(QStringLiteral("songs")).toObject();
            if (event_playing_ &&
                songs.value(QStringLiteral("exclude_music_events"))
                    .toBool(true)) {
                continue;
            }
            if (!presenter_track_in_reference(presenter_active_item(r, weekday, minutes), track)) continue;
            const QString path = presenter_find_song_locution(r, track);
            if (path.isEmpty()) continue;
            const int every =
                qMax(1, songs.value(QStringLiteral("every")).toInt(1));
            const QString name = r.value(QStringLiteral("name")).toString();
            const int n = presenter_song_count_.value(name, 0) + 1;
            if (n < every) {
                presenter_song_count_.insert(name, n);
                continue;
            }
            presenter_song_count_.insert(name, 0);
            IntroPending clip;
            clip.path = path;
            clip.music_level =
                qBound(0, songs.value(QStringLiteral("level")).toInt(30), 100);
            clip.down_ms = songs.value(QStringLiteral("down_ms")).toInt(-1);
            clip.up_ms = songs.value(QStringLiteral("up_ms")).toInt(-1);
            clip.owner_deck0 = true;
            clip.track = track;
            presenter_voice_request(clip);
            return true;
        }
        // Mensaje interactivo si toca (con evento de música en el aire, los
        // locutores que lo excluyen no actúan).
        for (const QJsonValue& v : due) {
            const QJsonObject r = v.toObject();
            if (event_playing_ &&
                r.value(QStringLiteral("songs"))
                    .toObject()
                    .value(QStringLiteral("exclude_music_events"))
                    .toBool(true)) {
                continue;
            }
            IntroPending clip;
            if (presenter_clip(r, QStringLiteral("interactive"), &clip)) {
                clip.owner_deck0 = true;
                clip.track = track;
                presenter_voice_request(clip);
                return true;
            }
        }
        return false;
    }

    // AutoIntro al empezar una canción (_schedule_intro de main_app.py):
    // la regla con la raíz de música más larga que contiene la pista, si
    // está activa y gana la probabilidad.
    void schedule_intro(const QString& track) {
        if (intro_delay_timer_) intro_delay_timer_->stop();
        intro_pending_valid_ = false;
        stop_intro_voice();
        const QJsonObject cfg = autointro_settings();
        if (!cfg.value(QStringLiteral("enabled")).toBool(false)) return;
        if (!QFileInfo(track).isFile()) return;
        const QDateTime now = QDateTime::currentDateTime();
        const int weekday = now.date().dayOfWeek() - 1;
        const int minutes = now.time().hour() * 60 + now.time().minute();
        const QStringList track_paths = {
            QDir::cleanPath(QFileInfo(track).absoluteFilePath()).toLower(),
            QDir::cleanPath(QFileInfo(track).canonicalFilePath()).toLower()};
        QJsonObject best;
        int best_len = -1;
        const QJsonArray rules = cfg.value(QStringLiteral("rules")).toArray();
        const QJsonArray candidates =
            rules.isEmpty() ? QJsonArray{cfg} : rules;
        for (const QJsonValue& v : candidates) {
            const QJsonObject rule = v.toObject();
            const QString music =
                rule.value(QStringLiteral("music")).toString();
            if (!rule.value(QStringLiteral("enabled")).toBool(true) ||
                music.isEmpty()) {
                continue;
            }
            if (rule.contains(QStringLiteral("schedules")) &&
                !presenter_schedule_active_json(
                    rule.value(QStringLiteral("schedules")).toArray(),
                    weekday, minutes)) {
                continue;  // sin franjas o fuera de ellas: no actúa
            }
            const bool recursive =
                rule.value(QStringLiteral("recursive")).toBool(true);
            const QStringList roots = {
                QDir::cleanPath(QFileInfo(music).absoluteFilePath())
                    .toLower(),
                QDir::cleanPath(QFileInfo(music).canonicalFilePath())
                    .toLower()};
            for (const QString& root : roots) {
                if (root.isEmpty()) continue;
                for (const QString& path : track_paths) {
                    if (path.isEmpty()) continue;
                    const bool match =
                        recursive
                            ? (path == root ||
                               path.startsWith(root + QLatin1Char('/')))
                            : (QDir::cleanPath(QFileInfo(path).absolutePath())
                                   .toLower() == root);
                    if (match && root.size() > best_len) {
                        best_len = root.size();
                        best = rule;
                    }
                }
            }
        }
        if (best_len < 0) return;
        const double chance =
            best.value(QStringLiteral("chance")).toDouble(100);
        if (QRandomGenerator::global()->generateDouble() * 100 >= chance) {
            return;  // descartada por probabilidad
        }
        const QString folder =
            best.value(QStringLiteral("folder")).toString();
        if (!QFileInfo(folder).isDir()) return;
        const QString intro = pick_random_audio(folder);
        if (intro.isEmpty()) return;
        IntroPending clip;
        clip.path = intro;
        clip.volume = qBound(0, best.value(QStringLiteral("volume")).toInt(80),
                             100) / 100.0;
        clip.music_level = -1;  // los AutoIntros no atenúan la música
        clip.owner_deck0 = true;
        clip.track = track;
        intro_pending_ = clip;
        intro_pending_valid_ = true;
        const int delay =
            qMax(0, int(best.value(QStringLiteral("delay")).toDouble(0) *
                        1000));
        if (delay == 0) {
            start_autointro();
        } else {
            if (!intro_delay_timer_) {
                intro_delay_timer_ = new QTimer(this);
                intro_delay_timer_->setSingleShot(true);
                connect(intro_delay_timer_, &QTimer::timeout, this,
                        [this] { start_autointro(); });
            }
            intro_delay_timer_->start(delay);
        }
    }

    // _start_intro de la app actual: solo si la pista sigue siendo la
    // actual.
    void start_autointro() {
        if (!intro_pending_valid_) return;
        const IntroPending clip = intro_pending_;
        intro_pending_valid_ = false;
        if (clip.owner_deck0 &&
            !(slots_[0].player && srb_deck_state(slots_[0].player) == 1 &&
              slots_[0].playing_path == clip.track)) {
            return;  // la pista cambió
        }
        intro_play_voice(clip);
    }

    // Al empezar una canción en Principal (_intro_on_music_started de la
    // app actual): Presentador y AutoIntro, sin cambiar la Lista Principal.
    void on_music_started(const QString& track) {
        if (presenter_intro(track)) return;
        schedule_intro(track);
    }

    // Reloj del Presentador y pisadores automáticos (_presenter_tick +
    // _auto_pisadores_tick de main_app.py; la app los corre cada 5 s).
    void presenter_tick() {
        const QJsonObject settings = presenter_settings();
        const QDateTime now = QDateTime::currentDateTime();
        const int weekday = now.date().dayOfWeek() - 1;
        const int minutes = now.time().hour() * 60 + now.time().minute();
        // Pisadores automáticos: cada N minutos, dentro de sus franjas,
        // sobre la música que esté en el aire.
        for (const QJsonValue& v :
             settings.value(QStringLiteral("pisadores")).toArray()) {
            const QJsonObject p = v.toObject();
            const QString name = p.value(QStringLiteral("name")).toString();
            const bool active =
                p.value(QStringLiteral("enabled")).toBool(true) &&
                presenter_schedule_active_json(
                    p.value(QStringLiteral("schedules")).toArray(), weekday,
                    minutes);
            if (!active) {
                pisador_last_.remove(name);  // al entrar en franja, de cero
                continue;
            }
            const qint64 now_ts = now.toSecsSinceEpoch();
            if (!pisador_last_.contains(name)) {
                pisador_last_.insert(name, now_ts);
                continue;
            }
            const int every =
                qMax(1, p.value(QStringLiteral("every_minutes")).toInt(10));
            if (now_ts - pisador_last_.value(name) < qint64(every) * 60) {
                continue;
            }
            pisador_last_.insert(name, now_ts);
            const bool music =
                slots_[0].player && srb_deck_state(slots_[0].player) == 1;
            const bool pis_busy =
                pisador_player_ && srb_deck_state(pisador_player_) == 1;
            const bool intro_busy =
                intro_player_ && srb_deck_state(intro_player_) == 1;
            if (!music || pis_busy || intro_busy) continue;
            const QString path = presenter_pick_file(
                p.value(QStringLiteral("folder")).toString(),
                QStringLiteral("pisador:") + name,
                p.value(QStringLiteral("random")).toBool(true));
            if (path.isEmpty()) continue;
            QJsonObject slot;
            slot[QStringLiteral("name")] = name;
            slot[QStringLiteral("path")] = path;
            slot[QStringLiteral("music")] =
                p.value(QStringLiteral("music")).toInt(30);
            slot[QStringLiteral("volume")] =
                p.value(QStringLiteral("volume")).toInt(100);
            play_pisador_slot(slot);
        }
        // Eventos por reloj: intro de turno, aviso de pausa, vuelta de la
        // pausa y despedida. Cada uno suena una sola vez.
        const QJsonArray rules =
            settings.value(QStringLiteral("rules")).toArray();
        if (rules.isEmpty() || !presenter_clock_) return;
        const QByteArray day =
            now.date().toString(QStringLiteral("yyyy-MM-dd")).toUtf8();
        srb_presenter_clock_begin(presenter_clock_, day.constData());
        for (const QJsonValue& v : rules) {
            const QJsonObject r = v.toObject();
            const QVector<SrbPresenterSlot> franjas = presenter_slots_of(
                r.value(QStringLiteral("schedules")).toArray());
            const int pause_minute =
                r.value(QStringLiteral("pause_call"))
                    .toObject()
                    .value(QStringLiteral("minute"))
                    .toInt(0);
            const QByteArray rname =
                r.value(QStringLiteral("name")).toString().toUtf8();
            const int events = srb_presenter_clock_tick(
                presenter_clock_, rname.constData(),
                r.value(QStringLiteral("enabled")).toBool(true) ? 1 : 0,
                franjas.constData(), franjas.size(), weekday, day.constData(),
                now.time().hour(), now.time().minute(), pause_minute);
            static const struct {
                int bit;
                const char* kind;
            } kKinds[] = {{SRB_PRESENTER_SHIFT_INTRO, "shift_intro"},
                          {SRB_PRESENTER_PAUSE_CALL, "pause_call"},
                          {SRB_PRESENTER_PAUSE_RETURN, "pause_return"},
                          {SRB_PRESENTER_FAREWELL, "farewell"}};
            for (const auto& k : kKinds) {
                if (!(events & k.bit)) continue;
                // Ya habla otra locución: descartada, como la app actual.
                if (intro_player_ && srb_deck_state(intro_player_) == 1) {
                    continue;
                }
                IntroPending clip;
                if (presenter_clip(r, QString::fromLatin1(k.kind), &clip)) {
                    presenter_voice_request(clip);
                }
            }
        }
    }

    void stop_deck(int deck, bool announce_it) {
        if (deck == 1) {
            sintonias_active_slot_ = {};
            sintonias_key_slot_ = {-1, -1};
        }
        if (deck == 0 && announce_it) ++podcast_immediate_generation_;
        if (deck == 0) cancel_xfade();
        slots_[deck].playing_path.clear();
        // Detener Principal a mano durante un evento también detiene la
        // grabación que el evento inició, como _check_event_recording de
        // la app actual al morir el reproductor del evento.
        if (deck == 0 && announce_it && event_playing_) {
            event_podcast_playing_ = false;
            event_playing_ = false;
            maybe_stop_event_recording();
            // La retransmisión pausada por el evento se reanuda (no durante
            // la cadena de eventos de un tono de desconexión).
            if (relay_dtmf_active_) {
                relay_dtmf_queue_.clear();
                relay_dtmf_active_ = false;
                event_m3u_remaining_.clear();
            }
            relay_local_break_.store(false);
        }
        // Detener el programa a mano también corta los superpuestos, como
        // _stop_deck de la app actual.
        if (announce_it && deck != 1) stop_overlay_decks();
        DeckSlot& slot = slots_[deck];
        slot.podcast_input.reset();
        if (deck == 0) podcast_pending_announcement_.clear();
        if (slot.decode) {
            slot.decode->kill();
            slot.decode->deleteLater();
            slot.decode = nullptr;
        }
        if (slot.decode_timeout) slot.decode_timeout->stop();
        slot.after_fade = nullptr;
        // Fundido al parar a mano (fade_on_stop de la app actual): la pista
        // baja con el fundido de salida en vez de cortar en seco.
        double fade_s = 0.0;
        int fade_curve = 0;
        if (announce_it && slot.player &&
            srb_deck_state(slot.player) == 1) {
            const QJsonObject f = fades_settings();
            if (f.value(QStringLiteral("enabled")).toBool(false) &&
                f.value(QStringLiteral("fade_on_stop")).toBool(false)) {
                fade_s = f.value(QStringLiteral("out")).toDouble(3.0);
                fade_curve = fade_curve_index(
                    f.value(QStringLiteral("curve")).toString());
            }
        }
        if (fade_s > 0.0 &&
            srb_deck_fade_stop(slot.player, fade_s, fade_curve) == 1) {
            slot.after_fade = [this, deck] {
                slots_[deck].playing_row = -1;
                slots_[deck].playing_path.clear();
                announce(tr("Detenido - %1").arg(deck_name(deck)));
            };
            if (deck_poll_) deck_poll_->start(500);
            return;
        }
        slot.playing_row = -1;
        if (slot.player) srb_deck_stop(slot.player);
        if (announce_it) {
            announce(tr("Detenido - %1").arg(deck_name(deck)));
        }
    }

    // Prueba de reproducción sin dispositivo real: silencio, tono DTMF
    // sintetizado y reproducción completa en el sumidero nulo (-3), porque
    // CI no tiene tarjeta de sonido.
    QString playback_selftest() {
        if (!slots_[0].player || !slots_[1].player ||
            !slots_[2].player || !pisador_player_) {
            return QStringLiteral("fallo: sin deck");
        }
        std::vector<float> silence(size_t(44100 / 5) * 2, 0.0f);
        if (srb_deck_load(slots_[0].player, silence.data(),
                          int64_t(silence.size() / 2)) !=
            int64_t(silence.size() / 2)) {
            return QStringLiteral("fallo: cargar silencio");
        }
        if (srb_deck_frames(slots_[0].player) != 44100 / 5) {
            return QStringLiteral("fallo: frames silencio (%1)")
                .arg(srb_deck_frames(slots_[0].player));
        }
        std::vector<float> tone;
        QString label;
        if (!synth_tone(tone_entry(QStringLiteral("DTMF"),
                                   QStringLiteral("5"), 0.1, 0.0, 80, true),
                        &tone, &label)) {
            return QStringLiteral("fallo: sintetizar tono");
        }
        if (tone.empty() || label != QStringLiteral("Tono DTMF 5")) {
            return QStringLiteral("fallo: tono vacío (%1)").arg(label);
        }
        bool audible = false;
        for (const float s : tone) {
            if (std::fabs(s) > 0.01f) {
                audible = true;
                break;
            }
        }
        if (!audible) return QStringLiteral("fallo: tono mudo");
        if (srb_deck_load(slots_[0].player, tone.data(), int64_t(tone.size() / 2)) < 0) {
            return QStringLiteral("fallo: cargar tono");
        }
        char err[256] = {0};
        if (srb_deck_play(slots_[0].player, -3, 1.0, err, sizeof(err)) != 0) {
            return QStringLiteral("fallo: play (%1)")
                .arg(QString::fromUtf8(err));
        }
        for (int i = 0; i < 300 && srb_deck_state(slots_[0].player) == 1; ++i) {
            QThread::msleep(10);
        }
        if (srb_deck_state(slots_[0].player) != 2) {
            return QStringLiteral("fallo: no termina (estado %1)")
                .arg(srb_deck_state(slots_[0].player));
        }
        if (srb_deck_position(slots_[0].player) != int64_t(tone.size() / 2)) {
            return QStringLiteral("fallo: posición (%1 de %2)")
                .arg(srb_deck_position(slots_[0].player))
                .arg(int64_t(tone.size() / 2));
        }
        srb_deck_stop(slots_[0].player);
        return QStringLiteral("ok");
    }

    int events_count_for_test() const { return events_list_ ? events_list_->count() : 0; }

    int playlist_count_for_test() const {
        return principal_list_ ? principal_list_->count() : 0;
    }

    int pisadores_count_for_test() const { return pisadores_assigned_; }

    // Roundtrip de listas .m3u y .rot en archivos temporales: tipos variados
    // en m3u, expansión de m3u anidada y rot solo con archivos reales.
    QString files_selftest() {
        const QString dir = QDir::temp().filePath(
            QStringLiteral("srb_shell_lists"));
        if (!QDir().mkpath(dir)) {
            return QStringLiteral("fallo: sin directorio temporal");
        }
        QString err;
        const QString m3u = QDir(dir).filePath(QStringLiteral("prueba.m3u"));
        const QStringList entries = {
            QStringLiteral("C:/musica/tema.mp3"),
            QStringLiteral("https://example.com/stream"),
            QStringLiteral("[SILENCIO: 5]"),
            QStringLiteral("[ALEATORIA]C:/carpeta"),
        };
        if (!write_playlist_file(m3u, entries, &err)) {
            return QStringLiteral("fallo al escribir m3u: %1").arg(err);
        }
        const QStringList back = read_playlist_file(m3u, &err);
        if (!err.isEmpty()) {
            QFile::remove(m3u);
            return QStringLiteral("fallo al leer m3u: %1").arg(err);
        }
        if (back != entries) {
            // Diagnóstico: bytes reales del archivo en disco.
            QString hex = QStringLiteral("sin archivo");
            QFile probe(m3u);
            if (probe.open(QIODevice::ReadOnly)) {
                const QByteArray head = probe.read(24);
                hex = QString::fromLatin1(head.toHex(' ')) +
                    QStringLiteral(" (%1 bytes)").arg(probe.size());
            }
            QFile::remove(m3u);
            return QStringLiteral("fallo: m3u roundtrip (%1) raw=[%2]")
                .arg(back.join(QStringLiteral("|"))).arg(hex);
        }
        QFile::remove(m3u);
        const QString inner =
            QDir(dir).filePath(QStringLiteral("inner.m3u"));
        if (!write_playlist_file(inner,
                {QStringLiteral("https://example.com/inner.mp3")}, &err)) {
            return QStringLiteral("fallo al escribir m3u interna: %1").arg(err);
        }
        const QString outer =
            QDir(dir).filePath(QStringLiteral("outer.m3u"));
        if (!write_playlist_file(outer, {inner}, &err)) {
            return QStringLiteral("fallo al escribir m3u externa: %1").arg(err);
        }
        const QStringList nested = read_playlist_file(outer, &err);
        QFile::remove(inner);
        QFile::remove(outer);
        if (nested !=
            QStringList{QStringLiteral("https://example.com/inner.mp3")}) {
            return QStringLiteral("fallo: m3u anidada (%1)")
                .arg(nested.join(QStringLiteral("|")));
        }
        const QString f1 = QDir(dir).filePath(QStringLiteral("a.mp3"));
        const QString f2 = QDir(dir).filePath(QStringLiteral("b.mp3"));
        {
            QFile a(f1);
            if (!a.open(QIODevice::WriteOnly)) {
                return QStringLiteral("fallo: fixture rot");
            }
            a.write("x");
        }
        {
            QFile b(f2);
            if (!b.open(QIODevice::WriteOnly)) {
                return QStringLiteral("fallo: fixture rot");
            }
            b.write("x");
        }
        const QString rot = QDir(dir).filePath(QStringLiteral("prueba.rot"));
        if (!write_playlist_file(rot, {f1, f2}, &err)) {
            return QStringLiteral("fallo al escribir rot: %1").arg(err);
        }
        const QStringList rot_back = read_playlist_file(rot, &err);
        QFile::remove(rot);
        QFile::remove(f1);
        QFile::remove(f2);
        QDir().rmdir(dir);
        if (rot_back.size() != 2 ||
            !rot_back.at(0).endsWith(QStringLiteral("a.mp3")) ||
            !rot_back.at(1).endsWith(QStringLiteral("b.mp3"))) {
            return QStringLiteral("fallo: rot roundtrip (%1)")
                .arg(rot_back.join(QStringLiteral("|")));
        }
        // Sesión de reproductores: archivo con 3 decks y versión 1.
        save_playlist_session();
        QFile sf(session_path());
        if (!sf.open(QIODevice::ReadOnly)) {
            return QStringLiteral("fallo: leer sesión");
        }
        const QJsonObject sroot =
            QJsonDocument::fromJson(sf.readAll()).object();
        if (sroot.value(QStringLiteral("version")).toInt() != 1 ||
            sroot.value(QStringLiteral("decks")).toArray().size() != 3) {
            return QStringLiteral("fallo: sesión inválida");
        }
        sf.close();
        QFile::remove(session_path());
        return QStringLiteral("ok");
    }

    // Roundtrip de escritura de pisadores.json en archivo temporal: un slot
    // editado debe reaparecer con sus valores al releer.
    QString pisadores_selftest() {
        QTemporaryDir tmp;
        if (!tmp.isValid()) return QStringLiteral("fallo: directorio temporal");
        for (bool sintonias : {false, true}) {
            const QString path = tmp.filePath(sintonias
                ? QStringLiteral("sintonias_cartuchera.json") : QStringLiteral("pisadores.json"));
            QVector<QJsonObject> pages(12);
            QJsonObject slot{{QStringLiteral("name"), QStringLiteral("Cuña de prueba")},
                {QStringLiteral("path"), QStringLiteral("cuna.mp3")},
                {QStringLiteral("music"), 25}, {QStringLiteral("volume"), 80}};
            if (sintonias) {
                slot[QStringLiteral("repeat")] = true;
                slot[QStringLiteral("follow_duck")] = true;
            }
            pisador_set_slot(pages[11], 9, slot);
            QString err;
            if (!save_pisadores_file(path, pages, 11, &err))
                return QStringLiteral("fallo al guardar cartuchera: %1").arg(err);
            QVector<QJsonObject> loaded;
            if (read_cart(sintonias, loaded, path) != 11 || loaded.size() != 12 ||
                pisador_slot_at(loaded.at(11), 9) != slot)
                return QStringLiteral("fallo: no se restauró la página 12 con su última casilla");
        }
        return QStringLiteral("ok");
    }

    // Roundtrip de la lista Principal sin diálogos (modo --selftest):
    // añade una pista, guarda en temporal, relee, quita y vuelve a guardar.
    // Roundtrip de perfiles sin diálogos (modo --selftest): validación
    // de nombres, crear/listar/eliminar bajo una raíz temporal, bloqueo
    // y protección del perfil en uso.
    QString profiles_selftest() {
        const QString root = QDir::temp().filePath(
            QStringLiteral("srb_shell_profiles_test"));
        QDir(root).removeRecursively();
        if (!valid_profile_name(QStringLiteral("emisora2")) ||
            !valid_profile_name(QStringLiteral("Mi Perfil_1")) ||
            valid_profile_name(QString()) ||
            valid_profile_name(QStringLiteral(" con espacio")) ||
            valid_profile_name(QStringLiteral("acent\u00f3s")) ||
            valid_profile_name(QStringLiteral("nombre.txt")) ||
            valid_profile_name(QStringLiteral("CON")) ||
            valid_profile_name(QStringLiteral("com1")) ||
            valid_profile_name(QStringLiteral("lpt9")) ||
            valid_profile_name(QStringLiteral("a").repeated(60))) {
            return QStringLiteral("fallo: validacion de nombres");
        }
        QString err;
        if (!create_profile_dir(root, QStringLiteral("alfa"), &err) ||
            !create_profile_dir(root, QStringLiteral("beta"), &err)) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: crear (%1)").arg(err);
        }
        if (create_profile_dir(root, QStringLiteral("alfa"), &err)) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: duplicado permitido");
        }
        const QStringList want = {QStringLiteral("alfa"),
                                  QStringLiteral("beta")};
        if (list_profiles(root) != want) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: listar (%1)")
                .arg(list_profiles(root).join(QStringLiteral(",")));
        }
        // El perfil en uso no se puede eliminar (comparación sin
        // distinción de mayúsculas, como la app actual).
        if (delete_profile_dir(root, QStringLiteral("ALFA"),
                               QStringLiteral("alfa"), &err) ||
            err != QStringLiteral("en uso")) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: perfil actual eliminable");
        }
        // Un bloqueo instance.lock tomado por otra instancia impide
        // eliminar, y al soltarlo ya se puede.
        QLockFile hold(QDir(root).filePath(
            QStringLiteral("beta/instance.lock")));
        if (!hold.tryLock(0)) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: bloqueo previo");
        }
        if (delete_profile_dir(root, QStringLiteral("beta"), QString(),
                               &err) ||
            err != QStringLiteral("en uso")) {
            hold.unlock();
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: elimino con bloqueo");
        }
        hold.unlock();
        if (!delete_profile_dir(root, QStringLiteral("beta"), QString(),
                                &err)) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: eliminar (%1)").arg(err);
        }
        if (list_profiles(root) != QStringList({QStringLiteral("alfa")})) {
            QDir(root).removeRecursively();
            return QStringLiteral("fallo: lista tras eliminar (%1)")
                .arg(list_profiles(root).join(QStringLiteral(",")));
        }
        QDir(root).removeRecursively();
        return QStringLiteral("ok");
    }

    QString playlist_selftest() {
        const int before = principal_list_ ? principal_list_->count() : 0;
        const QString tmp =
            QDir::temp().filePath(QStringLiteral("srb_shell_selftest_config.json"));
        QString err;
        auto* item = new QListWidgetItem(QStringLiteral("pista prueba.mp3"));
        item->setData(Qt::UserRole, QStringLiteral("/tmp/pista prueba.mp3"));
        principal_list_->addItem(item);
        if (!save_playlist(tmp, &err)) {
            delete principal_list_->takeItem(principal_list_->count() - 1);
            return QStringLiteral("fallo al guardar lista: %1").arg(err);
        }
        int in_file = -1;
        {
            QFile f(tmp);
            if (f.open(QIODevice::ReadOnly)) {
                in_file = QJsonDocument::fromJson(f.readAll()).object()
                    .value(QStringLiteral("playlist")).toArray().size();
            }
        }
        delete principal_list_->takeItem(principal_list_->count() - 1);
        if (in_file != before + 1) {
            QFile::remove(tmp);
            return QStringLiteral("fallo al releer lista: %1 pistas").arg(in_file);
        }
        if (!save_playlist(tmp, &err)) {
            return QStringLiteral("fallo al guardar lista: %1").arg(err);
        }
        QFile::remove(tmp);
        // Marcas y URLs: etiquetas visibles y guardado en la configuración.
        if (track_label(QStringLiteral("[ALEATORIA]C:/musica")) !=
                QStringLiteral("Pista aleatoria: C:/musica") ||
            track_label(QStringLiteral("[SILENCIO: 5]")) !=
                QStringLiteral("[SILENCIO: 5]") ||
            track_label(QStringLiteral("https://example.com/a.mp3")) !=
                QStringLiteral("https://example.com/a.mp3")) {
            return QStringLiteral("fallo: etiquetas de pistas especiales");
        }
        auto* special = new QListWidgetItem(
            track_label(QStringLiteral("[SILENCIO: 5]")));
        special->setData(Qt::UserRole, QStringLiteral("[SILENCIO: 5]"));
        principal_list_->addItem(special);
        if (!save_playlist(tmp, &err)) {
            delete principal_list_->takeItem(principal_list_->count() - 1);
            return QStringLiteral("fallo al guardar lista especial: %1").arg(err);
        }
        bool special_saved = false;
        {
            QFile f(tmp);
            if (f.open(QIODevice::ReadOnly)) {
                const QJsonArray pl =
                    QJsonDocument::fromJson(f.readAll()).object()
                        .value(QStringLiteral("playlist")).toArray();
                for (const QJsonValue& v : pl) {
                    if (v.toString() == QStringLiteral("[SILENCIO: 5]")) {
                        special_saved = true;
                    }
                }
            }
        }
        delete principal_list_->takeItem(principal_list_->count() - 1);
        QFile::remove(tmp);
        if (!special_saved) {
            return QStringLiteral("fallo: la marca de silencio no se guardó");
        }
        return QStringLiteral("ok");
    }

    // Cola de prioridad sin diálogos (modo --selftest): marcar, encolar,
    // podar las entradas que salen de su lista y desencolar, como Q y
    // Mayús+Q de la app actual.
    QString cola_selftest() {
        if (!principal_list_ || !slots_[1].list) {
            return QStringLiteral("fallo: listas no creadas");
        }
        if (!priority_queue_.isEmpty()) {
            return QStringLiteral("fallo: cola no vacía al empezar");
        }
        const int principal_before = principal_list_->count();
        const int sintonias_before = slots_[1].list->count();
        auto* p1 = make_track_item(QStringLiteral("cola p1"),
                                   QStringLiteral("/tmp/cola_p1.mp3"));
        auto* p2 = make_track_item(QStringLiteral("cola p2"),
                                   QStringLiteral("/tmp/cola_p2.mp3"));
        principal_list_->addItem(p1);
        principal_list_->addItem(p2);
        auto* s1 = make_track_item(QStringLiteral("cola s1"),
                                   QStringLiteral("/tmp/cola_s1.mp3"));
        slots_[1].list->addItem(s1);
        QString fail;
        bool p2_removed = false;
        // Marca con datos + casilla, como Espacio en la lista.
        p1->setData(Qt::UserRole + 1, true);
        p1->setCheckState(Qt::Checked);
        p2->setData(Qt::UserRole + 1, true);
        p2->setCheckState(Qt::Checked);
        queue_paths(marked_or_current_paths(principal_list_), 0);
        if (priority_queue_.size() != 2 ||
            priority_queue_.at(0).second != QStringLiteral("/tmp/cola_p1.mp3") ||
            priority_queue_.at(1).second != QStringLiteral("/tmp/cola_p2.mp3")) {
            fail = QStringLiteral("fallo: encolado de marcadas");
        }
        if (fail.isEmpty()) {
            slots_[1].list->setCurrentRow(sintonias_before);
            queue_paths(marked_or_current_paths(slots_[1].list), 1);
            if (priority_queue_.size() != 2 || play_from_priority_queue(1) ||
                priority_queue_.size() != 2 || !slots_[1].list->parentWidget()->isHidden() || slots_[1].list->focusPolicy() != Qt::NoFocus) {
                fail = QStringLiteral("fallo: Sintonías no debe acceder a la cola");
            }
        }
        if (fail.isEmpty()) {
            delete principal_list_->takeItem(principal_list_->row(p2));
            p2_removed = true;
            priority_queue_.append({1, QStringLiteral("/tmp/cola_s1.mp3")});
            prune_priority_queue();
            if (priority_queue_.size() != 1 || priority_queue_.first().second != QStringLiteral("/tmp/cola_p1.mp3")) {
                fail = QStringLiteral("fallo: poda de borradas y antiguas entradas de Sintonías");
            }
        }
        if (fail.isEmpty()) {
            unqueue_paths(QStringList{QStringLiteral("/tmp/cola_p1.mp3")}, 0);
            if (!priority_queue_.isEmpty()) fail = QStringLiteral("fallo: desencolado");
        }
        priority_queue_.clear();
        delete principal_list_->takeItem(principal_list_->row(p1));
        if (!p2_removed) delete principal_list_->takeItem(principal_list_->row(p2));
        delete slots_[1].list->takeItem(slots_[1].list->row(s1));
        if (principal_list_->count() != principal_before ||
            slots_[1].list->count() != sintonias_before) {
            return QStringLiteral("fallo: listas no restauradas");
        }
        return fail.isEmpty() ? QStringLiteral("ok") : fail;
    }

    const QVector<QJsonObject>& events_for_test() const { return events_; }

    QString config_status_for_test() const { return config_status_; }

    // Configuración de retransmisión sin diálogos ni red (modo --selftest):
    // validación de URL y límites de latencia y silencio por evento, como
    // la app actual.
    QString relay_selftest() {
        const QJsonObject audio;   // sin salidas enrutadas
        QJsonObject ev;
        RelayConfig cfg;
        ev[QStringLiteral("param")] =
            QStringLiteral("http://example.com/stream");
        if (!relay_config_from_event(ev, audio, &cfg)) {
            return QStringLiteral("fallo: URL http válida rechazada");
        }
        if (cfg.latency_ms != 600 || cfg.silence_enabled ||
            cfg.silence_threshold != -45 || cfg.silence_seconds != 5) {
            return QStringLiteral("fallo: valores por defecto");
        }
        ev[QStringLiteral("param")] = QStringLiteral("ftp://example.com/x");
        if (relay_config_from_event(ev, audio, &cfg)) {
            return QStringLiteral("fallo: URL no http aceptada");
        }
        ev[QStringLiteral("param")] =
            QStringLiteral("https://example.com/radio");
        ev[QStringLiteral("relay_latency_ms")] = 300;
        ev[QStringLiteral("silence_enabled")] = true;
        ev[QStringLiteral("silence_threshold")] = -100;
        ev[QStringLiteral("silence_seconds")] = 9999;
        if (!relay_config_from_event(ev, audio, &cfg)) {
            return QStringLiteral("fallo: URL https válida rechazada");
        }
        if (cfg.latency_ms != 300 || !cfg.silence_enabled ||
            cfg.silence_threshold != -80 || cfg.silence_seconds != 300) {
            return QStringLiteral("fallo: límites no aplicados");
        }
        ev[QStringLiteral("relay_latency_ms")] = 1234;
        if (!relay_config_from_event(ev, audio, &cfg) ||
            cfg.latency_ms != 600) {
            return QStringLiteral("fallo: latencia inválida no cae a 600");
        }
        return QStringLiteral("ok");
    }

    // Detectores de tonos de la retransmisión sin red (modo --selftest):
    // DTMF "*" y MF de 50 Hz sintetizados, como la app actual.
    QString tonos_relay_selftest() {
        const double pi = 3.14159265358979323846;
        // DTMF "*": 941 + 1209 Hz durante 0,5 s en estéreo.
        {
            const std::size_t frames = 22050;
            std::vector<float> pcm(frames * 2);
            for (std::size_t i = 0; i < frames; ++i) {
                const float v = float(
                    0.35 * (std::sin(2.0 * pi * 941.0 * i / 44100.0) +
                            std::sin(2.0 * pi * 1209.0 * i / 44100.0)));
                pcm[2 * i] = v;
                pcm[2 * i + 1] = v;
            }
            auto det = RelayToneDetector::dtmf(QStringLiteral("*"));
            bool hit = false;
            for (std::size_t off = 0; off < frames; off += 2205) {
                if (det->process(pcm.data() + off * 2, 2205)) hit = true;
            }
            if (!hit) return QStringLiteral("fallo: DTMF * no detectado");
            auto det2 = RelayToneDetector::dtmf(QStringLiteral("5"));
            bool hit2 = false;
            for (std::size_t off = 0; off < frames; off += 2205) {
                if (det2->process(pcm.data() + off * 2, 2205)) hit2 = true;
            }
            if (hit2) {
                return QStringLiteral("fallo: DTMF * confundido con 5");
            }
            auto det3 = RelayToneDetector::dtmf(QStringLiteral("*"));
            std::vector<float> sil(2205 * 2, 0.0f);
            if (det3->process(sil.data(), 2205)) {
                return QStringLiteral("fallo: silencio detectado como DTMF");
            }
        }
        // MF: 50 Hz durante 3 s.
        {
            auto det = RelayToneDetector::low_mf(50.0, 2.0);
            bool hit = false;
            std::vector<float> block(2205 * 2);
            for (std::size_t off = 0; off < 44100 * 3; off += 2205) {
                for (std::size_t i = 0; i < 2205; ++i) {
                    const float v = float(
                        0.35 * std::sin(2.0 * pi * 50.0 * (off + i) /
                                        44100.0));
                    block[2 * i] = v;
                    block[2 * i + 1] = v;
                }
                if (det->process(block.data(), 2205)) {
                    hit = true;
                    break;
                }
            }
            if (!hit) return QStringLiteral("fallo: MF 50 Hz no detectado");
        }
        return QStringLiteral("ok");
    }

    // Roundtrip de edición sin diálogos (modo --selftest): añade un evento
    // interno, guarda en un archivo temporal (nunca en la config real),
    // relee, elimina y vuelve a guardar. Devuelve "ok" o "fallo: motivo".
    QString edit_selftest() {
        const int before = events_.size();
        QJsonObject ev;
        ev[QStringLiteral("id")] = QStringLiteral("selftest-interno");
        ev[QStringLiteral("name")] = QStringLiteral("Evento de prueba interno");
        ev[QStringLiteral("category")] = QStringLiteral("General");
        ev[QStringLiteral("action")] = QStringLiteral("Reproducir Archivo de Audio...");
        ev[QStringLiteral("param")] = QStringLiteral("/tmp/prueba.mp3");
        ev[QStringLiteral("kind")] = QStringLiteral("Normal");
        QJsonObject sched;
        sched[QStringLiteral("time")] = QStringLiteral("09:30");
        QJsonArray days; days.append(0); days.append(2); days.append(4);
        sched[QStringLiteral("days")] = days;
        QJsonArray scheds; scheds.append(sched);
        ev[QStringLiteral("schedules")] = scheds;
        events_.append(ev);

        const QString tmp =
            QDir::temp().filePath(QStringLiteral("srb_shell_selftest_config.json"));
        QString err;
        if (!save_events(tmp, &err)) return QStringLiteral("fallo al guardar: %1").arg(err);
        const int after_add = events_in_file(tmp);
        if (after_add != before + 1) {
            events_.removeLast();
            QFile::remove(tmp);
            return QStringLiteral("fallo al releer: %1 eventos tras añadir").arg(after_add);
        }
        events_.removeLast();
        if (!save_events(tmp, &err)) return QStringLiteral("fallo al guardar: %1").arg(err);
        const int after_del = events_in_file(tmp);
        QFile::remove(tmp);
        if (after_del != before) {
            return QStringLiteral("fallo al releer: %1 eventos tras eliminar").arg(after_del);
        }
        // Roundtrip de pausa de la parrilla en archivo temporal.
        const bool was_paused = scheduler_paused_;
        scheduler_paused_ = !was_paused;
        if (!save_scheduler_paused(tmp, &err)) {
            scheduler_paused_ = was_paused;
            return QStringLiteral("fallo al guardar pausa: %1").arg(err);
        }
        bool paused_in_file = false;
        {
            QFile f(tmp);
            if (f.open(QIODevice::ReadOnly)) {
                paused_in_file = QJsonDocument::fromJson(f.readAll()).object()
                    .value(QStringLiteral("scheduler")).toObject()
                    .value(QStringLiteral("paused")).toBool();
            }
        }
        scheduler_paused_ = was_paused;
        if (!save_scheduler_paused(tmp, &err)) {
            return QStringLiteral("fallo al guardar pausa: %1").arg(err);
        }
        QFile::remove(tmp);
        if (paused_in_file == was_paused) {
            return QStringLiteral("fallo: la pausa no se escribió en el archivo");
        }
        // Campos antiguos time/days/times coherentes con varios horarios.
        QJsonObject multi;
        QJsonObject s1;
        s1[QStringLiteral("time")] = QStringLiteral("08:15");
        QJsonArray d1; d1.append(1);
        s1[QStringLiteral("days")] = d1;
        QJsonObject s2;
        s2[QStringLiteral("time")] = QStringLiteral("20:45");
        QJsonArray d2; d2.append(5); d2.append(6);
        s2[QStringLiteral("days")] = d2;
        QJsonArray ms; ms.append(s1); ms.append(s2);
        multi[QStringLiteral("schedules")] = ms;
        sync_legacy_time_fields(multi);
        if (multi.value(QStringLiteral("time")).toString() !=
                QStringLiteral("08:15") ||
            multi.value(QStringLiteral("days")).toArray().size() != 1 ||
            multi.value(QStringLiteral("times")).toArray().size() != 2 ||
            multi.value(QStringLiteral("times")).toArray().at(1).toString() !=
                QStringLiteral("20:45")) {
            return QStringLiteral("fallo: campos antiguos de horarios");
        }
        return QStringLiteral("ok");
    }

    QString first_event_text_for_test() const {
        if (events_list_ && events_list_->count() > 0) {
            return events_list_->item(0)->text();
        }
        return QString();
    }

    // Roundtrip de ajustes de audio sin diálogo: escribir el objeto audio
    // en la sesión y leerlo de vuelta; la enumeración de dispositivos no
    // debe fallar aunque CI no tenga tarjeta.
    // Dispositivo y ganancia de Master 1 según los ajustes de audio: sin
    // activar, o con el bus de emisión (-2), sale por el predeterminado.
    static void master_output(const QJsonObject& audio, int* device,
                              double* gain) {
        const bool enabled =
            audio.value(QStringLiteral("principal_enabled")).toBool(false);
        int dev = audio.value(QStringLiteral("principal_device_id")).toInt(-1);
        if (!enabled || dev < 0) dev = -1;
        *device = dev;
        const int pct = audio.value(QStringLiteral("output_volumes"))
            .toObject().value(QStringLiteral("principal")).toInt(100);
        *gain = qBound(0, pct, 100) / 100.0;
    }

    // Master 2: segundo destino del programa. Sin activar o sin dispositivo
    // (-2), no hay segundo destino (-4); su volumen es output_volumes.master2.
    static void master2_output(const QJsonObject& audio, int* device,
                               double* gain) {
        const bool enabled =
            audio.value(QStringLiteral("master2_enabled")).toBool(false);
        const int dev = audio.value(QStringLiteral("master2_device_id")).toInt(-2);
        *device = (!enabled || dev == -2) ? -4 : dev;
        const int pct = audio.value(QStringLiteral("output_volumes"))
            .toObject().value(QStringLiteral("master2")).toInt(100);
        *gain = qBound(0, pct, 100) / 100.0;
    }

    // Monitor 1 / Monitor 2: copias del programa en su dispositivo. Sin
    // activar o sin dispositivo (-2), no hay destino (-4). Monitor 1 usa
    // el predeterminado (-1) si no se eligió otro.
    static void monitor_output(const QJsonObject& audio, const QString& key,
                               int* device, double* gain) {
        const bool enabled =
            audio.value(key + QStringLiteral("_enabled")).toBool(false);
        const int dev = audio.value(key + QStringLiteral("_device_id"))
            .toInt(key == QStringLiteral("monitor") ? -1 : -2);
        *device = (!enabled || dev == -2) ? -4 : dev;
        const int pct = audio.value(QStringLiteral("output_volumes"))
            .toObject().value(key).toInt(100);
        *gain = qBound(0, pct, 100) / 100.0;
    }

    // Reproduce un deck por todas las salidas activas (Master 1, Master 2,
    // Monitor 1 y Monitor 2) con el volumen de cada una por `base`.
    static int play_all_outputs(void* player, const QJsonObject& audio,
                                double base, char* err, size_t err_size) {
        int devs[4];
        double vols[4];
        double g = 1.0;
        master_output(audio, &devs[0], &g);
        vols[0] = base * g;
        master2_output(audio, &devs[1], &g);
        vols[1] = base * g;
        monitor_output(audio, QStringLiteral("monitor"), &devs[2], &g);
        vols[2] = base * g;
        monitor_output(audio, QStringLiteral("monitor2"), &devs[3], &g);
        vols[3] = base * g;
        return srb_deck_playn(player, devs, vols, 4, err, err_size);
    }

    // Atenuación (ducking) de un deck: el pisador baja Principal y
    // Sintonías al "música %" del pisador; el atenuador manual (tecla M)
    // baja Principal, Sintonías y Auxiliar al porcentaje configurado.
    static double duck_target_for(int deck, bool manual, double manual_pct,
                                  bool pisador_playing, double pisador_music,
                                  bool voice = false, double voice_pct = 100.0) {
        double g = manual ? qBound(0.0, manual_pct, 100.0) / 100.0 : 1.0;
        if (voice) {
            g *= qBound(0.0, voice_pct, 100.0) / 100.0;
        }
        if (deck != 2 && pisador_playing) {
            g *= qBound(0.0, pisador_music, 100.0) / 100.0;
        }
        return g;
    }

    QString atenuador_selftest() {
        if (duck_target_for(0, false, 30, false, 30) != 1.0) {
            return QStringLiteral("fallo: sin atenuar");
        }
        if (duck_target_for(0, true, 30, false, 30) != 0.3) {
            return QStringLiteral("fallo: manual");
        }
        if (duck_target_for(1, false, 30, true, 40) != 0.4) {
            return QStringLiteral("fallo: pisador");
        }
        if (qAbs(duck_target_for(0, true, 50, true, 40) - 0.2) > 1e-9) {
            return QStringLiteral("fallo: ambos");
        }
        if (duck_target_for(2, false, 30, true, 40) != 1.0) {
            return QStringLiteral("fallo: auxiliar con pisador");
        }
        if (duck_target_for(2, true, 30, true, 40) != 0.3) {
            return QStringLiteral("fallo: auxiliar manual");
        }
        QJsonObject a;
        a[QStringLiteral("monitor_enabled")] = true;
        QJsonObject v;
        v[QStringLiteral("monitor")] = 20;
        a[QStringLiteral("output_volumes")] = v;
        int dev = 0;
        double gain = 0;
        monitor_output(a, QStringLiteral("monitor"), &dev, &gain);
        if (dev != -1 || gain != 0.2) return QStringLiteral("fallo: monitor1");
        monitor_output(a, QStringLiteral("monitor2"), &dev, &gain);
        if (dev != -4) return QStringLiteral("fallo: monitor2 apagado");
        a[QStringLiteral("monitor2_enabled")] = true;
        a[QStringLiteral("monitor2_device_id")] = 5;
        monitor_output(a, QStringLiteral("monitor2"), &dev, &gain);
        if (dev != 5 || gain != 1.0) return QStringLiteral("fallo: monitor2");
        return QStringLiteral("ok");
    }

    QString entradas_selftest() {
        if (int(inputs_.size()) != kLiveInputCount || input_bank_ != 0 || !input_bank_label_ ||
            !input_bank_actions_[0] || !input_bank_actions_[1])
            return QStringLiteral("fallo: entradas iniciales");
        for (int bank = 0; bank < 2; ++bank) {
            for (int n = 1; n <= kInputsPerBank; ++n) {
                const int slot = input_slot(bank, n);
                const auto& in = *inputs_[slot];
                const auto kind = bank == 0 ? QStringLiteral("mic") : QStringLiteral("line");
                if (in.kind != kind || in.index != n || in.active.load() || !input_buttons_[slot] ||
                    input_shortcut(n) != QStringLiteral("Ctrl+Shift+%1").arg(n == 10 ? 0 : n))
                    return QStringLiteral("fallo: posición de entrada");
            }
        }
        // Marcas sintéticas bien separadas: cambiar de zona no toca el audio.
        auto& mic10 = *inputs_[input_slot(0, 10)];
        auto& line1 = *inputs_[input_slot(1, 1)];
        mic10.active.store(true);
        line1.active.store(true);
        select_input_bank(1, false);
        const bool kept = mic10.active.load() && line1.active.load() &&
            !inputs_[input_slot(1, 10)]->active.load() && input_bank_ == 1 &&
            input_bank_label_->accessibleName() == input_bank_name(1) &&
            input_bank_actions_[1]->isChecked() && !input_bank_actions_[0]->isChecked();
        mic10.active.store(false);
        line1.active.store(false);
        select_input_bank(0, false);
        if (!kept || input_bank_ != 0 || !input_bank_actions_[0]->isChecked())
            return QStringLiteral("fallo: conmutación de zona");
        // Ganancia de entrada: volumen (0-200 %) por preamplificación en dB,
        // con los límites de la app actual (-24..24 dB, 0..200 %).
        if (qAbs(input_gain(100, 0) - 1.0) > 1e-9)
            return QStringLiteral("fallo: ganancia unidad");
        if (qAbs(input_gain(50, 0) - 0.5) > 1e-9)
            return QStringLiteral("fallo: volumen 50");
        if (qAbs(input_gain(300, 0) - 2.0) > 1e-9)
            return QStringLiteral("fallo: volumen tope");
        if (qAbs(input_gain(100, 6) - std::pow(10.0, 6.0 / 20.0)) > 1e-9)
            return QStringLiteral("fallo: preamplificación");
        if (qAbs(input_gain(100, -40) - std::pow(10.0, -24.0 / 20.0)) > 1e-9)
            return QStringLiteral("fallo: preamplificación tope");
        // Enrutado: sin marca explícita la entrada sale por la salida.
        QJsonObject routes;
        if (!input_routed_to(routes, QStringLiteral("monitor"),
                             QStringLiteral("mic_1")))
            return QStringLiteral("fallo: ruta por defecto");
        QJsonObject mon;
        mon[QStringLiteral("mic_1")] = false;
        routes[QStringLiteral("monitor")] = mon;
        if (input_routed_to(routes, QStringLiteral("monitor"),
                            QStringLiteral("mic_1")))
            return QStringLiteral("fallo: ruta desmarcada");
        if (!input_routed_to(routes, QStringLiteral("monitor"),
                             QStringLiteral("line_2")))
            return QStringLiteral("fallo: otra entrada por defecto");
        // Silenciar al abrir el micrófono: solo con micro abierto y salida
        // marcada.
        QJsonObject mom;
        if (mute_on_mic_gain(mom, QStringLiteral("principal"), true) != 1.0)
            return QStringLiteral("fallo: silencio sin marcar");
        mom[QStringLiteral("principal")] = true;
        if (mute_on_mic_gain(mom, QStringLiteral("principal"), true) != 0.0)
            return QStringLiteral("fallo: silencio con micro");
        if (mute_on_mic_gain(mom, QStringLiteral("principal"), false) != 1.0)
            return QStringLiteral("fallo: silencio sin micro");
        if (mute_on_mic_gain(mom, QStringLiteral("monitor"), true) != 1.0)
            return QStringLiteral("fallo: silencio otra salida");
        // Ducking por voz: multiplica como el manual, sobre todos los decks.
        if (duck_target_for(0, false, 30, false, 30, true, 30) != 0.3)
            return QStringLiteral("fallo: voz");
        if (duck_target_for(2, false, 30, true, 40, true, 50) != 0.5)
            return QStringLiteral("fallo: voz auxiliar");
        if (qAbs(duck_target_for(0, true, 50, true, 40, true, 50) - 0.1) > 1e-9)
            return QStringLiteral("fallo: voz combinada");
        return QStringLiteral("ok");
    }

    void apply_ducks(bool manual_changed) {
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const double pct =
            audio.value(QStringLiteral("ducking_attenuation_pct")).toInt(30);
        const bool pis = pisador_player_ &&
                         srb_deck_state(pisador_player_) == 1;
        const bool pres = intro_ducking_ && intro_player_ &&
                          srb_deck_state(intro_player_) == 1;
        const bool voice = voice_ducking_.load();
        const double voice_pct =
            audio.value(QStringLiteral("ducking_voice_pct")).toInt(30);
        double down = 60.0;
        double up = 60.0;
        if (presenter_ramp_pending_) {
            // Rampa de la locución del Presentador; sin propia, la de la
            // voz (como pisador_ramp_ms de la app actual).
            presenter_ramp_pending_ = false;
            down = presenter_down_ms_ >= 0
                ? double(presenter_down_ms_)
                : audio.value(QStringLiteral("ducking_voice_down_ms")).toInt(100);
            up = presenter_up_ms_ >= 0
                ? double(presenter_up_ms_)
                : audio.value(QStringLiteral("ducking_voice_up_ms")).toInt(500);
        } else if (voice_ramp_pending_.exchange(false)) {
            down = audio.value(QStringLiteral("ducking_voice_down_ms")).toInt(100);
            up = audio.value(QStringLiteral("ducking_voice_up_ms")).toInt(500);
        } else if (manual_changed) {
            down = audio.value(QStringLiteral("ducking_manual_down_ms")).toInt(80);
            up = audio.value(QStringLiteral("ducking_manual_up_ms")).toInt(150);
        }
        for (int deck = 0; deck < 3; ++deck) {
            if (!slots_[deck].player) continue;
            if (deck == 1) {
                const bool followed = sintonias_active_slot_.value(QStringLiteral("follow_duck")).toBool();
                const double gain = followed ? duck_target_for(deck, manual_ducking_, pct, false,
                                                               100, voice, voice_pct) : 1.0;
                srb_deck_set_duck(slots_[deck].player, gain, down, up);
                continue;
            }
            double target =
                duck_target_for(deck, manual_ducking_, pct, pis,
                                pisador_music_, voice, voice_pct);
            if (deck != 2 && pres) {
                target *= qBound(0.0, presenter_music_, 100.0) / 100.0;
            }
            // Pre-fundido de toks: la música baja poco a poco hasta el
            // segundo 55, como toks_fade_deadline de la app actual.
            if (deck != 2 && toks_prefade_armed_) {
                target *= toks_prefade_gain_;
            }
            srb_deck_set_duck(slots_[deck].player, target, down, up);
        }
    }

    // ── Entradas en directo (presentador) ──────────────────────────────
    // Micrófonos 1-10 y líneas 1-10 con captura nativa, volumen y
    // preamplificación, enrutado por salida, envío al bus de emisión,
    // ducking por voz y "silenciar al abrir el micrófono", como la app
    // actual. La configuración vive en audio.mics / audio.lines /
    // audio.output_routes / audio.mute_on_mic / audio.ducking_*.

    static constexpr int kInputsPerBank = 10;
    static constexpr int kLiveInputCount = 2 * kInputsPerBank;

    static int input_slot(int bank, int number) {
        return bank * kInputsPerBank + number - 1;
    }

    static QString input_shortcut(int number) {
        return QStringLiteral("Ctrl+Shift+%1").arg(number % 10);
    }

    QString input_bank_name(int bank) const {
        return bank == 0 ? tr("Zona de micrófonos") : tr("Zona de líneas");
    }

    void select_input_bank(int bank, bool speak = true) {
        input_bank_ = bank;
        const QString name = input_bank_name(bank);
        if (input_bank_label_) {
            input_bank_label_->setText(name);
            input_bank_label_->setAccessibleName(name);
        }
        for (int i = 0; i < 2; ++i) {
            if (input_bank_actions_[i]) input_bank_actions_[i]->setChecked(i == bank);
        }
        if (speak) {
            input_bank_notice_ = std::chrono::steady_clock::now();
            announce(name);
        }
    }

    void refresh_input_buttons() {
        for (size_t i = 0; i < inputs_.size(); ++i) {
            auto* button = input_buttons_[i];
            if (!button) continue;
            const auto& in = *inputs_[i];
            const bool active = in.active.load();
            const bool mic = in.kind == QLatin1String("mic");
            const QString full = mic ? tr("Micrófono %1").arg(in.index) : tr("Línea %1").arg(in.index);
            const QString brief = mic ? tr("Mic %1").arg(in.index) : full;
            const QString state = mic ? (active ? tr("activo") : tr("inactivo"))
                                      : (active ? tr("activa") : tr("inactiva"));
            const QString label = brief + QStringLiteral(": ") + state;
            if (button->text() != label) {
                button->setAccessibleName(full + QStringLiteral(", ") + state);
                button->setToolTip(button->accessibleName());
                button->setText(label);
                button->setStyleSheet(active ? QStringLiteral("QPushButton { background-color: #237a3b; color: white; }") : QString());
            }
        }
    }

    struct LiveInput {
        QString kind;                 // "mic" o "line"
        int index = 1;                // 1..10
        std::atomic<bool> active{false};
        int channels = 1;
        void* queue = nullptr;        // cola nativa de captura
        void* stream = nullptr;       // stream de entrada PortAudio
    };

    static double input_gain(int volume_pct, int preamp_db) {
        return qBound(0, volume_pct, 200) / 100.0 *
               std::pow(10.0, qBound(-24, preamp_db, 24) / 20.0);
    }

    static bool input_routed_to(const QJsonObject& routes,
                                const QString& output, const QString& sid) {
        return routes.value(output).toObject().value(sid).toBool(true);
    }

    static double mute_on_mic_gain(const QJsonObject& mom,
                                   const QString& output, bool mic_open) {
        return (mic_open && mom.value(output).toBool(false)) ? 0.0 : 1.0;
    }

    static QJsonObject input_cfg_entry(const QJsonObject& audio,
                                       const QString& kind, int index) {
        return audio
            .value(kind == QLatin1String("mic") ? QStringLiteral("mics")
                                                : QStringLiteral("lines"))
            .toObject()
            .value(QString::number(index))
            .toObject();
    }

    // Foto de la sección audio para el hilo de entradas (la GUI es la
    // única que lee la sesión; el hilo nunca toca config_object()).
    void refresh_inputs_cfg() {
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        {
            std::lock_guard<std::mutex> lock(inputs_cfg_mutex_);
            inputs_audio_cfg_ = audio;
        }
        reconcile_input_outputs();
        apply_mute_on_mic();
    }

    static QString input_output_name(int o) {
        static const char* names[4] = {"principal", "master2", "monitor",
                                       "monitor2"};
        return QString::fromLatin1(names[o]);
    }

    // Abre o cierra los streams de salida por donde salen las entradas:
    // una salida lo tiene si está activa con dispositivo y alguna entrada
    // la tiene marcada en su matriz de enrutado.
    void reconcile_input_outputs() {
        QJsonObject audio;
        {
            std::lock_guard<std::mutex> lock(inputs_cfg_mutex_);
            audio = inputs_audio_cfg_;
        }
        const QJsonObject routes =
            audio.value(QStringLiteral("output_routes")).toObject();
        char err[256] = {0};
        std::lock_guard<std::mutex> lock(inputs_outs_mutex_);
        for (int o = 0; o < 4; ++o) {
            int dev = -4;
            double g = 1.0;
            if (o == 0) master_output(audio, &dev, &g);
            else if (o == 1) master2_output(audio, &dev, &g);
            else if (o == 2) monitor_output(audio, QStringLiteral("monitor"), &dev, &g);
            else monitor_output(audio, QStringLiteral("monitor2"), &dev, &g);
            bool wanted = dev != -4;
            if (wanted) {
                wanted = false;
                for (size_t s = 0; s < inputs_.size() && !wanted; ++s) {
                    const LiveInput& in = *inputs_[s];
                    const QString sid = QStringLiteral("%1_%2")
                                            .arg(in.kind)
                                            .arg(in.index);
                    if (input_routed_to(routes, input_output_name(o), sid))
                        wanted = true;
                }
            }
            if (!wanted) {
                if (inputs_outs_[o]) {
                    srb_audio_output_close(inputs_outs_[o], 0);
                    inputs_outs_[o] = nullptr;
                }
                continue;
            }
            if (inputs_outs_[o]) continue;
            if (dev < 0) dev = srb_audio_default_output();
            void* out = srb_audio_output_open(dev, 44100.0, 2, 1024, 0.05, 1,
                                              err, sizeof(err));
            if (out && srb_audio_output_start(out, err, sizeof(err)) != 0) {
                srb_audio_output_close(out, 1);
                out = nullptr;
            }
            inputs_outs_[o] = out;
        }
    }

    void close_input_outputs() {
        std::lock_guard<std::mutex> lock(inputs_outs_mutex_);
        for (int o = 0; o < 4; ++o) {
            if (inputs_outs_[o]) {
                srb_audio_output_close(inputs_outs_[o], 0);
                inputs_outs_[o] = nullptr;
            }
        }
    }

    bool any_input_active() const {
        for (const auto& in : inputs_)
            if (in->active.load()) return true;
        return false;
    }

    void ensure_inputs_thread() {
        if (inputs_thread_.joinable()) return;
        // Anillo corto: la cola suelta los bloques viejos si el mezclador
        // no consume (sin encoders) y el arrastre al cerrar una entrada es
        // como mucho ~140 ms.
        if (!bus_ring_) bus_ring_ = srb_capture_create(2, 6);
        if (bus_ring_) srb_capture_clear(bus_ring_);
        inputs_stop_.store(false);
        inputs_thread_ = std::thread([this] { inputs_loop(); });
    }

    void maybe_stop_inputs_thread() {
        if (any_input_active()) return;
        if (inputs_thread_.joinable()) {
            inputs_stop_.store(true);
            inputs_thread_.join();
        }
        close_input_outputs();
        if (bus_ring_) srb_capture_clear(bus_ring_);
    }

    void shutdown_inputs() {
        for (auto& in : inputs_) in->active.store(false);
        mic_open_.store(false);
        if (inputs_thread_.joinable()) {
            inputs_stop_.store(true);
            inputs_thread_.join();
        }
        close_input_outputs();
        for (auto& in : inputs_) {
            if (in->stream) {
                srb_audio_output_close(in->stream, 1);
                in->stream = nullptr;
            }
            if (in->queue) {
                srb_capture_destroy(in->queue);
                in->queue = nullptr;
            }
        }
        if (bus_ring_) {
            srb_capture_destroy(bus_ring_);
            bus_ring_ = nullptr;
        }
    }

    void toggle_input(int slot) {
        if (slot < 0 || slot >= int(inputs_.size())) return;
        LiveInput& in = *inputs_[size_t(slot)];
        const bool is_mic = in.kind == QLatin1String("mic");
        const QString nombre =
            is_mic ? tr("Micrófono %1").arg(in.index)
                   : tr("Línea de entrada %1").arg(in.index);
        if (in.active.load()) {
            in.active.store(false);
            if (in.stream) {
                srb_audio_output_close(in.stream, 1);
                in.stream = nullptr;
            }
            if (in.queue) srb_capture_clear(in.queue);
            announce(tr("%1 desactivado").arg(nombre));
        } else {
            QString error;
            if (!start_input(in, &error)) {
                announce(error.isEmpty()
                             ? tr("No se pudo activar %1").arg(nombre)
                             : error);
                return;
            }
            announce(tr("%1 activado").arg(nombre));
        }
        bool mic_open = false;
        bool any_active = false;
        for (const auto& p : inputs_) {
            if (p->active.load()) {
                any_active = true;
                if (p->kind == QLatin1String("mic")) mic_open = true;
            }
        }
        mic_open_.store(mic_open);
        if (!any_active && bus_ring_) srb_capture_clear(bus_ring_);
        if (mic_open) {
            if (!mute_timer_->isActive()) mute_timer_->start(250);
        } else {
            mute_timer_->stop();
        }
        apply_mute_on_mic();
        maybe_stop_inputs_thread();
        refresh_input_buttons();
    }

    bool start_input(LiveInput& in, QString* error) {
        refresh_inputs_cfg();
        const QJsonObject cfg =
            input_cfg_entry(inputs_audio_cfg_, in.kind, in.index);
        int dev = cfg.value(QStringLiteral("device_id")).toInt(-1);
        if (dev == -1) dev = srb_audio_default_input();
        if (dev < 0) {
            *error = tr("Configure un dispositivo de entrada en Ajustes de audio");
            return false;
        }
        // Canales del dispositivo, como la app actual: 1 si es mono, 2 si no.
        int channels = 1;
        {
            char name[256] = {0};
            int max_in = 0, max_out = 0;
            double rate = 0.0;
            char derr[64] = {0};
            srb_audio_load(nullptr, derr, sizeof(derr));
            if (srb_audio_device_info(dev, name, sizeof(name), &max_in,
                                      &max_out, &rate, nullptr, 0)) {
                channels = max_in >= 2 ? 2 : 1;
            }
        }
        in.channels = channels;
        if (!in.queue) in.queue = srb_capture_create(size_t(channels), 8);
        if (!in.queue) {
            *error = tr("No se pudo crear la cola de captura");
            return false;
        }
        srb_capture_clear(in.queue);
        char err[256] = {0};
        // 1 = SRB_AUDIO_CB_CAPTURE_QUEUE (audio_io.cpp).
        in.stream = srb_audio_stream_open_cb(dev, -1, channels, 0, 44100.0,
                                             1024, 0.05, 1, 1, in.queue,
                                             err, sizeof(err));
        if (!in.stream ||
            srb_audio_output_start(in.stream, err, sizeof(err)) != 0) {
            if (in.stream) {
                srb_audio_output_close(in.stream, 1);
                in.stream = nullptr;
            }
            *error = tr("No se pudo abrir el dispositivo de entrada");
            return false;
        }
        in.active.store(true);
        ensure_inputs_thread();
        return true;
    }

    // Hilo de mezcla de las entradas: cada bloque lee las colas de
    // captura, aplica volumen y preamplificación, reparte por las salidas
    // enrutadas y empuja al anillo del bus de emisión lo marcado con
    // send_encoder. El reloj lo dan las escrituras bloqueantes de las
    // salidas abiertas; sin salidas, un reloj de 1024 frames a 44100 Hz.
    void inputs_loop() {
        constexpr std::size_t kFrames = 1024;
        std::vector<float> mix[4];
        for (auto& m : mix) m.resize(kFrames * 2);
        std::vector<float> bus(kFrames * 2);
        std::vector<float> dry(kFrames * 2);
        std::vector<float> scratch(kFrames * 2);
        auto tick = std::chrono::steady_clock::now();
        while (!inputs_stop_.load()) {
            tick += std::chrono::microseconds(1000000LL * (long long)kFrames / 44100);
            QJsonObject audio;
            {
                std::lock_guard<std::mutex> lock(inputs_cfg_mutex_);
                audio = inputs_audio_cfg_;
            }
            const QJsonObject routes =
                audio.value(QStringLiteral("output_routes")).toObject();
            const QJsonObject volumes =
                audio.value(QStringLiteral("output_volumes")).toObject();
            const QJsonObject mom =
                audio.value(QStringLiteral("mute_on_mic")).toObject();
            const bool voice_enabled =
                audio.value(QStringLiteral("ducking_active")).toBool(true) &&
                audio.value(QStringLiteral("ducking_voice_enabled")).toBool(false);
            QStringList voice_sources;
            for (const auto& v : audio
                     .value(QStringLiteral("ducking_voice_sources")).toArray())
                voice_sources << v.toString();
            const double voice_threshold = std::pow(
                10.0, audio.value(QStringLiteral("ducking_voice_threshold_db"))
                          .toDouble(-35) / 20.0);
            const qint64 hold_ms =
                audio.value(QStringLiteral("ducking_voice_hold_ms")).toInt(350);
            bool voice = false;
            {
                std::lock_guard<std::mutex> lock(inputs_outs_mutex_);
                for (auto& m : mix) std::fill(m.begin(), m.end(), 0.0f);
                for (auto& in : inputs_) {
                    if (!in->active.load() || !in->queue) continue;
                    const std::size_t got =
                        srb_capture_read(in->queue, scratch.data(), kFrames);
                    for (std::size_t f = 0; f < kFrames; ++f) {
                        float l = 0.0f, r = 0.0f;
                        if (f < got) {
                            if (in->channels == 1) {
                                l = r = scratch[f];
                            } else {
                                l = scratch[2 * f];
                                r = scratch[2 * f + 1];
                            }
                        }
                        dry[2 * f] = l;
                        dry[2 * f + 1] = r;
                    }
                    const QString sid = QStringLiteral("%1_%2")
                                            .arg(in->kind)
                                            .arg(in->index);
                    // RMS en seco, antes de la ganancia: nunca silencia la
                    // entrada, como la app actual.
                    if (voice_enabled && voice_sources.contains(sid) &&
                        double(srb_voice_rms(dry.data(), kFrames)) >=
                            voice_threshold) {
                        voice = true;
                    }
                    const QJsonObject cfg =
                        input_cfg_entry(audio, in->kind, in->index);
                    const double g = input_gain(
                        cfg.value(QStringLiteral("volume")).toInt(100),
                        cfg.value(QStringLiteral("preamp_db")).toInt(0));
                    if (g != 1.0)
                        for (auto& s : dry) s = float(s * g);
                    for (int o = 0; o < 4; ++o) {
                        if (!inputs_outs_[o]) continue;
                        if (!input_routed_to(routes, input_output_name(o), sid))
                            continue;
                        for (std::size_t i = 0; i < dry.size(); ++i)
                            mix[o][i] += dry[i];
                    }
                    if (cfg.value(QStringLiteral("send_encoder")).toBool(true))
                        for (std::size_t i = 0; i < dry.size(); ++i)
                            bus[i] += dry[i];
                }
                const bool mic_open = mic_open_.load();
                for (int o = 0; o < 4; ++o) {
                    if (!inputs_outs_[o]) continue;
                    if (mute_on_mic_gain(mom, input_output_name(o), mic_open) == 0.0) {
                        // Salida silenciada: se escribe silencio para no
                        // perder el reloj del dispositivo, como la app.
                        std::fill(mix[o].begin(), mix[o].end(), 0.0f);
                    } else {
                        const double g = qBound(
                            0, volumes.value(input_output_name(o)).toInt(100),
                            100) / 100.0;
                        if (g != 1.0)
                            for (auto& s : mix[o]) s = float(s * g);
                    }
                    (void)srb_audio_output_write(inputs_outs_[o], mix[o].data(),
                                                 kFrames);
                }
            }
            if (bus_ring_)
                srb_capture_append(bus_ring_, bus.data(), kFrames);
            std::fill(bus.begin(), bus.end(), 0.0f);
            // Ducking por voz con retención, como la app actual.
            const qint64 now_ms = QDateTime::currentMSecsSinceEpoch();
            if (voice) voice_until_ms_ = now_ms + hold_ms;
            const bool duck_voice =
                voice_enabled && (voice || now_ms < voice_until_ms_);
            if (duck_voice != voice_ducking_.load()) {
                voice_ducking_.store(duck_voice);
                voice_ramp_pending_.store(true);
                QTimer::singleShot(0, this, [this] { apply_ducks(false); });
            }
            std::this_thread::sleep_until(tick);
        }
    }

    // "Silenciar al abrir el micrófono": las salidas marcadas enmudecen
    // por completo (programa incluido) mientras haya un micro abierto. Se
    // aplica en vivo con la ganancia por destino de cada deck, sin
    // reconstruir streams.
    void apply_mute_on_mic() {
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const QJsonObject mom =
            audio.value(QStringLiteral("mute_on_mic")).toObject();
        const bool mic_open = mic_open_.load();
        for (int sink = 0; sink < 4; ++sink) {
            const double g =
                mute_on_mic_gain(mom, input_output_name(sink), mic_open);
            for (int deck = 0; deck < 3; ++deck) {
                if (slots_[deck].player)
                    srb_deck_set_output_gain(slots_[deck].player, sink, g);
            }
            if (pisador_player_)
                srb_deck_set_output_gain(pisador_player_, sink, g);
            if (intro_player_)
                srb_deck_set_output_gain(intro_player_, sink, g);
        }
    }

    void stop_preview() {
        if (preview_decode_) {
            preview_decode_->kill();
            preview_decode_->deleteLater();
            preview_decode_ = nullptr;
        }
        if (preview_player_) srb_deck_stop(preview_player_);
    }

    void play_preview_pcm(std::vector<float>& pcm, const QString& label) {
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const int dev = audio.value(QStringLiteral("preview_device_id")).toInt(-2);
        const double vol = qBound(0, audio.value(QStringLiteral("output_volumes"))
                                         .toObject()
                                         .value(QStringLiteral("preview"))
                                         .toInt(100), 100) / 100.0;
        if (srb_deck_load(preview_player_, pcm.data(), int64_t(pcm.size() / 2)) < 0) {
            announce(tr("No se pudo reproducir el archivo en preescucha"));
            return;
        }
        char err[256] = {0};
        const int devs[1] = {dev};
        const double vols[1] = {vol};
        if (srb_deck_playn(preview_player_, devs, vols, 1, err, sizeof(err)) != 0) {
            announce(tr("No se pudo reproducir el archivo en preescucha"));
            return;
        }
        announce(tr("Preescucha: %1").arg(label));
    }

    void toggle_preview() {
        if (preview_player_ && (srb_deck_state(preview_player_) == 1 ||
                                preview_decode_)) {
            stop_preview();
            announce(tr("Preescucha detenida"));
            return;
        }
        QWidget* fw = QApplication::focusWidget();
        int deck = -1;
        for (int i = 0; i < 3; ++i) {
            if (slots_[i].list && fw && (fw == slots_[i].list ||
                                         slots_[i].list->isAncestorOf(fw))) {
                deck = i;
            }
        }
        if (deck < 0 || !slots_[deck].list->currentItem()) {
            announce(tr("Seleccione una pista del reproductor activo"));
            return;
        }
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const int dev = audio.value(QStringLiteral("preview_device_id")).toInt(-2);
        bool occupied = false;
        for (const QString& key : {QStringLiteral("principal"),
                                   QStringLiteral("master2"),
                                   QStringLiteral("monitor"),
                                   QStringLiteral("monitor2")}) {
            if (audio.value(key + QStringLiteral("_enabled")).toBool(false) &&
                audio.value(key + QStringLiteral("_device_id")).toInt(-2) == dev) {
                occupied = true;
            }
        }
        if (!audio.value(QStringLiteral("preview_enabled")).toBool(false) ||
            dev < 0 || occupied) {
            announce(tr("Configure un dispositivo independiente de preescucha"));
            return;
        }
        const QString raw = slots_[deck].list->currentItem()
            ->data(Qt::UserRole).toString().trimmed();
        if (raw.isEmpty()) {
            announce(tr("Seleccione un archivo de audio para preescuchar"));
            return;
        }
        std::vector<float> pcm;
        QString label;
        if (synth_silence(raw, &pcm)) {
            play_preview_pcm(pcm, tr("Silencio"));
            return;
        }
        if (synth_tone(raw, &pcm, &label)) {
            play_preview_pcm(pcm, label);
            return;
        }
        QString path = raw;
        QString folder;
        if (raw.startsWith(QStringLiteral("[ALEATORIA]"))) {
            folder = raw.mid(QStringLiteral("[ALEATORIA]").size());
        } else if (QFileInfo(raw).isDir()) {
            folder = raw;
        }
        if (!folder.isEmpty()) path = pick_random_audio(folder);
        const bool is_url = path.contains(QStringLiteral("://"));
        if (path.isEmpty()) {
            announce(tr("No hay audio disponible para preescuchar"));
            return;
        }
        if (!is_url && !QFileInfo(path).isFile()) {
            announce(tr("Seleccione un archivo de audio para preescuchar"));
            return;
        }
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) {
            announce(tr("No se pudo reproducir el archivo en preescucha"));
            return;
        }
        auto* proc = new QProcess(this);
        preview_decode_ = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error");
        if (is_url) args << QStringLiteral("-rw_timeout") << QStringLiteral("15000000");
        args << QStringLiteral("-i") << path << QStringLiteral("-vn")
             << QStringLiteral("-ac") << QStringLiteral("2")
             << QStringLiteral("-ar") << QStringLiteral("44100")
             << QStringLiteral("-f") << QStringLiteral("f32le")
             << QStringLiteral("pipe:1");
        const QString shown = track_label(path);
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, proc, shown](int code, QProcess::ExitStatus) {
                    if (proc != preview_decode_) {
                        proc->deleteLater();
                        return;
                    }
                    preview_decode_ = nullptr;
                    const QByteArray out = proc->readAllStandardOutput();
                    proc->deleteLater();
                    if (code != 0 || out.size() < 8 || (out.size() % 8) ||
                        out.size() > 400ll * 1024 * 1024) {
                        announce(tr("No se pudo reproducir el archivo en preescucha"));
                        return;
                    }
                    std::vector<float> data(size_t(out.size() / 4));
                    std::memcpy(data.data(), out.constData(), size_t(out.size()));
                    play_preview_pcm(data, shown);
                });
        proc->start(exe, args);
    }

    void toggle_manual_ducking() {
        manual_ducking_ = !manual_ducking_;
        apply_ducks(true);
        announce(manual_ducking_ ? tr("Atenuador activado")
                                 : tr("Atenuador desactivado"));
    }

    QString salida_selftest() {
        QJsonObject a;
        a[QStringLiteral("principal_enabled")] = true;
        a[QStringLiteral("principal_device_id")] = 3;
        QJsonObject v;
        v[QStringLiteral("principal")] = 50;
        a[QStringLiteral("output_volumes")] = v;
        int dev = 0;
        double gain = 0;
        master_output(a, &dev, &gain);
        if (dev != 3 || gain != 0.5) return QStringLiteral("fallo: activo");
        a[QStringLiteral("principal_device_id")] = -2;
        master_output(a, &dev, &gain);
        if (dev != -1) return QStringLiteral("fallo: bus");
        a[QStringLiteral("principal_device_id")] = 3;
        a[QStringLiteral("principal_enabled")] = false;
        master_output(a, &dev, &gain);
        if (dev != -1) return QStringLiteral("fallo: desactivado");
        master_output(QJsonObject(), &dev, &gain);
        if (dev != -1 || gain != 1.0) return QStringLiteral("fallo: vacío");
        QJsonObject m2;
        m2[QStringLiteral("master2_enabled")] = true;
        m2[QStringLiteral("master2_device_id")] = 5;
        QJsonObject v2;
        v2[QStringLiteral("master2")] = 40;
        m2[QStringLiteral("output_volumes")] = v2;
        master2_output(m2, &dev, &gain);
        if (dev != 5 || gain != 0.4) return QStringLiteral("fallo: master2 activo");
        m2[QStringLiteral("master2_device_id")] = -2;
        master2_output(m2, &dev, &gain);
        if (dev != -4) return QStringLiteral("fallo: master2 sin dispositivo");
        m2[QStringLiteral("master2_device_id")] = 5;
        m2[QStringLiteral("master2_enabled")] = false;
        master2_output(m2, &dev, &gain);
        if (dev != -4) return QStringLiteral("fallo: master2 desactivado");
        master2_output(QJsonObject(), &dev, &gain);
        if (dev != -4 || gain != 1.0) return QStringLiteral("fallo: master2 vacío");
        return QStringLiteral("ok");
    }

    QString audio_selftest() {
        QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const int original =
            audio.value(QStringLiteral("principal_volume")).toInt(100);
        const int probe = original == 42 ? 43 : 42;
        audio[QStringLiteral("principal_volume")] = probe;
        audio[QStringLiteral("ducking_voice_enabled")] = true;
        QJsonObject config = config_object();
        config[QStringLiteral("audio")] = audio;
        const QByteArray raw =
            QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            return QStringLiteral("fallo: escribir (%1)")
                .arg(QString::fromUtf8(err));
        }
        const QJsonObject back_audio =
            config_object().value(QStringLiteral("audio")).toObject();
        if (back_audio.value(QStringLiteral("principal_volume")).toInt(-1) !=
            probe) {
            return QStringLiteral("fallo: roundtrip");
        }
        if (!back_audio.value(QStringLiteral("ducking_voice_enabled"))
                 .toBool(false)) {
            return QStringLiteral("fallo: roundtrip ducking");
        }
        {
            // Micrófonos y líneas: ida y vuelta de la preamplificación.
            QJsonObject a2 = back_audio;
            QJsonObject mics = a2.value(QStringLiteral("mics")).toObject();
            QJsonObject m1 = mics.value(QStringLiteral("1")).toObject();
            m1[QStringLiteral("preamp_db")] = -7;
            m1[QStringLiteral("send_encoder")] = false;
            mics[QStringLiteral("1")] = m1;
            a2[QStringLiteral("mics")] = mics;
            QJsonObject c2 = config_object();
            QJsonObject line_cfg = a2.value(QStringLiteral("lines")).toObject();
            auto line10 = line_cfg.value(QStringLiteral("10")).toObject();
            line10[QStringLiteral("preamp_db")] = 9;
            line_cfg[QStringLiteral("10")] = line10;
            a2[QStringLiteral("lines")] = line_cfg;
            c2[QStringLiteral("audio")] = a2;
            const QByteArray raw2 =
                QJsonDocument(c2).toJson(QJsonDocument::Compact);
            if (!srb_session_config_set_json(session_, raw2.constData(),
                                             static_cast<size_t>(raw2.size()),
                                             err, sizeof(err))) {
                return QStringLiteral("fallo: escribir mics");
            }
            const QJsonObject m_back =
                config_object().value(QStringLiteral("audio")).toObject()
                    .value(QStringLiteral("mics")).toObject()
                    .value(QStringLiteral("1")).toObject();
            const auto l_back = input_cfg_entry(config_object().value(QStringLiteral("audio")).toObject(),
                                                QStringLiteral("line"), 10);
            if (l_back.value(QStringLiteral("preamp_db")).toInt() != 9)
                return QStringLiteral("fallo: roundtrip línea 10");
            if (m_back.value(QStringLiteral("preamp_db")).toInt(0) != -7 ||
                m_back.value(QStringLiteral("send_encoder")).toBool(true)) {
                return QStringLiteral("fallo: roundtrip mics");
            }
        }
        {
            // Grabador y locuciones horarias: ida y vuelta.
            QJsonObject c3 = config_object();
            QJsonObject rec = c3.value(QStringLiteral("recorder")).toObject();
            rec[QStringLiteral("split_interval_minutes")] = 37;
            c3[QStringLiteral("recorder")] = rec;
            QJsonObject ta = c3.value(QStringLiteral("time_announcement")).toObject();
            ta[QStringLiteral("format")] = 12;
            QJsonObject tk = ta.value(QStringLiteral("toks")).toObject();
            tk[QStringLiteral("previous_fade_duration")] = 3.5;
            ta[QStringLiteral("toks")] = tk;
            c3[QStringLiteral("time_announcement")] = ta;
            const QByteArray raw3 =
                QJsonDocument(c3).toJson(QJsonDocument::Compact);
            if (!srb_session_config_set_json(session_, raw3.constData(),
                                             static_cast<size_t>(raw3.size()),
                                             err, sizeof(err))) {
                return QStringLiteral("fallo: escribir grabador");
            }
            const QJsonObject b3 = config_object();
            if (b3.value(QStringLiteral("recorder")).toObject()
                    .value(QStringLiteral("split_interval_minutes")).toInt(0) != 37 ||
                b3.value(QStringLiteral("time_announcement")).toObject()
                    .value(QStringLiteral("format")).toInt(0) != 12 ||
                b3.value(QStringLiteral("time_announcement")).toObject()
                    .value(QStringLiteral("toks")).toObject()
                    .value(QStringLiteral("previous_fade_duration")).toDouble(0) != 3.5) {
                return QStringLiteral("fallo: roundtrip grabador/locuciones");
            }
        }
        {
            // Accesibilidad, fundidos y sistema: ida y vuelta.
            QJsonObject c4 = config_object();
            QJsonObject ew = c4.value(QStringLiteral("end_warning")).toObject();
            ew[QStringLiteral("seconds")] = 21;
            c4[QStringLiteral("end_warning")] = ew;
            QJsonObject fd = c4.value(QStringLiteral("fades")).toObject();
            fd[QStringLiteral("overlap")] = 1.5;
            c4[QStringLiteral("fades")] = fd;
            QJsonObject sy = c4.value(QStringLiteral("system")).toObject();
            sy[QStringLiteral("seek_seconds")] = 9;
            c4[QStringLiteral("system")] = sy;
            const QByteArray raw4 =
                QJsonDocument(c4).toJson(QJsonDocument::Compact);
            if (!srb_session_config_set_json(session_, raw4.constData(),
                                             static_cast<size_t>(raw4.size()),
                                             err, sizeof(err))) {
                return QStringLiteral("fallo: escribir accesibilidad");
            }
            const QJsonObject b4 = config_object();
            if (b4.value(QStringLiteral("end_warning")).toObject()
                    .value(QStringLiteral("seconds")).toInt(0) != 21 ||
                b4.value(QStringLiteral("fades")).toObject()
                    .value(QStringLiteral("overlap")).toDouble(0) != 1.5 ||
                b4.value(QStringLiteral("system")).toObject()
                    .value(QStringLiteral("seek_seconds")).toInt(0) != 9) {
                return QStringLiteral("fallo: roundtrip accesibilidad/sistema");
            }
        }
        char derr[64] = {0};
        srb_audio_load(nullptr, derr, sizeof(derr));
        if (srb_audio_device_count() < -1) {
            return QStringLiteral("fallo: enumeración");
        }
        return QStringLiteral("ok");
    }

    // Vencimiento de la parrilla sin reloj real (modo --selftest): un
    // evento interno vence exactamente en su sello, no en el segundo
    // siguiente ni en otro día de la semana; deshabilitado no vence; un
    // inmediato se recupera en la ventana de segundos perdidos y uno normal
    // no. Valida el formato del sello (weekday 0 = lunes, ymd) y el FFI.
    // Prueba de humo de encoders: servidor integrado + apretón de manos de
    // sesión nativa contra 127.0.0.1 (sin ffmpeg ni audio). "ok" o motivo.
    QString encoders_selftest() {
        const unsigned port = 18987;
        void* srv = srb_iserver_create("127.0.0.1", port);
        if (!srv) return QStringLiteral("sin_servidor");
        QString result = QStringLiteral("ok");
        for (;;) {
            if (srb_iserver_register_mount(srv, "/prueba", "MP3", "Prueba", "",
                                           128, 10, 0, nullptr) != 1) {
                result = QStringLiteral("registro");
                break;
            }
            if (srb_iserver_start(srv) != 1) {
                result = QStringLiteral("arranque");
                break;
            }
            void* session = srb_enc_session_create();
            if (!session) {
                result = QStringLiteral("sesion");
                break;
            }
            int http_code = 0;
            char err[256] = {0};
            const int rc = srb_enc_session_open(session, "127.0.0.1", (int)port, 0,
                "source", "local", "/prueba", "Prueba", "audio/mpeg",
                128, 44100, 2, 3000, 3000, &http_code, err, sizeof(err));
            if (rc != 0 || srb_enc_session_is_connected(session) != 1) {
                result = QStringLiteral("conexion_%1_%2").arg(rc).arg(http_code);
            } else if (srb_iserver_set_title(srv, "/prueba", "Prueba") != 1) {
                result = QStringLiteral("titulo");
            }
            srb_enc_session_close(session);
            srb_enc_session_destroy(session);
            break;
        }
        srb_iserver_stop(srv);
        srb_iserver_destroy(srv);
        return result;
    }

    // Cola nativa de grabación + escritor WAV: ida y vuelta sin audio real.
    QString grabacion_selftest() {
        void* q = srb_recording_queue_create();
        if (!q) return QStringLiteral("fallo:cola");
        float src[8] = {0.0f, 0.5f, -0.5f, 1.0f, -1.0f, 0.25f, 0.0f, 0.0f};
        float dst[8] = {};
        srb_recording_queue_push(q, src, 4, 1024);
        std::size_t dropped = 1;
        const std::size_t got = srb_recording_queue_read(q, dst, 4, &dropped);
        srb_recording_queue_close(q);
        srb_recording_queue_destroy(q);
        if (got != 4 || dropped != 0 || dst[1] != 0.5f || dst[2] != -0.5f)
            return QStringLiteral("fallo:cola_datos");
        const QString path = QDir(QDir::tempPath()).filePath(
            QStringLiteral("srb_selftest_rec.wav"));
        QFile::remove(path);
        if (!rec_open_wav(path)) return QStringLiteral("fallo:wav_abrir");
        unsigned char pcm[32];
        srb_pcm16le(pcm, src, 8);
        if (!rec_sink_write(pcm, sizeof(pcm))) {
            rec_close_sink();
            return QStringLiteral("fallo:wav_escribir");
        }
        rec_close_sink();
        QFile f(path);
        if (!f.open(QIODevice::ReadOnly)) return QStringLiteral("fallo:wav_leer");
        const QByteArray all = f.readAll();
        f.close();
        QFile::remove(path);
        const bool hdr = all.size() == 44 + 32 &&
                         all.mid(0, 4) == "RIFF" && all.mid(8, 4) == "WAVE" &&
                         (quint8)all.at(40) == 32;  // tamaño de datos = 32
        return hdr ? QStringLiteral("ok") : QStringLiteral("fallo:wav_cabecera");
    }

    QString reloj_selftest() {
        if (!session_) return QStringLiteral("fallo: sin sesión");
        const int base = events_.size();
        QJsonObject ev;
        ev[QStringLiteral("id")] = QStringLiteral("selftest-reloj");
        ev[QStringLiteral("name")] = QStringLiteral("Evento de reloj interno");
        ev[QStringLiteral("action")] =
            QStringLiteral("Reproducir Archivo de Audio...");
        ev[QStringLiteral("param")] = QStringLiteral("/tmp/prueba.mp3");
        ev[QStringLiteral("kind")] = QStringLiteral("Normal");
        QJsonObject sched;
        sched[QStringLiteral("time")] = QStringLiteral("23:41:17");
        QJsonArray days; days.append(2);  // miércoles
        sched[QStringLiteral("days")] = days;
        QJsonArray scheds; scheds.append(sched);
        ev[QStringLiteral("schedules")] = scheds;
        events_.append(ev);
        const int idx = events_.size() - 1;

        auto upload = [this]() {
            QJsonArray arr;
            for (const QJsonObject& e : events_) arr.append(e);
            const QByteArray raw =
                QJsonDocument(arr).toJson(QJsonDocument::Compact);
            char err[256] = {0};
            return srb_session_events_set_json(session_, raw.constData(),
                                               size_t(raw.size()), err,
                                               sizeof(err)) != 0;
        };
        auto cleanup = [this, base, &upload]() {
            while (events_.size() > base) events_.removeLast();
            upload();
        };
        if (!upload()) {
            cleanup();
            return QStringLiteral("fallo: no se pudo registrar la parrilla");
        }
        // Miércoles 9 de diciembre de 2026, 23:41:17 local.
        const QDateTime hit_dt(QDate(2026, 12, 9), QTime(23, 41, 17));
        const SrbEventStamp hit = stamp_from_epoch(hit_dt.toSecsSinceEpoch());
        if (hit.hour != 23 || hit.minute != 41 || hit.second != 17 ||
                hit.weekday != 2 || hit.ymd != 20261209) {
            cleanup();
            return QStringLiteral("fallo: sello mal construido");
        }
        if (!due_indices({hit}).contains(idx)) {
            cleanup();
            return QStringLiteral("fallo: el evento no venció en su sello");
        }
        const SrbEventStamp miss = stamp_from_epoch(
            hit_dt.addSecs(1).toSecsSinceEpoch());
        if (due_indices({miss}).contains(idx)) {
            cleanup();
            return QStringLiteral("fallo: el evento venció un segundo tarde");
        }
        const SrbEventStamp other_day = stamp_from_epoch(
            hit_dt.addDays(1).toSecsSinceEpoch());
        if (due_indices({other_day}).contains(idx)) {
            cleanup();
            return QStringLiteral("fallo: el evento venció en un día que no "
                                  "le corresponde");
        }
        // Recuperación tras un cuelgue: un inmediato vence en cualquiera de
        // los segundos perdidos; uno normal solo en el último sello.
        QJsonObject imm = ev;
        imm[QStringLiteral("id")] = QStringLiteral("selftest-reloj-inmediato");
        imm[QStringLiteral("name")] = QStringLiteral("Evento inmediato interno");
        imm[QStringLiteral("immediate")] = true;
        QJsonObject sched2;
        sched2[QStringLiteral("time")] = QStringLiteral("23:41:15");
        QJsonArray days2; days2.append(2);
        sched2[QStringLiteral("days")] = days2;
        QJsonArray scheds2; scheds2.append(sched2);
        imm[QStringLiteral("schedules")] = scheds2;
        events_.append(imm);
        const int imm_idx = events_.size() - 1;
        if (!upload()) {
            cleanup();
            return QStringLiteral("fallo: no se pudo registrar el inmediato");
        }
        // La ventana de recuperación incluye los segundos perdidos desde el
        // primero (la app actual: previous+1 .. actual), aquí 15, 16 y 17.
        std::vector<SrbEventStamp> window;
        for (int s = 15; s <= 17; ++s) {
            window.push_back(stamp_from_epoch(
                QDateTime(QDate(2026, 12, 9), QTime(23, 41, s))
                    .toSecsSinceEpoch()));
        }
        const QVector<int> due = due_indices(window);
        if (!due.contains(imm_idx)) {
            cleanup();
            return QStringLiteral("fallo: el inmediato no se recuperó en la "
                                  "ventana");
        }
        // El evento normal (23:41:17) sí vence: es el último sello. Uno
        // normal programado a las 23:41:15 no debe vencer en esta ventana.
        QJsonObject late = ev;
        late[QStringLiteral("id")] = QStringLiteral("selftest-reloj-tardio");
        late[QStringLiteral("schedules")] = scheds2;
        events_.append(late);
        const int late_idx = events_.size() - 1;
        if (!upload()) {
            cleanup();
            return QStringLiteral("fallo: no se pudo registrar el tardío");
        }
        if (due_indices(window).contains(late_idx)) {
            cleanup();
            return QStringLiteral("fallo: un evento normal venció en un "
                                  "sello que no era el último");
        }
        // Deshabilitado no vence.
        events_[idx][QStringLiteral("disabled")] = true;
        if (!upload()) {
            cleanup();
            return QStringLiteral("fallo: no se pudo deshabilitar");
        }
        if (due_indices({hit}).contains(idx)) {
            cleanup();
            return QStringLiteral("fallo: un evento deshabilitado venció");
        }
        // Pausa de la parrilla: el desempate de inmediatos reconoce el
        // evento programado para este minuto.
        if (!event_programmed_this_minute(ev, hit_dt)) {
            cleanup();
            return QStringLiteral("fallo: desempate de inmediatos");
        }
        cleanup();
        return QStringLiteral("ok");
    }

    // Sesión de reproductores: guardar, mutar y restaurar Sintonías y
    // Auxiliar con el archivo playlist_session.json real.
    QString sesion_selftest() {
        if (!slots_[1].list || !slots_[2].list) {
            return QStringLiteral("fallo: sin listas");
        }
        const int antes1 = slots_[1].list->count();
        const int antes2 = slots_[2].list->count();
        save_playlist_session();
        QFile f(session_path());
        if (!f.open(QIODevice::ReadOnly)) {
            return QStringLiteral("fallo: sin archivo");
        }
        const QJsonObject root =
            QJsonDocument::fromJson(f.readAll()).object();
        if (root.value(QStringLiteral("version")).toInt() != 1 ||
            root.value(QStringLiteral("decks")).toArray().size() != 3) {
            return QStringLiteral("fallo: formato");
        }
        slots_[1].list->clear();
        slots_[2].list->clear();
        restore_playlist_session();
        if (slots_[1].list->count() != antes1) {
            return QStringLiteral("fallo: sintonias %1->%2")
                .arg(antes1)
                .arg(slots_[1].list->count());
        }
        if (slots_[2].list->count() != antes2) {
            return QStringLiteral("fallo: auxiliar %1->%2")
                .arg(antes2)
                .arg(slots_[2].list->count());
        }
        return QStringLiteral("ok");
    }

    // Botón marcado como oculto para NVDA: su interfaz accesible sale con
    // estado invisible y sin nombre; uno normal no cambia.
    QString nvda_hidden_selftest() {
        // Mismo patrón que el botón del gestor: propiedad antes del texto,
        // porque setText cachea la interfaz de accesibilidad al emitir el
        // evento de cambio de nombre. Las interfaces no se liberan: el
        // selftest corre una vez y termina.
        QPushButton probe;
        probe.setProperty("srb_oculto_nvda", true);
        probe.setText(tr("Probar"));
        QAccessibleInterface* iface =
            QAccessible::queryAccessibleInterface(&probe);
        if (!iface) return QStringLiteral("fallo: sin interfaz");
        const QString nombre = iface->text(QAccessible::Name);
        if (!nombre.isEmpty()) {
            return QStringLiteral("fallo: con nombre (%1)").arg(nombre);
        }
        if (!iface->state().invisible) {
            return QStringLiteral("fallo: visible");
        }
        // Control: un botón normal conserva su nombre accesible.
        QPushButton normal;
        normal.setText(tr("Normal"));
        QAccessibleInterface* iface2 =
            QAccessible::queryAccessibleInterface(&normal);
        if (!iface2 || iface2->text(QAccessible::Name).isEmpty()) {
            return QStringLiteral("fallo: botón normal sin nombre");
        }
        return QStringLiteral("ok");
    }

protected:
    void closeEvent(QCloseEvent* event) override {
        stop_all_receivers();
        {
            std::lock_guard<std::mutex> lock(encoders_mutex_);
            remote_server_.reset();
        }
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
#ifdef Q_OS_WIN
        // Menús Win32 nativos (hito 5): NVDA los trata como menús clásicos;
        // los de Qt 6 son solo UIA y NVDA no anuncia bien su cierre (pedido
        // de Rubén, dic 2026). La ruta Qt queda para offscreen (selftest)
        // y para compilar fuera de Windows.
        if (QGuiApplication::platformName() != QStringLiteral("offscreen")) {
            create_menus_win32();
            return;
        }
#endif
        create_menus_qt();
    }

    void create_menus_qt() {
        QMenuBar* bar = menuBar();
        bar->setAccessibleName(tr("Barra de menús"));

        QMenu* menu_lista = bar->addMenu(tr("&Lista"));
        menu_lista->setAccessibleName(tr("Menú Lista"));
        QMenu* lists_menu = menu_lista->addMenu(tr("Gestionar listas"));
        lists_menu->setAccessibleName(tr("Gestionar listas"));
        auto* list_new = new QAction(tr("Nuevo"), this);
        list_new->setShortcut(QKeySequence(QStringLiteral("Ctrl+Shift+N")));
        connect(list_new, &QAction::triggered, this,
                [this] { playlist_new(); });
        lists_menu->addAction(list_new);
        auto* list_open = new QAction(tr("Abrir..."), this);
        list_open->setShortcut(QKeySequence(QStringLiteral("Ctrl+Shift+O")));
        connect(list_open, &QAction::triggered, this,
                [this] { playlist_open(); });
        lists_menu->addAction(list_open);
        auto* list_save = new QAction(tr("Guardar"), this);
        list_save->setShortcut(QKeySequence(QStringLiteral("Ctrl+S")));
        connect(list_save, &QAction::triggered, this,
                [this] { playlist_save(); });
        lists_menu->addAction(list_save);
        auto* list_save_as = new QAction(tr("Guardar como..."), this);
        list_save_as->setShortcut(QKeySequence(QStringLiteral("Ctrl+Shift+S")));
        connect(list_save_as, &QAction::triggered, this,
                [this] { playlist_save_as(); });
        lists_menu->addAction(list_save_as);
        menu_lista->addSeparator();
        // Las acciones de lista operan sobre la lista del reproductor
        // Principal, como en la app actual cuando esa lista tiene el foco.
        auto* add_files_action = new QAction(
            tr("Añadir archivos de audio al reproductor seleccionado..."), this);
        add_files_action->setShortcut(QKeySequence(QStringLiteral("O")));
        connect(add_files_action, &QAction::triggered, this,
                [this] { add_tracks(); });
        menu_lista->addAction(add_files_action);
        auto* add_url_action = new QAction(tr("Abrir URL de audio..."), this);
        add_url_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+U")));
        connect(add_url_action, &QAction::triggered, this,
                [this] { add_audio_url(); });
        menu_lista->addAction(add_url_action);
        auto* time_announce_action =
            new QAction(tr("Insertar locución horaria"), this);
        connect(time_announce_action, &QAction::triggered, this,
                [this] { insert_time_announcement(); });
        menu_lista->addAction(time_announce_action);
        auto* silence_action = new QAction(tr("Insertar silencio..."), this);
        silence_action->setShortcut(QKeySequence(QStringLiteral("F5")));
        connect(silence_action, &QAction::triggered, this,
                [this] { insert_silence(); });
        menu_lista->addAction(silence_action);
        auto* remove_action = new QAction(tr("Eliminar pista seleccionada"), this);
        connect(remove_action, &QAction::triggered, this,
                [this] { remove_track(); });
        menu_lista->addAction(remove_action);
        auto* random_action =
            new QAction(tr("Insertar pista aleatoria (carpeta)..."), this);
        random_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+L")));
        connect(random_action, &QAction::triggered, this,
                [this] { add_random_folder(); });
        menu_lista->addAction(random_action);
        menu_lista->addSeparator();
        QAction* exit_action = new QAction(tr("Cerrar el programa"), this);
        connect(exit_action, &QAction::triggered, this, &QWidget::close);
        menu_lista->addAction(exit_action);

        QMenu* menu_config = bar->addMenu(tr("&Configuración"));
        menu_config->setAccessibleName(tr("Menú Configuración"));
        auto* profiles_action =
            new QAction(tr("Gestionar perfiles..."), this);
        profiles_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+N")));
        connect(profiles_action, &QAction::triggered, this,
                [this] { manage_profiles(); });
        menu_config->addAction(profiles_action);
        auto* audio_action = new QAction(
            tr("Ajustes de audio, dispositivos y encoders..."), this);
        audio_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+O")));
        connect(audio_action, &QAction::triggered, this,
                [this] { open_audio_settings(); });
        menu_config->addAction(audio_action);

        QMenu* menu_tools = bar->addMenu(tr("&Herramientas"));
        auto* input_bank_menu = menu_tools->addMenu(tr("Zona de entradas"));
        for (int bank = 0; bank < 2; ++bank) {
            auto* action = input_bank_menu->addAction(input_bank_name(bank));
            action->setCheckable(true);
            action->setChecked(bank == input_bank_);
            input_bank_actions_[bank] = action;
            connect(action, &QAction::triggered, this, [this, bank] { select_input_bank(bank); });
        }
        menu_tools->setAccessibleName(tr("Menú Herramientas"));
        auto* record_action = new QAction(tr("Iniciar grabación (R)"), this);
        record_action->setShortcut(QKeySequence(QStringLiteral("R")));
        connect(record_action, &QAction::triggered, this,
                [this] { if (!typing_focus()) toggle_recording(); });
        menu_tools->addAction(record_action);
        record_action_ = record_action;
        auto* remote_action =
            new QAction(tr("Recepciones de audio remoto..."), this);
        connect(remote_action, &QAction::triggered, this,
                [this] { manage_remote_receptions(); });
        menu_tools->addAction(remote_action);
        auto* sources_action =
            new QAction(tr("Fuentes del servidor de audio remoto..."), this);
        connect(sources_action, &QAction::triggered, this,
                [this] { manage_remote_sources(); });
        menu_tools->addAction(sources_action);
        auto* identity_action =
            new QAction(tr("Datos del servidor de audio remoto..."), this);
        connect(identity_action, &QAction::triggered, this,
                [this] { show_remote_server_identity(); });
        menu_tools->addAction(identity_action);
        auto* users_action =
            new QAction(tr("Gestionar usuarios de audio remoto..."), this);
        connect(users_action, &QAction::triggered, this,
                [this] { manage_remote_users(); });
        menu_tools->addAction(users_action);
        auto* server_cfg_action =
            new QAction(tr("Configurar servidor de audio remoto..."), this);
        connect(server_cfg_action, &QAction::triggered, this,
                [this] { configure_remote_server(); });
        menu_tools->addAction(server_cfg_action);
        auto* bridge_sender_action = new QAction(tr("Puentes de emisión remota..."), this);
        connect(bridge_sender_action, &QAction::triggered, this,
                [this] { manage_bridge_senders(); });
        menu_tools->addAction(bridge_sender_action);
        auto* pisadores_action =
            new QAction(tr("Gestor de pisadores..."), this);
        pisadores_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+K")));
        connect(pisadores_action, &QAction::triggered, this,
                [this] { manage_pisadores(); });
        menu_tools->addAction(pisadores_action);
        auto* sintonias_action = menu_tools->addAction(tr("Gestor de sintonías..."));
        sintonias_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+J")));
        sintonias_action->setAutoRepeat(false);
        connect(sintonias_action, &QAction::triggered, this, [this] { manage_pisadores(true); });
        auto* tones_action =
            new QAction(tr("Generador de tonos DTMF y MF..."), this);
        connect(tones_action, &QAction::triggered, this,
                [this] { manage_tone_generator(); });
        menu_tools->addAction(tones_action);

        QMenu* menu_help = bar->addMenu(tr("&Ayuda"));
        menu_help->setAccessibleName(tr("Menú Ayuda"));
        auto* update_action =
            new QAction(tr("Buscar actualizaciones..."), this);
        update_action->setShortcut(QKeySequence(QStringLiteral("Ctrl+Alt+U")));
        connect(update_action, &QAction::triggered, this,
                [this] { check_updates(); });
        menu_help->addAction(update_action);
        // NVDA no anuncia el cierre de los menús Qt con Escape (Qt 6 usa
        // UIA y no emite el foco al cerrar el popup); los menús clásicos
        // de Windows sí lo hacen (pedido de Rubén, dic 2026). Reenviar el
        // evento de foco no basta porque NVDA lo descarta al creer que el
        // foco no cambió, así que al cerrarse el último popup se anuncia
        // por voz el nombre del control que recupera el foco, por el mismo
        // canal nvdaController que usa announce().
        for (QMenu* m : bar->findChildren<QMenu*>()) {
            QObject::connect(m, &QMenu::aboutToHide, this, [this] {
                QTimer::singleShot(150, this, [this] {
                    if (QApplication::activePopupWidget() != nullptr) return;
                    if (std::chrono::steady_clock::now() - input_bank_notice_ < std::chrono::milliseconds(500)) return;
                    QWidget* w = QApplication::focusWidget();
                    QString name = w ? w->accessibleName() : QString();
                    if (name.isEmpty() && w) name = w->objectName();
                    if (name.isEmpty()) name = windowTitle();
                    if (!name.isEmpty()) announce(name);
                });
            });
        }
        auto* build_action = new QAction(tr("Acerca de..."), this);
        connect(build_action, &QAction::triggered, this,
                [this] { show_build_info(); });
        menu_help->insertAction(update_action, build_action);
        auto* manual_action = new QAction(tr("Manual de ayuda..."), this);
        manual_action->setShortcut(QKeySequence(QStringLiteral("F1")));
        connect(manual_action, &QAction::triggered, this,
                [this] { show_help_manual(); });
        menu_help->addAction(manual_action);
        auto* history_action = new QAction(tr("Historial de cambios..."), this);
        connect(history_action, &QAction::triggered, this,
                [this] { show_change_history(); });
        menu_help->addAction(history_action);
        auto* mail_action = new QAction(tr("Contactar por e-mail..."), this);
        connect(mail_action, &QAction::triggered, this, [] {
            QDesktopServices::openUrl(
                QUrl(QStringLiteral("mailto:radio@serviciosderadio.com")));
        });
        menu_help->addAction(mail_action);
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

#ifdef Q_OS_WIN
    // ---- Menús Win32 nativos (hito 5) ----
    // Misma estructura, textos y atajos que create_menus_qt. Las acciones
    // siguen siendo QAction (mismos atajos y conexiones); el menú nativo
    // solo las dispara por WM_COMMAND, y el texto y el estado se
    // sincronizan al abrir cada menú (WM_INITMENUPOPUP), p. ej. para
    // "Iniciar/Detener grabación (R)".

    QAction* reg_menu_action(HMENU parent, const QString& text,
                             const QString& shortcut,
                             const std::function<void()>& fn) {
        auto* a = new QAction(text, this);
        if (!shortcut.isEmpty())
            a->setShortcut(QKeySequence(shortcut));  // contexto ventana, como en el menú Qt
        if (fn) connect(a, &QAction::triggered, this, fn);
        addAction(a);  // el atajo sigue vivo aunque el menú sea nativo
        const int id = next_menu_id_++;
        AppendMenuW(parent, MF_STRING, (UINT_PTR)id,
                    reinterpret_cast<LPCWSTR>(text.utf16()));
        menu_actions_[id] = a;
        menu_items_.append({parent, id});
        return a;
    }

    void create_menus_win32() {
        HMENU bar = CreateMenu();

        HMENU m_lista = CreatePopupMenu();
        HMENU m_gestion = CreatePopupMenu();
        reg_menu_action(m_gestion, tr("Nuevo"), QStringLiteral("Ctrl+Shift+N"), [this] { playlist_new(); });
        reg_menu_action(m_gestion, tr("Abrir..."), QStringLiteral("Ctrl+Shift+O"), [this] { playlist_open(); });
        reg_menu_action(m_gestion, tr("Guardar"), QStringLiteral("Ctrl+S"), [this] { playlist_save(); });
        reg_menu_action(m_gestion, tr("Guardar como..."), QStringLiteral("Ctrl+Shift+S"), [this] { playlist_save_as(); });
        AppendMenuW(m_lista, MF_POPUP, (UINT_PTR)m_gestion,
                    reinterpret_cast<LPCWSTR>(tr("Gestionar listas").utf16()));
        AppendMenuW(m_lista, MF_SEPARATOR, 0, nullptr);
        reg_menu_action(m_lista, tr("Añadir archivos de audio al reproductor seleccionado..."),
                        QStringLiteral("O"), [this] { add_tracks(); });
        reg_menu_action(m_lista, tr("Abrir URL de audio..."), QStringLiteral("Ctrl+U"), [this] { add_audio_url(); });
        reg_menu_action(m_lista, tr("Insertar locución horaria"), QString(), [this] { insert_time_announcement(); });
        reg_menu_action(m_lista, tr("Insertar silencio..."), QStringLiteral("F5"), [this] { insert_silence(); });
        reg_menu_action(m_lista, tr("Eliminar pista seleccionada"), QString(), [this] { remove_track(); });
        reg_menu_action(m_lista, tr("Insertar pista aleatoria (carpeta)..."), QStringLiteral("Ctrl+L"), [this] { add_random_folder(); });
        AppendMenuW(m_lista, MF_SEPARATOR, 0, nullptr);
        reg_menu_action(m_lista, tr("Cerrar el programa"), QString(), [this] { close(); });
        AppendMenuW(bar, MF_POPUP, (UINT_PTR)m_lista,
                    reinterpret_cast<LPCWSTR>(tr("&Lista").utf16()));

        HMENU m_config = CreatePopupMenu();
        reg_menu_action(m_config, tr("Gestionar perfiles..."), QStringLiteral("Ctrl+N"), [this] { manage_profiles(); });
        reg_menu_action(m_config, tr("Ajustes de audio, dispositivos y encoders..."),
                        QStringLiteral("Ctrl+O"), [this] { open_audio_settings(); });
        AppendMenuW(bar, MF_POPUP, (UINT_PTR)m_config,
                    reinterpret_cast<LPCWSTR>(tr("&Configuración").utf16()));

        HMENU m_tools = CreatePopupMenu();
        HMENU input_bank_menu = CreatePopupMenu();
        for (int bank = 0; bank < 2; ++bank) {
            auto* action = reg_menu_action(input_bank_menu, input_bank_name(bank), QString(),
                                           [this, bank] { select_input_bank(bank); });
            action->setCheckable(true);
            action->setChecked(bank == input_bank_);
            input_bank_actions_[bank] = action;
        }
        AppendMenuW(m_tools, MF_POPUP, (UINT_PTR)input_bank_menu,
                    reinterpret_cast<LPCWSTR>(tr("Zona de entradas").utf16()));
        record_action_ = reg_menu_action(m_tools, tr("Iniciar grabación (R)"),
                                         QStringLiteral("R"), [this] { if (!typing_focus()) toggle_recording(); });
        reg_menu_action(m_tools, tr("Recepciones de audio remoto..."), QString(), [this] { manage_remote_receptions(); });
        reg_menu_action(m_tools, tr("Fuentes del servidor de audio remoto..."), QString(), [this] { manage_remote_sources(); });
        reg_menu_action(m_tools, tr("Datos del servidor de audio remoto..."), QString(), [this] { show_remote_server_identity(); });
        reg_menu_action(m_tools, tr("Gestionar usuarios de audio remoto..."), QString(), [this] { manage_remote_users(); });
        reg_menu_action(m_tools, tr("Configurar servidor de audio remoto..."), QString(), [this] { configure_remote_server(); });
        reg_menu_action(m_tools, tr("Puentes de emisión remota..."), QString(), [this] { manage_bridge_senders(); });
        reg_menu_action(m_tools, tr("Gestor de pisadores..."), QStringLiteral("Ctrl+K"), [this] { manage_pisadores(); });
        reg_menu_action(m_tools, tr("Gestor de sintonías..."), QStringLiteral("Ctrl+J"), [this] { manage_pisadores(true); })->setAutoRepeat(false);
        reg_menu_action(m_tools, tr("Generador de tonos DTMF y MF..."), QString(), [this] { manage_tone_generator(); });
        AppendMenuW(bar, MF_POPUP, (UINT_PTR)m_tools,
                    reinterpret_cast<LPCWSTR>(tr("&Herramientas").utf16()));

        HMENU m_help = CreatePopupMenu();
        reg_menu_action(m_help, tr("Acerca de..."), QString(), [this] { show_build_info(); });
        reg_menu_action(m_help, tr("Buscar actualizaciones..."), QStringLiteral("Ctrl+Alt+U"), [this] { check_updates(); });
        reg_menu_action(m_help, tr("Manual de ayuda..."), QStringLiteral("F1"), [this] { show_help_manual(); });
        reg_menu_action(m_help, tr("Historial de cambios..."), QString(), [this] { show_change_history(); });
        reg_menu_action(m_help, tr("Contactar por e-mail..."), QString(), [] {
            QDesktopServices::openUrl(
                QUrl(QStringLiteral("mailto:radio@serviciosderadio.com")));
        });
        reg_menu_action(m_help, tr("Acerca de la nueva interfaz"), QString(), [this] {
            QMessageBox::information(this, tr("Nueva interfaz"),
                tr("Este es el esqueleto de la futura interfaz de Servicios "
                   "Radio Broadcaster, escrita en C++ con Qt. Por ahora solo "
                   "muestra la estructura de la ventana y la parrilla de "
                   "eventos; la app principal sigue siendo la de siempre."));
        });
        AppendMenuW(bar, MF_POPUP, (UINT_PTR)m_help,
                    reinterpret_cast<LPCWSTR>(tr("&Ayuda").utf16()));

        SetMenu((HWND)winId(), bar);
        if (!menu_filter_) {
            menu_filter_ = new Win32MenuFilter(this);
            QCoreApplication::instance()->installNativeEventFilter(menu_filter_);
        }
    }

    // WM_COMMAND de un menú nativo -> dispara su QAction. Al abrir cada
    // menú se sincronizan texto, estado y marca desde las acciones, y
    // durante el bucle del menú se desactivan los atajos globales, como
    // hace set_global_shortcuts en la app actual.
    bool handle_win32_menu_message(MSG* msg, qintptr* result) {
        if (msg->message == WM_HOTKEY && msg->hwnd == hide_hotkey_window_ &&
            msg->wParam == kHideHotkeyId && hide_hotkey_window_) {
            if (QApplication::activeModalWidget()) return true;
            if (isVisible() && !isMinimized() && isActiveWindow()) {
                hide();
                announce(tr("Broadcaster oculto; el atajo vuelve a mostrarlo"));
            } else {
                restore_from_hidden_mode();
            }
            if (result) *result = 0;
            return true;
        }
        if (msg->message == WM_COMMAND && HIWORD(msg->wParam) == 0) {
            QAction* a = menu_actions_.value((int)LOWORD(msg->wParam));
            if (!a) return false;
            a->trigger();
            if (result) *result = 0;
            return true;
        }
        if (msg->message == WM_INITMENUPOPUP && HIWORD(msg->lParam) == FALSE) {
            const HMENU hm = (HMENU)msg->wParam;
            for (const auto& it : menu_items_) {
                if (it.parent != hm) continue;
                QAction* a = menu_actions_.value(it.id);
                if (!a) continue;
                QString text = a->text();
                MENUITEMINFOW mi = {};
                mi.cbSize = sizeof(mi);
                mi.fMask = MIIM_STATE | MIIM_STRING;
                mi.fState = a->isEnabled() ? MFS_ENABLED : MFS_GRAYED;
                if (a->isCheckable() && a->isChecked()) mi.fState |= MFS_CHECKED;
                mi.dwTypeData = (LPWSTR)text.utf16();
                SetMenuItemInfoW(hm, (UINT)it.id, FALSE, &mi);
            }
            return false;
        }
        if (msg->message == WM_ENTERMENULOOP && msg->wParam == FALSE) {
            menu_shortcuts_state_.clear();
            for (QShortcut* sc : findChildren<QShortcut*>()) {
                menu_shortcuts_state_[sc] = sc->isEnabled();
                sc->setEnabled(false);
            }
            return false;
        }
        if (msg->message == WM_EXITMENULOOP) {
            for (auto it = menu_shortcuts_state_.begin();
                 it != menu_shortcuts_state_.end(); ++it) {
                if (it.key()) it.key()->setEnabled(it.value());
            }
            menu_shortcuts_state_.clear();
            return false;
        }
        return false;
    }
#endif  // Q_OS_WIN

    QListWidget* create_deck_list(const QString& deck_name) {
        auto* list = new DeckTrackList;
        list->speak = [this](const QString& text) { announce(text); };
        list->setAccessibleName(deck_name);  // como la app actual
        // Sin descripción accesible: la app actual no la pone en las
        // listas de reproductores (igualdad NVDA).
        if (deck_name == tr("Principal")) {
            principal_list_ = list;
            slots_[0].list = list;
            connect(list, &QListWidget::itemActivated, this,
                    [this](QListWidgetItem*) { play_selected(0); });
        } else if (deck_name == tr("Sintonías")) {
            slots_[1].list = list;
            connect(list, &QListWidget::itemActivated, this,
                    [this](QListWidgetItem*) { play_selected(1); });
        } else if (deck_name == tr("Auxiliar")) {
            slots_[2].list = list;
            // La app actual sí describe esta lista (paridad NVDA).
            list->setAccessibleDescription(
                tr("Lista independiente, sin cola"));
            connect(list, &QListWidget::itemActivated, this,
                    [this](QListWidgetItem*) { play_selected(2); });
        }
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
            auto* list = create_deck_list(name);
            layout->addWidget(list);
            if (name == tr("Sintonías")) {
                // Keep loading/saving the legacy playlist without a visible
                // player; the cart keeps using this deck and its fades.
                group->setParent(central);
                list->setFocusPolicy(Qt::NoFocus);
                group->hide();
                continue;
            }
            if (name == tr("Principal")) {
                auto* deck_buttons = new QHBoxLayout;
                auto* add_button = new QPushButton(tr("Añadir archivos..."));
                add_button->setFocusPolicy(Qt::NoFocus);
                add_button->setAccessibleName(tr("Añadir archivos a la lista Principal"));
                connect(add_button, &QPushButton::clicked, this, [this] { add_tracks(); });
                auto* remove_button = new QPushButton(tr("Quitar pista"));
                remove_button->setFocusPolicy(Qt::NoFocus);
                remove_button->setAccessibleName(tr("Quitar la pista seleccionada de la lista Principal"));
                connect(remove_button, &QPushButton::clicked, this, [this] { remove_track(); });
                deck_buttons->addWidget(add_button);
                deck_buttons->addWidget(remove_button);
                layout->addLayout(deck_buttons);
                auto* remove_shortcut = new QShortcut(QKeySequence::Delete, principal_list_);
                remove_shortcut->setContext(Qt::WidgetShortcut);
                connect(remove_shortcut, &QShortcut::activated, this, [this] { remove_track(); });
            } else {
                // Sintonías y Auxiliar: cargar, quitar, reproducir y
                // detener, como los botones de la app actual.
                const int deck = (name == tr("Sintonías")) ? 1 : 2;
                auto* deck_buttons = new QHBoxLayout;
                auto* add_button = new QPushButton(tr("Añadir archivos..."));
                add_button->setFocusPolicy(Qt::NoFocus);
                add_button->setAccessibleName(
                    deck == 1
                        ? tr("Añadir archivos al reproductor Sintonías")
                        : tr("Añadir archivos al reproductor Auxiliar"));
                connect(add_button, &QPushButton::clicked, this,
                        [this, deck] { add_secondary_tracks(deck); });
                auto* remove_button = new QPushButton(tr("Quitar pista"));
                remove_button->setFocusPolicy(Qt::NoFocus);
                remove_button->setAccessibleName(
                    deck == 1
                        ? tr("Quitar la pista seleccionada de Sintonías")
                        : tr("Quitar la pista seleccionada del Auxiliar"));
                connect(remove_button, &QPushButton::clicked, this,
                        [this, deck] { remove_secondary_track(deck); });
                auto* play_button = new QPushButton(tr("Reproducir"));
                play_button->setFocusPolicy(Qt::NoFocus);
                play_button->setAccessibleName(
                    tr("Reproducir en %1").arg(deck_name(deck)));
                connect(play_button, &QPushButton::clicked, this,
                        [this, deck] { play_selected(deck); });
                auto* stop_button = new QPushButton(tr("Detener"));
                stop_button->setFocusPolicy(Qt::NoFocus);
                stop_button->setAccessibleName(
                    tr("Detener %1").arg(deck_name(deck)));
                connect(stop_button, &QPushButton::clicked, this,
                        [this, deck] { stop_deck(deck, true); });
                deck_buttons->addWidget(add_button);
                deck_buttons->addWidget(remove_button);
                deck_buttons->addWidget(play_button);
                deck_buttons->addWidget(stop_button);
                layout->addLayout(deck_buttons);
            }
            decks_layout->addWidget(group);
        }
        main_layout->addLayout(decks_layout, 1);

        // Grabar: inicia o detiene la grabación local (atajo R), como el
        // botón de la app actual. NoFocus para no romper la navegación.
        record_button_ = new QPushButton(tr("Grabar"));
        record_button_->setFocusPolicy(Qt::NoFocus);
        record_button_->setAccessibleName(tr("Grabar"));
        record_button_->setAccessibleDescription(
            tr("Inicia o detiene la grabación local. Atajo: R"));
        connect(record_button_, &QPushButton::clicked, this,
                [this] { toggle_recording(); });
        main_layout->addWidget(record_button_);

        input_bank_label_ = new QLabel(input_bank_name(input_bank_));
        input_bank_label_->setObjectName(QStringLiteral("inputBankLabel"));
        input_bank_label_->setAccessibleName(input_bank_label_->text());
        input_bank_label_->setToolTip(tr("Ctrl+Mayús+1 a 0: el 0 es la entrada 10"));
        input_bank_label_->setFocusPolicy(Qt::NoFocus);
        main_layout->addWidget(input_bank_label_);
        auto* input_rows = new QHBoxLayout;
        for (int bank = 0; bank < 2; ++bank) {
            auto* group = new QGroupBox(bank == 0 ? tr("Micrófonos") : tr("Líneas de entrada"));
            auto* grid = new QGridLayout(group);
            for (int n = 1; n <= kInputsPerBank; ++n) {
                auto* button = new QPushButton(group);
                button->setFocusPolicy(Qt::NoFocus);
                const int slot = input_slot(bank, n);
                input_buttons_[slot] = button;
                connect(button, &QPushButton::clicked, this, [this, slot] { toggle_input(slot); });
                grid->addWidget(button, (n - 1) / 5, (n - 1) % 5);
            }
            input_rows->addWidget(group);
        }
        main_layout->addLayout(input_rows);

        auto* cart = new QGroupBox(tr("Cartuchera de pisadores"));
        cart->setAccessibleName(tr("Cartuchera de pisadores"));
        auto* cart_layout = new QVBoxLayout(cart);
        cart_page_ = new QComboBox;
        cart_page_->setAccessibleName(tr("Página de la cartuchera"));
        for (int i = 0; i < 10; ++i) {
            cart_page_->addItem(tr("Página %1").arg(QString(QLatin1Char("1234567890"[i]))));
        }
        connect(cart_page_, &QComboBox::currentIndexChanged, this,
                [this](int index) { refresh_cart(index); });
        cart_layout->addWidget(cart_page_);
        cart_list_ = new QListWidget;
        cart_list_->setAccessibleName(tr("Pisadores de la página"));
        cart_list_->setAccessibleDescription(
            tr("Edita los pisadores con Ctrl+K o desde el menú Herramientas. "
               "Intro sobre un pisador lo reproduce; también suenan con las "
               "teclas 1 a 0 y Escape detiene."));
        connect(cart_list_, &QListWidget::itemActivated, this,
                [this](QListWidgetItem* item) {
                    play_pisador(cart_list_->row(item));
                });
        cart_layout->addWidget(cart_list_);
        main_layout->addWidget(cart);

        auto* event_group = new QGroupBox(tr("Planificador de eventos"));
        event_group->setAccessibleName(tr("Planificador de eventos"));
        auto* event_layout = new QVBoxLayout(event_group);
        events_list_ = new QListWidget;
        events_list_->setAccessibleName(tr("Eventos programados"));
        events_list_->setAccessibleDescription(
            tr("Pulsa Enter sobre un evento para ver su detalle. Debajo están "
               "los botones para añadir, editar y eliminar; Supr elimina el "
               "evento seleccionado e Insert añade uno nuevo."));
        connect(events_list_, &QListWidget::itemActivated, this,
                [this](QListWidgetItem* item) {
                    show_event_detail(events_list_->row(item));
                });
        event_layout->addWidget(events_list_);

        auto* event_buttons = new QHBoxLayout;
        auto* add_button = new QPushButton(tr("Añadir evento..."));
        add_button->setFocusPolicy(Qt::NoFocus);
        add_button->setAccessibleName(tr("Añadir evento"));
        connect(add_button, &QPushButton::clicked, this, [this] { add_event(); });
        auto* edit_button = new QPushButton(tr("Editar evento..."));
        edit_button->setFocusPolicy(Qt::NoFocus);
        edit_button->setAccessibleName(tr("Editar evento"));
        connect(edit_button, &QPushButton::clicked, this, [this] { edit_event(); });
        auto* delete_button = new QPushButton(tr("Eliminar evento"));
        delete_button->setFocusPolicy(Qt::NoFocus);
        delete_button->setAccessibleName(tr("Eliminar evento"));
        connect(delete_button, &QPushButton::clicked, this, [this] { delete_event(); });
        pause_button_ = new QPushButton;
        pause_button_->setFocusPolicy(Qt::NoFocus);
        connect(pause_button_, &QPushButton::clicked, this, [this] { toggle_scheduler_pause(); });
        update_pause_button();
        event_buttons->addWidget(add_button);
        event_buttons->addWidget(edit_button);
        event_buttons->addWidget(delete_button);
        event_buttons->addWidget(pause_button_);
        event_layout->addLayout(event_buttons);

        auto* pause_shortcut = new QShortcut(QKeySequence(Qt::Key_F3), this);
        connect(pause_shortcut, &QShortcut::activated, this, [this] { toggle_scheduler_pause(); });

        auto* delete_shortcut = new QShortcut(QKeySequence::Delete, events_list_);
        delete_shortcut->setContext(Qt::WidgetShortcut);
        connect(delete_shortcut, &QShortcut::activated, this, [this] { delete_event(); });
        auto* insert_shortcut = new QShortcut(QKeySequence(Qt::Key_Insert), events_list_);
        insert_shortcut->setContext(Qt::WidgetShortcut);
        connect(insert_shortcut, &QShortcut::activated, this, [this] { add_event(); });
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
        const QJsonObject config = doc.object();
        const QJsonObject scheduler =
            config.value(QStringLiteral("scheduler")).toObject();
        scheduler_paused_ = scheduler.value(QStringLiteral("paused")).toBool();
        event_warning_ = config.value(QStringLiteral("event_warning")).toObject();
        const QJsonArray events = scheduler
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

    void load_events(bool quiet = false) {
        int64_t needed = srb_session_events_json(session_, nullptr, 0);
        if (needed >= 0) {
            if (!quiet) announce(tr("No hay eventos programados"));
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
        } else if (!quiet) {
            announce(tr("%1 eventos cargados").arg(count));
        }
    }

    // La lista de reproducción guardada vive en config.playlist (rutas).
    // Se muestra en el reproductor Principal con el nombre de archivo.
    void load_playlist() {
        if (!principal_list_) return;
        principal_list_->clear();
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) return;  // configuración vacía
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) return;
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) return;
        const QJsonArray playlist =
            doc.object().value(QStringLiteral("playlist")).toArray();
        for (const QJsonValue& v : playlist) {
            const QString path = v.toString();
            if (path.isEmpty()) continue;
            auto* item = make_track_item(track_label(path), path);
            principal_list_->addItem(item);
        }
    }

    // Sesión de reproductores (playlist_session.json junto a la
    // configuración), mismo formato que la app actual: entradas, fila
    // actual y banderas m3u de cada deck. Principal se restaura desde la
    // lista de la configuración (load_playlist); aquí se guardan y se
    // restauran Sintonías y Auxiliar.
    QString session_path() const {
        const QString dir = QFileInfo(config_path_).absolutePath();
        return QDir(dir).filePath(QStringLiteral("playlist_session.json"));
    }

    void save_playlist_session() {
        QJsonArray decks;
        QListWidget* lists[3] = {principal_list_, slots_[1].list,
                                 slots_[2].list};
        for (int d = 0; d < 3; ++d) {
            QJsonObject deck;
            QJsonArray entries;
            if (lists[d]) {
                for (int i = 0; i < lists[d]->count(); ++i) {
                    entries.append(
                        lists[d]->item(i)->data(Qt::UserRole).toString());
                }
            }
            deck[QStringLiteral("entries")] = entries;
            deck[QStringLiteral("path")] =
                (d == 0 && !playlist_file_.isEmpty())
                    ? QJsonValue(playlist_file_)
                    : QJsonValue(QJsonValue::Null);
            deck[QStringLiteral("saved")] =
                d == 0 ? QJsonArray::fromStringList(playlist_saved_)
                       : entries;
            deck[QStringLiteral("row")] =
                lists[d] ? lists[d]->currentRow() : -1;
            decks.append(deck);
        }
        QJsonObject root;
        root[QStringLiteral("version")] = 1;
        root[QStringLiteral("decks")] = decks;
        root[QStringLiteral("queue")] = QJsonArray();
        root[QStringLiteral("sintonias_m3u")] = sintonias_m3u_;
        root[QStringLiteral("auxiliar_m3u")] = auxiliar_m3u_;
        QSaveFile f(session_path());
        if (!f.open(QIODevice::WriteOnly)) return;
        f.write(QJsonDocument(root).toJson(QJsonDocument::Compact));
        f.commit();
    }

    void restore_playlist_session() {
        QFile f(session_path());
        if (!f.open(QIODevice::ReadOnly)) return;
        const QJsonObject root =
            QJsonDocument::fromJson(f.readAll()).object();
        if (root.value(QStringLiteral("version")).toInt() != 1) return;
        const QJsonArray decks =
            root.value(QStringLiteral("decks")).toArray();
        if (decks.size() != 3) return;
        sintonias_m3u_ =
            root.value(QStringLiteral("sintonias_m3u")).toBool();
        auxiliar_m3u_ = root.value(QStringLiteral("auxiliar_m3u")).toBool();
        // Sin anuncios ni movimientos de foco al arrancar, como la app
        // actual.
        for (int d = 1; d < 3; ++d) {
            QListWidget* list = slots_[d].list;
            if (!list) continue;
            const QJsonObject deck = decks.at(d).toObject();
            const QJsonArray entries =
                deck.value(QStringLiteral("entries")).toArray();
            list->clear();
            for (const QJsonValue& v : entries) {
                const QString raw = v.toString();
                if (raw.isEmpty()) continue;
                auto* item = make_track_item(track_label(raw), raw);
                list->addItem(item);
            }
            const int row = deck.value(QStringLiteral("row")).toInt(-1);
            if (row >= 0 && row < list->count()) list->setCurrentRow(row);
        }
    }

    // Cartuchera: pisadores.json vive junto a radio_config.json. Solo
    // lectura: páginas y ranuras con su nombre o archivo, como la app actual.
    QString cart_path(bool sintonias) const {
        return QDir(QFileInfo(config_path_).absolutePath()).filePath(
            sintonias ? QStringLiteral("sintonias_cartuchera.json") : QStringLiteral("pisadores.json"));
    }

    int read_cart(bool sintonias, QVector<QJsonObject>& result, const QString& file = {}) {
        result.clear();
        QFile f(file.isEmpty() ? cart_path(sintonias) : file);
        QJsonObject saved;
        if (f.open(QIODevice::ReadOnly)) saved = QJsonDocument::fromJson(f.readAll()).object();
        const QJsonArray pages = saved.value(QStringLiteral("pages")).toArray();
        const int count = pages.isEmpty() ? 10 : int(pages.size());
        for (int i = 0; i < count; ++i) {
            QJsonObject page = i < pages.size() ? pages.at(i).toObject() : QJsonObject();
            if (page.value(QStringLiteral("name")).toString().isEmpty()) {
                page[QStringLiteral("name")] = tr("Página %1").arg(!sintonias && i == 9 ? 0 : i + 1);
            }
            result.append(page);
        }
        return qBound(0, saved.value(QStringLiteral("active")).toInt(), count - 1);
    }

    void refresh_pisador_pages(int active) {
        if (cart_page_) {
            QSignalBlocker blocker(cart_page_);
            cart_page_->clear();
            for (const QJsonObject& page : pisador_pages_)
                cart_page_->addItem(page.value(QStringLiteral("name")).toString());
            cart_page_->setCurrentIndex(active);
        }
        refresh_cart(active);
    }

    void load_pisadores() {
        const int active = read_cart(false, pisador_pages_);
        refresh_pisador_pages(active);
    }

    void load_sintonias_cart() {
        sintonia_page_ = read_cart(true, sintonia_pages_);
    }

    // --- Ajustes de audio (F6b): pestañas Salidas y Preescucha ---
    // Como la app actual (los apartados de enrutado, micrófonos, líneas y
    // ducking llegan en pasos siguientes). Dispositivos enumerados con la
    // DLL (índices PortAudio, la misma numeración de sounddevice).

    bool save_audio_settings(const QJsonObject& audio, QString* error) {
        QJsonObject sections;
        sections[QStringLiteral("audio")] = audio;
        if (!save_sections(sections, error)) return false;
        // La configuración nueva (dispositivos, enrutado, volúmenes) se
        // aplica en vivo a las entradas abiertas.
        refresh_inputs_cfg();
        return true;
    }

    // Sustituye secciones de primer nivel del radio_config.json (audio,
    // recorder, time_announcement...) y guarda el archivo.
    bool save_sections(const QJsonObject& sections, QString* error) {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) {
            *error = tr("la configuración está vacía");
            return false;
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote =
            srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) {
            *error = tr("no se pudo leer la configuración");
            return false;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) {
            *error = tr("la configuración no es un objeto JSON");
            return false;
        }
        QJsonObject config = doc.object();
        for (auto it = sections.begin(); it != sections.end(); ++it) {
            config[it.key()] = it.value();
        }
        const QByteArray raw =
            QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        if (!srb_session_config_save(session_,
                                     config_path_.toUtf8().constData(),
                                     2, err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        return true;
    }

    // Dispositivos de salida con canales, con el índice como prefijo,
    // como la app actual.
    QList<std::pair<int, QString>> output_devices() {
        QList<std::pair<int, QString>> devs;
        char err[64] = {0};
        srb_audio_load(nullptr, err, sizeof(err));  // idempotente
        const int count = srb_audio_device_count();
        for (int i = 0; i < count; ++i) {
            char name[256] = {0};
            char host[64] = {0};
            int max_in = 0, max_out = 0;
            double rate = 0.0;
            if (!srb_audio_device_info(i, name, sizeof(name), &max_in,
                                       &max_out, &rate, host, sizeof(host))) {
                continue;
            }
            if (max_out > 0) {
                devs.append({i, QStringLiteral("%1: %2")
                                .arg(i)
                                .arg(QString::fromUtf8(name))});
            }
        }
        return devs;
    }

    void open_audio_settings() {
        QDialog dialog(this);
        dialog.setWindowTitle(
            tr("Configuración - Servicios Radio Broadcaster"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        auto* tabs = new QTabWidget(&dialog);
        tabs->setAccessibleName(tr("Categorías de configuración"));
        layout->addWidget(tabs);

        const QJsonObject audio0 =
            config_object().value(QStringLiteral("audio")).toObject();
        const QJsonObject volumes0 =
            audio0.value(QStringLiteral("output_volumes")).toObject();
        const QJsonObject mute0 =
            audio0.value(QStringLiteral("mute_on_mic")).toObject();

        auto* outputs = new QTabWidget;
        auto* device_tabs = new QTabWidget;
        device_tabs->setAccessibleName(tr("Dispositivos de salida"));
        struct OutWidgets {
            QCheckBox* enabled = nullptr;
            QComboBox* device = nullptr;
            QSlider* volume = nullptr;
            QCheckBox* mute = nullptr;
        };
        OutWidgets out[4];
        const QString keys[4] = {
            QStringLiteral("principal"), QStringLiteral("master2"),
            QStringLiteral("monitor"), QStringLiteral("monitor2")};
        const QString labels[4] = {tr("Master 1"), tr("Master 2"),
                                   tr("Monitor 1"), tr("Monitor 2")};
        const bool allow_none[4] = {false, true, false, true};
        const bool has_mute[4] = {true, true, false, false};

        auto fill_devices = [this](QComboBox* combo, bool none_item,
                                   int current) {
            combo->clear();
            if (none_item) combo->addItem(tr("Sin dispositivo"), -2);
            combo->addItem(tr("Predeterminado del sistema"), -1);
            const auto devs = output_devices();
            for (const auto& d : devs) combo->addItem(d.second, d.first);
            const int idx = combo->findData(current);
            combo->setCurrentIndex(idx >= 0 ? idx : 0);
        };

        for (int i = 0; i < 4; ++i) {
            auto* group = new QGroupBox(labels[i]);
            group->setAccessibleName(labels[i]);
            auto* form = new QFormLayout(group);
            auto* chk =
                new QCheckBox(tr("Activar %1").arg(labels[i]), group);
            chk->setAccessibleName(tr("Activar %1").arg(labels[i]));
            chk->setChecked(
                audio0.value(keys[i] + QStringLiteral("_enabled"))
                    .toBool(false));
            form->addRow(chk);
            auto* combo = new QComboBox(group);
            combo->setAccessibleName(
                tr("Dispositivo de audio de %1").arg(labels[i]));
            fill_devices(combo, allow_none[i],
                         audio0.value(keys[i] + QStringLiteral("_device_id"))
                             .toInt(allow_none[i] ? -2 : -1));
            form->addRow(tr("Dispositivo:"), combo);
            auto* slider = new QSlider(Qt::Horizontal, group);
            slider->setRange(0, 100);
            slider->setValue(volumes0.value(keys[i]).toInt(100));
            slider->setAccessibleName(
                tr("Volumen de %1 en porcentaje").arg(labels[i]));
            form->addRow(tr("Volumen (%):"), slider);
            out[i].enabled = chk;
            out[i].device = combo;
            out[i].volume = slider;
            if (has_mute[i]) {
                auto* mute = new QCheckBox(
                    tr("Silenciar al abrir el micrófono"), group);
                mute->setAccessibleName(
                    tr("%1: Silenciar al abrir el micrófono")
                        .arg(labels[i]));
                mute->setChecked(mute0.value(keys[i]).toBool(false));
                form->addRow(mute);
                out[i].mute = mute;
            }
            device_tabs->addTab(group, labels[i]);
        }
        auto* refresh =
            new QPushButton(tr("Actualizar dispositivos de audio"));
        refresh->setAccessibleName(tr("Actualizar dispositivos de audio"));
        QObject::connect(refresh, &QPushButton::clicked, &dialog, [&] {
            for (int i = 0; i < 4; ++i) {
                fill_devices(out[i].device, allow_none[i],
                             out[i].device->currentData().toInt());
            }
            QMessageBox::information(&dialog, tr("Dispositivos de audio"),
                tr("Lista actualizada. No se han reiniciado los flujos de "
                   "audio."));
        });
        {
            auto* refresh_page = new QWidget;
            auto* refresh_form = new QFormLayout(refresh_page);
            refresh_form->addRow(refresh);
            device_tabs->addTab(refresh_page, tr("Actualizar dispositivos"));
        }
        outputs->addTab(device_tabs, tr("Dispositivos"));

        // Subpestaña Enrrutado (con la erre doble, como la app actual):
        // qué entradas y efectos llegan a cada salida.
        auto* routing = new QWidget;
        auto* route_layout = new QVBoxLayout(routing);
        auto* route_tabs = new QTabWidget(routing);
        route_tabs->setAccessibleName(tr("Apartados de enrutamiento"));
        route_layout->addWidget(route_tabs);
        const QJsonObject routes0 =
            audio0.value(QStringLiteral("output_routes")).toObject();
        const QJsonObject effects0 =
            audio0.value(QStringLiteral("output_effects")).toObject();
        QCheckBox* route_checks[4][kLiveInputCount] = {};
        QCheckBox* effect_checks[4][3] = {};
        const QString fx_keys[3] = {QStringLiteral("delay"),
                                    QStringLiteral("reverb"),
                                    QStringLiteral("vst")};
        const QString fx_labels[3] = {tr("Delay"), tr("Reverb"), tr("VST")};
        for (int i = 0; i < 4; ++i) {
            auto* group = new QGroupBox(labels[i]);
            group->setAccessibleName(labels[i]);
            auto* form = new QFormLayout(group);
            const QJsonObject r0 = routes0.value(keys[i]).toObject();
            for (int kind = 0; kind < 2; ++kind) {
                const QString kind_key =
                    kind == 0 ? QStringLiteral("mic") : QStringLiteral("line");
                const QString kind_label =
                    kind == 0 ? tr("Micrófono") : tr("Línea de entrada");
                for (int n = 1; n <= kInputsPerBank; ++n) {
                    const QString sid =
                        QStringLiteral("%1_%2").arg(kind_key).arg(n);
                    auto* check = new QCheckBox(
                        tr("Incluir %1 %2 en %3")
                            .arg(kind_label)
                            .arg(n)
                            .arg(labels[i]),
                        group);
                    check->setChecked(r0.value(sid).toBool(true));
                    form->addRow(check);
                    route_checks[i][input_slot(kind, n)] = check;
                }
            }
            const QJsonObject e0 = effects0.value(keys[i]).toObject();
            for (int f = 0; f < 3; ++f) {
                auto* fx = new QCheckBox(
                    tr("Incluir %1 en %2").arg(fx_labels[f]).arg(labels[i]),
                    group);
                fx->setChecked(
                    e0.value(fx_keys[f]).toBool(fx_keys[f] !=
                                                QStringLiteral("vst")));
                form->addRow(fx);
                effect_checks[i][f] = fx;
            }
            route_tabs->addTab(group, labels[i]);
        }
        outputs->addTab(routing, tr("Enrrutado"));

        auto* preview = new QWidget;
        auto* preview_form = new QFormLayout(preview);
        auto* preview_enabled =
            new QCheckBox(tr("Activar dispositivo de preescucha"), preview);
        preview_enabled->setAccessibleName(
            tr("Activar dispositivo de preescucha"));
        preview_enabled->setChecked(
            audio0.value(QStringLiteral("preview_enabled")).toBool(false));
        auto* preview_device = new QComboBox(preview);
        preview_device->setAccessibleName(
            tr("Dispositivo independiente de preescucha"));
        preview_device->addItem(tr("Sin dispositivo"), -2);
        {
            // Sin prefijo de índice en los nombres, como la app actual.
            char err[64] = {0};
            srb_audio_load(nullptr, err, sizeof(err));
            const int count = srb_audio_device_count();
            for (int i = 0; i < count; ++i) {
                char name[256] = {0};
                int max_in = 0, max_out = 0;
                double rate = 0.0;
                if (!srb_audio_device_info(i, name, sizeof(name), &max_in,
                                           &max_out, &rate, nullptr, 0)) {
                    continue;
                }
                if (max_out > 0) {
                    preview_device->addItem(QString::fromUtf8(name), i);
                }
            }
        }
        {
            const int idx = preview_device->findData(
                audio0.value(QStringLiteral("preview_device_id"))
                    .toInt(-2));
            preview_device->setCurrentIndex(idx >= 0 ? idx : 0);
        }
        auto* preview_volume = new QSlider(Qt::Horizontal, preview);
        preview_volume->setRange(0, 100);
        preview_volume->setValue(
            volumes0.value(QStringLiteral("preview")).toInt(100));
        preview_volume->setAccessibleName(
            tr("Volumen de preescucha en porcentaje"));
        preview_form->addRow(preview_enabled);
        preview_form->addRow(tr("Dispositivo de preescucha:"),
                             preview_device);
        preview_form->addRow(tr("Volumen (%):"), preview_volume);
        outputs->addTab(preview, tr("Preescucha"));

        // Micrófonos y líneas de entrada, como la app actual: diez
        // apartados cada una con dispositivo de entrada, ganancia, DSP,
        // envío a encoders, preamplificación y botones de efectos.
        struct InputCtl {
            QComboBox* device = nullptr;
            QSlider* volume = nullptr;
            QCheckBox* dsp = nullptr;
            QCheckBox* send = nullptr;
            QSlider* preamp = nullptr;
        };
        InputCtl in_ctl[2][kInputsPerBank];
        const QJsonObject mics0 =
            audio0.value(QStringLiteral("mics")).toObject();
        const QJsonObject lines0 =
            audio0.value(QStringLiteral("lines")).toObject();
        auto fill_inputs = [&](QComboBox* combo, int current) {
            combo->clear();
            combo->addItem(tr("Predeterminado del sistema"), -1);
            char ierr[64] = {0};
            srb_audio_load(nullptr, ierr, sizeof(ierr));
            const int icount = srb_audio_device_count();
            for (int d = 0; d < icount; ++d) {
                char name[256] = {0};
                int max_in = 0, max_out = 0;
                double rate = 0.0;
                if (!srb_audio_device_info(d, name, sizeof(name), &max_in,
                                           &max_out, &rate, nullptr, 0)) {
                    continue;
                }
                if (max_in > 0) {
                    combo->addItem(QStringLiteral("%1: %2")
                                       .arg(d)
                                       .arg(QString::fromUtf8(name)),
                                   d);
                }
            }
            const int at = combo->findData(current);
            combo->setCurrentIndex(at >= 0 ? at : 0);
        };
        auto* entradas = new QTabWidget;
        entradas->setAccessibleName(tr("Apartados de Entradas"));
        for (int kind = 0; kind < 2; ++kind) {
            const bool is_mic = kind == 0;
            auto* tab = new QWidget;
            auto* tab_layout = new QVBoxLayout(tab);
            auto* sub = new QTabWidget(tab);
            sub->setAccessibleName(is_mic ? tr("Apartados de micrófono")
                                          : tr("Apartados de línea"));
            tab_layout->addWidget(sub);
            const QJsonObject src = is_mic ? mics0 : lines0;
            for (int n = 1; n <= kInputsPerBank; ++n) {
                const QJsonObject c0 =
                    src.value(QString::number(n)).toObject();
                const QString title =
                    is_mic ? tr("Micrófono %1").arg(n)
                           : tr("Línea de Entrada %1").arg(n);
                auto* group = new QGroupBox(title);
                auto* form = new QFormLayout(group);
                InputCtl& c = in_ctl[kind][n - 1];
                c.device = new QComboBox(group);
                fill_inputs(c.device, c0.value(QStringLiteral("device_id"))
                                          .toInt(-1));
                c.volume = new QSlider(Qt::Horizontal, group);
                c.volume->setRange(0, 150);
                c.volume->setValue(
                    c0.value(QStringLiteral("volume")).toInt(100));
                c.dsp = new QCheckBox(
                    tr("Aplicar procesador DSP de canal (Gate, Delay, "
                       "Reverb, Chorus, Flanger)"),
                    group);
                c.dsp->setChecked(
                    c0.value(QStringLiteral("use_dsp")).toBool(true));
                c.send = new QCheckBox(
                    is_mic ? tr("Enviar micrófono %1 a los encoders").arg(n)
                           : tr("Enviar línea %1 a los encoders").arg(n),
                    group);
                c.send->setChecked(
                    c0.value(QStringLiteral("send_encoder")).toBool(true));
                c.preamp = new QSlider(Qt::Horizontal, group);
                c.preamp->setRange(-24, 24);
                c.preamp->setValue(
                    c0.value(QStringLiteral("preamp_db")).toInt(0));
                c.preamp->setAccessibleName(
                    (is_mic ? tr("Preamplificación micrófono %1 en decibelios")
                            : tr("Preamplificación línea %1 en decibelios"))
                        .arg(n));
                auto* fx_row = new QHBoxLayout;
                const QString fx_names[5] = {tr("Gate"), tr("Delay"),
                                             tr("Reverb"), tr("Chorus"),
                                             tr("Flanger")};
                for (int f = 0; f < 5; ++f) {
                    const QString label =
                        is_mic ? tr("Ajustar %1 Mic %2...")
                                     .arg(fx_names[f]).arg(n)
                               : tr("Ajustar %1 Línea %2...")
                                     .arg(fx_names[f]).arg(n);
                    auto* b = new QPushButton(label, group);
                    b->setAccessibleName(label);
                    QObject::connect(b, &QPushButton::clicked, &dialog, [&] {
                        QMessageBox::information(&dialog, tr("Efectos"),
                            tr("Los efectos de canal aún no están "
                               "disponibles en la nueva interfaz."));
                    });
                    fx_row->addWidget(b);
                }
                form->addRow(new QLabel(tr("Entrada de Audio:")), c.device);
                form->addRow(new QLabel(tr("Ganancia (%):")), c.volume);
                form->addRow(c.dsp);
                form->addRow(c.send);
                form->addRow(tr("Preamplificación (dB):"), c.preamp);
                form->addRow(tr("Efectos dedicados:"), fx_row);
                if (!is_mic) {
                    auto* tone = new QPushButton(
                        tr("Configurar detector DTMF y MF"), group);
                    tone->setAccessibleName(
                        tr("Configurar detector DTMF y MF"));
                    QObject::connect(tone, &QPushButton::clicked, &dialog, [&] {
                        QMessageBox::information(&dialog, tr("Detector"),
                            tr("El detector DTMF y MF aún no está "
                               "disponible en la nueva interfaz."));
                    });
                    form->addRow(tone);
                }
                sub->addTab(group, is_mic ? tr("Micrófono %1").arg(n)
                                          : tr("Línea %1").arg(n));
            }
            auto* refresh_in =
                new QPushButton(tr("Actualizar dispositivos de audio"));
            refresh_in->setAccessibleName(tr("Actualizar dispositivos de audio"));
            QObject::connect(refresh_in, &QPushButton::clicked, &dialog, [&] {
                for (int k = 0; k < 2; ++k) {
                    for (int m = 0; m < kInputsPerBank; ++m) {
                        fill_inputs(in_ctl[k][m].device,
                                    in_ctl[k][m].device->currentData().toInt());
                    }
                }
                QMessageBox::information(&dialog, tr("Dispositivos de audio"),
                    tr("Lista actualizada. No se han reiniciado los flujos "
                       "de audio."));
            });
            tab_layout->addWidget(refresh_in);
            entradas->addTab(tab, is_mic ? tr("Micrófonos")
                                         : tr("Líneas de Entrada"));
        }
        auto* audio_tabs = new QTabWidget;
        audio_tabs->setAccessibleName(tr("Apartados de Audio"));
        audio_tabs->addTab(entradas, tr("Entradas"));
        audio_tabs->addTab(outputs, tr("Salidas"));
        tabs->addTab(audio_tabs, tr("Audio"));

        // Ducking, como la app actual (la casilla "Atenuación manual con M"
        // está oculta allí; aquí no se crea).
        auto* duck = new QWidget;
        auto* duck_form = new QFormLayout(duck);
        duck_form->addRow(
            new QLabel(tr("Pulse M para activar o desactivar el atenuador.")));
        auto* duck_pct = new QSpinBox(duck);
        duck_pct->setRange(0, 100);
        duck_pct->setSuffix(tr(" %"));
        duck_pct->setValue(
            audio0.value(QStringLiteral("ducking_attenuation_pct")).toInt(30));
        duck_form->addRow(tr("Nivel de música con atenuador activo:"),
                          duck_pct);
        QList<std::pair<QString, QSpinBox*>> duck_spins;
        auto duck_spin = [&](const QString& key, const QString& label,
                             int low, int high, const QString& suffix,
                             int def) {
            auto* spin = new QSpinBox(duck);
            spin->setRange(low, high);
            spin->setSuffix(suffix);
            spin->setValue(audio0.value(key).toInt(def));
            spin->setAccessibleName(label);
            duck_form->addRow(label, spin);
            duck_spins.append({key, spin});
        };
        duck_spin(QStringLiteral("ducking_manual_down_ms"),
                  tr("Manual: tiempo de bajada"), 0, 10000, tr(" ms"), 80);
        duck_spin(QStringLiteral("ducking_manual_up_ms"),
                  tr("Manual: tiempo de subida"), 0, 10000, tr(" ms"), 150);
        auto* duck_voice =
            new QCheckBox(tr("Activar atenuación automática por voz"), duck);
        duck_voice->setChecked(
            audio0.value(QStringLiteral("ducking_voice_enabled"))
                .toBool(false));
        duck_form->addRow(duck_voice);
        const QJsonArray duck_sources0 =
            audio0.value(QStringLiteral("ducking_voice_sources")).toArray();
        QList<std::pair<QString, QCheckBox*>> duck_source_checks;
        for (int kind = 0; kind < 2; ++kind) {
            const QString kind_key =
                kind == 0 ? QStringLiteral("mic") : QStringLiteral("line");
            const QString kind_label =
                kind == 0 ? tr("Micrófono") : tr("Línea de entrada");
            for (int n = 1; n <= kInputsPerBank; ++n) {
                const QString sid =
                    QStringLiteral("%1_%2").arg(kind_key).arg(n);
                auto* check = new QCheckBox(
                    tr("Detectar voz en %1 %2").arg(kind_label).arg(n), duck);
                check->setChecked(
                    duck_sources0.contains(QJsonValue(sid)));
                duck_form->addRow(check);
                duck_source_checks.append({sid, check});
            }
        }
        duck_spin(QStringLiteral("ducking_voice_threshold_db"),
                  tr("Automática: umbral de voz"), -80, 0, tr(" dBFS"), -35);
        duck_spin(QStringLiteral("ducking_voice_pct"),
                  tr("Automática: nivel de música"), 0, 100, tr(" %"), 30);
        duck_spin(QStringLiteral("ducking_voice_down_ms"),
                  tr("Automática: tiempo de bajada"), 0, 10000, tr(" ms"),
                  100);
        duck_spin(QStringLiteral("ducking_voice_hold_ms"),
                  tr("Automática: espera sin voz"), 0, 10000, tr(" ms"), 350);
        duck_spin(QStringLiteral("ducking_voice_up_ms"),
                  tr("Automática: tiempo de subida"), 0, 10000, tr(" ms"),
                  500);
        tabs->addTab(duck, tr("Ducking"));

        // Encoders: lista y edición del archivo de encoders.
        auto* red_tabs = new QTabWidget;
        red_tabs->setAccessibleName(tr("Apartados de Red"));
        red_tabs->addTab(make_encoders_page(&dialog, encoders_json_path(config_path_, profile_name_),
                             QDir(QFileInfo(config_path_).absolutePath()).filePath(QStringLiteral("server_config.json")),
                             [this] { encoders_reload_runtime(); },
                             [this](int row) { encoder_toggle_row(row); },
                             [this](int row) { return encoder_is_connected(row); }),
                         tr("Encoders"));
        // DNS dinámico: gestor de proveedores, como se acordó con Rubén el
        // 8 dic 2026 (lista con casillas, Añadir/Editar/Eliminar/Actualizar
        // ahora, estado que lee NVDA). Sin llaves de ámbito: la lista se lee
        // al aceptar el diálogo.
        auto* ddns_page = new QWidget;
        auto* ddns_lay = new QVBoxLayout(ddns_page);
        auto* ddns_list = new QListWidget(ddns_page);
        ddns_list->setAccessibleName(tr("Proveedores de DNS dinámico"));
        QJsonArray ddns_working =
            config_object().value(QStringLiteral("ddns")).toObject()
                .value(QStringLiteral("providers")).toArray();
        int ddns_next_id = 1;
        for (const QJsonValue& v : ddns_working)
            ddns_next_id =
                std::max(ddns_next_id,
                         v.toObject().value(QStringLiteral("id")).toInt(0) + 1);
        const auto ddns_refresh = [this, ddns_list, &ddns_working] {
            QSignalBlocker block(ddns_list);
            ddns_list->clear();
            for (const QJsonValue& v : ddns_working) {
                const QJsonObject p = v.toObject();
                QString text = p.value(QStringLiteral("name")).toString();
                const QString st =
                    p.value(QStringLiteral("last_status")).toString();
                if (!st.isEmpty()) text += QStringLiteral(" — ") + st;
                auto* item = new QListWidgetItem(text, ddns_list);
                item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
                item->setCheckState(p.value(QStringLiteral("enabled")).toBool()
                                        ? Qt::Checked
                                        : Qt::Unchecked);
            }
        };
        ddns_refresh();
        QObject::connect(ddns_list, &QListWidget::itemChanged, &dialog,
                         [ddns_list, &ddns_working](QListWidgetItem* item) {
            const int row = ddns_list->row(item);
            if (row < 0 || row >= ddns_working.size()) return;
            QJsonObject p = ddns_working[row].toObject();
            p[QStringLiteral("enabled")] = item->checkState() == Qt::Checked;
            ddns_working[row] = p;
        });
        auto* ddns_btns = new QHBoxLayout;
        auto* ddns_add = new QPushButton(tr("Añadir..."), ddns_page);
        auto* ddns_edit = new QPushButton(tr("Editar..."), ddns_page);
        auto* ddns_del = new QPushButton(tr("Eliminar"), ddns_page);
        auto* ddns_now = new QPushButton(tr("Actualizar ahora"), ddns_page);
        ddns_btns->addWidget(ddns_add);
        ddns_btns->addWidget(ddns_edit);
        ddns_btns->addWidget(ddns_del);
        ddns_btns->addWidget(ddns_now);
        ddns_lay->addWidget(ddns_list);
        ddns_lay->addLayout(ddns_btns);
        QObject::connect(ddns_add, &QPushButton::clicked, &dialog,
                         [this, &ddns_working, &ddns_next_id, ddns_refresh,
                          ddns_page] {
            const QJsonObject p = ddns_edit_dialog(ddns_page, {});
            if (p.isEmpty()) return;
            QJsonObject np = p;
            np[QStringLiteral("id")] = ddns_next_id++;
            ddns_working.append(np);
            ddns_refresh();
        });
        QObject::connect(ddns_edit, &QPushButton::clicked, &dialog,
                         [this, ddns_list, &ddns_working, ddns_refresh,
                          ddns_page] {
            const int row = ddns_list->currentRow();
            if (row < 0 || row >= ddns_working.size()) {
                announce(tr("Elige un proveedor de la lista"));
                return;
            }
            const QJsonObject p =
                ddns_edit_dialog(ddns_page, ddns_working[row].toObject());
            if (p.isEmpty()) return;
            ddns_working[row] = p;
            ddns_refresh();
        });
        QObject::connect(ddns_del, &QPushButton::clicked, &dialog,
                         [this, ddns_list, &ddns_working, ddns_refresh,
                          ddns_page] {
            const int row = ddns_list->currentRow();
            if (row < 0 || row >= ddns_working.size()) {
                announce(tr("Elige un proveedor de la lista"));
                return;
            }
            const QString name = ddns_working[row]
                                     .toObject()
                                     .value(QStringLiteral("name"))
                                     .toString();
            if (QMessageBox::question(
                    ddns_page, tr("DNS dinámico"),
                    tr("¿Eliminar el proveedor %1?").arg(name)) !=
                QMessageBox::Yes)
                return;
            ddns_working.removeAt(row);
            ddns_refresh();
        });
        QObject::connect(ddns_now, &QPushButton::clicked, &dialog,
                         [this, ddns_list, &ddns_working] {
            const int row = ddns_list->currentRow();
            if (row < 0 || row >= ddns_working.size()) {
                announce(tr("Elige un proveedor de la lista"));
                return;
            }
            const QJsonObject p = ddns_working[row].toObject();
            if (!p.value(QStringLiteral("enabled")).toBool()) {
                announce(tr("Ese proveedor está desactivado"));
                return;
            }
            announce(tr("Actualizando DNS dinámico de %1...")
                         .arg(p.value(QStringLiteral("name")).toString()));
            ddns_update_provider(p, true);
        });
        red_tabs->addTab(ddns_page, tr("DNS dinámico"));
        // Sincronización de hora: cadena por la conexión remota, como la
        // página del mismo nombre de la app (el servidor NTP se gestiona en
        // la app actual). Sin llaves de ámbito: los controles se leen al
        // aceptar el diálogo.
        auto* clk_page = new QWidget;
        auto* clk_lay = new QVBoxLayout(clk_page);
        const QJsonObject chain0 =
            config_object().value(QStringLiteral("system")).toObject()
                .value(QStringLiteral("clock_chain")).toObject();
        auto* clk_send = new QCheckBox(
            tr("Enviar mi hora a los equipos conectados"), clk_page);
        clk_send->setChecked(
            chain0.value(QStringLiteral("send")).toBool(false));
        auto* clk_follow = new QCheckBox(
            tr("Seguir la hora del equipo principal"), clk_page);
        clk_follow->setChecked(
            chain0.value(QStringLiteral("follow")).toBool(false));
        auto* clk_source = new QComboBox(clk_page);
        clk_source->setAccessibleName(tr("Equipo principal"));
        {
            const int chain_source0 =
                chain0.value(QStringLiteral("source")).toInt(-1);
            for (const int ci : clock_chain_candidates()) {
                QString cname = remote_receiver_data(ci)
                                    .value(QStringLiteral("name")).toString();
                if (cname.isEmpty())
                    cname = tr("Recepción %1").arg(ci + 1);
                clk_source->addItem(cname, ci);
                if (ci == chain_source0)
                    clk_source->setCurrentIndex(clk_source->count() - 1);
            }
        }
        // Solo lectura pero enfocable, para que el lector de pantalla lo
        // lea como el campo de estado de la app.
        auto* clk_status = new QLineEdit(clk_page);
        clk_status->setReadOnly(true);
        clk_status->setAccessibleName(tr("Estado de la sincronización de hora"));
        auto* clk_note = new QLabel(
            tr("El cambio de fuente se aplica al reconectar la recepción. "
               "El servidor NTP se gestiona en la app actual."),
            clk_page);
        clk_note->setWordWrap(true);
        auto* clk_form = new QFormLayout;
        clk_lay->addWidget(clk_send);
        clk_lay->addWidget(clk_follow);
        clk_form->addRow(tr("Equipo principal:"), clk_source);
        clk_lay->addLayout(clk_form);
        clk_lay->addWidget(clk_note);
        clk_lay->addWidget(clk_status);
        clk_lay->addStretch(1);
        clk_status->setText(clock_chain_status_text());
        clk_status->setCursorPosition(0);
        auto* clk_timer = new QTimer(clk_page);
        clk_timer->setInterval(2000);
        QObject::connect(clk_timer, &QTimer::timeout, clk_page,
                         [this, clk_status] {
                             clk_status->setText(clock_chain_status_text());
                             clk_status->setCursorPosition(0);
                         });
        clk_timer->start();
        red_tabs->addTab(clk_page, tr("Sincronización de hora"));
        tabs->addTab(red_tabs, tr("Red"));

        // Grabador Local, como la app actual.
        const QJsonObject cfg0 = config_object();
        const QJsonObject rec0 =
            cfg0.value(QStringLiteral("recorder")).toObject();
        auto* rec_tab = new QTabWidget;
        rec_tab->setAccessibleName(tr("Apartados de Grabador Local"));
        auto* rec_page1 = new QWidget;
        auto* rec_form = new QFormLayout(rec_page1);
        auto* rec_page2 = new QWidget;
        auto* rec_form2 = new QFormLayout(rec_page2);
        auto* rec_dir = new QLineEdit(
            rec0.value(QStringLiteral("output_dir")).toString(), rec_tab);
        rec_dir->setAccessibleName(tr("Carpeta de Grabación"));
        auto* rec_browse = new QPushButton(tr("Examinar..."), rec_tab);
        rec_browse->setAccessibleName(tr("Examinar..."));
        QObject::connect(rec_browse, &QPushButton::clicked, &dialog, [&] {
            const QString d = QFileDialog::getExistingDirectory(
                &dialog, tr("Seleccionar Carpeta de Grabación"));
            if (!d.isEmpty()) rec_dir->setText(d);
        });
        auto* rec_dir_row = new QHBoxLayout;
        rec_dir_row->addWidget(rec_dir);
        rec_dir_row->addWidget(rec_browse);
        auto* rec_format = new QComboBox(rec_tab);
        rec_format->addItems({QStringLiteral("MP3"), QStringLiteral("WAV")});
        rec_format->setCurrentText(
            rec0.value(QStringLiteral("format")).toString(QStringLiteral("MP3")));
        auto* rec_bitrate = new QComboBox(rec_tab);
        for (int b : {64, 96, 128, 160, 192, 256, 320}) {
            rec_bitrate->addItem(tr("%1 kbps").arg(b), b);
        }
        {
            const int at = rec_bitrate->findData(
                rec0.value(QStringLiteral("bitrate")).toInt(192));
            rec_bitrate->setCurrentIndex(at >= 0 ? at : 4);
        }
        auto sync_bitrate = [rec_format, rec_bitrate] {
            rec_bitrate->setEnabled(rec_format->currentText() ==
                                    QStringLiteral("MP3"));
        };
        QObject::connect(rec_format, &QComboBox::currentTextChanged, rec_tab,
                         [sync_bitrate](const QString&) { sync_bitrate(); });
        sync_bitrate();
        auto* rec_split =
            new QCheckBox(tr("Dividir grabaciones en bloques de tiempo continuos"),
                          rec_tab);
        rec_split->setChecked(
            rec0.value(QStringLiteral("split_enabled")).toBool(false));
        auto* rec_mins = new QSpinBox(rec_tab);
        rec_mins->setRange(1, 1440);
        rec_mins->setSuffix(tr(" minutos"));
        rec_mins->setValue(
            rec0.value(QStringLiteral("split_interval_minutes")).toInt(60));
        auto* rec_vst =
            new QCheckBox(tr("Procesar grabación mediante VST"), rec_tab);
        rec_vst->setAccessibleName(tr("Procesar grabación mediante VST"));
        rec_vst->setChecked(rec0.value(QStringLiteral("use_vst")).toBool(true));
        rec_form->addRow(new QLabel(tr("Carpeta de Grabación:")), rec_dir_row);
        rec_form->addRow(tr("Formato de Grabación:"), rec_format);
        rec_form->addRow(tr("Calidad / Bitrate:"), rec_bitrate);
        rec_form2->addRow(rec_vst);
        rec_form2->addRow(rec_split);
        rec_form2->addRow(new QLabel(tr("Intervalo de archivo:")), rec_mins);
        rec_tab->addTab(rec_page1, tr("Archivo y formato"));
        rec_tab->addTab(rec_page2, tr("División de archivos"));
        tabs->addTab(rec_tab, tr("Grabador Local"));

        // Locuciones Horarias, como la app actual.
        const QJsonObject ta0 =
            cfg0.value(QStringLiteral("time_announcement")).toObject();
        QJsonObject toks0 = ta0.value(QStringLiteral("toks")).toObject();
        if (!toks0.value(QStringLiteral("generated")).toInt(0)) {
            // Migración: sin archivo válido antes no sonaban toks; se mantiene.
            const QString old_file =
                toks0.value(QStringLiteral("file")).toString().trimmed();
            if (old_file.isEmpty() || !QFileInfo(old_file).isFile()) {
                toks0[QStringLiteral("half")] = false;
                toks0[QStringLiteral("hour")] = false;
            }
        }
        if (!toks0.contains(QStringLiteral("enabled"))) {
            // Quien ya tenía tonos activos los conserva; el resto, desactivado.
            toks0[QStringLiteral("enabled")] =
                !toks0.isEmpty() &&
                (toks0.value(QStringLiteral("half")).toBool(true) ||
                 toks0.value(QStringLiteral("hour")).toBool(true));
        }
        toks0.remove(QStringLiteral("file"));
        const QJsonObject tfades0 = ta0.value(QStringLiteral("fades")).toObject();
        const QJsonObject tkfades0 = toks0.value(QStringLiteral("fades")).toObject();
        auto* ta_tab = new QWidget;
        auto* ta_form = new QFormLayout(ta_tab);
        auto dir_row = [&](QWidget* parent, const QString& value,
                           const QString& name, const QString& browse_label,
                           const QString& dialog_title, bool file,
                           QLineEdit** edit_out) {
            auto* edit = new QLineEdit(value, parent);
            if (!name.isEmpty()) edit->setAccessibleName(name);
            auto* b = new QPushButton(browse_label, parent);
            b->setAccessibleName(browse_label);
            QObject::connect(b, &QPushButton::clicked, &dialog,
                             [this, &dialog, edit, dialog_title, file] {
                const QString d = file
                    ? QFileDialog::getOpenFileName(
                          &dialog, dialog_title, QString(),
                          tr("Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a "
                             "*.alac *.aiff *.aif *.wma *.opus)"))
                    : QFileDialog::getExistingDirectory(&dialog, dialog_title);
                if (!d.isEmpty()) edit->setText(d);
            });
            auto* row = new QHBoxLayout;
            row->addWidget(edit);
            row->addWidget(b);
            *edit_out = edit;
            return row;
        };
        QLineEdit* ta_dir = nullptr;
        QLineEdit* ta_manual = nullptr;
        auto* ta_dir_row = dir_row(
            ta_tab, ta0.value(QStringLiteral("folder")).toString(), QString(),
            tr("Examinar..."), tr("Seleccionar Carpeta de Locuciones"), false,
            &ta_dir);
        auto* ta_enabled = new QCheckBox(
            tr("Activar locuciones horarias automáticas"), ta_tab);
        ta_enabled->setChecked(ta0.value(QStringLiteral("enabled")).toBool(true));
        ta_form->addRow(new QLabel(tr("Carpeta de Locuciones (hXXmYY.mp3):")),
                        ta_dir_row);
        ta_form->addRow(ta_enabled);
        auto* ta_format = new QComboBox(ta_tab);
        ta_format->addItem(tr("24 horas"), 24);
        ta_format->addItem(tr("12 horas"), 12);
        ta_format->setAccessibleName(tr("Formato de locución horaria"));
        ta_format->setCurrentIndex(
            ta0.value(QStringLiteral("format")).toInt(24) == 12 ? 1 : 0);
        ta_form->addRow(tr("Formato de locución horaria:"), ta_format);
        auto* manual_row = dir_row(
            ta_tab,
            ta0.value(QStringLiteral("manual_folder"))
                .toString(ta0.value(QStringLiteral("folder")).toString()),
            tr("Carpeta de locuciones manuales H"),
            tr("Examinar locuciones manuales"),
            tr("Carpeta de locuciones manuales"), false, &ta_manual);
        ta_form->addRow(tr("Carpeta de locuciones manuales H:"), manual_row);
        // Minutos de locuciones automáticas.
        QList<int> auto_minutes;
        {
            if (ta0.contains(QStringLiteral("minutes"))) {
                const QJsonArray arr =
                    ta0.value(QStringLiteral("minutes")).toArray();
                for (const QJsonValue& v : arr) auto_minutes.append(v.toInt());
            } else {
                auto_minutes.append(0);
            }
        }
        auto* minutes_btn = new QPushButton(
            tr("Configurar minutos de locuciones automáticas"), ta_tab);
        minutes_btn->setAccessibleName(
            tr("Configurar minutos de locuciones automáticas"));
        QObject::connect(minutes_btn, &QPushButton::clicked, &dialog, [&] {
            QDialog md(&dialog);
            md.setWindowTitle(tr("Minutos de locuciones automáticas"));
            auto* ml = new QVBoxLayout(&md);
            auto* scroll = new QScrollArea(&md);
            scroll->setWidgetResizable(true);
            auto* page = new QWidget;
            auto* cl = new QVBoxLayout(page);
            QList<QCheckBox*> checks;
            for (int m = 0; m < 60; ++m) {
                auto* c = new QCheckBox(
                    tr("Minuto %1").arg(m, 2, 10, QLatin1Char('0')), page);
                c->setChecked(auto_minutes.contains(m));
                cl->addWidget(c);
                checks.append(c);
            }
            scroll->setWidget(page);
            auto* all = new QPushButton(tr("Marcar todos"), &md);
            auto* none = new QPushButton(tr("Desmarcar todos"), &md);
            QObject::connect(all, &QPushButton::clicked, &md, [&] {
                for (auto* c : checks) c->setChecked(true);
            });
            QObject::connect(none, &QPushButton::clicked, &md, [&] {
                for (auto* c : checks) c->setChecked(false);
            });
            ml->addWidget(all);
            ml->addWidget(none);
            ml->addWidget(scroll);
            auto* bb = new QDialogButtonBox(
                QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &md);
            QObject::connect(bb, &QDialogButtonBox::accepted, &md, &QDialog::accept);
            QObject::connect(bb, &QDialogButtonBox::rejected, &md, &QDialog::reject);
            ml->addWidget(bb);
            if (md.exec() == QDialog::Accepted) {
                auto_minutes.clear();
                for (int m = 0; m < 60; ++m) {
                    if (checks[m]->isChecked()) auto_minutes.append(m);
                }
            }
        });
        ta_form->addRow(minutes_btn);
        auto hourly_exclusions = ta0.value(QStringLiteral("exclusions")).toArray();
        auto* excl_btn = new QPushButton(
            tr("Gestionar exclusiones de locuciones automáticas"), ta_tab);
        excl_btn->setAccessibleName(
            tr("Gestionar exclusiones de locuciones automáticas"));
        QObject::connect(excl_btn, &QPushButton::clicked, &dialog, [&] {
            edit_hourly_exclusions(&dialog, hourly_exclusions, false,
                QSet<int>(auto_minutes.begin(), auto_minutes.end()));
        });
        ta_form->addRow(excl_btn);
        auto make_dspin = [&](QWidget* parent, double max, int dec,
                              double value, const QString& name) {
            auto* d = new QDoubleSpinBox(parent);
            d->setRange(0, max);
            d->setDecimals(dec);
            d->setValue(value);
            d->setAccessibleName(name);
            return d;
        };
        auto* ta_advance = make_dspin(
            ta_tab, 30, 2, tfades0.value(QStringLiteral("overlap")).toDouble(0),
            tr("Adelanto de la siguiente pista en segundos"));
        ta_advance->setSingleStep(0.1);
        ta_form->addRow(tr("Adelanto de la siguiente pista (segundos)"),
                        ta_advance);
        auto* ta_fade_in = make_dspin(
            ta_tab, 30, 2, tfades0.value(QStringLiteral("in")).toDouble(0),
            tr("Fundido de entrada de locuciones"));
        ta_form->addRow(tr("Fundido de entrada de locuciones (segundos)"),
                        ta_fade_in);
        auto* ta_fade_out = make_dspin(
            ta_tab, 30, 2, tfades0.value(QStringLiteral("out")).toDouble(0),
            tr("Fundido de salida de locuciones"));
        ta_form->addRow(tr("Fundido de salida de locuciones (segundos)"),
                        ta_fade_out);
        auto* toks_enabled = new QCheckBox(tr("Activar tonos horarios"), ta_tab);
        toks_enabled->setChecked(
            toks0.value(QStringLiteral("enabled")).toBool(false));
        ta_form->addRow(toks_enabled);
        auto* tk_fade_in = make_dspin(
            ta_tab, 30, 2, tkfades0.value(QStringLiteral("in")).toDouble(0),
            tr("Fundido de entrada de toks"));
        ta_form->addRow(tr("Fundido de entrada de toks (segundos)"), tk_fade_in);
        auto* tk_fade_out = make_dspin(
            ta_tab, 30, 2, tkfades0.value(QStringLiteral("out")).toDouble(0),
            tr("Fundido de salida de toks"));
        ta_form->addRow(tr("Fundido de salida de toks (segundos)"), tk_fade_out);
        // Volumen del tono horario: oculto, se conserva el nivel guardado.
        const int toks_volume_value = toks0.value(QStringLiteral("volume")).toInt(100);
        auto* toks_fade_stop = new QCheckBox(
            tr("Desvanecer y detener la reproducción antes de los toks"), ta_tab);
        toks_fade_stop->setChecked(
            toks0.value(QStringLiteral("fade_stop")).toBool(false));
        ta_form->addRow(toks_fade_stop);
        auto* toks_prev = make_dspin(
            ta_tab, 55, 1,
            toks0.value(QStringLiteral("previous_fade_duration")).toDouble(5.0),
            tr("Duración del fundido previo a los toks en segundos"));
        toks_prev->setSingleStep(0.1);
        ta_form->addRow(tr("Duración del fundido previo (segundos):"), toks_prev);
        auto toks_exclusions = toks0.value(QStringLiteral("exclusions")).toArray();
        auto* toks_excl_btn = new QPushButton(
            tr("Gestionar exclusiones de toks horarios"), ta_tab);
        toks_excl_btn->setAccessibleName(
            tr("Gestionar exclusiones de toks horarios"));
        QObject::connect(toks_excl_btn, &QPushButton::clicked, &dialog, [&] {
            edit_hourly_exclusions(&dialog, toks_exclusions, true, QSet<int>{29, 59});
        });
        ta_form->addRow(toks_excl_btn);
        // Con "Activar tonos horarios" desmarcada, el resto de ajustes de toks
        // queda deshabilitado.
        {
            QWidget* toks_dependents[] = {tk_fade_in, tk_fade_out, toks_fade_stop,
                                          toks_prev, toks_excl_btn};
            auto sync_toks = [toks_enabled, toks_dependents] {
                for (QWidget* w : toks_dependents) w->setEnabled(toks_enabled->isChecked());
            };
            QObject::connect(toks_enabled, &QCheckBox::toggled, ta_tab, sync_toks);
            sync_toks();
        }
        tabs->addTab(ta_tab, tr("Locuciones Horarias"));

        // Accesibilidad, como la app actual (tres apartados).
        const QJsonObject cfg1 = config_object();
        const QJsonObject ew0 = cfg1.value(QStringLiteral("end_warning")).toObject();
        const QJsonObject ev0 = cfg1.value(QStringLiteral("event_warning")).toObject();
        const QJsonObject ad0 = cfg1.value(QStringLiteral("ad_warnings")).toObject();
        auto* acc_tabs = new QTabWidget;
        acc_tabs->setAccessibleName(tr("Apartados de accesibilidad"));
        auto* acc_end = new QWidget;
        auto* acc_end_form = new QFormLayout(acc_end);
        auto* acc_ev = new QWidget;
        auto* acc_ev_form = new QFormLayout(acc_ev);
        auto* acc_ads = new QWidget;
        auto* acc_ads_form = new QFormLayout(acc_ads);
        auto digits = [&](int lo, int hi, const QString& name, int value) {
            auto* f = new QLineEdit;
            f->setMaxLength(2);
            f->setAccessibleName(
                tr("%1, 2 dígitos, de %2 a %3")
                    .arg(name)
                    .arg(lo, 2, 10, QLatin1Char('0'))
                    .arg(qMin(99, hi), 2, 10, QLatin1Char('0')));
            f->setText(QStringLiteral("%1").arg(value, 2, 10, QLatin1Char('0')));
            return f;
        };
        auto digits_value = [](QLineEdit* f, int lo, int hi) {
            bool ok = false;
            int v = f->text().trimmed().toInt(&ok);
            if (!ok) v = 0;
            return qBound(lo, v, qMin(99, hi));
        };
        auto warning_mode = [&](const QString& name, const QString& value) {
            auto* c = new QComboBox;
            c->setAccessibleName(name);
            c->addItem(tr("Lector de pantalla"), QStringLiteral("reader"));
            c->addItem(tr("Pitidos"), QStringLiteral("beep"));
            c->addItem(tr("Pitidos y voz"), QStringLiteral("beep_voice"));
            c->addItem(tr("Voz"), QStringLiteral("voice"));
            const int at = c->findData(value);
            c->setCurrentIndex(at >= 0 ? at : 0);
            return c;
        };
        auto beep_spin = [&](int value) {
            auto* b = new QSpinBox;
            b->setRange(0, 100);
            b->setSuffix(tr(" %"));
            b->setAccessibleName(tr("Volumen de los pitidos de aviso"));
            b->setValue(value);
            return b;
        };
        struct Dur { QLineEdit* m; QLineEdit* s; int lo; int hi; };
        auto duration_fields = [&](QFormLayout* form, const QString& label,
                                   int value, int lo, int hi) {
            Dur d;
            d.lo = lo;
            d.hi = hi;
            d.m = digits(0, hi / 60, label + tr(", minutos"), value / 60);
            d.s = digits(0, 59, label + tr(", segundos"), value % 60);
            form->addRow(label + tr(" (minutos):"), d.m);
            form->addRow(label + tr(" (segundos):"), d.s);
            return d;
        };
        auto duration_value = [&](const Dur& d) {
            const int m = digits_value(d.m, 0, d.hi / 60);
            const int sec = digits_value(d.s, 0, 59);
            return qBound(d.lo, m * 60 + sec, d.hi);
        };
        // Fin de canción
        auto* ew_enabled = new QCheckBox(tr("Activar aviso de fin de canción"));
        ew_enabled->setChecked(ew0.value(QStringLiteral("enabled")).toBool(false));
        auto* ew_seconds = digits(1, 99, tr("Segundos antes del fin de canción"),
            qMin(99, ew0.value(QStringLiteral("seconds")).toInt(15)));
        const QString ew_legacy =
            (ew0.value(QStringLiteral("speech")).toBool(true) &&
             ew0.value(QStringLiteral("beep")).toBool(false))
                ? QStringLiteral("beep_voice")
                : ew0.value(QStringLiteral("beep")).toBool(false)
                      ? QStringLiteral("beep")
                      : QStringLiteral("reader");
        auto* ew_mode = warning_mode(tr("Modo de aviso de fin de canción"),
            ew0.value(QStringLiteral("mode")).toString(ew_legacy));
        auto* ew_beep = beep_spin(ew0.value(QStringLiteral("beep_volume")).toInt(50));
        acc_end_form->addRow(ew_enabled);
        acc_end_form->addRow(tr("Antelación:"), ew_seconds);
        acc_end_form->addRow(tr("Modo de aviso:"), ew_mode);
        acc_end_form->addRow(tr("Volumen de pitidos:"), ew_beep);
        // Próximo evento
        auto* ev_enabled = new QCheckBox(tr("Activar aviso del próximo evento programado"));
        ev_enabled->setChecked(ev0.value(QStringLiteral("enabled")).toBool(false));
        acc_ev_form->addRow(ev_enabled);
        auto* ev_mode = warning_mode(tr("Modo de aviso del próximo evento"),
            ev0.value(QStringLiteral("mode")).toString(QStringLiteral("reader")));
        acc_ev_form->addRow(tr("Modo de aviso:"), ev_mode);
        auto* ev_beep = beep_spin(ev0.value(QStringLiteral("beep_volume")).toInt(50));
        acc_ev_form->addRow(tr("Volumen de pitidos:"), ev_beep);
        const Dur ev_lead = duration_fields(acc_ev_form,
            tr("Antelación del próximo evento"),
            ev0.value(QStringLiteral("lead")).toInt(120), 1, 3600);
        const Dur ev_interval = duration_fields(acc_ev_form,
            tr("Intervalo de avisos del próximo evento"),
            ev0.value(QStringLiteral("interval")).toInt(30), 5, 600);
        auto sync_ev = [=] {
            const bool on = ev_enabled->isChecked();
            ev_lead.m->setEnabled(on);
            ev_lead.s->setEnabled(on);
            ev_interval.m->setEnabled(on);
            ev_interval.s->setEnabled(on);
        };
        QObject::connect(ev_enabled, &QCheckBox::toggled, ev_enabled,
                         [sync_ev](bool) { sync_ev(); });
        sync_ev();
        // Pautas publicitarias
        auto* ad_enabled = new QCheckBox(tr("Activar avisos de pautas publicitarias"));
        ad_enabled->setChecked(ad0.value(QStringLiteral("enabled")).toBool(false));
        acc_ads_form->addRow(ad_enabled);
        auto* ad_mode = warning_mode(tr("Modo de aviso de pautas"),
            ad0.value(QStringLiteral("mode")).toString(QStringLiteral("reader")));
        acc_ads_form->addRow(tr("Modo de aviso:"), ad_mode);
        auto* ad_beep = beep_spin(ad0.value(QStringLiteral("beep_volume")).toInt(50));
        acc_ads_form->addRow(tr("Volumen de pitidos:"), ad_beep);
        auto* ad_count = new QSpinBox;
        ad_count->setRange(1, 4);
        ad_count->setValue(ad0.value(QStringLiteral("count")).toInt(2));
        acc_ads_form->addRow(tr("Pautas por hora:"), ad_count);
        const int ad_start_def[4] = {0, 30, 15, 45};
        const QJsonArray ad_starts0 = ad0.value(QStringLiteral("starts")).toArray();
        const QJsonArray ad_durs0 = ad0.value(QStringLiteral("durations")).toArray();
        QLineEdit* ad_start[4] = {};
        QLineEdit* ad_dur[4] = {};
        for (int i = 0; i < 4; ++i) {
            auto* st = new QLineEdit(QStringLiteral("%1").arg(
                i < ad_starts0.size() ? ad_starts0.at(i).toInt() : ad_start_def[i],
                2, 10, QLatin1Char('0')));
            st->setMaxLength(2);
            st->setAccessibleName(
                tr("Minuto de inicio pauta %1, 2 dígitos, de 00 a 59").arg(i + 1));
            auto* du = digits(1, 59, tr("Duración pauta %1, minutos").arg(i + 1),
                i < ad_durs0.size() ? ad_durs0.at(i).toInt() : 4);
            acc_ads_form->addRow(tr("Minuto de inicio pauta %1:").arg(i + 1), st);
            acc_ads_form->addRow(tr("Duración pauta %1 (minutos):").arg(i + 1), du);
            ad_start[i] = st;
            ad_dur[i] = du;
        }
        const Dur ad_pre = duration_fields(acc_ads_form, tr("Preaviso de pauta"),
            ad0.value(QStringLiteral("prewarning")).toInt(60), 0, 600);
        const Dur ad_interval = duration_fields(acc_ads_form,
            tr("Intervalo de avisos de pauta"),
            ad0.value(QStringLiteral("interval")).toInt(30), 5, 600);
        auto sync_ads = [=] {
            const bool on = ad_enabled->isChecked();
            ad_count->setEnabled(on);
            for (int i = 0; i < 4; ++i) {
                const bool row_on = on && i < ad_count->value();
                ad_start[i]->setEnabled(row_on);
                ad_dur[i]->setEnabled(row_on);
            }
            ad_pre.m->setEnabled(on);
            ad_pre.s->setEnabled(on);
            ad_interval.m->setEnabled(on);
            ad_interval.s->setEnabled(on);
        };
        QObject::connect(ad_enabled, &QCheckBox::toggled, ad_enabled,
                         [sync_ads](bool) { sync_ads(); });
        QObject::connect(ad_count, &QSpinBox::valueChanged, ad_count,
                         [sync_ads](int) { sync_ads(); });
        sync_ads();
        acc_tabs->addTab(acc_end, tr("Fin de canción"));
        acc_tabs->addTab(acc_ev, tr("Próximo evento"));
        acc_tabs->addTab(acc_ads, tr("Pautas publicitarias"));
        tabs->addTab(acc_tabs, tr("Accesibilidad"));

        // Fundidos y AutoIntros.
        const QJsonObject fd0 = cfg1.value(QStringLiteral("fades")).toObject();
        const QJsonObject ai0 = cfg1.value(QStringLiteral("autointros")).toObject();
        auto* fd_tab = new QWidget;
        auto* fd_form = new QFormLayout(fd_tab);
        auto* fd_enabled = new QCheckBox(tr("Activar Fundidos"));
        fd_enabled->setChecked(fd0.value(QStringLiteral("enabled")).toBool(false));
        fd_form->addRow(fd_enabled);
        auto fade_spin = [&](const QString& key, const QString& label, double def) {
            auto* d = new QDoubleSpinBox;
            d->setRange(0, 30);
            d->setDecimals(2);
            d->setSingleStep(0.1);
            d->setValue(fd0.value(key).toDouble(def));
            d->setAccessibleName(label);
            fd_form->addRow(label, d);
            return d;
        };
        auto* fd_in = fade_spin(QStringLiteral("in"), tr("Fundido de entrada (segundos)"), 2.0);
        auto* fd_out = fade_spin(QStringLiteral("out"), tr("Fundido de salida (segundos)"), 3.0);
        auto* fd_overlap = fade_spin(QStringLiteral("overlap"), tr("Solapamiento (segundos)"), 3.0);
        auto* fd_curve = new QComboBox;
        fd_curve->setAccessibleName(tr("Tipo de curva de fundido"));
        fd_curve->addItem(tr("Lineal"), QStringLiteral("linear"));
        fd_curve->addItem(tr("Potencia constante"), QStringLiteral("power"));
        fd_curve->addItem(tr("Logarítmica"), QStringLiteral("log"));
        fd_curve->addItem(tr("Curva S"), QStringLiteral("smooth"));
        fd_curve->addItem(tr("Caída rápida"), QStringLiteral("fast"));
        {
            const int at = fd_curve->findData(
                fd0.value(QStringLiteral("curve")).toString(QStringLiteral("fast")));
            fd_curve->setCurrentIndex(at >= 0 ? at : 0);
        }
        fd_form->addRow(tr("Tipo de curva de fundido"), fd_curve);
        auto* fd_trim = new QCheckBox(tr("Omitir silencios al principio y al final de las pistas"));
        fd_trim->setChecked(fd0.value(QStringLiteral("trim_silence")).toBool(true));
        fd_form->addRow(fd_trim);
        auto* fd_db = new QSpinBox;
        fd_db->setRange(-80, -20);
        fd_db->setValue(fd0.value(QStringLiteral("silence_db")).toInt(-50));
        fd_db->setAccessibleName(tr("Umbral de silencio en dBFS"));
        fd_db->setSuffix(tr(" dBFS"));
        fd_form->addRow(tr("Umbral de silencio"), fd_db);
        auto* fd_stop = new QCheckBox(tr("Fundido al parar la pista a mano"));
        fd_stop->setChecked(fd0.value(QStringLiteral("fade_on_stop")).toBool(false));
        fd_stop->setAccessibleName(
            tr("Fundido al parar la pista a mano: al detener la reproducción "
               "manualmente, la pista baja con el fundido de salida en vez "
               "de cortar en seco"));
        fd_form->addRow(fd_stop);
        // Fundidos personalizados por carpetas, como el diálogo de la app
        // actual: nombre, carpeta, recursividad, activación, exclusión del
        // recorte de silencios, tiempos y tipo.
        QJsonArray fd_rules_working =
            cfg1.value(QStringLiteral("folder_fades")).toArray();
        auto* fd_folders = new QPushButton(tr("Fundidos personalizados por carpetas..."));
        fd_folders->setAccessibleName(tr("Fundidos personalizados por carpetas..."));
        QObject::connect(fd_folders, &QPushButton::clicked, &dialog,
                         [this, &dialog, &fd_rules_working] {
            QDialog mgr(&dialog);
            mgr.setWindowTitle(QObject::tr("Fundidos personalizados por carpetas"));
            auto* ml = new QVBoxLayout(&mgr);
            auto* rules_list = new QListWidget(&mgr);
            rules_list->setAccessibleName(QObject::tr("Reglas de fundido por carpeta"));
            auto rule_label = [](const QJsonObject& r) {
                return QStringLiteral("%1 — %2 (%3)")
                    .arg(r.value(QStringLiteral("name")).toString(),
                         r.value(QStringLiteral("folder")).toString(),
                         r.value(QStringLiteral("type"))
                             .toString(QStringLiteral("Música")));
            };
            auto refresh = [&] {
                rules_list->clear();
                for (const QJsonValue& v : fd_rules_working) {
                    rules_list->addItem(rule_label(v.toObject()));
                }
            };
            refresh();
            auto edit_rule = [&](QJsonObject rule, int row) {
                QDialog ed(&mgr);
                ed.setWindowTitle(row < 0 ? QObject::tr("Añadir carpeta")
                                          : QObject::tr("Editar carpeta"));
                auto* ef = new QFormLayout(&ed);
                auto* name = new QLineEdit(
                    rule.value(QStringLiteral("name")).toString(), &ed);
                name->setAccessibleName(QObject::tr("Nombre de la regla"));
                ef->addRow(QObject::tr("Nombre:"), name);
                auto* folder = new QLineEdit(
                    rule.value(QStringLiteral("folder")).toString(), &ed);
                folder->setAccessibleName(QObject::tr("Carpeta"));
                auto* browse = new QPushButton(QObject::tr("Examinar..."), &ed);
                auto* frow = new QWidget(&ed);
                auto* fh = new QHBoxLayout(frow);
                fh->setContentsMargins(0, 0, 0, 0);
                fh->addWidget(folder);
                fh->addWidget(browse);
                ef->addRow(QObject::tr("Carpeta:"), frow);
                QObject::connect(browse, &QPushButton::clicked, &ed, [&] {
                    const QString dir = QFileDialog::getExistingDirectory(
                        &ed, QObject::tr("Carpeta de la regla"), folder->text());
                    if (!dir.isEmpty()) folder->setText(dir);
                });
                auto* recursive = new QCheckBox(
                    QObject::tr("Incluir subcarpetas"), &ed);
                recursive->setChecked(
                    rule.value(QStringLiteral("recursive")).toBool(true));
                ef->addRow(recursive);
                auto* enabled = new QCheckBox(
                    QObject::tr("Fundidos activados en esta carpeta"), &ed);
                enabled->setChecked(
                    rule.value(QStringLiteral("enabled")).toBool(true));
                ef->addRow(enabled);
                auto* exclude = new QCheckBox(
                    QObject::tr("No recortar silencios en esta carpeta"), &ed);
                exclude->setChecked(
                    rule.value(QStringLiteral("exclude_silence")).toBool(false));
                ef->addRow(exclude);
                auto make_spin = [&](const QString& key, const QString& label,
                                     double def) {
                    auto* d = new QDoubleSpinBox(&ed);
                    d->setRange(0, 30);
                    d->setDecimals(2);
                    d->setSingleStep(0.1);
                    d->setValue(rule.value(key).toDouble(def));
                    d->setAccessibleName(label);
                    ef->addRow(label, d);
                    return d;
                };
                auto* in_s = make_spin(QStringLiteral("in"),
                    QObject::tr("Fundido de entrada (segundos)"), 2.0);
                auto* out_s = make_spin(QStringLiteral("out"),
                    QObject::tr("Fundido de salida (segundos)"), 3.0);
                auto* overlap = make_spin(QStringLiteral("overlap"),
                    QObject::tr("Solapamiento (segundos)"), 3.0);
                auto* type = new QComboBox(&ed);
                type->addItems({QObject::tr("Música"), QObject::tr("Indicativo"), QObject::tr("Promo"),
                                QObject::tr("Publicidad"), QObject::tr("Otros contenidos")});
                type->setCurrentText(
                    rule.value(QStringLiteral("type"))
                        .toString(QStringLiteral("Música")));
                type->setAccessibleName(QObject::tr("Tipo de contenido"));
                ef->addRow(QObject::tr("Tipo:"), type);
                auto* bb = new QDialogButtonBox(
                    QDialogButtonBox::Save | QDialogButtonBox::Cancel, &ed);
                bb->button(QDialogButtonBox::Save)->setText(QObject::tr("Guardar"));
                bb->button(QDialogButtonBox::Cancel)->setText(QObject::tr("Cancelar"));
                QObject::connect(bb, &QDialogButtonBox::rejected,
                                 &ed, &QDialog::reject);
                QObject::connect(bb, &QDialogButtonBox::accepted, &ed, [&] {
                    if (folder->text().trimmed().isEmpty()) {
                        QMessageBox::warning(&ed, QObject::tr("Falta la carpeta"),
                            QObject::tr("Elige la carpeta de la regla."));
                        return;
                    }
                    // No dos reglas para la misma carpeta, como la app.
                    const QString norm = norm_folder(folder->text());
                    for (int i = 0; i < fd_rules_working.size(); ++i) {
                        if (i == row) continue;
                        if (norm_folder(fd_rules_working.at(i).toObject()
                                .value(QStringLiteral("folder")).toString()) ==
                            norm) {
                            QMessageBox::warning(&ed, QObject::tr("Carpeta repetida"),
                                QObject::tr("Ya hay una regla para esa carpeta."));
                            return;
                        }
                    }
                    QJsonObject out = rule;
                    out[QStringLiteral("name")] = name->text().trimmed();
                    out[QStringLiteral("folder")] = folder->text().trimmed();
                    out[QStringLiteral("recursive")] = recursive->isChecked();
                    out[QStringLiteral("enabled")] = enabled->isChecked();
                    out[QStringLiteral("exclude_silence")] = exclude->isChecked();
                    out[QStringLiteral("in")] = in_s->value();
                    out[QStringLiteral("out")] = out_s->value();
                    out[QStringLiteral("overlap")] = overlap->value();
                    out[QStringLiteral("type")] = type->currentText();
                    if (row < 0) {
                        fd_rules_working.append(out);
                    } else {
                        fd_rules_working[row] = out;
                    }
                    ed.accept();
                });
                ef->addRow(bb);
                ed.exec();
            };
            auto* add_btn = new QPushButton(QObject::tr("Añadir..."), &mgr);
            auto* edit_btn = new QPushButton(QObject::tr("Editar..."), &mgr);
            auto* remove_btn = new QPushButton(QObject::tr("Quitar"), &mgr);
            auto* brow = new QHBoxLayout;
            brow->addWidget(add_btn);
            brow->addWidget(edit_btn);
            brow->addWidget(remove_btn);
            ml->addWidget(rules_list);
            ml->addLayout(brow);
            QObject::connect(add_btn, &QPushButton::clicked, &mgr, [&] {
                edit_rule(QJsonObject(), -1);
                refresh();
            });
            QObject::connect(edit_btn, &QPushButton::clicked, &mgr, [&] {
                const int row = rules_list->currentRow();
                if (row < 0 || row >= fd_rules_working.size()) return;
                edit_rule(fd_rules_working.at(row).toObject(), row);
                refresh();
            });
            QObject::connect(remove_btn, &QPushButton::clicked, &mgr, [&] {
                const int row = rules_list->currentRow();
                if (row < 0 || row >= fd_rules_working.size()) return;
                fd_rules_working.removeAt(row);
                refresh();
            });
            auto* mbb = new QDialogButtonBox(QDialogButtonBox::Close, &mgr);
            mbb->button(QDialogButtonBox::Close)->setText(QObject::tr("Cerrar"));
            QObject::connect(mbb, &QDialogButtonBox::rejected,
                             &mgr, &QDialog::reject);
            ml->addWidget(mbb);
            mgr.resize(560, 420);
            mgr.exec();
        });
        fd_form->addRow(fd_folders);
        tabs->addTab(fd_tab, tr("Fundidos"));
        auto* ai_tab = new QWidget;
        auto* ai_form = new QFormLayout(ai_tab);
        auto* ai_enabled = new QCheckBox(tr("Activar AutoIntros"));
        ai_enabled->setChecked(ai0.value(QStringLiteral("enabled")).toBool(false));
        ai_form->addRow(ai_enabled);
        QJsonArray ai_rules_working =
            ai0.value(QStringLiteral("rules")).toArray();
        auto* ai_manage = new QPushButton(tr("Gestionar AutoIntros..."));
        ai_manage->setAccessibleName(tr("Gestionar AutoIntros..."));
        QObject::connect(ai_manage, &QPushButton::clicked, &dialog,
                         [&dialog, &ai_rules_working] {
            SrbAutoIntroDialog dlg(&dialog, ai_rules_working);
            if (dlg.exec() == QDialog::Accepted) {
                ai_rules_working = dlg.value();
            }
        });
        ai_form->addRow(ai_manage);
        tabs->addTab(ai_tab, tr("AutoIntros"));

        // Presentador automático: locutores y pisadores automáticos, como
        // las pestañas de Locuciones de la app actual.
        const QJsonObject pres0 =
            cfg1.value(QStringLiteral("presenters")).toObject();
        QJsonArray pres_rules_working =
            pres0.value(QStringLiteral("rules")).toArray();
        QJsonArray pres_pisadores_working =
            pres0.value(QStringLiteral("pisadores")).toArray();
        auto* pres_tab = new QWidget;
        auto* pres_form = new QFormLayout(pres_tab);
        auto* pres_manage = new QPushButton(tr("Gestionar locutores..."));
        pres_manage->setAccessibleName(
            tr("Gestionar locutores del Presentador automático"));
        QObject::connect(pres_manage, &QPushButton::clicked, &dialog,
                         [&dialog, &pres_rules_working] {
            SrbPresenterManagerDialog dlg(&dialog, pres_rules_working);
            if (dlg.exec() == QDialog::Accepted) {
                pres_rules_working = dlg.value();
            }
        });
        pres_form->addRow(pres_manage);
        auto* pres_pis = new QPushButton(tr("Gestionar pisadores automáticos..."));
        pres_pis->setAccessibleName(tr("Gestionar pisadores automáticos"));
        QObject::connect(pres_pis, &QPushButton::clicked, &dialog,
                         [&dialog, &pres_pisadores_working] {
            SrbAutoPisadoresDialog dlg(&dialog, pres_pisadores_working);
            if (dlg.exec() == QDialog::Accepted) {
                pres_pisadores_working = dlg.value();
            }
        });
        pres_form->addRow(pres_pis);
        tabs->addTab(pres_tab, tr("Presentador"));

        // Sistema (tres apartados) y Plugins VST vacío.
        const QJsonObject sy0 = cfg1.value(QStringLiteral("system")).toObject();
        auto* sys_tabs = new QTabWidget;
        sys_tabs->setAccessibleName(tr("Apartados de Sistema"));
        auto* sys_start = new QWidget;
        auto* sys_form = new QFormLayout(sys_start);
        auto* sys_autostart = new QCheckBox(tr("Iniciar automáticamente con Windows"));
        sys_autostart->setChecked(sy0.value(QStringLiteral("autostart")).toBool(false));
        // El registro de Windows lo gestiona la app actual; aquí solo se
        // muestra el estado guardado.
        sys_autostart->setEnabled(false);
        sys_form->addRow(sys_autostart);
        auto* sys_hidden = new QCheckBox(tr("Iniciar el programa oculto"));
        sys_hidden->setChecked(sy0.value(QStringLiteral("start_hidden")).toBool(false));
        sys_hidden->setAccessibleDescription(
            tr("Usa Control, Mayúsculas y H o abre el mismo acceso directo para mostrarlo."));
#ifdef Q_OS_WIN
        sys_hidden->setEnabled(true);
#else
        sys_hidden->setEnabled(false);
#endif
        sys_form->addRow(sys_hidden);
        auto* sys_autoplay = new QCheckBox(
            tr("Iniciar automáticamente la lista principal al abrir el programa"));
        sys_autoplay->setChecked(sy0.value(QStringLiteral("playlist_autoplay")).toBool(false));
        sys_autoplay->setAccessibleName(sys_autoplay->text());
        auto* sys_dev = new QCheckBox(tr("Activar canal de desarrollo (usuarios avanzados)"));
        sys_dev->setChecked(sy0.value(QStringLiteral("development_updates")).toBool(false));
        sys_dev->setAccessibleDescription(
            tr("Recibir versiones experimentales que pueden contener errores"));
        sys_form->addRow(sys_dev);
        sys_form->addRow(new QLabel(tr("Búsqueda automática de actualizaciones cada 24 horas.")));
        auto* backup_btn = new QPushButton(tr("Crear copia de seguridad..."));
        auto* restore_btn = new QPushButton(tr("Restaurar copia de seguridad..."));
        for (QPushButton* b : {backup_btn, restore_btn}) {
            b->setAccessibleName(b->text());
            QObject::connect(b, &QPushButton::clicked, &dialog, [&] {
                QMessageBox::information(&dialog, tr("Copia de seguridad"),
                    tr("Las copias de seguridad aún no están disponibles en "
                       "la nueva interfaz."));
            });
            sys_form->addRow(b);
        }
        auto* sys_players = new QWidget;
        auto* players_form = new QFormLayout(sys_players);
        players_form->addRow(sys_autoplay);
        auto* sys_seek = new QComboBox;
        for (int sec = 1; sec <= 30; ++sec) {
            sys_seek->addItem(sec == 1 ? tr("1 segundo") : tr("%1 segundos").arg(sec), sec);
        }
        sys_seek->setAccessibleName(tr("Salto de Control+AvPág y Control+RePág"));
        {
            const int cur = qBound(1, sy0.value(QStringLiteral("seek_seconds")).toInt(5), 30);
            sys_seek->setCurrentIndex(sys_seek->findData(cur));
        }
        players_form->addRow(
            tr("Salto de adelantar y retroceder (Ctrl+AvPág / Ctrl+RePág):"), sys_seek);
        auto* sys_perf = new QWidget;
        auto* perf_form = new QFormLayout(sys_perf);
        auto* perf_buffer = new QComboBox;
        perf_buffer->setAccessibleName(tr("Búfer de reproducción local"));
        for (int ms : {50, 75, 100, 150, 200, 250, 500, 1000, 2000}) {
            perf_buffer->addItem(tr("%1 milisegundos").arg(ms), ms);
        }
        {
            const int saved_ms = audio0.value(QStringLiteral("audio_buffer_ms")).toInt(100);
            const int at = perf_buffer->findData(saved_ms == 25 ? 50 : saved_ms);
            perf_buffer->setCurrentIndex(at >= 0 ? at : perf_buffer->findData(100));
        }
        auto* perf_profile = new QComboBox;
        perf_profile->addItem(tr("Bajo consumo"), QStringLiteral("low"));
        perf_profile->addItem(tr("Equilibrado"), QStringLiteral("balanced"));
        perf_profile->addItem(tr("Alto consumo"), QStringLiteral("high"));
        perf_profile->addItem(tr("Agresivo"), QStringLiteral("aggressive"));
        {
            const int at = perf_profile->findData(
                audio0.value(QStringLiteral("performance_profile")).toString(QStringLiteral("balanced")));
            perf_profile->setCurrentIndex(at >= 0 ? at : 1);
        }
        QObject::connect(perf_profile, &QComboBox::currentIndexChanged, perf_buffer,
                         [perf_profile, perf_buffer](int) {
            const QString k = perf_profile->currentData().toString();
            const int ms = k == QStringLiteral("low") ? 200 : k == QStringLiteral("high") ? 100
                          : k == QStringLiteral("aggressive") ? 50 : 150;
            perf_buffer->setCurrentIndex(perf_buffer->findData(ms));
        });
        perf_form->addRow(tr("Perfil de rendimiento:"), perf_profile);
        perf_form->addRow(tr("Búfer de reproducción local:"), perf_buffer);
        auto* perf_mmcss = new QCheckBox(tr("Activar prioridad multimedia en Windows"));
        perf_mmcss->setChecked(audio0.value(QStringLiteral("audio_mmcss_enabled")).toBool(true));
        perf_form->addRow(perf_mmcss);
        sys_tabs->addTab(sys_start, tr("Opciones de inicio y actualización"));
        sys_tabs->addTab(sys_players, tr("Reproductores"));
        sys_tabs->addTab(sys_perf, tr("Rendimiento y estabilidad"));
        const QJsonObject vst0 = cfg1.value(QStringLiteral("vst")).toObject();
        auto* vst_plugins = new QJsonArray(vst0.value(QStringLiteral("plugins")).toArray());
        QObject::connect(&dialog, &QObject::destroyed, [vst_plugins] { delete vst_plugins; });
        auto* vst_tabs = new QTabWidget;
        vst_tabs->setAccessibleName(tr("Apartados de plugins VST"));
        vst_tabs->addTab(make_vst_plugins_page(&dialog, vst_plugins), tr("Plugins"));
        auto* vst_bridge = new QWidget;
        auto* vst_form = new QFormLayout(vst_bridge);
        auto* vst_enabled = new QCheckBox(tr("Activar VST experimental en emisión y grabación"));
        vst_enabled->setChecked(vst0.value(QStringLiteral("enabled")).toBool(false));
        vst_form->addRow(vst_enabled);
        auto* vst_in = new QSpinBox;
        auto* vst_out = new QSpinBox;
        vst_in->setRange(-24, 18);
        vst_out->setRange(-24, 18);
        vst_in->setSuffix(QStringLiteral(" dB"));
        vst_out->setSuffix(QStringLiteral(" dB"));
        vst_in->setValue(vst0.value(QStringLiteral("input_db")).toInt(0));
        vst_out->setValue(vst0.value(QStringLiteral("output_db")).toInt(0));
        vst_in->setAccessibleName(tr("Ganancia de entrada VST"));
        vst_out->setAccessibleName(tr("Ganancia de salida VST"));
        vst_form->addRow(tr("Ganancia de entrada VST"), vst_in);
        vst_form->addRow(tr("Ganancia de salida VST"), vst_out);
        auto* vst_note = new QLabel(tr(
            "Los parámetros de cada plugin, el estado real y los medidores de picos se ven en la aplicación actual. Las salidas físicas tienen una casilla VST independiente en Audio, Salidas, Enrrutado."));
        vst_note->setWordWrap(true);
        vst_form->addRow(vst_note);
        vst_tabs->addTab(vst_bridge, tr("Puente VST"));
        sys_tabs->addTab(vst_tabs, tr("Plugins VST"));
        tabs->addTab(sys_tabs, tr("Sistema"));
        // Registros: qué se anota en error.log. Los errores siempre se anotan.
        auto* logs_tab = new QWidget;
        auto* logs_form = new QFormLayout(logs_tab);
        const QJsonObject log0 = sy0.value(QStringLiteral("log_categories")).toObject();
        QList<QPair<QString, QCheckBox*>> log_checks;
        auto* logs_all = new QPushButton(tr("Marcar todos los registros"));
        auto* logs_none = new QPushButton(tr("Desmarcar todos los registros"));
        logs_form->addRow(logs_all);
        logs_form->addRow(logs_none);
        const QPair<QString, QString> log_cats[] = {
            {QStringLiteral("audio"), tr("Audio y motor")},
            {QStringLiteral("eventos"), tr("Eventos y planificador")},
            {QStringLiteral("encoders"), tr("Encoders y emisión")},
            {QStringLiteral("remoto"), tr("Remoto")},
            {QStringLiteral("vst"), tr("Plugins VST")},
            {QStringLiteral("reproductores"), tr("Reproductores y listas")}};
        for (const auto& cat : log_cats) {
            auto* cb = new QCheckBox(tr("Anotar: %1").arg(cat.second));
            cb->setChecked(log0.value(cat.first).toBool(true));
            logs_form->addRow(cb);
            log_checks.append({cat.first, cb});
        }
        logs_form->addRow(new QLabel(
            tr("Los errores internos siempre se anotan, aunque desmarque todo.")));
        QObject::connect(logs_all, &QPushButton::clicked, &dialog, [log_checks] {
            for (const auto& p : log_checks) p.second->setChecked(true);
        });
        QObject::connect(logs_none, &QPushButton::clicked, &dialog, [log_checks] {
            for (const auto& p : log_checks) p.second->setChecked(false);
        });
        // Registros y Accesibilidad son subpestañas de Sistema (antes de Plugins VST).
        {
            const int vst_i = sys_tabs->count() - 1;
            sys_tabs->insertTab(vst_i, logs_tab, tr("Registros"));
            tabs->removeTab(tabs->indexOf(acc_tabs));
            sys_tabs->insertTab(vst_i + 1, acc_tabs, tr("Accesibilidad"));
        }
        // Sistema primero.
        tabs->tabBar()->moveTab(tabs->indexOf(sys_tabs), 0);
        tabs->setCurrentIndex(0);



        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
        buttons->button(QDialogButtonBox::Ok)->setText(tr("Aceptar"));
        buttons->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog,
                         &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog,
                         &QDialog::reject);
        layout->addWidget(buttons);
        dialog.resize(560, 620);
        if (dialog.exec() != QDialog::Accepted) return;

        QJsonObject audio = audio0;
        QJsonObject volumes = volumes0;
        QJsonObject mute = mute0;
        for (int i = 0; i < 4; ++i) {
            audio[keys[i] + QStringLiteral("_enabled")] =
                out[i].enabled->isChecked();
            audio[keys[i] + QStringLiteral("_device_id")] =
                out[i].device->currentData().toInt();
            volumes[keys[i]] = out[i].volume->value();
            if (out[i].mute) mute[keys[i]] = out[i].mute->isChecked();
        }
        volumes[QStringLiteral("preview")] = preview_volume->value();
        audio[QStringLiteral("output_volumes")] = volumes;
        QJsonObject routes = routes0;
        QJsonObject effects = effects0;
        for (int i = 0; i < 4; ++i) {
            QJsonObject r = routes.value(keys[i]).toObject();
            for (int kind = 0; kind < 2; ++kind) {
                const QString kind_key =
                    kind == 0 ? QStringLiteral("mic") : QStringLiteral("line");
                for (int n = 1; n <= kInputsPerBank; ++n) {
                    r[QStringLiteral("%1_%2").arg(kind_key).arg(n)] =
                        route_checks[i][input_slot(kind, n)]->isChecked();
                }
            }
            routes[keys[i]] = r;
            QJsonObject e = effects.value(keys[i]).toObject();
            for (int f = 0; f < 3; ++f) {
                e[fx_keys[f]] = effect_checks[i][f]->isChecked();
            }
            effects[keys[i]] = e;
        }
        audio[QStringLiteral("output_routes")] = routes;
        audio[QStringLiteral("output_effects")] = effects;
        audio[QStringLiteral("ducking_attenuation_pct")] = duck_pct->value();
        for (const auto& ds : duck_spins) {
            audio[ds.first] = ds.second->value();
        }
        audio[QStringLiteral("ducking_voice_enabled")] =
            duck_voice->isChecked();
        QJsonArray duck_sources;
        for (const auto& sc : duck_source_checks) {
            if (sc.second->isChecked()) duck_sources.append(sc.first);
        }
        audio[QStringLiteral("ducking_voice_sources")] = duck_sources;
        {
            QJsonObject mics = mics0;
            QJsonObject lines = lines0;
            for (int kind = 0; kind < 2; ++kind) {
                QJsonObject& target = kind == 0 ? mics : lines;
                for (int n = 1; n <= kInputsPerBank; ++n) {
                    const InputCtl& c = in_ctl[kind][n - 1];
                    QJsonObject o = target.value(QString::number(n)).toObject();
                    o[QStringLiteral("device_id")] = c.device->currentData().toInt();
                    o[QStringLiteral("volume")] = c.volume->value();
                    o[QStringLiteral("use_dsp")] = c.dsp->isChecked();
                    o[QStringLiteral("send_encoder")] = c.send->isChecked();
                    o[QStringLiteral("preamp_db")] = c.preamp->value();
                    target[QString::number(n)] = o;
                }
            }
            audio[QStringLiteral("mics")] = mics;
            audio[QStringLiteral("lines")] = lines;
        }
        audio[QStringLiteral("mute_on_mic")] = mute;
        audio[QStringLiteral("preview_enabled")] =
            preview_enabled->isChecked();
        audio[QStringLiteral("preview_device_id")] =
            preview_device->currentData().toInt();
        QJsonObject recorder = rec0;
        recorder[QStringLiteral("output_dir")] = rec_dir->text().trimmed();
        recorder[QStringLiteral("format")] = rec_format->currentText();
        if (rec_bitrate->currentData().isValid()) {
            recorder[QStringLiteral("bitrate")] = rec_bitrate->currentData().toInt();
        }
        recorder[QStringLiteral("use_vst")] = rec_vst->isChecked();
        recorder[QStringLiteral("split_enabled")] = rec_split->isChecked();
        recorder[QStringLiteral("split_interval_minutes")] = rec_mins->value();
        QJsonObject ta = ta0;
        ta[QStringLiteral("folder")] = ta_dir->text().trimmed();
        ta[QStringLiteral("format")] = ta_format->currentData().toInt();
        ta[QStringLiteral("manual_folder")] = ta_manual->text().trimmed();
        QJsonArray minutes_json;
        for (int m : auto_minutes) minutes_json.append(m);
        ta[QStringLiteral("minutes")] = minutes_json;
        if (hourly_exclusions != ta0.value(QStringLiteral("exclusions")).toArray())
            ta[QStringLiteral("exclusions")] = hourly_exclusions;
        ta[QStringLiteral("enabled")] = ta_enabled->isChecked();
        QJsonObject tfades = tfades0;
        tfades[QStringLiteral("curve")] = QStringLiteral("linear");
        tfades[QStringLiteral("enabled")] = true;
        tfades[QStringLiteral("in")] = ta_fade_in->value();
        tfades[QStringLiteral("out")] = ta_fade_out->value();
        tfades[QStringLiteral("overlap")] = ta_advance->value();
        ta[QStringLiteral("fades")] = tfades;
        QJsonObject toks = toks0;
        if (toks_exclusions != toks0.value(QStringLiteral("exclusions")).toArray())
            toks[QStringLiteral("exclusions")] = toks_exclusions;
        // half y hour: ocultos; se conservan los valores guardados (vienen de toks0).
        toks.remove(QStringLiteral("file"));
        toks[QStringLiteral("generated")] = 1;
        toks[QStringLiteral("enabled")] = toks_enabled->isChecked();
        if (toks_enabled->isChecked() &&
            !toks.value(QStringLiteral("half")).toBool(true) &&
            !toks.value(QStringLiteral("hour")).toBool(true)) {
            toks[QStringLiteral("half")] = true;
            toks[QStringLiteral("hour")] = true;
        }
        toks.remove(QStringLiteral("pips_freq"));
        toks.remove(QStringLiteral("pips_ms"));
        toks[QStringLiteral("volume")] = toks_volume_value;
        toks[QStringLiteral("fade_stop")] = toks_fade_stop->isChecked();
        toks[QStringLiteral("previous_fade_duration")] = toks_prev->value();
        QJsonObject tkfades = tkfades0;
        tkfades[QStringLiteral("in")] = tk_fade_in->value();
        tkfades[QStringLiteral("out")] = tk_fade_out->value();
        toks[QStringLiteral("fades")] = tkfades;
        ta[QStringLiteral("toks")] = toks;
        audio[QStringLiteral("audio_buffer_ms")] = perf_buffer->currentData().toInt();
        audio[QStringLiteral("local_latency_v2")] = true;
        audio[QStringLiteral("performance_profile")] = perf_profile->currentData().toString();
        audio[QStringLiteral("audio_mmcss_enabled")] = perf_mmcss->isChecked();
        QJsonObject end_warning = ew0;
        end_warning[QStringLiteral("beep_volume")] = ew_beep->value();
        end_warning[QStringLiteral("enabled")] = ew_enabled->isChecked();
        end_warning[QStringLiteral("seconds")] = digits_value(ew_seconds, 1, 99);
        const QString ew_m = ew_mode->currentData().toString();
        end_warning[QStringLiteral("mode")] = ew_m;
        end_warning[QStringLiteral("speech")] = ew_m != QStringLiteral("beep");
        end_warning[QStringLiteral("beep")] =
            ew_m == QStringLiteral("beep") || ew_m == QStringLiteral("beep_voice");
        QJsonObject event_warning = ev0;
        event_warning[QStringLiteral("beep_volume")] = ev_beep->value();
        event_warning[QStringLiteral("mode")] = ev_mode->currentData().toString();
        event_warning[QStringLiteral("enabled")] = ev_enabled->isChecked();
        event_warning[QStringLiteral("lead")] = duration_value(ev_lead);
        event_warning[QStringLiteral("interval")] = duration_value(ev_interval);
        QJsonObject ad_warnings = ad0;
        ad_warnings[QStringLiteral("beep_volume")] = ad_beep->value();
        ad_warnings[QStringLiteral("mode")] = ad_mode->currentData().toString();
        ad_warnings[QStringLiteral("enabled")] = ad_enabled->isChecked();
        ad_warnings[QStringLiteral("count")] = ad_count->value();
        QJsonArray starts_out, durs_out;
        for (int i = 0; i < 4; ++i) {
            starts_out.append(digits_value(ad_start[i], 0, 59));
            durs_out.append(digits_value(ad_dur[i], 1, 59));
        }
        ad_warnings[QStringLiteral("starts")] = starts_out;
        ad_warnings[QStringLiteral("durations")] = durs_out;
        ad_warnings[QStringLiteral("prewarning")] = duration_value(ad_pre);
        ad_warnings[QStringLiteral("interval")] = duration_value(ad_interval);
        QJsonObject fades = fd0;
        fades[QStringLiteral("enabled")] = fd_enabled->isChecked();
        fades[QStringLiteral("in")] = fd_in->value();
        fades[QStringLiteral("out")] = fd_out->value();
        fades[QStringLiteral("overlap")] = fd_overlap->value();
        fades[QStringLiteral("curve")] = fd_curve->currentData().toString();
        fades[QStringLiteral("trim_silence")] = fd_trim->isChecked();
        fades[QStringLiteral("silence_db")] = fd_db->value();
        fades[QStringLiteral("fade_on_stop")] = fd_stop->isChecked();
        QJsonObject autointros = ai0;
        autointros[QStringLiteral("enabled")] = ai_enabled->isChecked();
        autointros[QStringLiteral("rules")] = ai_rules_working;
        QJsonObject presenters = pres0;
        presenters[QStringLiteral("rules")] = pres_rules_working;
        presenters[QStringLiteral("pisadores")] = pres_pisadores_working;
        QJsonObject system = sy0;
        system.remove(QStringLiteral("hide_shortcut"));
        system.remove(QStringLiteral("start_minimized"));
        system.remove(QStringLiteral("tray"));
        system.remove(QStringLiteral("tray_on_close"));
        if (sys_hidden->isEnabled()) system[QStringLiteral("start_hidden")] = sys_hidden->isChecked();
        system[QStringLiteral("playlist_autoplay")] = sys_autoplay->isChecked();
        system[QStringLiteral("seek_seconds")] = sys_seek->currentData().toInt();
        system[QStringLiteral("development_updates")] = sys_dev->isChecked();
        system.remove(QStringLiteral("update_interval"));
        QJsonObject clock_chain;
        clock_chain[QStringLiteral("send")] = clk_send->isChecked();
        clock_chain[QStringLiteral("follow")] = clk_follow->isChecked();
        clock_chain[QStringLiteral("source")] =
            clk_source->currentData().isValid()
                ? clk_source->currentData().toInt()
                : -1;
        system[QStringLiteral("clock_chain")] = clock_chain;
        // DNS dinámico: conserva el estado en vivo (última IP, último
        // estado) de los proveedores que siguen existiendo.
        {
            const QJsonArray live =
                config_object().value(QStringLiteral("ddns")).toObject()
                    .value(QStringLiteral("providers")).toArray();
            for (int i = 0; i < ddns_working.size(); ++i) {
                QJsonObject p = ddns_working[i].toObject();
                const int pid = p.value(QStringLiteral("id")).toInt(-1);
                for (const QJsonValue& lv : live) {
                    const QJsonObject l = lv.toObject();
                    if (l.value(QStringLiteral("id")).toInt(-2) == pid) {
                        p[QStringLiteral("last_ip")] =
                            l.value(QStringLiteral("last_ip"));
                        p[QStringLiteral("last_ok")] =
                            l.value(QStringLiteral("last_ok"));
                        p[QStringLiteral("last_status")] =
                            l.value(QStringLiteral("last_status"));
                        break;
                    }
                }
                ddns_working[i] = p;
            }
        }
        QJsonObject ddns_sec;
        ddns_sec[QStringLiteral("providers")] = ddns_working;
        {
            QJsonObject logcats;
            for (const auto& p : log_checks) {
                logcats[p.first] = p.second->isChecked();
            }
            system[QStringLiteral("log_categories")] = logcats;
        }
        QJsonObject vst = vst0;
        vst[QStringLiteral("enabled")] = vst_enabled->isChecked();
        vst[QStringLiteral("plugins")] = *vst_plugins;
        vst[QStringLiteral("input_db")] = vst_in->value();
        vst[QStringLiteral("output_db")] = vst_out->value();
        QJsonObject sections;
        sections[QStringLiteral("vst")] = vst;
        sections[QStringLiteral("audio")] = audio;
        sections[QStringLiteral("recorder")] = recorder;
        sections[QStringLiteral("time_announcement")] = ta;
        sections[QStringLiteral("end_warning")] = end_warning;
        sections[QStringLiteral("event_warning")] = event_warning;
        sections[QStringLiteral("ad_warnings")] = ad_warnings;
        sections[QStringLiteral("fades")] = fades;
        sections[QStringLiteral("folder_fades")] = fd_rules_working;
        sections[QStringLiteral("autointros")] = autointros;
        sections[QStringLiteral("presenters")] = presenters;
        sections[QStringLiteral("system")] = system;
        sections[QStringLiteral("ddns")] = ddns_sec;
        QString err;
        if (!save_sections(sections, &err)) {
            QMessageBox::warning(this, tr("Configuración"), err);
        } else {
            // La cadena se aplica en caliente; la recepción elegida pide la
            // hora del principal al reconectar (como en la app).
            apply_clock_chain_config();
            // Los proveedores de DNS dinámico se reprograman desde cero.
            ddns_next_run_.clear();
            ddns_tick();
        }
    }

    // Gestor de pisadores, como el de la app actual (Ctrl+K): renombrar
    // páginas, editar cada slot (nombre, archivo o carpeta, volúmenes),
    // probar en emisión y quitar asignaciones.
public:
    void set_profile_name(const QString& name) { profile_name_ = name; }

    void show_at_startup() {
#ifdef Q_OS_WIN
        if (hide_recovery_ready_ && hide_hotkey_window_ && config_object()
                .value(QStringLiteral("system")).toObject()
                .value(QStringLiteral("start_hidden")).toBool(false)) {
            QApplication::setQuitOnLastWindowClosed(false);
            return;
        }
#endif
        show();
    }

    void start_hide_shortcut(const QString& server_name) {
#ifdef Q_OS_WIN
        auto* server = new QLocalServer(this);
        server->setSocketOptions(QLocalServer::UserAccessOption);
        // The caller holds the per-profile lock. A stale socket is ours to clear.
        QLocalServer::removeServer(server_name);
        if (!server->listen(server_name)) {
            announce(tr("No se pudo preparar el acceso para recuperar la ventana."));
            return; // never hide without the recovery path
        }
        connect(server, &QLocalServer::newConnection, this, [this, server] {
            while (server->hasPendingConnections()) {
                auto* socket = server->nextPendingConnection();
                restore_from_hidden_mode();
                socket->deleteLater();
            }
        });
        hide_recovery_ready_ = true;
        refresh_hide_shortcut();
#else
        Q_UNUSED(server_name);
#endif
    }

private:
#ifdef Q_OS_WIN
    void refresh_hide_shortcut() {
        if (!hide_recovery_ready_) return;
        const auto key = srb::parse_hide_shortcut(QStringLiteral("Ctrl+Shift+H"));
        if (hide_hotkey_window_) {
            UnregisterHotKey(hide_hotkey_window_, kHideHotkeyId);
            hide_hotkey_window_ = nullptr;
        }
        const HWND target = reinterpret_cast<HWND>(winId());
        if (key && RegisterHotKey(target, kHideHotkeyId, key->modifiers | MOD_NOREPEAT, key->key)) {
            hide_hotkey_window_ = target;
        } else {
            announce(tr("El atajo global para ocultar o mostrar el programa no está disponible."));
        }
    }

    void restore_from_hidden_mode() {
        showNormal();
        QApplication::setQuitOnLastWindowClosed(true);
        raise();
        activateWindow();
        QTimer::singleShot(100, this, [this] {
            if (isVisible() && !isMinimized() && principal_list_)
                principal_list_->setFocus(Qt::OtherFocusReason);
        });
        announce(tr("Broadcaster visible"));
    }
#endif

    // Objeto de configuración completo (vacío si no se puede leer).
    QJsonObject config_object() const {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) return {};
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote =
            srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) return {};
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        return doc.isObject() ? doc.object() : QJsonObject();
    }

    // Buscar actualizaciones (Ctrl+Alt+U): consulta el repo de releases
    // como la app actual, pero solo informa; la descarga e instalación
    // siguen en la aplicación principal.
    void check_updates() {
        if (isolated_trial_) {
            announce(tr("El ensayo aislado no instala actualizaciones del programa de emisión."));
            return;
        }
        if (update_reply_) return;  // consulta en curso
        QString current;
        QFile vf(QDir(QCoreApplication::applicationDirPath())
                     .filePath(QStringLiteral("version.txt")));
        if (vf.open(QIODevice::ReadOnly | QIODevice::Text)) {
            current = QString::fromUtf8(vf.readAll()).trimmed();
        }
        if (current.isEmpty()) current = QStringLiteral("0.0.0");
        const bool development = config_object()
            .value(QStringLiteral("system")).toObject()
            .value(QStringLiteral("development_updates")).toBool(false);
        const QString endpoint = development
            ? QStringLiteral("releases?per_page=100")
            : QStringLiteral("releases/latest");
        QNetworkRequest req(QUrl(QStringLiteral(
            "https://api.github.com/repos/rubenwilson1/"
            "ServiciosRadioBroadcaster-Updates/") + endpoint));
        req.setHeader(QNetworkRequest::UserAgentHeader,
                      QStringLiteral("ServiciosRadioBroadcaster"));
        req.setRawHeader("Accept", "application/vnd.github+json");
        announce(tr("Buscando actualizaciones..."));
        update_reply_ = net_->get(req);
        QObject::connect(update_reply_, &QNetworkReply::finished, this,
                         [this, current, development] {
            QNetworkReply* reply = update_reply_;
            update_reply_ = nullptr;
            reply->deleteLater();
            if (reply->error() != QNetworkReply::NoError) {
                QMessageBox::warning(this, tr("Actualizaciones"),
                    tr("No se pudo consultar: %1")
                        .arg(reply->errorString()));
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(reply->readAll());
            QJsonObject release;
            if (doc.isArray()) {
                release = pick_update_release(doc.array(), development);
            } else if (doc.isObject()) {
                release = doc.object();
            }
            const QString tag =
                release.value(QStringLiteral("tag_name")).toString();
            const QString latest = tag.startsWith(QLatin1Char('v'))
                ? tag.mid(1) : tag;
            qint64 key[4];
            if (!version_key(tag, key)) {
                QMessageBox::warning(this, tr("Actualizaciones"),
                    tr("No hay versiones disponibles para esta "
                       "plataforma."));
                return;
            }
            const bool newer = version_compare(latest, current) > 0 ||
                (!development && current.endsWith(QStringLiteral("-dev")) &&
                 !latest.endsWith(QStringLiteral("-dev")));
            if (newer) {
                QMessageBox box(this);
                box.setIcon(QMessageBox::Question);
                box.setWindowTitle(tr("Actualización disponible"));
                box.setText(tr("Versión %1 (%2) disponible. Si acepta, se "
                    "descargará e instalará sola: el programa se cerrará "
                    "(aunque haya emisión) y se reiniciará al terminar.")
                        .arg(latest,
                             latest.endsWith(QStringLiteral("-dev"))
                                 ? tr("desarrollo experimental")
                                 : tr("estable")));
                QPushButton* yes = box.addButton(tr("&Sí"), QMessageBox::YesRole);
                QPushButton* no = box.addButton(tr("&No"), QMessageBox::NoRole);
                box.setDefaultButton(yes);
                box.setEscapeButton(no);
                box.exec();
                if (box.clickedButton() == yes) {
                    start_update_download(release);
                }
            } else {
                QMessageBox::information(this, tr("Actualizaciones"),
                    tr("No hay una versión más reciente."));
            }
        });
    }

    // Descarga e instalación desatendida, como _download_update y
    // _finish_update_download de la app actual: solo desde el repo de
    // actualizaciones, con suma SHA-256 verificada, instalador silencioso
    // lanzado cuando este proceso termina, y reinicio al acabar.
    void start_update_download(const QJsonObject& release) {
        if (isolated_trial_ || download_reply_) return;
        QString url, name, digest;
        const QJsonArray assets =
            release.value(QStringLiteral("assets")).toArray();
        for (const QJsonValue& av : assets) {
            const QJsonObject a = av.toObject();
            const QString n = a.value(QStringLiteral("name")).toString();
            if (n == QStringLiteral("ServiciosRadioBroadcaster_Setup.exe") ||
                n == QStringLiteral("ServiciosRadioBroadcaster_Setup_DEV.exe")) {
                name = n;
                url = a.value(QStringLiteral("browser_download_url")).toString();
                digest = a.value(QStringLiteral("digest")).toString();
                break;
            }
        }
        if (!digest.startsWith(QStringLiteral("sha256:"))) {
            QMessageBox::warning(this, tr("Actualizaciones"),
                tr("No hay un instalador con suma SHA-256 verificable."));
            return;
        }
        if (!url.startsWith(QStringLiteral(
                "https://github.com/rubenwilson1/"
                "ServiciosRadioBroadcaster-Updates/releases/download/"))) {
            QMessageBox::warning(this, tr("Error de actualización"),
                tr("Origen de descarga inválido"));
            return;
        }
        const QString expected = digest.mid(7).toLower();
        auto* dir = new QTemporaryDir(QDir::temp().filePath(
            QStringLiteral("RadioBroadcasterUpdate-XXXXXX")));
        dir->setAutoRemove(false);
        if (!dir->isValid()) {
            delete dir;
            QMessageBox::warning(this, tr("Error de actualización"),
                tr("No se pudo crear la carpeta temporal."));
            return;
        }
        const QString folder = dir->path();
        delete dir;
        const QString path = QDir(folder).filePath(name);
        auto* file = new QFile(path, this);
        if (!file->open(QIODevice::WriteOnly)) {
            file->deleteLater();
            QMessageBox::warning(this, tr("Error de actualización"),
                tr("No se pudo crear el archivo del instalador."));
            return;
        }
        announce(tr("Descargando actualización"));
        QNetworkRequest req{QUrl(url)};
        req.setHeader(QNetworkRequest::UserAgentHeader,
                      QStringLiteral("ServiciosRadioBroadcaster"));
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute,
                         QNetworkRequest::NoLessSafeRedirectPolicy);
        auto* hash = new QCryptographicHash(QCryptographicHash::Sha256);
        download_reply_ = net_->get(req);
        QNetworkReply* reply = download_reply_;
        QObject::connect(reply, &QNetworkReply::readyRead, this,
                         [reply, file, hash] {
            const QByteArray chunk = reply->readAll();
            hash->addData(chunk);
            file->write(chunk);
        });
        QObject::connect(reply, &QNetworkReply::finished, this,
                         [this, reply, file, hash, expected, path, folder] {
            download_reply_ = nullptr;
            reply->deleteLater();
            const QByteArray rest = reply->readAll();
            hash->addData(rest);
            file->write(rest);
            file->close();
            file->deleteLater();
            const QString got = QString::fromLatin1(
                hash->result().toHex()).toLower();
            delete hash;
            QString error;
            if (reply->error() != QNetworkReply::NoError) {
                error = reply->errorString();
            } else if (got != expected) {
                error = tr("La suma SHA-256 no coincide");
            }
            if (!error.isEmpty()) {
                QDir(folder).removeRecursively();
                QMessageBox::warning(this, tr("Error de actualización"),
                                     error);
                return;
            }
            finish_update(path);
        });
    }

    void finish_update(const QString& path) {
        // Aceptar la actualización ya es aceptar instalarla: sin segunda
        // pregunta (pedido de Rubén). Siempre corta la emisión.
        announce(tr("Actualizando"));
        const QString app_dir = QDir::toNativeSeparators(
            QCoreApplication::applicationDirPath());
        auto q = [](QString v) { return v.replace(QLatin1Char('\''),
                                                  QStringLiteral("''")); };
        const QString script = QStringLiteral(
            "Wait-Process -Id %1 -ErrorAction SilentlyContinue; "
            "Start-Process -FilePath '%2' -ArgumentList '/VERYSILENT', "
            "'/SUPPRESSMSGBOXES', '/NORESTART', '/NOCLOSEAPPLICATIONS', "
            "'/RELANZAR', '/DIR=%3'")
            .arg(QCoreApplication::applicationPid())
            .arg(q(QDir::toNativeSeparators(path)))
            .arg(q(app_dir));
        const bool started = QProcess::startDetached(
            QStringLiteral("powershell"),
            {QStringLiteral("-NoProfile"), QStringLiteral("-NonInteractive"),
             QStringLiteral("-WindowStyle"), QStringLiteral("Hidden"),
             QStringLiteral("-Command"), script},
            QFileInfo(path).absolutePath());
        if (!started) {
            QMessageBox::warning(this, tr("Error de instalación"),
                tr("No se pudo iniciar el instalador."));
            return;
        }
        announce(tr("Reiniciando"));
        QTimer::singleShot(800, qApp, &QCoreApplication::quit);
    }

    // Lógica de actualizaciones sin red (modo --selftest): claves de
public:
    // versión y elección de release candidata, como la app actual.
    QString updates_selftest() {
        if (version_compare(QStringLiteral("1.70.208-dev"),
                            QStringLiteral("1.70.208")) >= 0 ||
            version_compare(QStringLiteral("1.70.208"),
                            QStringLiteral("1.70.208-dev")) <= 0 ||
            version_compare(QStringLiteral("1.70.209-dev"),
                            QStringLiteral("1.70.208")) <= 0 ||
            version_compare(QStringLiteral("1.70.208"),
                            QStringLiteral("1.70.208")) != 0 ||
            version_compare(QStringLiteral("foo"),
                            QStringLiteral("1.0.0")) >= 0) {
            return QStringLiteral("fallo: claves de version");
        }
        auto release = [](const char* tag, bool prerelease, bool draft,
                          bool asset) {
            QJsonObject rel;
            rel[QStringLiteral("tag_name")] = QString::fromUtf8(tag);
            rel[QStringLiteral("prerelease")] = prerelease;
            rel[QStringLiteral("draft")] = draft;
            QJsonArray assets;
            if (asset) {
                QJsonObject a;
                a[QStringLiteral("name")] = QStringLiteral(
                    "ServiciosRadioBroadcaster_Setup.exe");
                assets.append(a);
            }
            rel[QStringLiteral("assets")] = assets;
            return rel;
        };
        QJsonArray all;
        all.append(release("v1.70.206-dev", true, false, true));
        all.append(release("v1.70.208-dev", true, false, true));
        all.append(release("v1.70.207-dev", true, true, true));   // borrador
        all.append(release("v1.70.999-dev", true, false, false)); // sin asset
        all.append(release("v1.69.5", false, false, true));       // estable
        QJsonObject best = pick_update_release(all, true);
        if (best.value(QStringLiteral("tag_name")).toString() !=
            QStringLiteral("v1.70.208-dev")) {
            return QStringLiteral("fallo: candidata dev (%1)")
                .arg(best.value(QStringLiteral("tag_name")).toString());
        }
        best = pick_update_release(all, false);
        if (best.value(QStringLiteral("tag_name")).toString() !=
            QStringLiteral("v1.69.5")) {
            return QStringLiteral("fallo: candidata estable (%1)")
                .arg(best.value(QStringLiteral("tag_name")).toString());
        }
        QJsonArray none;
        none.append(release("v1.70.208-dev", true, false, true));
        if (!pick_update_release(none, false).isEmpty()) {
            return QStringLiteral("fallo: sin candidatas");
        }
        return QStringLiteral("ok");
    }

    // Ajustes del generador de tonos, en config.tone_generator como la
    // app actual (los ajustes de dispositivo se conservan aunque el shell
    // aún no reproduce audio).
    QJsonObject tone_settings() const {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) return {};
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote =
            srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) return {};
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) return {};
        return doc.object().value(QStringLiteral("tone_generator")).toObject();
    }

    bool save_tone_settings(const QJsonObject& settings, QString* error) {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) {
            *error = tr("la configuración está vacía");
            return false;
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote =
            srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) {
            *error = tr("no se pudo leer la configuración");
            return false;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) {
            *error = tr("la configuración no es un objeto JSON");
            return false;
        }
        QJsonObject config = doc.object();
        config[QStringLiteral("tone_generator")] = settings;
        const QByteArray raw =
            QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        if (!srb_session_config_save(session_, config_path_.toUtf8().constData(),
                                     2, err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        return true;
    }

    // Generador de tonos DTMF y MF, espejo de DTMFGeneratorDialog de la
    // app actual. Sin preescucha ni selector de dispositivo: el shell aún
    // no reproduce audio.
    void manage_tone_generator() {
        const QJsonObject saved = tone_settings();
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Generador de tonos DTMF y MF"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* form = new QFormLayout(&dialog);
        auto* kind = new QComboBox(&dialog);
        kind->setAccessibleName(tr("Sistema de tonos"));
        kind->addItems({QStringLiteral("DTMF"), QStringLiteral("MF")});
        kind->setCurrentText(
            saved.value(QStringLiteral("kind")).toString(QStringLiteral("DTMF")));
        form->addRow(tr("Sistema de tonos:"), kind);
        auto* sequence = new QLineEdit(
            saved.value(QStringLiteral("dtmf")).toString(), &dialog);
        sequence->setMaxLength(128);
        sequence->setAccessibleName(
            tr("Secuencia DTMF (0-9, A-D, * y #)"));
        form->addRow(tr("Secuencia DTMF (0-9, A-D, * y #)"), sequence);
        auto* mf_sequence = new QLineEdit(
            saved.value(QStringLiteral("mf")).toString(), &dialog);
        mf_sequence->setMaxLength(128);
        mf_sequence->setAccessibleName(
            tr("Secuencia MF en Hz (separar con punto y coma)"));
        form->addRow(tr("Secuencia MF en Hz (separar con punto y coma)"),
                     mf_sequence);
        auto* duration = new QSpinBox(&dialog);
        duration->setRange(20, 5000);
        duration->setValue(saved.value(QStringLiteral("duration")).toInt(250));
        duration->setAccessibleName(tr("Duración de tono (ms)"));
        form->addRow(tr("Duración de tono (ms):"), duration);
        auto* pause = new QSpinBox(&dialog);
        pause->setRange(0, 5000);
        pause->setValue(saved.value(QStringLiteral("pause")).toInt(100));
        pause->setAccessibleName(tr("Pausa entre tonos (ms)"));
        form->addRow(tr("Pausa entre tonos (ms):"), pause);
        auto* volume = new QSpinBox(&dialog);
        volume->setRange(0, 100);
        volume->setValue(saved.value(QStringLiteral("volume")).toInt(100));
        volume->setAccessibleName(tr("Volumen (%)"));
        form->addRow(tr("Volumen (%):"), volume);
        auto* mf_duration = new QDoubleSpinBox(&dialog);
        mf_duration->setDecimals(2);
        mf_duration->setRange(2.0, 60.0);
        mf_duration->setValue(
            saved.value(QStringLiteral("mf_duration")).toDouble(3.0));
        mf_duration->setAccessibleName(tr("Duración MF (segundos)"));
        form->addRow(tr("Duración MF (segundos):"), mf_duration);
        auto* mf_pause = new QDoubleSpinBox(&dialog);
        mf_pause->setDecimals(2);
        mf_pause->setRange(0.0, 60.0);
        mf_pause->setValue(
            saved.value(QStringLiteral("mf_pause")).toDouble(1.0));
        mf_pause->setAccessibleName(tr("Pausa MF (segundos)"));
        form->addRow(tr("Pausa MF (segundos):"), mf_pause);
        auto* zero_fade =
            new QCheckBox(tr("Excluir fundidos (fundido 0)"), &dialog);
        zero_fade->setChecked(
            saved.value(QStringLiteral("zero_fade")).toBool(true));
        form->addRow(zero_fade);

        auto select_kind = [&] {
            const bool mf = kind->currentText() == QStringLiteral("MF");
            sequence->setEnabled(!mf);
            mf_sequence->setEnabled(mf);
            duration->setEnabled(!mf);
            pause->setEnabled(!mf);
            mf_duration->setEnabled(mf);
            mf_pause->setEnabled(mf);
        };
        QObject::connect(kind, &QComboBox::currentTextChanged, &dialog,
                         [&](const QString&) { select_kind(); });
        select_kind();

        auto current_settings = [&] {
            QJsonObject s;
            s[QStringLiteral("kind")] = kind->currentText();
            s[QStringLiteral("dtmf")] = sequence->text();
            s[QStringLiteral("mf")] = mf_sequence->text();
            s[QStringLiteral("duration")] = duration->value();
            s[QStringLiteral("pause")] = pause->value();
            s[QStringLiteral("volume")] = volume->value();
            s[QStringLiteral("mf_duration")] = mf_duration->value();
            s[QStringLiteral("mf_pause")] = mf_pause->value();
            // El dispositivo elegido en la app actual se conserva.
            s[QStringLiteral("device")] =
                saved.value(QStringLiteral("device")).toInt(-2);
            s[QStringLiteral("zero_fade")] = zero_fade->isChecked();
            return s;
        };
        auto save = [&] {
            QString err;
            if (!save_tone_settings(current_settings(), &err)) {
                QMessageBox::warning(&dialog, tr("Tonos"), err);
                return false;
            }
            return true;
        };
        auto build_entry = [&]() -> QString {
            const bool mf = kind->currentText() == QStringLiteral("MF");
            const QString seq =
                (mf ? mf_sequence : sequence)->text().trimmed().toUpper();
            const double dur =
                mf ? mf_duration->value() : duration->value() / 1000.0;
            const double pau =
                mf ? mf_pause->value() : pause->value() / 1000.0;
            const QString entry = tone_entry(kind->currentText(), seq, dur,
                                             pau, volume->value(),
                                             zero_fade->isChecked());
            if (!tone_spec_freqs(entry, nullptr)) {
                if (mf) {
                    QMessageBox::warning(&dialog, tr("MF"),
                        tr("Introduzca frecuencias de 5 a 100 Hz separadas "
                           "por punto y coma."));
                } else {
                    QMessageBox::warning(&dialog, tr("Secuencia inválida"),
                        tr("Escriba una secuencia válida para el sistema "
                           "seleccionado."));
                }
                return QString();
            }
            return entry;
        };

        auto* insert_btn = new QPushButton(
            tr("Insertar en la lista Principal"), &dialog);
        insert_btn->setAutoDefault(false);
        QObject::connect(insert_btn, &QPushButton::clicked, &dialog, [&] {
            const QString entry = build_entry();
            if (entry.isEmpty()) return;
            if (!save()) return;
            insert_generated_entry(entry);
            announce(tr("Configuración de tonos guardada"));
            dialog.accept();
        });
        form->addRow(insert_btn);
        auto* save_btn =
            new QPushButton(tr("Guardar configuración"), &dialog);
        save_btn->setAutoDefault(false);
        QObject::connect(save_btn, &QPushButton::clicked, &dialog, [&] {
            if (save()) announce(tr("Configuración de tonos guardada"));
        });
        form->addRow(save_btn);
        auto* close_btn = new QPushButton(tr("Cerrar"), &dialog);
        close_btn->setAutoDefault(false);
        QObject::connect(close_btn, &QPushButton::clicked, &dialog,
                         &QDialog::reject);
        form->addRow(close_btn);
        dialog.exec();
    }

    // Roundtrip de tonos DTMF/MF sin diálogos (modo --selftest):
    // validación de entradas [SRB-TONE:...] y conservación en m3u.
    QString tone_selftest() {
        QVector<QVector<double>> freqs;
        const QString dtmf = tone_entry(QStringLiteral("DTMF"),
            QStringLiteral("12A#*0"), 0.25, 0.1, 100, true);
        if (!tone_spec_freqs(dtmf, &freqs) || freqs.size() != 6 ||
            freqs.at(0) != QVector<double>({697, 1209}) ||
            freqs.at(2) != QVector<double>({697, 1633}) ||
            freqs.at(3) != QVector<double>({941, 1477}) ||
            freqs.at(4) != QVector<double>({941, 1209}) ||
            freqs.at(5) != QVector<double>({941, 1336})) {
            return QStringLiteral("fallo: entrada DTMF (%1)").arg(dtmf);
        }
        freqs.clear();
        const QString mf = tone_entry(QStringLiteral("MF"),
            QStringLiteral("90;50,5"), 3.0, 1.0, 80, false);
        if (!tone_spec_freqs(mf, &freqs) || freqs.size() != 2 ||
            freqs.at(0) != QVector<double>({90.0}) ||
            freqs.at(1) != QVector<double>({50.5})) {
            return QStringLiteral("fallo: entrada MF (%1)").arg(mf);
        }
        // Inválidas: tecla fuera del teclado, frecuencia fuera de rango,
        // duración o volumen fuera de rango, secuencia vacía, JSON roto.
        if (tone_spec_freqs(tone_entry(QStringLiteral("DTMF"),
                QStringLiteral("12E"), 0.25, 0.1, 100, true), nullptr) ||
            tone_spec_freqs(tone_entry(QStringLiteral("MF"),
                QStringLiteral("4"), 3.0, 1.0, 100, true), nullptr) ||
            tone_spec_freqs(tone_entry(QStringLiteral("MF"),
                QStringLiteral("101"), 3.0, 1.0, 100, true), nullptr) ||
            tone_spec_freqs(tone_entry(QStringLiteral("DTMF"),
                QStringLiteral("1"), 61.0, 0.1, 100, true), nullptr) ||
            tone_spec_freqs(tone_entry(QStringLiteral("DTMF"),
                QStringLiteral("1"), 0.25, 0.1, 101, true), nullptr) ||
            tone_spec_freqs(tone_entry(QStringLiteral("DTMF"), QString(),
                0.25, 0.1, 100, true), nullptr) ||
            tone_spec_freqs(QStringLiteral("[SRB-TONE:{json roto}]"),
                            nullptr)) {
            return QStringLiteral("fallo: validacion de tonos");
        }
        // Conservación en m3u: la entrada de tono sobrevive ida y vuelta
        // como comentario #SRB-TONE:.
        const QString dir = QDir::temp().filePath(
            QStringLiteral("srb_shell_tone_test"));
        QDir().mkpath(dir);
        const QString m3u = QDir(dir).filePath(QStringLiteral("tonos.m3u"));
        QString err;
        const QStringList entries = {dtmf, mf};
        if (!write_playlist_file(m3u, entries, &err)) {
            QDir(dir).removeRecursively();
            return QStringLiteral("fallo: escribir m3u (%1)").arg(err);
        }
        const QStringList back = read_playlist_file(m3u, &err);
        QFile::remove(m3u);
        QDir(dir).removeRecursively();
        if (!err.isEmpty()) {
            return QStringLiteral("fallo: leer m3u con tonos (%1)").arg(err);
        }
        if (back != entries) {
            return QStringLiteral("fallo: m3u con tonos (%1)")
                .arg(back.join(QStringLiteral("|")));
        }
        return QStringLiteral("ok");
    }

    // Gestión de perfiles (Ctrl+N), espejo de _manage_profiles de la app
    // actual: crear perfil limpio, abrir el seleccionado en una instancia
    // nueva y eliminarlo con confirmación y bloqueo.
    void manage_profiles() {
        if (isolated_trial_) {
            announce(tr("El ensayo aislado no abre ni modifica los perfiles del programa de emisión."));
            return;
        }
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Gestión de perfiles"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        auto* listing = new QListWidget(&dialog);
        listing->setAccessibleName(tr("Perfiles existentes"));
        layout->addWidget(listing);
        const QString root = profiles_root();
        listing->addItems(list_profiles(root));

        auto launch = [&](const QString& name) {
            QProcess::startDetached(
                QCoreApplication::applicationFilePath(),
                {QStringLiteral("--profile"), name});
            dialog.accept();
        };
        auto create = [&] {
            bool ok = false;
            const QString name = QInputDialog::getText(
                &dialog, tr("Nuevo perfil"), tr("Nombre del perfil:"),
                QLineEdit::Normal, QString(), &ok).trimmed();
            if (!ok) return;
            if (!valid_profile_name(name)) {
                QMessageBox::warning(&dialog, tr("Perfil"),
                    tr("Use letras sin acentos, números, espacios, "
                       "guiones o guiones bajos."));
                return;
            }
            QString err;
            if (!create_profile_dir(root, name, &err)) {
                QMessageBox::warning(&dialog, tr("Perfil"), err);
                return;
            }
            launch(name);
        };
        auto open_existing = [&] {
            QListWidgetItem* item = listing->currentItem();
            if (item) launch(item->text());
        };
        auto remove_profile = [&] {
            QListWidgetItem* item = listing->currentItem();
            if (!item) return;
            const QString name = item->text();
            if (QMessageBox::question(&dialog, tr("Eliminar perfil"),
                    tr("¿Eliminar definitivamente el perfil %1, su "
                       "configuración y sus archivos internos, incluidas "
                       "las grabaciones?").arg(name),
                    QMessageBox::Yes | QMessageBox::No,
                    QMessageBox::No) != QMessageBox::Yes) return;
            QString err;
            if (!delete_profile_dir(root, name, profile_name_, &err)) {
                if (err == QStringLiteral("en uso")) {
                    QMessageBox::warning(&dialog, tr("Perfil en uso"),
                        tr("Cierre la instancia del perfil antes de "
                           "eliminarlo."));
                } else {
                    QMessageBox::warning(&dialog, tr("Eliminar perfil"),
                                         err);
                }
                return;
            }
            delete listing->takeItem(listing->row(item));
            nvda_.speak(tr("Perfil eliminado: %1").arg(name));
        };

        auto* create_btn =
            new QPushButton(tr("Crear perfil limpio"), &dialog);
        QObject::connect(create_btn, &QPushButton::clicked, &dialog, create);
        layout->addWidget(create_btn);
        auto* open_btn =
            new QPushButton(tr("Abrir perfil seleccionado"), &dialog);
        QObject::connect(open_btn, &QPushButton::clicked, &dialog,
                         open_existing);
        layout->addWidget(open_btn);
        auto* del_btn =
            new QPushButton(tr("Eliminar perfil seleccionado"), &dialog);
        QObject::connect(del_btn, &QPushButton::clicked, &dialog,
                         remove_profile);
        layout->addWidget(del_btn);
        auto* close_btn = new QPushButton(tr("Cerrar"), &dialog);
        QObject::connect(close_btn, &QPushButton::clicked, &dialog,
                         &QDialog::reject);
        layout->addWidget(close_btn);
        dialog.exec();
    }

    // Recepciones de audio remoto: diez ranuras como en la app actual
    // (remote_dialog.py). Edita la sección "remote_audio" del archivo de
    // configuración. La conexión real y el estado se ven en la app actual.
    void manage_remote_receptions() {
        const QJsonObject cfg = config_object();
        const QJsonObject ra0 = cfg.value(QStringLiteral("remote_audio")).toObject();
        QJsonArray recv = ra0.value(QStringLiteral("receivers")).toArray();
        while (recv.size() < 10) recv.append(QJsonObject());
        while (recv.size() > 10) recv.removeLast();

        QVector<QPair<QString, QString>> dests = {
            {QStringLiteral("principal"), tr("Master 1")},
            {QStringLiteral("master2"), tr("Master 2")},
            {QStringLiteral("monitor"), tr("Monitor 1")},
            {QStringLiteral("monitor2"), tr("Monitor 2")}};
        const QJsonArray encs = load_encoders_file(
            encoders_json_path(config_path_, profile_name_));
        for (const QJsonValue& v : encs) {
            const QJsonObject e = v.toObject();
            const QString id = e.value(QStringLiteral("id")).toString();
            if (id.isEmpty()) continue;
            dests.append({QStringLiteral("encoder:") + id,
                          tr("Encoder: %1").arg(e.value(QStringLiteral("name")).toString())});
        }
        dests.append({QStringLiteral("recording"), tr("Grabación")});

        QDialog dialog(this);
        dialog.setWindowTitle(tr("Recepciones de audio remoto"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* lay = new QVBoxLayout(&dialog);
        auto* form = new QFormLayout;
        lay->addLayout(form);
        auto* slot_combo = new QComboBox(&dialog);
        slot_combo->setAccessibleName(tr("Recepción remota"));
        for (int i = 0; i < 10; ++i) {
            QString name = recv.at(i).toObject().value(QStringLiteral("name")).toString();
            if (name.isEmpty()) name = tr("Recepción remota %1").arg(i + 1);
            slot_combo->addItem(QStringLiteral("%1. %2").arg(i + 1).arg(name));
        }
        form->addRow(tr("Recepción"), slot_combo);
        auto* name = new QLineEdit(&dialog);
        auto* mode = new QComboBox(&dialog);
        mode->addItem(tr("Automática"), QStringLiteral("automatic"));
        mode->addItem(tr("Directa"), QStringLiteral("direct"));
        mode->addItem(tr("Puente"), QStringLiteral("bridge"));
        auto* address = new QLineEdit(&dialog);
        auto* username = new QLineEdit(&dialog);
        auto* token = new QLineEdit(&dialog);
        token->setEchoMode(QLineEdit::Password);
        auto* bitrate = new QComboBox(&dialog);
        for (int kb = 6; kb <= 512; ++kb) {
            bitrate->addItem(tr("Opus %1 kbps").arg(kb), kb * 1000);
        }
        auto* volume = new QDoubleSpinBox(&dialog);
        volume->setRange(0, 100);
        volume->setSuffix(QStringLiteral(" %"));
        struct Row { QString label; QWidget* w; };
        const QVector<Row> top = {
            {tr("Nombre"), name}, {tr("Modo de conexión"), mode},
            {tr("Dirección del servidor"), address}, {tr("Usuario"), username},
            {tr("Contraseña"), token}, {tr("Formato de audio solicitado"), bitrate},
            {tr("Volumen"), volume}};
        for (const Row& r : top) {
            r.w->setAccessibleName(r.label);
            form->addRow(r.label, r.w);
        }
        const QStringList bkeys = {QStringLiteral("bridge_host"), QStringLiteral("bridge_port"),
                                   QStringLiteral("bridge_username"), QStringLiteral("bridge_password"),
                                   QStringLiteral("bridge_room")};
        const QStringList blabels = {tr("IP o nombre DNS del puente"), tr("Puerto del puente"),
                                     tr("Usuario del puente"), tr("Contraseña del puente"),
                                     tr("Identificador de conexión")};
        QVector<QLineEdit*> bfields;
        for (int i = 0; i < bkeys.size(); ++i) {
            auto* f = new QLineEdit(&dialog);
            f->setAccessibleName(blabels[i]);
            if (bkeys[i] == QStringLiteral("bridge_password")) f->setEchoMode(QLineEdit::Password);
            form->addRow(blabels[i], f);
            bfields.append(f);
        }
        auto* sil_on = new QCheckBox(tr("Activar detector de silencio"), &dialog);
        sil_on->setAccessibleName(sil_on->text());
        form->addRow(sil_on);
        auto* sil_db = new QDoubleSpinBox(&dialog);
        sil_db->setRange(-90, -10);
        sil_db->setSuffix(QStringLiteral(" dBFS"));
        sil_db->setAccessibleName(tr("Umbral de silencio"));
        form->addRow(tr("Umbral de silencio"), sil_db);
        auto* sil_s = new QDoubleSpinBox(&dialog);
        sil_s->setRange(0.1, 60);
        sil_s->setSingleStep(0.1);
        sil_s->setSuffix(tr(" segundos"));
        sil_s->setAccessibleName(tr("Duración del silencio"));
        form->addRow(tr("Duración del silencio"), sil_s);
        QObject::connect(sil_on, &QCheckBox::toggled, sil_db, &QWidget::setEnabled);
        QObject::connect(sil_on, &QCheckBox::toggled, sil_s, &QWidget::setEnabled);
        auto* fade_in = new QDoubleSpinBox(&dialog);
        auto* fade_out = new QDoubleSpinBox(&dialog);
        for (auto* f : {fade_in, fade_out}) {
            f->setRange(0, 30);
            f->setSingleStep(0.1);
            f->setSuffix(tr(" segundos"));
        }
        fade_in->setAccessibleName(tr("Fundido de entrada"));
        fade_out->setAccessibleName(tr("Fundido de salida"));
        form->addRow(tr("Fundido de entrada"), fade_in);
        form->addRow(tr("Fundido de salida"), fade_out);
        auto* buffer_ms = new QSpinBox(&dialog);
        buffer_ms->setRange(150, 3000);
        buffer_ms->setSingleStep(50);
        buffer_ms->setSuffix(tr(" milisegundos"));
        buffer_ms->setAccessibleName(tr("Búfer del receptor"));
        form->addRow(tr("Búfer del receptor"), buffer_ms);
        lay->addWidget(new QLabel(tr("Salidas de monitorización independiente"), &dialog));
        QVector<QCheckBox*> mon;
        for (const auto& d : dests) {
            auto* c = new QCheckBox(d.second, &dialog);
            c->setAccessibleName(tr("Monitorización por ") + d.second);
            lay->addWidget(c);
            mon.append(c);
        }
        auto update_mode = [=] {
            const QString m = mode->currentData().toString();
            form->setRowVisible(address, m != QStringLiteral("bridge"));
            for (QLineEdit* f : bfields) form->setRowVisible(f, m != QStringLiteral("direct"));
        };
        QObject::connect(mode, &QComboBox::currentIndexChanged, &dialog, [=](int) { update_mode(); });

        int index = 0;
        auto load = [&] {
            const QJsonObject d = recv.at(index).toObject();
            name->setText(d.value(QStringLiteral("name")).toString());
            address->setText(d.value(QStringLiteral("address")).toString());
            username->setText(d.value(QStringLiteral("username")).toString());
            token->setText(d.value(QStringLiteral("username")).toString().isEmpty()
                               ? QString() : d.value(QStringLiteral("token")).toString());
            mode->setCurrentIndex(std::max(0, mode->findData(
                d.value(QStringLiteral("mode")).toString(QStringLiteral("automatic")))));
            const int br = d.value(QStringLiteral("bitrate")).toInt(128000);
            bitrate->setCurrentIndex(std::max(0, bitrate->findData(
                (br >= 6000 && br <= 512000 && br % 1000 == 0) ? br : 128000)));
            for (int i = 0; i < bkeys.size(); ++i) {
                bfields[i]->setText(d.value(bkeys[i]).toString(
                    bkeys[i] == QStringLiteral("bridge_port") ? QStringLiteral("8766") : QString()));
            }
            const QJsonArray md = d.value(QStringLiteral("monitor_destinations")).toArray();
            for (int i = 0; i < dests.size(); ++i) {
                bool on = false;
                for (const QJsonValue& v : md) on = on || v.toString() == dests[i].first;
                mon[i]->setChecked(on);
            }
            volume->setValue(d.value(QStringLiteral("volume")).toDouble(1.0) * 100.0);
            fade_in->setValue(d.value(QStringLiteral("fade_in")).toDouble(0));
            fade_out->setValue(d.value(QStringLiteral("fade_out")).toDouble(0));
            buffer_ms->setValue(d.value(QStringLiteral("buffer_ms")).toInt(400));
            sil_on->setChecked(d.value(QStringLiteral("silence_enabled")).toBool(false));
            sil_db->setValue(d.value(QStringLiteral("silence_db")).toDouble(-55));
            sil_s->setValue(d.value(QStringLiteral("silence_seconds")).toDouble(2));
            sil_db->setEnabled(sil_on->isChecked());
            sil_s->setEnabled(sil_on->isChecked());
            update_mode();
        };
        auto store = [&] {
            const QJsonObject prev = recv.at(index).toObject();
            QJsonObject d = prev;
            for (int i = 0; i < bkeys.size(); ++i) {
                d[bkeys[i]] = bkeys[i] == QStringLiteral("bridge_password")
                                  ? bfields[i]->text() : bfields[i]->text().trimmed();
            }
            const QString nm = name->text().trimmed();
            d[QStringLiteral("name")] = nm.isEmpty() ? tr("Recepción remota %1").arg(index + 1) : nm;
            d[QStringLiteral("address")] = address->text().trimmed();
            d[QStringLiteral("token")] = token->text();
            d[QStringLiteral("username")] = username->text().trimmed();
            d[QStringLiteral("mode")] = mode->currentData().toString();
            d[QStringLiteral("bitrate")] = bitrate->currentData().toInt();
            QJsonArray md;
            for (int i = 0; i < dests.size(); ++i) {
                if (mon[i]->isChecked()) md.append(dests[i].first);
            }
            d[QStringLiteral("monitor_destinations")] = md;
            d[QStringLiteral("fade_in")] = fade_in->value();
            d[QStringLiteral("fade_out")] = fade_out->value();
            d[QStringLiteral("buffer_ms")] = buffer_ms->value();
            d[QStringLiteral("volume")] = volume->value() / 100.0;
            d[QStringLiteral("silence_enabled")] = sil_on->isChecked();
            d[QStringLiteral("silence_db")] = sil_db->value();
            d[QStringLiteral("silence_seconds")] = sil_s->value();
            auto changed = [&](const QString& k) {
                return prev.value(k).toVariant().toString() != d.value(k).toVariant().toString();
            };
            if (changed(QStringLiteral("bridge_host")) || changed(QStringLiteral("bridge_port"))) {
                d[QStringLiteral("bridge_fingerprint")] = QString();
            }
            if (changed(QStringLiteral("address")) || changed(QStringLiteral("bridge_host")) ||
                changed(QStringLiteral("bridge_port")) || changed(QStringLiteral("bridge_room")) ||
                changed(QStringLiteral("mode"))) {
                d[QStringLiteral("fingerprint")] = QString();
            }
            recv.replace(index, d);
        };
        load();
        QObject::connect(slot_combo, &QComboBox::currentIndexChanged, &dialog, [&](int i) {
            store();
            index = i;
            load();
        });
        auto* note = new QLabel(tr(
            "Las recepciones configuradas con usuario y clave se conectan solas al abrir el programa. Pulsa Mayús+1 a Mayús+0 en la ventana principal para monitorizar cada recepción. Las huellas de confianza se gestionan en la aplicación actual."),
            &dialog);
        note->setWordWrap(true);
        lay->addWidget(note);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
        buttons->button(QDialogButtonBox::Ok)->setText(tr("Guardar"));
        buttons->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        lay->addWidget(buttons);
        if (dialog.exec() != QDialog::Accepted) return;
        store();
        QJsonObject ra = ra0;
        ra[QStringLiteral("receivers")] = recv;
        QJsonObject sections;
        sections[QStringLiteral("remote_audio")] = ra;
        QString error;
        if (!save_sections(sections, &error)) {
            QMessageBox::warning(this, tr("Recepciones de audio remoto"),
                                 tr("No se pudo guardar: %1").arg(error));
            return;
        }
        QMessageBox::information(this, tr("Recepciones de audio remoto"),
                                 tr("Recepciones guardadas."));
    }

    // --- Servidor de audio remoto (hito 4a: diálogos y configuración) ----
    // Espejo de los cuatro diálogos de main_app.py. El servidor en sí
    // (TLS, autenticación y streaming) llega en el hito 4b; aquí se guarda
    // la configuración y se gestionan los usuarios con el mismo formato de
    // archivo que la app actual (remote_users.json).

    // 4b: arranca o para el servidor nativo según la configuración guardada.
    // La identidad TLS se reutiliza del perfil (remote_identity/, la genera
    // la app actual); si no existe, se informa y no se arranca.
    void remote_server_runtime_reload(QString* error, bool quiet) {
        if (error) error->clear();
        std::lock_guard<std::mutex> lock(encoders_mutex_);
        const QJsonObject rs = config_object().value(QStringLiteral("remote_server")).toObject();
        const bool enabled = rs.value(QStringLiteral("enabled")).toBool(false);
        const int port = rs.value(QStringLiteral("port")).toInt(8765);
        if (!enabled) {
            if (remote_server_) {
                remote_server_.reset();
                if (!quiet) announce(tr("Servidor de audio remoto detenido"));
            }
            return;
        }
        if (remote_server_ && remote_server_->port == port) return;
        remote_server_.reset();
        QString cert = rs.value(QStringLiteral("certificate")).toString();
        QString key = rs.value(QStringLiteral("private_key")).toString();
        const QDir dir(remote_data_dir(config_path_));
        if (cert.isEmpty() || !QFile::exists(cert))
            cert = dir.filePath(QStringLiteral("remote_identity/remote-cert.pem"));
        if (key.isEmpty() || !QFile::exists(key))
            key = dir.filePath(QStringLiteral("remote_identity/remote-key.pem"));
        if (!QFile::exists(cert) || !QFile::exists(key)) {
            if (error) *error = tr("la identidad TLS no existe todavía; arranca el servidor una vez desde el programa actual");
            return;
        }
        auto rt = std::make_unique<RemoteServerRuntime>();
        const QString host = rs.value(QStringLiteral("host")).toString(QStringLiteral("0.0.0.0"));
        const QString users = dir.filePath(QStringLiteral("remote_users.json"));
        if (!rt->start(host, port, cert, key, users, error)) return;
        remote_server_ = std::move(rt);
        if (!quiet)
            announce(tr("Servidor de audio remoto en marcha en el puerto %1").arg(port));
    }

    // Recepciones que pueden ser fuente de la cadena de hora (como
    // clock_candidates de remote_controller.py: usuario, token y dirección).
    QList<int> clock_chain_candidates() const {
        QList<int> out;
        for (int i = 0; i < 10; ++i) {
            const QJsonObject d = remote_receiver_data(i);
            if (!d.value(QStringLiteral("username")).toString().isEmpty() &&
                !d.value(QStringLiteral("token")).toString().isEmpty() &&
                !d.value(QStringLiteral("address")).toString().trimmed().isEmpty())
                out.append(i);
        }
        return out;
    }

    // Aplica system.clock_chain, como configure_chain de native_clock.py
    // (candidato único automático si no hay fuente elegida).
    void apply_clock_chain_config() {
        const QJsonObject settings =
            config_object().value(QStringLiteral("system")).toObject()
                .value(QStringLiteral("clock_chain")).toObject();
        int source = settings.value(QStringLiteral("source")).toInt(-1);
        if (source == -1) {
            const QList<int> candidates = clock_chain_candidates();
            if (candidates.size() == 1) source = candidates.first();
        } else if (source < 0 || source > 9) {
            source = -1;
        }
        srb_chain_clock_configure(
            settings.value(QStringLiteral("send")).toBool() ? 1 : 0,
            settings.value(QStringLiteral("follow")).toBool() ? 1 : 0,
            source);
    }

    // Texto de estado de la cadena, como _update_ntp_page de la app.
    QString clock_chain_status_text() {
        int csend = 0, cfollow = 0, csource = -1;
        srb_chain_clock_config(&csend, &cfollow, &csource);
        int64_t delta_us = 0;
        const int code = srb_chain_clock_now(nullptr, &delta_us, nullptr);
        const QString fallback = srb_clock_offset_us()
                                     ? tr("NTP propio")
                                     : tr("reloj local");
        QStringList parts;
        if (csend)
            parts << tr("Enviando mi hora a los equipos conectados");
        if (cfollow) {
            if (code == 3) {
                const double delta_ms = delta_us / 1000.0;
                parts << tr("Siguiendo al principal (desfase UTC %1 ms)")
                             .arg((delta_ms >= 0 ? QStringLiteral("+")
                                                 : QString()) +
                                  QString::number(delta_ms, 'f', 1));
            } else if (code == 1) {
                parts << tr("Sin recepción elegida; usando %1").arg(fallback);
            } else {
                parts << tr("Sin hora del principal; usando %1").arg(fallback);
            }
        }
        if (parts.isEmpty()) return tr("Cadena de hora desactivada.");
        return parts.join(QStringLiteral(". ")) + QStringLiteral(".");
    }

    // --- DNS dinámico (Red > DNS dinámico) ---
    // Acordado con Rubén (8 dic 2026): No-IP, DynDNS y OVH por el protocolo
    // estándar; cPanel por URL de actualización o por API con usuario y
    // token; URL personalizada con marcador {ip}; frecuencia en minutos por
    // proveedor (desde 1); aviso hablado solo al cambiar la IP o fallar una
    // actualización; contraseñas cifradas con DPAPI y nunca visibles.

    QJsonArray ddns_providers() const {
        return config_object().value(QStringLiteral("ddns")).toObject()
            .value(QStringLiteral("providers")).toArray();
    }

    void ddns_start() {
        if (!ddns_timer_) {
            ddns_timer_ = new QTimer(this);
            ddns_timer_->setInterval(30000);
            connect(ddns_timer_, &QTimer::timeout, this,
                    [this] { ddns_tick(); });
        }
        ddns_timer_->start();
        ddns_tick();
    }

    void ddns_tick() {
        const qint64 now = QDateTime::currentSecsSinceEpoch();
        for (const QJsonValue& v : ddns_providers()) {
            const QJsonObject p = v.toObject();
            if (!p.value(QStringLiteral("enabled")).toBool()) continue;
            const int id = p.value(QStringLiteral("id")).toInt(-1);
            if (id < 0) continue;
            if (now >= ddns_next_run_.value(id, 0))
                ddns_update_provider(p, false);
        }
    }

    QString ddns_password(const QJsonObject& p) const {
        const QString b64 =
            p.value(QStringLiteral("password_dpapi")).toString();
        if (b64.isEmpty()) return QString();
        QByteArray plain;
        if (!dpapi_recover(QByteArray::fromBase64(b64.toLatin1()), &plain))
            return QString();
        return QString::fromUtf8(plain);
    }

    void ddns_update_provider(const QJsonObject& p, bool forced) {
        const int id = p.value(QStringLiteral("id")).toInt(-1);
        if (id < 0) return;
        if (!forced && !p.value(QStringLiteral("enabled")).toBool()) return;
        const int interval =
            std::max(1, p.value(QStringLiteral("interval_min")).toInt(10));
        ddns_next_run_[id] =
            QDateTime::currentSecsSinceEpoch() + interval * 60;
        ddns_with_public_ip([this, p, forced](const QString& ip) {
            if (ip.isEmpty()) {
                ddns_record_result(p, 2, tr("sin IP pública"), QString());
                return;
            }
            const QString last_ip =
                p.value(QStringLiteral("last_ip")).toString();
            if (!forced && ip == last_ip &&
                p.value(QStringLiteral("last_ok")).toBool())
                return;  // sin cambios: silencio, como se acordó
            ddns_send(p, ip);
        });
    }

    void ddns_send(const QJsonObject& p, const QString& ip) {
        const QByteArray kind =
            p.value(QStringLiteral("kind")).toString().toUtf8();
        const QByteArray host =
            p.value(QStringLiteral("host")).toString().toUtf8();
        const QByteArray zone =
            p.value(QStringLiteral("zone")).toString().toUtf8();
        const QByteArray user =
            p.value(QStringLiteral("user")).toString().toUtf8();
        const QByteArray pass = ddns_password(p).toUtf8();
        const QByteArray url_cfg =
            p.value(QStringLiteral("url")).toString().toUtf8();
        const QByteArray ip8 = ip.toUtf8();
        char url[1024] = {0}, auth[512] = {0}, err[256] = {0};
        if (!srb_ddns_build_request(
                kind.constData(), host.constData(), zone.constData(),
                user.constData(), pass.constData(), url_cfg.constData(),
                ip8.constData(), url, sizeof(url), auth, sizeof(auth), err,
                sizeof(err))) {
            ddns_record_result(p, 2, QString::fromUtf8(err), ip);
            return;
        }
        QNetworkRequest req{QUrl(QString::fromUtf8(url))};
        req.setHeader(QNetworkRequest::UserAgentHeader,
                      QStringLiteral("ServiciosRadioBroadcaster"));
        if (auth[0]) req.setRawHeader("Authorization", auth);
        req.setAttribute(QNetworkRequest::RedirectPolicyAttribute,
                         QNetworkRequest::NoLessSafeRedirectPolicy);
        QNetworkReply* reply = net_->get(req);
        QPointer<ShellWindow> guard(this);
        QObject::connect(reply, &QNetworkReply::finished, this,
                         [guard, reply, p, ip, kind] {
            reply->deleteLater();
            if (!guard) return;
            if (reply->error() != QNetworkReply::NoError) {
                guard->ddns_record_result(
                    p, 2,
                    QStringLiteral("red: %1").arg(reply->errorString()), ip);
                return;
            }
            const QByteArray body = reply->readAll();
            char detail[128] = {0};
            const int code = srb_ddns_result(
                kind.constData(),
                reply->attribute(QNetworkRequest::HttpStatusCodeAttribute)
                    .toInt(),
                body.constData(), detail, sizeof(detail));
            guard->ddns_record_result(p, code, QString::fromUtf8(detail), ip);
        });
    }

    // Guarda última IP/estado del proveedor y avisa solo al cambiar la IP
    // o fallar (códigos: 0 actualizado, 1 sin cambios, 2 error).
    void ddns_record_result(QJsonObject p, int code, const QString& detail,
                            const QString& ip) {
        const int id = p.value(QStringLiteral("id")).toInt(-1);
        if (id < 0) return;
        const QString name = p.value(QStringLiteral("name")).toString();
        const QString hhmm =
            QDateTime::currentDateTime().toString(QStringLiteral("HH:mm"));
        QString status;
        if (code == 0)
            status = tr("Al día (%1, %2)").arg(ip, hhmm);
        else if (code == 1)
            status = tr("Sin cambios (%1, %2)").arg(ip, hhmm);
        else
            status = tr("Error: %1 (%2)").arg(detail, hhmm);
        p[QStringLiteral("last_ip")] = ip;
        p[QStringLiteral("last_ok")] = code <= 1;
        p[QStringLiteral("last_status")] = status;
        QJsonArray arr = ddns_providers();
        bool found = false;
        for (int i = 0; i < arr.size(); ++i) {
            if (arr[i].toObject().value(QStringLiteral("id")).toInt(-1) ==
                id) {
                arr[i] = p;
                found = true;
                break;
            }
        }
        if (found) {
            QJsonObject sections;
            QJsonObject sec;
            sec[QStringLiteral("providers")] = arr;
            sections[QStringLiteral("ddns")] = sec;
            QString err;
            if (!save_sections(sections, &err))
                announce(tr("No se pudo guardar el DNS dinámico: %1")
                             .arg(err));
        }
        if (code == 0)
            announce(tr("DNS dinámico %1: IP actualizada a %2")
                         .arg(name, ip));
        else if (code == 2)
            announce(tr("DNS dinámico %1: %2").arg(name, status));
    }

    // IP pública con caché de un minuto: api.ipify.org y, si falla,
    // ifconfig.me (recomendación aceptada el 8 dic 2026).
    void ddns_with_public_ip(std::function<void(const QString&)> cb) {
        if (ddns_ip_age_.isValid() && !ddns_public_ip_.isEmpty() &&
            ddns_ip_age_.elapsed() < 60000) {
            cb(ddns_public_ip_);
            return;
        }
        ddns_ip_callbacks_.push_back(std::move(cb));
        if (ddns_ip_pending_) return;
        ddns_ip_pending_ = true;
        ddns_fetch_ip(QStringLiteral("https://api.ipify.org"), true);
    }

    void ddns_fetch_ip(const QString& url, bool primary) {
        QNetworkRequest req{QUrl(url)};
        req.setHeader(QNetworkRequest::UserAgentHeader,
                      QStringLiteral("ServiciosRadioBroadcaster"));
        QNetworkReply* reply = net_->get(req);
        QPointer<ShellWindow> guard(this);
        QObject::connect(reply, &QNetworkReply::finished, this,
                         [guard, reply, primary] {
            reply->deleteLater();
            if (!guard) return;
            const QString ip =
                QString::fromUtf8(reply->readAll()).trimmed();
            if (reply->error() == QNetworkReply::NoError && !ip.isEmpty() &&
                ip.size() < 64) {
                guard->ddns_public_ip_ = ip;
                guard->ddns_ip_age_.start();
                guard->ddns_flush_ip_callbacks(ip);
            } else if (primary) {
                guard->ddns_fetch_ip(
                    QStringLiteral("https://ifconfig.me/ip"), false);
            } else {
                guard->ddns_ip_pending_ = false;
                guard->ddns_flush_ip_callbacks(QString());
            }
        });
    }

    void ddns_flush_ip_callbacks(const QString& ip) {
        ddns_ip_pending_ = false;
        std::vector<std::function<void(const QString&)>> cbs;
        cbs.swap(ddns_ip_callbacks_);
        for (auto& cb : cbs) cb(ip);
    }

    // Diálogo de alta/edición de un proveedor. Devuelve el objeto listo
    // para guardar, o vacío si se cancela. La contraseña nunca se muestra:
    // al editar, dejarla vacía conserva la guardada (cifrada con DPAPI).
    QJsonObject ddns_edit_dialog(QWidget* parent, const QJsonObject& existing) {
        QDialog dlg(parent);
        dlg.setWindowTitle(existing.isEmpty() ? tr("Añadir proveedor")
                                              : tr("Editar proveedor"));
        auto* lay = new QVBoxLayout(&dlg);
        auto* form = new QFormLayout;
        auto* kind = new QComboBox(&dlg);
        kind->setAccessibleName(tr("Tipo de proveedor"));
        kind->addItem(tr("No-IP"), QStringLiteral("noip"));
        kind->addItem(tr("DynDNS"), QStringLiteral("dyndns"));
        kind->addItem(tr("OVH"), QStringLiteral("ovh"));
        kind->addItem(tr("cPanel (URL de actualización)"),
                      QStringLiteral("cpanel_url"));
        kind->addItem(tr("cPanel (API con usuario y token)"),
                      QStringLiteral("cpanel_api"));
        kind->addItem(tr("URL personalizada"), QStringLiteral("custom_url"));
        const QString kind0 =
            existing.value(QStringLiteral("kind")).toString();
        const int kind_idx = kind->findData(kind0);
        if (kind_idx >= 0) kind->setCurrentIndex(kind_idx);
        auto* name = new QLineEdit(
            existing.value(QStringLiteral("name")).toString(), &dlg);
        name->setAccessibleName(tr("Nombre para mostrar"));
        auto* host = new QLineEdit(
            existing.value(QStringLiteral("host")).toString(), &dlg);
        auto* zone = new QLineEdit(
            existing.value(QStringLiteral("zone")).toString(), &dlg);
        auto* user = new QLineEdit(
            existing.value(QStringLiteral("user")).toString(), &dlg);
        auto* pass = new QLineEdit(&dlg);
        pass->setEchoMode(QLineEdit::Password);
        pass->setAccessibleName(tr("Contraseña o token"));
        if (!existing.isEmpty())
            pass->setPlaceholderText(
                tr("Guardada; escribe solo para cambiarla"));
        auto* url = new QLineEdit(
            existing.value(QStringLiteral("url")).toString(), &dlg);
        auto* interval = new QSpinBox(&dlg);
        interval->setRange(1, 1440);
        interval->setSuffix(tr(" min"));
        interval->setValue(std::max(
            1, existing.value(QStringLiteral("interval_min")).toInt(10)));
        interval->setAccessibleName(
            tr("Frecuencia de comprobación en minutos"));
        auto* enabled = new QCheckBox(tr("Activado"), &dlg);
        enabled->setChecked(
            existing.value(QStringLiteral("enabled")).toBool(true));
        auto* host_label = new QLabel(tr("Host (nombre a actualizar):"), &dlg);
        auto* zone_label = new QLabel(tr("Zona DNS (dominio principal):"), &dlg);
        auto* user_label = new QLabel(tr("Usuario:"), &dlg);
        auto* pass_label = new QLabel(tr("Contraseña o token:"), &dlg);
        auto* url_label = new QLabel(
            tr("URL de actualización ({ip} opcional):"), &dlg);
        form->addRow(tr("Tipo:"), kind);
        form->addRow(tr("Nombre:"), name);
        form->addRow(host_label, host);
        form->addRow(zone_label, zone);
        form->addRow(user_label, user);
        form->addRow(pass_label, pass);
        form->addRow(url_label, url);
        form->addRow(tr("Comprobar cada:"), interval);
        lay->addLayout(form);
        lay->addWidget(enabled);
        const auto set_kind = [=] {
            const QString k = kind->currentData().toString();
            const bool dyndns2 =
                k == QLatin1String("noip") || k == QLatin1String("dyndns") ||
                k == QLatin1String("ovh");
            const bool api = k == QLatin1String("cpanel_api");
            const bool url_mode = k == QLatin1String("cpanel_url") ||
                                  k == QLatin1String("custom_url");
            host_label->setVisible(dyndns2 || api);
            host->setVisible(dyndns2 || api);
            zone_label->setVisible(api);
            zone->setVisible(api);
            user_label->setVisible(dyndns2 || api);
            user->setVisible(dyndns2 || api);
            pass_label->setVisible(dyndns2 || api);
            pass->setVisible(dyndns2 || api);
            url_label->setVisible(url_mode);
            url->setVisible(url_mode);
        };
        QObject::connect(kind,
                         QOverload<int>::of(&QComboBox::currentIndexChanged),
                         &dlg, [set_kind](int) { set_kind(); });
        set_kind();
        auto* bb = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dlg);
        bb->button(QDialogButtonBox::Ok)->setText(tr("Aceptar"));
        bb->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        QObject::connect(bb, &QDialogButtonBox::accepted, &dlg,
                         &QDialog::accept);
        QObject::connect(bb, &QDialogButtonBox::rejected, &dlg,
                         &QDialog::reject);
        lay->addWidget(bb);
        if (dlg.exec() != QDialog::Accepted) return {};
        const QString k = kind->currentData().toString();
        const bool dyndns2 = k == QLatin1String("noip") ||
                             k == QLatin1String("dyndns") ||
                             k == QLatin1String("ovh");
        const bool api = k == QLatin1String("cpanel_api");
        const bool url_mode = !dyndns2 && !api;
        if ((dyndns2 || api) && host->text().trimmed().isEmpty()) {
            QMessageBox::warning(parent, tr("DNS dinámico"),
                                 tr("Falta el host."));
            return {};
        }
        if (url_mode && url->text().trimmed().isEmpty()) {
            QMessageBox::warning(parent, tr("DNS dinámico"),
                                 tr("Falta la URL de actualización."));
            return {};
        }
        if ((dyndns2 || api) && existing.isEmpty() &&
            pass->text().isEmpty()) {
            QMessageBox::warning(parent, tr("DNS dinámico"),
                                 tr("Falta la contraseña o el token."));
            return {};
        }
        QJsonObject out = existing;
        out[QStringLiteral("kind")] = k;
        QString shown = name->text().trimmed();
        if (shown.isEmpty())
            shown = host->text().trimmed().isEmpty()
                        ? kind->currentText()
                        : host->text().trimmed();
        out[QStringLiteral("name")] = shown;
        out[QStringLiteral("host")] = host->text().trimmed();
        out[QStringLiteral("zone")] = zone->text().trimmed();
        out[QStringLiteral("user")] = user->text().trimmed();
        out[QStringLiteral("url")] = url->text().trimmed();
        out[QStringLiteral("interval_min")] = interval->value();
        out[QStringLiteral("enabled")] = enabled->isChecked();
        if (!pass->text().isEmpty()) {
            out[QStringLiteral("password_dpapi")] = QString::fromLatin1(
                dpapi_protect(pass->text().toUtf8()).toBase64());
        }
        return out;
    }

    // Ajustes de la recepción i (remote_audio.receivers[i]); vacío si no
    // existe esa ranura.
    QJsonObject remote_receiver_data(int index) const {
        const QJsonArray recv = config_object()
                                    .value(QStringLiteral("remote_audio"))
                                    .toObject()
                                    .value(QStringLiteral("receivers"))
                                    .toArray();
        if (index < 0 || index >= recv.size()) return QJsonObject();
        return recv.at(index).toObject();
    }

    // Arranca el cliente de la recepción i en silencio (sin salidas: la
    // reproducción la activa el monitor con Shift+N, como la app).
    bool start_receiver_runtime(int index, bool announce_errors) {
        const QJsonObject d = remote_receiver_data(index);
        QString host;
        int port = 8765;
        if (!receiver_parse_address(
                d.value(QStringLiteral("address")).toString(), &host, &port)) {
            if (announce_errors)
                announce(tr("La recepción %1 no tiene una dirección válida")
                             .arg(index + 1));
            return false;
        }
        QString fp;
        if (!receiver_normalize_fingerprint(
                d.value(QStringLiteral("fingerprint")).toString(), &fp)) {
            if (announce_errors) announce(tr("Huella SHA-256 inválida"));
            return false;
        }
        if (!receiver_codecs_.loaded) {
            QString cerr;
            if (!receiver_codecs_.load(&cerr)) {
                if (announce_errors) announce(cerr);
                return false;
            }
        }
        receivers_rt_[index].reset();
        auto rt = std::make_unique<RemoteReceiverRuntime>();
        rt->name = d.value(QStringLiteral("name")).toString();
        if (rt->name.isEmpty())
            rt->name = tr("Recepción %1").arg(index + 1);
        rt->host = host;
        rt->port = port;
        rt->username = d.value(QStringLiteral("username")).toString();
        rt->password = d.value(QStringLiteral("token")).toString();
        rt->fingerprint_hex = fp;
        rt->bitrate = migrate_opus_bitrate_cpp(
            d.value(QStringLiteral("bitrate")).toInt(128000), 128000);
        // Cadena de hora: esta recepción pide la hora del principal solo si
        // es la fuente elegida (como clock_index en remote_controller.py).
        {
            int chain_send = 0, chain_follow = 0, chain_source = -1;
            srb_chain_clock_config(&chain_send, &chain_follow, &chain_source);
            rt->clock_index =
                chain_follow && chain_source == index ? index : -1;
        }
        rt->volume = d.value(QStringLiteral("volume")).toDouble(1.0);
        const int buf = d.value(QStringLiteral("buffer_ms")).toInt(400);
        rt->fifo_cap_frames = static_cast<std::size_t>(
                                  qBound(40, buf, 5000)) *
                              44100 / 1000;
        rt->codecs = &receiver_codecs_;
        QPointer<ShellWindow> guard(this);
        const int slot = index;
        rt->on_state = [guard, slot](const QString& state) {
            if (!guard) return;
            QMetaObject::invokeMethod(
                guard.data(),
                [guard, slot, state]() {
                    if (!guard) return;
                    auto& rt2 = guard->receivers_rt_[slot];
                    if (rt2)
                        guard->announce(rt2->name + QStringLiteral(", ") +
                                        state);
                },
                Qt::QueuedConnection);
        };
        rt->start();
        receivers_rt_[index] = std::move(rt);
        return true;
    }

    // Salidas de monitorización de la recepción i: solo si su monitor está
    // activado (Shift+N), como el monitor remoto de la app actual. Los
    // destinos "encoder:<id>" y "recording" los sirve receiver_monitor_sink.
    void apply_receiver_outputs(int index) {
        auto& rt = receivers_rt_[index];
        if (!rt) return;
        QVector<int> devices;
        QVector<QString> encoder_ids;
        bool to_recording = false;
        if (remote_monitor_slots_.contains(index)) {
            const QJsonObject d = remote_receiver_data(index);
            const QJsonObject audio =
                config_object().value(QStringLiteral("audio")).toObject();
            const QJsonArray dests =
                d.value(QStringLiteral("monitor_destinations")).toArray();
            for (const QJsonValue& v : dests) {
                const QString dest = v.toString();
                int dev = -2;
                double gain = 1.0;
                if (dest == QStringLiteral("monitor") ||
                    dest == QStringLiteral("monitor2")) {
                    monitor_output(audio, dest, &dev, &gain);
                } else if (dest == QStringLiteral("principal")) {
                    master_output(audio, &dev, &gain);
                } else if (dest == QStringLiteral("master2")) {
                    master2_output(audio, &dev, &gain);
                } else if (dest == QStringLiteral("recording")) {
                    to_recording = true;
                    continue;
                } else if (dest.startsWith(QStringLiteral("encoder:"))) {
                    const QString id = dest.mid(QStringLiteral("encoder:").size());
                    if (!id.isEmpty() && !encoder_ids.contains(id)) {
                        encoder_ids.append(id);
                    }
                    continue;
                } else {
                    continue;
                }
                if (dev == -1) dev = srb_audio_default_output();
                if (dev >= 0 && !devices.contains(dev)) devices.append(dev);
            }
        }
        rt->set_outputs(devices);
        if (encoder_ids.isEmpty() && !to_recording) {
            rt->set_sink_hook(nullptr);
        } else {
            rt->set_sink_hook(
                [this, index, encoder_ids, to_recording](const float* data,
                                                         std::size_t frames) {
                    receiver_monitor_sink(index, encoder_ids, to_recording,
                                          data, frames);
                });
        }
    }

    // Monitorización remota hacia la grabación local y los encoders al aire,
    // con el volumen de la recepción, como el monitor remoto de la app
    // actual (monitor_candidates). Se ejecuta en el hilo de red.
    void receiver_monitor_sink(int index, const QVector<QString>& encoder_ids,
                               bool to_recording, const float* data,
                               std::size_t frames) {
        auto& rt = receivers_rt_[index];
        if (!rt || !data || !frames) return;
        const float volume = static_cast<float>(rt->volume);
        std::vector<float> scaled(data, data + frames * 2);
        if (volume != 1.0f) {
            for (float& s : scaled) s *= volume;
        }
        if (to_recording && recording_.load() && rec_queue_) {
            srb_recording_queue_push(rec_queue_, scaled.data(), frames,
                                     (std::size_t)44100 * 5);
        }
        if (encoder_ids.isEmpty()) return;
        std::vector<unsigned char> pcm(frames * 4);
        std::lock_guard<std::mutex> lock(encoders_mutex_);
        for (const auto& enc : encoders_rt_) {
            if (!enc || !enc->connected.load() || !enc->queue) continue;
            if (!encoder_ids.contains(
                    enc->config.value(QStringLiteral("id")).toString())) {
                continue;
            }
            srb_pcm16le(pcm.data(), scaled.data(), scaled.size());
            srb_encoder_queue_push(enc->queue,
                reinterpret_cast<const char*>(pcm.data()), pcm.size());
        }
    }

    // Shift+1..0: activa o desactiva el monitor de la recepción, como
    // _toggle_remote_monitor de main_app.py.
    void toggle_remote_monitor(int index) {
        if (index < 0 || index >= 10) return;
        if (remote_monitor_slots_.contains(index)) {
            remote_monitor_slots_.remove(index);
            apply_receiver_outputs(index);
            announce(tr("Monitor remoto %1 desactivado").arg(index + 1));
            return;
        }
        const QJsonObject d = remote_receiver_data(index);
        if (d.isEmpty()) {
            announce(tr("La recepción %1 no está configurada").arg(index + 1));
            return;
        }
        bool any_supported = false;
        const QJsonArray dests =
            d.value(QStringLiteral("monitor_destinations")).toArray();
        for (const QJsonValue& v : dests) {
            const QString s = v.toString();
            if (s == QStringLiteral("monitor") ||
                s == QStringLiteral("monitor2") ||
                s == QStringLiteral("principal") ||
                s == QStringLiteral("master2")) {
                any_supported = true;
                break;
            }
        }
        if (!any_supported) {
            announce(tr("Seleccione salidas de monitorización en recepciones remotas"));
            return;
        }
        if (!receivers_rt_[index]) {
            announce(tr("%1, silenciada, conectando")
                         .arg(d.value(QStringLiteral("name"))
                                  .toString()
                                  .isEmpty()
                              ? tr("Recepción %1").arg(index + 1)
                              : d.value(QStringLiteral("name")).toString()));
            if (!start_receiver_runtime(index, true)) return;
        }
        remote_monitor_slots_.insert(index);
        apply_receiver_outputs(index);
        announce(tr("Monitor remoto %1 activado").arg(index + 1));
    }

    // Autoconexión al arrancar, como la app: recepciones con usuario,
    // token y dirección arrancan en silencio (sin salidas).
    void receivers_autostart() {
        for (int i = 0; i < 10; ++i) {
            const QJsonObject d = remote_receiver_data(i);
            if (d.isEmpty()) continue;
            if (d.value(QStringLiteral("username")).toString().isEmpty() ||
                d.value(QStringLiteral("token")).toString().isEmpty() ||
                d.value(QStringLiteral("address")).toString().isEmpty())
                continue;
            start_receiver_runtime(i, false);
        }
    }

    void stop_all_receivers() {
        for (int i = 0; i < 10; ++i) receivers_rt_[i].reset();
        remote_monitor_slots_.clear();
    }

    QString recepciones_selftest() {
        QString h;
        int prt = 0;
        if (!receiver_parse_address(QStringLiteral("reina.ejemplo.es:9000"),
                                    &h, &prt) ||
            h != QStringLiteral("reina.ejemplo.es") || prt != 9000)
            return QStringLiteral("fallo: dirección con puerto");
        if (!receiver_parse_address(QStringLiteral("tls://reina.ejemplo.es"),
                                    &h, &prt) ||
            h != QStringLiteral("reina.ejemplo.es") || prt != 8765)
            return QStringLiteral("fallo: dirección sin puerto");
        QString fp;
        QString raw;
        for (int i = 0; i < 64; ++i) raw += QLatin1Char('a');
        if (!receiver_normalize_fingerprint(raw, &fp) || fp != raw)
            return QStringLiteral("fallo: huella válida");
        if (receiver_normalize_fingerprint(QStringLiteral("zz"), &fp))
            return QStringLiteral("fallo: huella corta aceptada");
        if (!receiver_normalize_fingerprint(QString(), &fp) || !fp.isEmpty())
            return QStringLiteral("fallo: huella vacía");
        if (migrate_opus_bitrate_cpp(705601, 128000) != 512000)
            return QStringLiteral("fallo: migración de bitrate");
        // Resolución de salidas de monitorización sobre una config mínima.
        QJsonObject audio;
        audio[QStringLiteral("monitor_enabled")] = true;
        audio[QStringLiteral("monitor_device_id")] = 3;
        int dev = -99;
        double gain = 0;
        monitor_output(audio, QStringLiteral("monitor"), &dev, &gain);
        if (dev != 3) return QStringLiteral("fallo: salida monitor");
        return QStringLiteral("ok");
    }

    static QByteArray bridge_sender_key(const QJsonObject& item) {
        return QJsonDocument(QJsonArray{item.value(QStringLiteral("host")),
            item.value(QStringLiteral("port")), item.value(QStringLiteral("room"))})
            .toJson(QJsonDocument::Compact);
    }

    QJsonArray bridge_sender_entries() const {
        return config_object().value(QStringLiteral("system")).toObject()
            .value(QStringLiteral("remote_bridge_senders")).toArray();
    }

    bool save_bridge_senders(const QJsonArray& entries) {
        QJsonObject system = config_object().value(QStringLiteral("system")).toObject();
        system[QStringLiteral("remote_bridge_senders")] = entries;
        QString error;
        return save_sections(QJsonObject{{QStringLiteral("system"), system}}, &error);
    }

    void bridge_sender_trust(const QByteArray& key, const QJsonObject& snapshot,
                             const QString& pin) {
        if (bridge_trust_open_ || !remote_server_) return;
        auto entries = bridge_sender_entries();
        qsizetype index = -1;
        for (qsizetype i = 0; i < entries.size(); ++i) {
            if (entries.at(i).toObject() == snapshot) { index = i; break; }
        }
        if (index < 0 || !snapshot.value(QStringLiteral("fingerprint")).toString().isEmpty() ||
            !std::any_of(remote_server_->bridges.begin(), remote_server_->bridges.end(),
                         [&key, &snapshot](const auto& rt) { return rt.key == key && rt.config == snapshot; })) return;
        bridge_trust_open_ = true;
        const auto answer = QMessageBox::question(this, tr("Confianza del puente de emisión"),
            tr("Puente %1:%2. Comprueba la huella con el administrador:\n%3\n¿Confiar permanentemente?")
                .arg(snapshot.value(QStringLiteral("host")).toString())
                .arg(snapshot.value(QStringLiteral("port")).toInt()).arg(pin),
            QMessageBox::Yes | QMessageBox::No, QMessageBox::No);
        bridge_trust_open_ = false;
        if (answer != QMessageBox::Yes || !remote_server_ || entries != bridge_sender_entries()) return;
        QJsonObject accepted = snapshot;
        accepted[QStringLiteral("fingerprint")] = pin;
        entries.replace(index, accepted);
        if (save_bridge_senders(entries)) {
            refresh_bridge_senders();
        } else {
            QMessageBox::warning(this, tr("Puente"), tr("No se pudo guardar la confianza."));
        }
    }

    void refresh_bridge_senders() {
        if (!remote_server_ || !remote_server_->server) return;
        const auto entries = bridge_sender_entries();
        auto& active = remote_server_->bridges;
        active.erase(std::remove_if(active.begin(), active.end(), [&entries](const auto& rt) {
            return std::none_of(entries.begin(), entries.end(), [&](const QJsonValue& item) {
                return item.toObject() == rt.config;
            });
        }), active.end());
        static const QRegularExpression room_pattern(QStringLiteral("^[A-Za-z0-9_-]{16,128}$"));
        for (const QJsonValue& entry : entries) {
            const auto item = entry.toObject();
            const auto key = bridge_sender_key(item);
            if (std::any_of(active.begin(), active.end(), [&key](const auto& rt) { return rt.key == key; })) continue;
            srb_bridge_sender::Config conf;
            conf.host = item.value(QStringLiteral("host")).toString().trimmed();
            conf.port = item.value(QStringLiteral("port")).toInt(8766);
            conf.room = item.value(QStringLiteral("room")).toString();
            conf.username = item.value(QStringLiteral("username")).toString();
            conf.password = item.value(QStringLiteral("password")).toString();
            if (conf.host.isEmpty() || conf.port < 1 || conf.port > 65535 ||
                conf.username.isEmpty() || conf.password.isEmpty() ||
                !room_pattern.match(conf.room).hasMatch() ||
                !receiver_normalize_fingerprint(item.value(QStringLiteral("fingerprint")).toString(),
                                                &conf.fingerprint)) continue;
            QPointer<ShellWindow> guard(this);
            try {
                auto sender = std::make_unique<srb_bridge_sender::Sender>(remote_server_->server,
                    srb_ds_serve_carrier, std::move(conf), [guard, key, item](const QString& pin) {
                        if (!guard) return;
                        QMetaObject::invokeMethod(guard.data(), [guard, key, item, pin] {
                            if (guard) guard->bridge_sender_trust(key, item, pin);
                        }, Qt::QueuedConnection);
                    });
                active.push_back({key, item, std::move(sender)});
            } catch (...) {
                announce(tr("No se pudo iniciar un puente de emisión remota"));
            }
        }
    }

    void manage_bridge_senders() {
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Puentes de emisión remota"));
        auto* layout = new QVBoxLayout(&dialog);
        auto* list = new QListWidget(&dialog);
        list->setAccessibleName(tr("Túneles de emisión configurados"));
        layout->addWidget(list);
        QJsonArray drafts = bridge_sender_entries();
        const auto refresh = [&] {
            list->clear();
            for (const QJsonValue& item : drafts) {
                const auto d = item.toObject();
                list->addItem(tr("%1:%2, %3").arg(d.value(QStringLiteral("host")).toString())
                    .arg(d.value(QStringLiteral("port")).toInt(8766))
                    .arg(d.value(QStringLiteral("room")).toString()));
            }
        };
        const auto edit = [&](int row) {
            const QJsonObject old = row >= 0 ? drafts.at(row).toObject() : QJsonObject();
            QDialog editor(&dialog);
            editor.setWindowTitle(tr("Configurar túnel de emisión"));
            auto* form = new QFormLayout(&editor);
            const auto line = [&](const QString& key, const QString& label) {
                auto* field = new QLineEdit(old.value(key).toString(), &editor);
                field->setAccessibleName(label);
                form->addRow(label, field);
                return field;
            };
            auto* host = line(QStringLiteral("host"), tr("IP o nombre DNS del puente"));
            auto* port = new QSpinBox(&editor);
            port->setRange(1, 65535);
            port->setValue(old.value(QStringLiteral("port")).toInt(8766));
            port->setAccessibleName(tr("Puerto del puente"));
            form->addRow(tr("Puerto"), port);
            auto* user = line(QStringLiteral("username"), tr("Usuario del puente"));
            auto* password = line(QStringLiteral("password"), tr("Contraseña del puente"));
            password->setEchoMode(QLineEdit::Password);
            auto* room = line(QStringLiteral("room"), tr("Identificador de conexión"));
            auto* buttons = new QDialogButtonBox(QDialogButtonBox::Save | QDialogButtonBox::Cancel, &editor);
            form->addRow(buttons);
            connect(buttons, &QDialogButtonBox::rejected, &editor, &QDialog::reject);
            connect(buttons, &QDialogButtonBox::accepted, &editor, [&] {
                static const QRegularExpression pattern(QStringLiteral("^[A-Za-z0-9_-]{16,128}$"));
                if (host->text().trimmed().isEmpty() || user->text().trimmed().isEmpty() ||
                    password->text().isEmpty() || !pattern.match(room->text().trimmed()).hasMatch()) {
                    QMessageBox::warning(&editor, tr("Puente"), tr("Completa dirección y credenciales. El identificador necesita 16 a 128 letras, cifras, guiones o subrayados."));
                    return;
                }
                QJsonObject d = old;
                d.remove(QStringLiteral("token"));
                d[QStringLiteral("host")] = host->text().trimmed();
                d[QStringLiteral("port")] = port->value();
                d[QStringLiteral("username")] = user->text().trimmed();
                d[QStringLiteral("password")] = password->text();
                d[QStringLiteral("room")] = room->text().trimmed();
                if (d.value(QStringLiteral("host")) != old.value(QStringLiteral("host")) ||
                    d.value(QStringLiteral("port")) != old.value(QStringLiteral("port"))) {
                    d[QStringLiteral("fingerprint")] = QString();
                }
                for (qsizetype i = 0; i < drafts.size(); ++i) {
                    if (i != row && bridge_sender_key(drafts.at(i).toObject()) == bridge_sender_key(d)) {
                        QMessageBox::warning(&editor, tr("Puente"), tr("El túnel ya está configurado."));
                        return;
                    }
                }
                if (row < 0) drafts.append(d); else drafts.replace(row, d);
                editor.accept();
            });
            if (editor.exec() == QDialog::Accepted) refresh();
        };
        auto* add = new QPushButton(tr("Añadir túnel"), &dialog);
        auto* change = new QPushButton(tr("Editar túnel"), &dialog);
        auto* remove = new QPushButton(tr("Eliminar túnel"), &dialog);
        layout->addWidget(add);
        layout->addWidget(change);
        layout->addWidget(remove);
        connect(add, &QPushButton::clicked, &dialog, [&] { edit(-1); });
        connect(change, &QPushButton::clicked, &dialog, [&] { if (list->currentRow() >= 0) edit(list->currentRow()); });
        connect(remove, &QPushButton::clicked, &dialog, [&] {
            if (list->currentRow() >= 0) { drafts.removeAt(list->currentRow()); refresh(); }
        });
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Save | QDialogButtonBox::Cancel, &dialog);
        layout->addWidget(buttons);
        connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
        connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        refresh();
        if (dialog.exec() != QDialog::Accepted) return;
        if (!save_bridge_senders(drafts)) {
            QMessageBox::warning(this, tr("Puentes de emisión remota"), tr("No se pudieron guardar los túneles."));
            return;
        }
        refresh_bridge_senders();
    }

    void configure_remote_server() {
        const QJsonObject cfg = config_object();
        QJsonObject rs = cfg.value(QStringLiteral("remote_server")).toObject();
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Configurar servidor de audio remoto"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* form = new QFormLayout(&dialog);
        auto* enabled = new QCheckBox(tr("Activar servidor de audio remoto"), &dialog);
        enabled->setChecked(rs.value(QStringLiteral("enabled")).toBool(false));
        auto* port = new QSpinBox(&dialog);
        port->setRange(1, 65535);
        port->setValue(rs.value(QStringLiteral("port")).toInt(8765));
        port->setAccessibleName(tr("Puerto de escucha"));
        form->addRow(enabled);
        form->addRow(tr("Puerto de escucha:"), port);
        auto* use_vst = new QCheckBox(tr("Enviar señal procesada por VST"), &dialog);
        use_vst->setChecked(rs.value(QStringLiteral("use_vst")).toBool(false));
        form->addRow(use_vst);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
        QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        form->addRow(buttons);
        if (dialog.exec() != QDialog::Accepted) return;
        rs[QStringLiteral("enabled")] = enabled->isChecked();
        rs[QStringLiteral("port")] = port->value();
        rs[QStringLiteral("use_vst")] = use_vst->isChecked();
        QJsonObject sections;
        sections[QStringLiteral("remote_server")] = rs;
        QString error;
        if (!save_sections(sections, &error)) {
            QMessageBox::warning(this, tr("Servidor remoto"),
                                 tr("No se pudo guardar la configuración."));
            return;
        }
        QString rt_error;
        remote_server_runtime_reload(&rt_error, false);
        refresh_bridge_senders();
        if (!rt_error.isEmpty())
            announce(tr("Servidor remoto: %1").arg(rt_error));
        else
            announce(tr("Configuración del servidor remoto guardada"));
    }

    void manage_remote_users() {
        const QString path = QDir(remote_data_dir(config_path_))
            .filePath(QStringLiteral("remote_users.json"));
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Gestionar usuarios de audio remoto"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        auto* listing = new QListWidget(&dialog);
        listing->setAccessibleName(tr("Usuarios del servidor de esta instancia"));
        layout->addWidget(listing);

        auto selected = [&]() -> QString {
            QListWidgetItem* item = listing->currentItem();
            return item ? item->data(Qt::UserRole).toString() : QString();
        };
        auto refresh = [&]() {
            const QString current = selected();
            listing->clear();
            // 4b: con el servidor nativo activo se listarán las conexiones.
            const QJsonObject users = remote_users_read(path);
            const QStringList names = users.keys();
            for (const QString& name : names) {
                const QJsonObject entry = users.value(name).toObject();
                const bool on = entry.value(QStringLiteral("enabled")).toBool(true);
                const int kb = wire_bitrate_cpp(
                    entry.value(QStringLiteral("maximum")).toInt(256000)) / 1000;
                QListWidgetItem* item = new QListWidgetItem(
                    name + (on ? tr(" - Activo") : tr(" - Desactivado"))
                    + tr(" - Máximo %1 kbps").arg(kb)
                    + tr(" - Sin conexiones"));
                item->setData(Qt::UserRole, name);
                listing->addItem(item);
                if (name == current) listing->setCurrentItem(item);
            }
            if (listing->currentRow() < 0 && listing->count())
                listing->setCurrentRow(0);
        };

        auto edit = [&](bool create) {
            const QString name = create ? QString() : selected();
            if (!create && name.isEmpty()) return;
            const QJsonObject users = remote_users_read(path);
            const QJsonObject entry = users.value(name).toObject();
            QDialog editor(&dialog);
            editor.setWindowTitle(create ? tr("Crear usuario") : tr("Editar usuario"));
            editor.setAccessibleName(editor.windowTitle());
            auto* form = new QFormLayout(&editor);
            auto* user = new QLineEdit(name, &editor);
            user->setAccessibleName(tr("Nombre de usuario"));
            user->setReadOnly(!create);
            auto* password = new QLineEdit(&editor);
            password->setAccessibleName(create
                ? tr("Contraseña")
                : tr("Nueva contraseña, dejar vacía para conservar"));
            password->setEchoMode(QLineEdit::Password);
            auto* enabled = new QCheckBox(tr("Usuario activo"), &editor);
            enabled->setChecked(entry.value(QStringLiteral("enabled")).toBool(true));
            auto* maximum = new QComboBox(&editor);
            maximum->setAccessibleName(tr("Bitrate máximo autorizado"));
            for (int kb = 6; kb <= 512; ++kb)
                maximum->addItem(tr("Opus %1 kbps").arg(kb), kb * 1000);
            const int cur = migrate_opus_bitrate_cpp(
                entry.value(QStringLiteral("maximum")).toInt(256000));
            const int idx = maximum->findData(cur);
            if (idx >= 0) maximum->setCurrentIndex(idx);
            form->addRow(tr("Usuario"), user);
            form->addRow(tr("Contraseña"), password);
            form->addRow(enabled);
            form->addRow(tr("Bitrate máximo"), maximum);
            auto* buttons = new QDialogButtonBox(
                QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &editor);
            QObject::connect(buttons, &QDialogButtonBox::accepted, &editor, &QDialog::accept);
            QObject::connect(buttons, &QDialogButtonBox::rejected, &editor, &QDialog::reject);
            form->addRow(buttons);
            if (editor.exec() != QDialog::Accepted) return;
            // RemoteUsers.put de la app: mismas validaciones y formato.
            QJsonObject all = remote_users_read(path);
            const QString uname = user->text().trimmed();
            QString fail;
            if (uname.isEmpty() || uname.size() > 128
                || (create && password->text().isEmpty()))
                fail = tr("Usuario o contraseña inválidos");
            else if (create && all.contains(uname))
                fail = tr("El usuario ya existe");
            QJsonObject e = all.value(uname).toObject();
            if (fail.isEmpty() && !password->text().isEmpty()) {
                QByteArray salt(16, 0);
                auto* rng = QRandomGenerator::system();
                for (int i = 0; i < 16; i += 4) {
                    const quint32 v = rng->generate();
                    salt[i] = char(v & 0xff);
                    salt[i + 1] = char((v >> 8) & 0xff);
                    salt[i + 2] = char((v >> 16) & 0xff);
                    salt[i + 3] = char((v >> 24) & 0xff);
                }
                e[QStringLiteral("salt")] = QString::fromLatin1(salt.toHex());
                e[QStringLiteral("digest")] = QString::fromLatin1(
                    remote_user_digest(password->text(), salt).toHex());
            }
            if (fail.isEmpty()
                && e.value(QStringLiteral("digest")).toString().isEmpty())
                fail = tr("Se requiere contraseña");
            if (!fail.isEmpty()) {
                QMessageBox::warning(&dialog, tr("Usuario"), fail);
                return;
            }
            e[QStringLiteral("enabled")] = enabled->isChecked();
            e[QStringLiteral("maximum")] = migrate_opus_bitrate_cpp(
                maximum->currentData().toInt());
            all[uname] = e;
            remote_users_save(path, all);
            refresh();
        };

        auto remove_user = [&]() {
            const QString name = selected();
            if (name.isEmpty()) return;
            if (QMessageBox::question(&dialog, tr("Eliminar usuario"),
                                      tr("¿Eliminar %1?").arg(name))
                    != QMessageBox::Yes)
                return;
            QJsonObject all = remote_users_read(path);
            all.remove(name);
            remote_users_save(path, all);
            refresh();
        };

        const QVector<QPair<QString, std::function<void()>>> buttons = {
            {tr("Crear usuario"), [&] { edit(true); }},
            {tr("Editar usuario"), [&] { edit(false); }},
            {tr("Eliminar usuario"), remove_user},
            // 4b: desconexión en vivo; sin servidor activo no hace nada.
            {tr("Desconectar usuario"), [] {}},
            {tr("Actualizar conexiones"), refresh},
            {tr("Cerrar"), [&dialog] { dialog.accept(); }},
        };
        for (const auto& b : buttons) {
            auto* button = new QPushButton(b.first, &dialog);
            QObject::connect(button, &QPushButton::clicked, &dialog, b.second);
            layout->addWidget(button);
        }
        refresh();
        dialog.exec();
    }

    void manage_remote_sources() {
        const QJsonObject cfg = config_object();
        const QJsonObject ra = cfg.value(QStringLiteral("remote_audio")).toObject();
        QSet<QString> selected;
        for (const QJsonValue& v : ra.value(QStringLiteral("send_sources")).toArray())
            selected.insert(v.toString());

        QVector<QPair<QString, QStringList>> sources = {
            {tr("Principal"), {QStringLiteral("deck_1_Principal"),
                               QStringLiteral("deck_5_Principal B")}},
            {tr("Sintonías"), {QStringLiteral("deck_2_Sintonías")}},
            {tr("Auxiliar"), {QStringLiteral("deck_3_Auxiliar")}},
            {tr("Locuciones horarias"), {QStringLiteral("deck_4_Hora")}},
            {tr("Toks"), {QStringLiteral("deck_90_Toks")}},
            {tr("AutoIntros"), {QStringLiteral("deck_6_AutoIntro")}},
            {tr("Cartuchera"), {QStringLiteral("deck_92_Pisador")}},
            {tr("Retransmisión"), {QStringLiteral("relay")}},
        };
        for (int i = 1; i <= 4; ++i)
            sources.append({tr("Micrófono %1").arg(i),
                            {QStringLiteral("mic_%1").arg(i)}});
        for (int i = 1; i <= 4; ++i)
            sources.append({tr("Línea de entrada %1").arg(i),
                            {QStringLiteral("line_%1").arg(i)}});
        // La app muestra siempre las diez recepciones, con nombre o sin él.
        QJsonArray recv = ra.value(QStringLiteral("receivers")).toArray();
        while (recv.size() < 10) recv.append(QJsonObject());
        for (int i = 0; i < 10; ++i) {
            const QString rname =
                recv.at(i).toObject().value(QStringLiteral("name")).toString();
            sources.append({tr("Recepción %1: %2").arg(i + 1).arg(rname),
                            {QStringLiteral("remote:%1").arg(i + 1)}});
        }

        QDialog dialog(this);
        dialog.setWindowTitle(tr("Fuentes del servidor de audio remoto"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        layout->addWidget(new QLabel(
            tr("Selecciona únicamente las fuentes que deseas transmitir."), &dialog));
        auto* scroll = new QScrollArea(&dialog);
        scroll->setWidgetResizable(true);
        auto* panel = new QWidget;
        auto* items = new QVBoxLayout(panel);
        QVector<QPair<QCheckBox*, QStringList>> checks;
        for (const auto& s : sources) {
            auto* check = new QCheckBox(s.first, panel);
            check->setAccessibleName(s.first);
            bool on = false;
            for (const QString& key : s.second)
                if (selected.contains(key)) { on = true; break; }
            check->setChecked(on);
            items->addWidget(check);
            checks.append({check, s.second});
        }
        scroll->setWidget(panel);
        layout->addWidget(scroll);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
        buttons->button(QDialogButtonBox::Ok)->setText(tr("Guardar"));
        buttons->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog, &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::reject);
        layout->addWidget(buttons);
        if (dialog.exec() != QDialog::Accepted) return;

        QSet<QString> new_sources;
        for (const auto& c : checks)
            if (c.first->isChecked())
                for (const QString& key : c.second) new_sources.insert(key);
        bool any_remote = false;
        for (const QString& key : new_sources)
            if (key.startsWith(QStringLiteral("remote:"))) { any_remote = true; break; }
        if (any_remote
            && QMessageBox::question(this, tr("Retorno de audio"),
                tr("Has seleccionado recepciones remotas para transmitir. "
                   "Esto puede producir un bucle de audio. ¿Guardar igualmente?"),
                QMessageBox::Yes | QMessageBox::No, QMessageBox::No)
                != QMessageBox::Yes)
            return;
        QStringList list = new_sources.values();
        list.sort();
        QJsonObject ra_new = ra;
        ra_new[QStringLiteral("send_sources")] = QJsonArray::fromStringList(list);
        QJsonObject sections;
        sections[QStringLiteral("remote_audio")] = ra_new;
        QString error;
        if (!save_sections(sections, &error)) {
            QMessageBox::warning(this, tr("Fuentes del servidor de audio remoto"),
                                 tr("No se pudo guardar: %1").arg(error));
        }
    }

    void show_remote_server_identity() {
        const QJsonObject rs = config_object()
            .value(QStringLiteral("remote_server")).toObject();
        const QString cert_path = rs.value(QStringLiteral("certificate")).toString();
        if (cert_path.isEmpty()) {
            QMessageBox::warning(this, tr("Servidor remoto"),
                tr("La identidad del servidor todavía no está disponible. "
                   "Consulta error.log."));
            return;
        }
        QFile cert_file(cert_path);
        QString fingerprint;
        if (cert_file.open(QIODevice::ReadOnly | QIODevice::Text)) {
            const QString pem = QString::fromLatin1(cert_file.readAll());
            const QString begin = QStringLiteral("-----BEGIN CERTIFICATE-----");
            const QString end = QStringLiteral("-----END CERTIFICATE-----");
            const int b = pem.indexOf(begin);
            const int e = pem.indexOf(end);
            if (b >= 0 && e > b) {
                const QByteArray der = QByteArray::fromBase64(
                    pem.mid(b + begin.size(), e - b - begin.size()).toLatin1());
                if (!der.isEmpty())
                    fingerprint = QString::fromLatin1(
                        QCryptographicHash::hash(der, QCryptographicHash::Sha256).toHex());
            }
        }
        if (fingerprint.isEmpty()) {
            QMessageBox::warning(this, tr("Servidor remoto"),
                                 tr("No se pudo leer el certificado."));
            return;
        }
        QString host = rs.value(QStringLiteral("host")).toString();
        if (host.isEmpty() || host == QStringLiteral("0.0.0.0")
            || host == QStringLiteral("::"))
            host = QHostInfo::localHostName();
        const QString port = QString::number(
            rs.value(QStringLiteral("port")).toInt(8765));

        QDialog dialog(this);
        dialog.setWindowTitle(tr("Datos del servidor de audio remoto"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        auto* form = new QFormLayout;
        layout->addLayout(form);
        const QVector<QPair<QString, QString>> fields = {
            {tr("Nombre local del servidor"), host},
            {tr("Puerto"), port},
            {tr("Huella SHA-256"), fingerprint},
        };
        for (const auto& f : fields) {
            auto* field = new QLineEdit(f.second, &dialog);
            field->setReadOnly(true);
            field->setAccessibleName(f.first);
            form->addRow(f.first, field);
            auto* copy = new QPushButton(tr("Copiar %1").arg(f.first.toLower()), &dialog);
            const QString value = f.second;
            QObject::connect(copy, &QPushButton::clicked, &dialog, [value] {
                QApplication::clipboard()->setText(value);
            });
            form->addRow(QString(), copy);
        }
        layout->addWidget(new QLabel(tr(
            "Para conexiones externas utiliza la dirección pública o DNS "
            "alcanzable. Comparte las credenciales individuales y la huella "
            "por un canal de confianza."), &dialog));
        auto* close = new QPushButton(tr("Cerrar"), &dialog);
        QObject::connect(close, &QPushButton::clicked, &dialog, &QDialog::accept);
        layout->addWidget(close);
        dialog.exec();
    }

    // Sin diálogos (modo --selftest): digest pbkdf2 idéntico al de la app
    // (vector de referencia de hashlib.pbkdf2_hmac), roundtrip del archivo
    // de usuarios y migración de bitrates heredados.
    QString remoto_selftest() {
        const QByteArray salt = QByteArray::fromHex("00112233445566778899aabbccddeeff");
        const QString digest = QString::fromLatin1(
            remote_user_digest(QStringLiteral("Clave de prueba \u00f1"), salt).toHex());
        if (digest != QStringLiteral(
                "845f2e0115cbfabe5864f55ad6749b5f4d02561da55ea9a297e31d5bf889b614"))
            return QStringLiteral("fallo-digest");
        const QString dir = QDir::temp().filePath(
            QStringLiteral("srb_shell_selftest_remoto"));
        QDir().mkpath(dir);
        const QString path = QDir(dir).filePath(QStringLiteral("remote_users.json"));
        QJsonObject users;
        QJsonObject entry;
        entry[QStringLiteral("salt")] = QString::fromLatin1(salt.toHex());
        entry[QStringLiteral("digest")] = digest;
        entry[QStringLiteral("enabled")] = true;
        entry[QStringLiteral("maximum")] = 128000;
        users[QStringLiteral("locutor")] = entry;
        if (!remote_users_save(path, users)) return QStringLiteral("fallo-guardar");
        const QJsonObject back = remote_users_read(path);
        const QJsonObject be = back.value(QStringLiteral("locutor")).toObject();
        if (be.value(QStringLiteral("digest")).toString() != digest
            || be.value(QStringLiteral("maximum")).toInt() != 128000)
            return QStringLiteral("fallo-leer");
        if (migrate_opus_bitrate_cpp(705601) != 512000
            || migrate_opus_bitrate_cpp(99999) != 256000
            || wire_bitrate_cpp(256002) != 256000)
            return QStringLiteral("fallo-migracion");
        return QStringLiteral("ok");
    }

    // Ayuda: mismos textos y comportamiento que la app actual.
    void show_text_dialog(const QString& title, const QString& accessible,
                          const QString& text, int w, int h) {
        QDialog dialog(this);
        dialog.setWindowTitle(title);
        dialog.resize(w, h);
        auto* lay = new QVBoxLayout(&dialog);
        auto* view = new QPlainTextEdit(&dialog);
        view->setLineWrapMode(QPlainTextEdit::NoWrap);
        view->setReadOnly(true);
        view->setTextInteractionFlags(Qt::TextSelectableByKeyboard |
                                      Qt::TextSelectableByMouse);
        view->setFocusPolicy(Qt::StrongFocus);
        view->setTabChangesFocus(true);
        view->setAccessibleName(accessible);
        view->setPlainText(text);
        lay->addWidget(view);
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Close, &dialog);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog,
                         &QDialog::reject);
        lay->addWidget(buttons);
        view->moveCursor(QTextCursor::Start);
        QTimer::singleShot(0, view, [view] { view->setFocus(); });
        dialog.exec();
    }

    void show_help_manual() {
        show_text_dialog(tr("Manual de ayuda - Servicios Radio Broadcaster"),
                         tr("Manual de ayuda"), help_manual_text(), 700, 500);
    }

    void show_change_history() {
        QString text;
        QFile f(QDir(QCoreApplication::applicationDirPath())
                    .filePath(QStringLiteral("historial_cambios.txt")));
        if (f.open(QIODevice::ReadOnly | QIODevice::Text)) {
            text = QString::fromUtf8(f.readAll()) + QStringLiteral("\n\n");
        }
        text += help_history_text();
        show_text_dialog(tr("Historial de cambios - Servicios Radio Broadcaster"),
                         tr("Historial de cambios"), text, 640, 480);
    }

    void show_build_info() {
        QString message = tr("Compilación sin información de rama y revisión.");
        QFile f(QDir(QCoreApplication::applicationDirPath())
                    .filePath(QStringLiteral("build_info.json")));
        if (f.open(QIODevice::ReadOnly)) {
            const QJsonObject o = QJsonDocument::fromJson(f.readAll()).object();
            if (o.contains(QStringLiteral("version")) &&
                o.contains(QStringLiteral("branch")) &&
                o.contains(QStringLiteral("commit"))) {
                message = tr("Versión: %1\nRama: %2\nRevisión: %3")
                              .arg(o.value(QStringLiteral("version")).toString(),
                                   o.value(QStringLiteral("branch")).toString(),
                                   o.value(QStringLiteral("commit")).toString());
            }
        }
        QMessageBox::information(
            this, tr("Acerca de Servicios Radio Broadcaster"), message);
    }

    void manage_pisadores(bool sintonias = false) {
        auto& current_pages = sintonias ? sintonia_pages_ : pisador_pages_;
        QVector<QJsonObject> pages = current_pages;
        if (pages.isEmpty()) return;
        int active = sintonias ? sintonia_page_ : (cart_page_ ? cart_page_->currentIndex() : 0);
        active = qBound(0, active, int(pages.size()) - 1);
        bool load_selected = false;
        QDialog dialog(this);
        dialog.setWindowTitle((sintonias ? tr("Gestor de sintonías") : tr("Gestor de pisadores")));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QVBoxLayout(&dialog);
        auto* pages_group = new QGroupBox(tr("Páginas"), &dialog);
        auto* page_form = new QFormLayout(pages_group);
        layout->addWidget(pages_group);
        auto* slots_group = new QGroupBox(sintonias ? tr("Sintonías") : tr("Pisadores"), &dialog);
        auto* slot_form = new QFormLayout(slots_group);
        layout->addWidget(slots_group, 1);

        auto* page_combo = new QComboBox(&dialog);
        page_combo->setAccessibleName((sintonias ? tr("Página de sintonías") : tr("Página de pisadores")));
        auto fill_pages = [&](int selected) {
            const QSignalBlocker blocker(page_combo);
            page_combo->clear();
            for (int i = 0; i < pages.size(); ++i) {
                page_combo->addItem(QStringLiteral("%1 - %2").arg(i + 1)
                    .arg(pages.at(i).value(QStringLiteral("name")).toString()));
            }
            page_combo->setCurrentIndex(selected);
        };
        fill_pages(active);
        page_form->addRow(tr("Página:"), page_combo);

        auto* page_name = new QLineEdit(&dialog);
        page_name->setAccessibleName(tr("Nombre de la página"));
        page_form->addRow(tr("Nombre de la página:"), page_name);

        auto* slot_rows_list = new QListWidget(&dialog);
        slot_rows_list->setAccessibleName((sintonias ? tr("Sintonías de la página") : tr("Pisadores de la página")));
        slot_form->addRow(slot_rows_list);
        auto* repeat = new QCheckBox(tr("Repetir sintonía seleccionada"), &dialog);
        auto* follow = new QCheckBox(tr("Aplicar el atenuador de música a la sintonía seleccionada"), &dialog);
        if (sintonias) {
            slot_form->addRow(repeat);
            slot_form->addRow(follow);
            connect(slot_rows_list, &QListWidget::currentRowChanged, &dialog, [&](int row) {
                const auto slot = row >= 0 && page_combo->currentIndex() >= 0
                    ? pisador_slot_at(pages.at(page_combo->currentIndex()), row) : QJsonObject{};
                const QSignalBlocker repeat_block(repeat), follow_block(follow);
                repeat->setChecked(slot.value(QStringLiteral("repeat")).toBool());
                follow->setChecked(slot.value(QStringLiteral("follow_duck")).toBool());
                repeat->setEnabled(row >= 0);
                follow->setEnabled(row >= 0);
            });
            auto toggle_option = [&](QCheckBox* check, const QString& key) {
                connect(check, &QCheckBox::toggled, &dialog, [&, key](bool enabled) {
                    const int row = slot_rows_list->currentRow();
                    const int page_index = page_combo->currentIndex();
                    if (row < 0 || page_index < 0) return;
                    auto page = pages.at(page_index);
                    auto slot = pisador_slot_at(page, row);
                    slot[key] = enabled;
                    pisador_set_slot(page, row, slot);
                    pages[page_index] = page;
                });
            };
            toggle_option(repeat, QStringLiteral("repeat"));
            toggle_option(follow, QStringLiteral("follow_duck"));
        } else {
            repeat->hide();
            follow->hide();
        }

        auto refresh_slot_rows = [&] {
            const int i = page_combo->currentIndex();
            page_name->setText(
                pages.at(i).value(QStringLiteral("name")).toString());
            slot_rows_list->clear();
            for (int j = 0; j < 10; ++j) {
                const QJsonObject slot = pisador_slot_at(pages.at(i), j);
                const QString name =
                    slot.value(QStringLiteral("name")).toString();
                const QString path =
                    slot.value(QStringLiteral("path")).toString();
                QString label;
                if (!path.isEmpty()) {
                    label = name.isEmpty() ? QFileInfo(path).fileName() : name;
                } else {
                    label = name.isEmpty() ? tr("Sin asignar") : name;
                }
                slot_rows_list->addItem(QStringLiteral("%1 - %2")
                    .arg(QString(QLatin1Char("1234567890"[j])), label));
            }
            slot_rows_list->setCurrentRow(0);
        };
        QObject::connect(page_name, &QLineEdit::textEdited, &dialog, [&] {
            const int i = page_combo->currentIndex();
            QJsonObject page = pages.at(i);
            QString name = page_name->text().trimmed();
            if (name.isEmpty()) {
                name = tr("Página %1").arg(i + 1);
            }
            page[QStringLiteral("name")] = name;
            pages[i] = page;
            page_combo->setItemText(i, QStringLiteral("%1 - %2")
                .arg(i + 1).arg(name));
        });
        QObject::connect(page_combo, &QComboBox::currentIndexChanged, &dialog,
                         [&](int) { refresh_slot_rows(); });

        QList<QWidget*> page_tab{page_combo, page_name};
        QList<QWidget*> slot_tab{slot_rows_list};
        if (sintonias) { slot_tab.append(repeat); slot_tab.append(follow); }
        auto add_cart_button = [&](QFormLayout* section, QList<QWidget*>& tab_order, const QString& label, auto action) {
            auto* button = new QPushButton(label, &dialog);
            button->setAutoDefault(false);
            if (label == tr("Cargar página"))
                button->setAccessibleDescription(tr("Guarda los cambios y activa la página seleccionada"));
            connect(button, &QPushButton::clicked, &dialog, action);
            section->addRow(button);
            tab_order.append(button);
        };
        add_cart_button(page_form, page_tab, tr("Cargar página"), [&] { load_selected = true; dialog.accept(); });
        add_cart_button(page_form, page_tab, tr("Añadir página"), [&] {
            QJsonObject page;
            page[QStringLiteral("name")] = tr("Página %1").arg(pages.size() + 1);
            pages.append(page);
            fill_pages(int(pages.size()) - 1);
            refresh_slot_rows();
        });
        add_cart_button(page_form, page_tab, tr("Quitar página"), [&] {
            if (pages.size() <= 1) return;
            const int i = page_combo->currentIndex();
            if (i < 0 || i >= pages.size()) return;
            pages.removeAt(i);
            if (i < active) --active;
            active = qMin(active, int(pages.size()) - 1);
            fill_pages(qMin(i, int(pages.size()) - 1));
            refresh_slot_rows();
        });

        auto edit_slot = [&] {
            const int i = page_combo->currentIndex();
            const int j = slot_rows_list->currentRow();
            if (j < 0) return;
            const QJsonObject slot = pisador_slot_at(pages.at(i), j);
            QDialog sub(&dialog);
            sub.setWindowTitle((sintonias ? tr("Configurar sintonía %1") : tr("Configurar pisador %1"))
                .arg(QString(QLatin1Char("1234567890"[j]))));
            sub.setAccessibleName(sub.windowTitle());
            auto* subform = new QFormLayout(&sub);
            auto* label = new QLineEdit(
                slot.value(QStringLiteral("name")).toString(), &sub);
            label->setAccessibleName((sintonias ? tr("Nombre de la sintonía") : tr("Nombre del pisador")));
            subform->addRow(tr("Nombre:"), label);
            auto* path = new QLineEdit(
                slot.value(QStringLiteral("path")).toString(), &sub);
            path->setAccessibleName((sintonias ? tr("Archivo de la sintonía") : tr("Archivo o carpeta del pisador")));
            subform->addRow((sintonias ? tr("Archivo:") : tr("Archivo o carpeta:")), path);
            auto* browse =
                new QPushButton(tr("Buscar archivo de audio..."), &sub);
            browse->setAccessibleName(tr("Buscar archivo de audio"));
            QObject::connect(browse, &QPushButton::clicked, &sub, [&] {
                const QString file = QFileDialog::getOpenFileName(&sub,
                    (sintonias ? tr("Archivo de la sintonía") : tr("Archivo del pisador")), QString(),
                    tr("Audio (*.mp3 *.wav *.ogg *.flac *.aac *.m4a *.alac "
                       "*.aiff *.aif *.wma *.opus)"));
                if (!file.isEmpty()) path->setText(file);
            });
            subform->addRow(browse);
            auto* folder = new QPushButton(
                tr("Seleccionar carpeta de audios..."), &sub);
            folder->setAccessibleName(tr("Seleccionar carpeta de audios"));
            QObject::connect(folder, &QPushButton::clicked, &sub, [&] {
                const QString dir = QFileDialog::getExistingDirectory(&sub,
                    tr("Carpeta de pisadores"), path->text());
                if (!dir.isEmpty()) path->setText(dir);
            });
            if (sintonias) folder->hide();
            else subform->addRow(folder);
            auto* music = new QSpinBox(&sub);
            music->setRange(0, 100);
            music->setSuffix(tr(" %"));
            music->setValue(slot.value(QStringLiteral("music")).toInt(30));
            music->setAccessibleName(
                tr("Volumen restante de Principal y Sintonías"));
            if (sintonias) music->hide();
            else subform->addRow(tr("Volumen restante de Principal y Sintonías:"), music);
            auto* volume = new QSpinBox(&sub);
            volume->setRange(0, 100);
            volume->setSuffix(tr(" %"));
            volume->setValue(slot.value(QStringLiteral("volume")).toInt(100));
            volume->setAccessibleName(tr("Volumen del pisador"));
            if (sintonias) volume->hide();
            else subform->addRow(tr("Volumen del pisador:"), volume);
            auto* sub_buttons = new QDialogButtonBox(
                QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &sub);
            sub_buttons->button(QDialogButtonBox::Ok)->setText(tr("Aceptar"));
            sub_buttons->button(QDialogButtonBox::Cancel)
                ->setText(tr("Cancelar"));
            QObject::connect(sub_buttons, &QDialogButtonBox::accepted, &sub,
                             &QDialog::accept);
            QObject::connect(sub_buttons, &QDialogButtonBox::rejected, &sub,
                             &QDialog::reject);
            subform->addRow(sub_buttons);
            if (sub.exec() != QDialog::Accepted) return;
            QJsonObject updated = slot;
            updated[QStringLiteral("name")] = label->text().trimmed();
            updated[QStringLiteral("path")] = path->text().trimmed();
            updated[QStringLiteral("music")] = music->value();
            updated[QStringLiteral("volume")] = volume->value();
            QJsonObject page = pages.at(i);
            pisador_set_slot(page, j, updated);
            pages[i] = page;
            refresh_slot_rows();
            slot_rows_list->setCurrentRow(j);
        };
        auto* edit_button = new QPushButton((sintonias ? tr("Editar sintonía...") : tr("Editar pisador...")), &dialog);
        edit_button->setAccessibleName((sintonias ? tr("Editar sintonía") : tr("Editar pisador")));
        QObject::connect(edit_button, &QPushButton::clicked, &dialog,
                         [&] { edit_slot(); });
        slot_form->addRow(edit_button);
        slot_tab.append(edit_button);
        QObject::connect(slot_rows_list, &QListWidget::itemActivated, &dialog,
                         [&](QListWidgetItem*) { edit_slot(); });
        // Petición de Rubén (6 dic, nota de voz 07:22): visible para
        // videntes pero sin foco y fuera del árbol de accesibilidad, para
        // que NVDA no lo lea (ver nvda_hidden_button_factory).
        // OJO: la propiedad va ANTES del texto. setText emite un evento de
        // accesibilidad que resuelve y cachea la interfaz en el acto; si el
        // texto va en el constructor se cachea la interfaz normal y la
        // oculta ya no llega.
        auto* test_button = new QPushButton(QString(), &dialog);
        if (!sintonias) {
            test_button->setProperty("srb_oculto_nvda", true);
            test_button->setFocusPolicy(Qt::NoFocus);
            test_button->setAccessibleName(QString());
        }
        test_button->setText((sintonias ? tr("Probar sintonía (en emisión)") : tr("Probar pisador (en emisión)")));
        QObject::connect(test_button, &QPushButton::clicked, &dialog, [&] {
            const int i = page_combo->currentIndex();
            const int j = slot_rows_list->currentRow();
            if (j < 0) return;
            const auto value = pisador_slot_at(pages.at(i), j);
            if (sintonias) play_sintonia_slot(value);
            else play_pisador_slot(value);
        });
        slot_form->addRow(test_button);
        if (sintonias) slot_tab.append(test_button);
        if (sintonias) add_cart_button(slot_form, slot_tab, tr("Detener sintonías"), [this] { stop_deck(1, true); });
        auto* clear_button = new QPushButton(tr("Quitar asignación"), &dialog);
        clear_button->setAccessibleName((sintonias ? tr("Quitar asignación de la sintonía") : tr("Quitar asignación del pisador")));
        QObject::connect(clear_button, &QPushButton::clicked, &dialog, [&] {
            const int i = page_combo->currentIndex();
            const int j = slot_rows_list->currentRow();
            if (j < 0) return;
            QJsonObject cleared;
            cleared[QStringLiteral("name")] = QString();
            cleared[QStringLiteral("path")] = QString();
            cleared[QStringLiteral("music")] = 30;
            cleared[QStringLiteral("volume")] = 100;
            QJsonObject page = pages.at(i);
            pisador_set_slot(page, j, cleared);
            pages[i] = page;
            refresh_slot_rows();
            slot_rows_list->setCurrentRow(j);
        });
        slot_form->addRow(clear_button);
        slot_tab.append(clear_button);

        refresh_slot_rows();
        slot_rows_list->setMinimumHeight(slot_rows_list->sizeHintForRow(0) * slot_rows_list->count()
                                        + 2 * slot_rows_list->frameWidth() + 2);
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Save | QDialogButtonBox::Cancel, &dialog);
        buttons->button(QDialogButtonBox::Save)->setText(tr("Guardar"));
        buttons->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        QObject::connect(buttons, &QDialogButtonBox::accepted, &dialog,
                         &QDialog::accept);
        QObject::connect(buttons, &QDialogButtonBox::rejected, &dialog,
                         &QDialog::reject);
        layout->addWidget(buttons);
        page_tab.append(slot_tab);
        page_tab.append(buttons->button(QDialogButtonBox::Save));
        page_tab.append(buttons->button(QDialogButtonBox::Cancel));
        for (int i = 1; i < page_tab.size(); ++i) QWidget::setTabOrder(page_tab[i - 1], page_tab[i]);
        page_combo->setFocus();
        dialog.resize(520, 560);
        if (dialog.exec() != QDialog::Accepted) return;

        if (load_selected) active = page_combo->currentIndex();
        QString err;
        if (!save_pisadores_file(cart_path(sintonias), pages, active, &err)) {
            QMessageBox::warning(this, dialog.windowTitle(), err);
            return;
        }
        current_pages = pages;
        if (sintonias) sintonia_page_ = active;
        else refresh_pisador_pages(active);
        if (load_selected) announce(pages.at(active).value(QStringLiteral("name")).toString());
    }

    void refresh_cart(int index) {
        if (!cart_list_ || index < 0 || index >= pisador_pages_.size()) return;
        cart_list_->clear();
        pisadores_assigned_ = 0;
        // Ojo: `slots` es macro de Qt (moc); no usarlo como nombre de variable.
        const QJsonArray slot_rows =
            pisador_pages_.at(index).value(QStringLiteral("slots")).toArray();
        for (int i = 0; i < 10; ++i) {
            const QJsonObject slot =
                i < slot_rows.size() ? slot_rows.at(i).toObject() : QJsonObject();
            const QString name = slot.value(QStringLiteral("name")).toString();
            const QString path = slot.value(QStringLiteral("path")).toString();
            // basename de la ruta guardada si no hay nombre, como la app actual
            QString label;
            if (!path.isEmpty()) {
                label = name.isEmpty() ? QFileInfo(path).fileName() : name;
            } else {
                label = name.isEmpty() ? tr("Sin asignar") : name;
            }
            if (!name.isEmpty() || !path.isEmpty()) ++pisadores_assigned_;
            cart_list_->addItem(QStringLiteral("%1 - %2")
                .arg(QString(QLatin1Char("1234567890"[i])), label));
        }
    }

    // ===== Reloj de la parrilla: vencimiento y disparo de eventos =====
    // Mismo comportamiento que el bucle de la app actual (main_app.py):
    // vencen los eventos de srb_session_events_due; los inmediatos suenan al
    // momento (si coinciden varios, prevalece el programado para ese minuto;
    // si ninguno, el primero); el resto espera a que el programa quede libre
    // y caduca por wait_minutes/wait_seconds.

    // Mientras suena la retransmisión con detector de tonos, los eventos
    // y la locución horaria automática esperan al tono de desconexión,
    // como la app actual.
    bool relay_holds_events() const {
        return relay_live_.load() && relay_disconnect_detector_;
    }

    bool programme_busy() const {
        return slots_[0].player && srb_deck_state(slots_[0].player) == 1;
    }

    // Clave de desduplicado: JSON compacto sin campos internos (guión bajo),
    // como event_key de la app actual.
    static QByteArray event_key(const QJsonObject& src) {
        QJsonObject ev;
        for (auto it = src.constBegin(); it != src.constEnd(); ++it) {
            if (!it.key().startsWith(QLatin1Char('_'))) {
                ev.insert(it.key(), it.value());
            }
        }
        return QJsonDocument(ev).toJson(QJsonDocument::Compact);
    }

    // Tiempo de espera agotado (wait_minutes/wait_seconds), reloj de pared,
    // como _event_wait_expired de la app actual.
    bool event_wait_expired(const QJsonObject& ev) const {
        const qint64 limit =
            qint64(ev.value(QStringLiteral("wait_minutes")).toInt()) * 60 +
            ev.value(QStringLiteral("wait_seconds")).toInt();
        if (limit <= 0) return false;
        const qint64 queued =
            ev.value(QStringLiteral("_queued_wall")).toInteger(0);
        return queued > 0 && QDateTime::currentSecsSinceEpoch() - queued >= limit;
    }

    // Programado exactamente para el minuto de now (desempate de inmediatos,
    // regla de Rubén del 06-12-2026), como _event_programmed_this_minute.
    static bool event_programmed_this_minute(const QJsonObject& ev,
                                             const QDateTime& now) {
        QJsonArray scheds = ev.value(QStringLiteral("schedules")).toArray();
        if (scheds.isEmpty()) {
            // Reglas sintetizadas: times/time × days, como la app actual.
            const QJsonValue times = ev.value(QStringLiteral("times"));
            if (times.isArray() && !times.toArray().isEmpty()) {
                for (const QJsonValue& t : times.toArray()) {
                    QJsonObject rule;
                    rule[QStringLiteral("time")] = t;
                    rule[QStringLiteral("days")] = ev.value(QStringLiteral("days"));
                    scheds.append(rule);
                }
            } else {
                QJsonObject rule;
                rule[QStringLiteral("time")] = ev.value(QStringLiteral("time"));
                rule[QStringLiteral("days")] = ev.value(QStringLiteral("days"));
                scheds.append(rule);
            }
        }
        const int weekday = now.date().dayOfWeek() - 1;  // 0 = lunes
        for (const QJsonValue& rv : scheds) {
            const QJsonObject rule = rv.toObject();
            const QStringList parts = rule.value(QStringLiteral("time"))
                .toString().split(QLatin1Char(':'));
            if (parts.size() < 2) continue;
            bool ok_h = false, ok_m = false;
            const int hour = parts.at(0).toInt(&ok_h);
            const int minute = parts.at(1).toInt(&ok_m);
            if (!ok_h || !ok_m) continue;
            if (hour != now.time().hour() || minute != now.time().minute()) {
                continue;
            }
            for (const QJsonValue& d : rule.value(QStringLiteral("days")).toArray()) {
                if (d.toInt(-1) == weekday) return true;
            }
        }
        return false;
    }

    // Índices de los eventos que vencen en los sellos dados (núcleo nativo,
    // la misma regla que la app actual). El segundo actual va el último.
    QVector<int> due_indices(const std::vector<SrbEventStamp>& stamps) {
        QVector<int> out;
        if (!session_ || stamps.empty()) return out;
        const int32_t n_events = int32_t(events_.size());
        std::vector<int32_t> buf(size_t(std::max<int32_t>(1, n_events)));
        const int32_t rc = srb_session_events_due(
            session_, stamps.data(), int32_t(stamps.size()), buf.data(),
            std::max<int32_t>(1, n_events));
        for (int32_t i = 0; i < rc; ++i) {
            if (buf[i] >= 0 && buf[i] < n_events) out.append(int(buf[i]));
        }
        return out;
    }

    void queue_pending_event(QJsonObject ev) {
        ev[QStringLiteral("_queued_wall")] = QDateTime::currentSecsSinceEpoch();
        pending_events_.append(ev);
    }

    // Resuelve el parámetro de un evento de audio: marca [ALEATORIA],
    // carpeta (suena una pista aleatoria de ella), URL o archivo, como
    // _resolve_playable_path de la app actual. Vacío si no es reproducible.
    QString resolve_event_entry(const QString& raw, bool* is_random) {
        QString folder;
        if (raw.startsWith(QStringLiteral("[ALEATORIA]"))) {
            folder = raw.mid(QStringLiteral("[ALEATORIA]").size());
        } else if (QFileInfo(raw).isDir()) {
            folder = raw;
        }
        if (!folder.isEmpty()) {
            const QString picked = pick_random_audio(folder);
            if (!picked.isEmpty()) {
                *is_random = true;
                return picked;
            }
            return QString();
        }
        if (raw.contains(QStringLiteral("://")) || QFileInfo::exists(raw)) {
            return raw;
        }
        return QString();
    }

    // Siguiente entrada de la lista .m3u de un evento (deck 0). Las
    // entradas inválidas se saltan; si no quedan ninguna, la lista Principal
    // retoma su cursor en el próximo sondeo del reproductor.
    bool play_event_entry(const QString& raw) {
        bool is_random = false;
        const QString path = resolve_event_entry(raw, &is_random);
        if (path.isEmpty()) {
            if (!event_m3u_remaining_.isEmpty()) {
                return play_event_entry(event_m3u_remaining_.takeFirst());
            }
            return false;
        }
        decode_and_play(0, path, QFileInfo(path).fileName(), is_random);
        return slots_[0].decode != nullptr;
    }

    // Dispara un evento de audio en Principal: detiene el programa y suena
    // el archivo (o la primera entrada de la lista .m3u, encadenando el
    // resto), conservando el cursor de la lista para retomarla al terminar,
    // como _execute_event_action de la app actual. Falso si no pudo sonar
    // Bloqueo de eventos (casilla "Bloquear otros eventos normales"), como
    // _protect_event de la app actual: el plazo cuenta desde la hora
    // programada; sin duración, dura hasta que el evento termina.
    void protect_event(const QJsonObject& ev, bool relay = false) {
        if (!ev.value(QStringLiteral("block")).toBool(false)) return;
        qint64 duration =
            ev.value(QStringLiteral("block_duration_seconds")).toInteger(0);
        if (duration <= 0) {
            duration = qint64(ev.value(QStringLiteral("block_minutes"))
                                  .toInt(0)) * 60;
        }
        qint64 elapsed = 0;
        const qint64 queued =
            ev.value(QStringLiteral("_queued_wall")).toInteger(0);
        if (queued > 0) {
            elapsed = QDateTime::currentSecsSinceEpoch() - queued;
        }
        event_lock_active_ = true;
        event_lock_relay_ = relay;
        blocked_events_.clear();
        if (duration > 0) {
            event_lock_deadline_ = QDateTime::currentDateTime().addSecs(
                std::max<qint64>(0, duration - elapsed));
        } else {
            event_lock_deadline_ = QDateTime();
        }
        announce(tr("Bloqueo de eventos activado"));
    }

    // Fin del bloqueo: cuando el evento termina o el plazo vence, como
    // _check_event_lock de la app actual; los eventos bloqueados se
    // descartan.
    void check_event_lock() {
        if (!event_lock_active_) return;
        const bool owner_alive = event_lock_relay_
            ? relay_thread_.joinable() && !relay_stop_.load()
            : event_playing_ && (slots_[0].decode || (slots_[0].player &&
                srb_deck_state(slots_[0].player) == 1));
        const bool expired = event_lock_deadline_.isValid() &&
            QDateTime::currentDateTime() >= event_lock_deadline_;
        if (owner_alive && !expired) return;
        event_lock_active_ = false;
        event_lock_relay_ = false;
        event_lock_deadline_ = QDateTime();
        announce(tr("Bloqueo de eventos finalizado"));
        for (const QJsonObject& ev : blocked_events_) {
            announce(tr("Evento %1 descartado por bloqueo")
                         .arg(ev.value(QStringLiteral("name")).toString()));
        }
        blocked_events_.clear();
    }

    // (acción aún no disponible o archivo inaccesible).
    // ---- Retransmisión por URL (retransmisión) ----
    // Como PersistentURLStreamManager de la app actual: un hilo propio
    // decodifica la URL con ffmpeg a bloques de PCM flotante estéreo de
    // 50 ms, los pasa por un búfer nativo con marcas de tiempo y los saca
    // por las salidas enrutadas y por el anillo relay_ring_ (que mezcla
    // ensure_mixer en la emisión). Los estados llegan a la interfaz por
    // on_relay_state. La detección de tonos de desconexión queda pendiente.

    // Lleva un estado del hilo de retransmisión a la interfaz. La URL
    // identifica al hilo: los estados de un hilo ya sustituido se ignoran.
    void relay_post_state(const QString& state, const QString& url) {
        QMetaObject::invokeMethod(
            this, [this, state, url] { on_relay_state(state, url); },
            Qt::QueuedConnection);
    }

    // Espera el ack de la interfaz al estado "live", como ready.wait(5) de
    // la app actual.
    bool relay_wait_ready() {
        const auto deadline = std::chrono::steady_clock::now() +
                              std::chrono::seconds(5);
        while (!relay_ready_.load() && !relay_stop_.load() &&
               std::chrono::steady_clock::now() < deadline) {
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
        return relay_ready_.load() && !relay_stop_.load();
    }

    // Pausa de un segundo entre intentos de conexión.
    void relay_cooldown() {
        for (int i = 0; i < 20 && !relay_stop_.load(); ++i) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
    }

    // Lista Principal de respaldo durante una caída de la retransmisión,
    // como la app actual: cola de prioridad si la hay, si no la lista.
    void start_relay_backup() {
        if (!event_lock_active_ && pending_events_.isEmpty() &&
            play_from_priority_queue(0)) {
            return;
        }
        if (!principal_list_ || !principal_list_->count()) return;
        const int row = principal_list_->currentRow();
        play_row(0, row >= 0 ? row : 0);
    }

    // Reanuda el programa tras "Detener retransmisión" si no hay eventos en
    // espera ni bloqueados y Principal no suena, como la app actual.
    void resume_programme_after_relay() {
        if (!pending_events_.isEmpty() || !blocked_events_.isEmpty()) return;
        if (slots_[0].player && srb_deck_state(slots_[0].player) == 1) return;
        if (play_from_priority_queue(0)) return;
        if (!principal_list_ || !principal_list_->count()) return;
        const int row = principal_list_->currentRow();
        play_row(0, row >= 0 ? row : 0);
    }

    // Estados de la retransmisión en el hilo de la interfaz, como
    // _on_relay_state de la app actual.
    void on_relay_state(const QString& state, const QString& url) {
        if (url != relay_url_) return;   // estado de un hilo ya sustituido
        if (state == QLatin1String("connection_tone_dtmf") ||
            state == QLatin1String("connection_tone_mf")) {
            announce(state.endsWith(QLatin1String("_mf"))
                         ? tr("Tono MF de conexión detectado")
                         : tr("Tono DTMF de conexión detectado"));
            return;
        }
        if (state == QLatin1String("disconnect_tone_dtmf") ||
            state == QLatin1String("disconnect_tone_mf")) {
            announce(state.endsWith(QLatin1String("_mf"))
                         ? tr("Tono MF de desconexión detectado")
                         : tr("Tono DTMF de desconexión detectado"));
            dtmf_break();
            return;
        }
        if (state == QLatin1String("live")) {
            if (relay_stop_.load()) return;
            relay_live_.store(true);
            if (relay_dtmf_active_) {
                // Cadena de eventos del tono en marcha: solo ack, como la
                // app actual.
                relay_ready_.store(true);
                return;
            }
            const bool recovering = relay_backup_active_;
            relay_backup_active_ = false;
            if (recovering) {
                // Para la lista de respaldo que sonó durante la caída.
                stop_deck(0, false);
                announce(tr("Retransmisión recuperada"));
            }
            relay_ready_.store(true);
            return;
        }
        if (state == QLatin1String("stopped")) {
            relay_live_.store(false);
            relay_backup_active_ = false;
            relay_disconnect_detector_ = false;
            announce(tr("Retransmisión detenida"));
            if (rec_event_owned_) maybe_stop_event_recording();
            if (relay_resume_after_stop_) {
                relay_resume_after_stop_ = false;
                resume_programme_after_relay();
            }
            relay_ready_.store(true);
            return;
        }
        // backup / silence: Lista Principal de respaldo, como la app actual.
        relay_live_.store(false);
        if (relay_stop_.load() || relay_dtmf_active_) return;
        if (!principal_list_ || !principal_list_->count()) return;
        if (!relay_backup_active_ && slots_[0].player &&
            srb_deck_state(slots_[0].player) == 1) return;
        announce(state == QLatin1String("silence")
                     ? tr("Silencio en retransmisión, Lista Principal de "
                          "respaldo")
                     : tr("Retransmisión no disponible, Lista Principal de "
                          "respaldo"));
        relay_backup_active_ = true;
        start_relay_backup();
    }

    // Tono de desconexión detectado: pausa la retransmisión y ejecuta los
    // eventos de audio pendientes y bloqueados, como _dtmf_break de la app
    // actual.
    void dtmf_break() {
        if ((event_lock_active_ && !event_lock_relay_) ||
            !relay_live_.load() || relay_dtmf_active_ || scheduler_paused_ ||
            !relay_disconnect_detector_) {
            return;
        }
        if (relay_tone_action_ == QStringLiteral("Sin acción")) return;
        QList<QJsonObject> ready;
        auto collect = [&ready](QList<QJsonObject>& src) {
            for (qsizetype i = 0; i < src.size();) {
                const QJsonObject ev = src.at(i);
                const QString action =
                    ev.value(QStringLiteral("action")).toString();
                const bool hourly = action ==
                    QStringLiteral("Insertar / Reproducir Locución Horaria");
                const bool playable = hourly ||
                    action.contains(QStringLiteral("Reproducir Archivo")) ||
                    action == QStringLiteral("Reproducir rotación (.rot)");
                if (playable && (hourly || QFileInfo(
                        ev.value(QStringLiteral("param")).toString()).isFile())) {
                    ready.append(ev);
                    src.removeAt(i);
                } else {
                    ++i;
                }
            }
        };
        collect(pending_events_);
        collect(blocked_events_);
        if (ready.isEmpty()) {
            announce(tr("No hay eventos de audio pendientes"));
            return;
        }
        if (event_lock_active_ && event_lock_relay_) {
            // El bloqueo de la propia retransmisión no frena sus tonos.
            event_lock_active_ = false;
            event_lock_relay_ = false;
            event_lock_deadline_ = QDateTime();
        }
        // Como la app actual: Alta primero; orden de llegada dentro de
        // cada prioridad (pendientes y luego bloqueados).
        std::stable_partition(ready.begin(), ready.end(), [](const QJsonObject& ev) {
            return ev.value(QStringLiteral("priority")).toString().trimmed()
                .compare(QLatin1String("alta"), Qt::CaseInsensitive) == 0;
        });
        relay_dtmf_queue_ = std::move(ready);
        relay_dtmf_active_ = true;
        relay_local_break_.store(true);
        if (relay_ring_) srb_capture_clear(relay_ring_);
        dtmf_next();
    }

    // Cadena de eventos tras el tono, como _dtmf_next de la app actual:
    // primero los recogidos por el tono, luego los pendientes normales, y
    // al final se reanuda la retransmisión o el programa.
    void dtmf_next() {
        if (!relay_dtmf_active_ || event_playing_ || slots_[0].decode ||
            programme_busy()) return;
        if (!relay_dtmf_queue_.isEmpty()) {
            const QJsonObject ev = relay_dtmf_queue_.takeFirst();
            const QString action =
                ev.value(QStringLiteral("action")).toString();
            if (action == QStringLiteral("Insertar / Reproducir Locución Horaria") ||
                QFileInfo::exists(
                    ev.value(QStringLiteral("param")).toString())) {
                execute_audio_event(ev);
                if (event_playing_ || slots_[0].decode) return;
            }
            QTimer::singleShot(0, this, [this] { dtmf_next(); });
            return;
        }
        if (!pending_events_.isEmpty() && !event_lock_active_ &&
            !pending_events_.first().contains(QStringLiteral("_podcast_wait")) &&
            !scheduler_paused_ && !programme_busy()) {
            const QJsonObject ev = pending_events_.takeFirst();
            if (!event_wait_expired(ev)) execute_audio_event(ev);
            if (!event_playing_) {
                QTimer::singleShot(0, this, [this] { dtmf_next(); });
            }
            return;
        }
        relay_dtmf_active_ = false;
        relay_local_break_.store(false);
        if (relay_live_.load()) {
            if (relay_metadata_ && !relay_name_.isEmpty()) {
                set_emission_title(relay_name_);
            }
            announce(tr("Retransmisión recuperada"));
        } else if (!(slots_[0].player &&
                     srb_deck_state(slots_[0].player) == 1)) {
            if (!play_from_priority_queue(0) && principal_list_ &&
                principal_list_->count()) {
                advance_from(0, slots_[0].playing_row);
            }
        }
    }

    // Configuración de una retransmisión a partir del evento, con las
    // mismas validaciones y límites que la app actual (URL http(s),
    // latencia 300/600/2000, umbral -80..-10 dB, 1..300 s).
    static bool relay_config_from_event(const QJsonObject& ev,
                                        const QJsonObject& audio,
                                        RelayConfig* cfg,
                                        QString* error = nullptr) {
        const QString param =
            ev.value(QStringLiteral("param")).toString().trimmed();
        if (!param.startsWith(QLatin1String("http://")) &&
            !param.startsWith(QLatin1String("https://"))) {
            return false;
        }
        cfg->url = param;
        const int lat =
            ev.value(QStringLiteral("relay_latency_ms")).toInt(600);
        cfg->latency_ms = (lat == 300 || lat == 2000) ? lat : 600;
        cfg->silence_enabled =
            ev.value(QStringLiteral("silence_enabled")).toBool(false);
        cfg->silence_threshold = qBound(
            -80, ev.value(QStringLiteral("silence_threshold")).toInt(-45), -10);
        cfg->silence_seconds = qBound(
            1, ev.value(QStringLiteral("silence_seconds")).toInt(5), 300);
        double g = 1.0;
        master_output(audio, &cfg->devs[0], &g);
        cfg->vols[0] = g;
        g = 1.0;
        master2_output(audio, &cfg->devs[1], &g);
        cfg->vols[1] = g;
        g = 1.0;
        monitor_output(audio, QStringLiteral("monitor"), &cfg->devs[2], &g);
        cfg->vols[2] = g;
        g = 1.0;
        monitor_output(audio, QStringLiteral("monitor2"), &cfg->devs[3], &g);
        cfg->vols[3] = g;
        // Tonos de desconexión y conexión, con las validaciones de la app.
        const QString dtmf_chars = QStringLiteral("0123456789ABCD*#");
        auto valid_code = [&dtmf_chars](const QString& code) {
            if (code.isEmpty()) return false;
            for (const QChar& c : code) {
                if (!dtmf_chars.contains(c)) return false;
            }
            return true;
        };
        cfg->dtmf_enabled =
            ev.value(QStringLiteral("dtmf_enabled")).toBool(false);
        // No sustituir un disparo externo por un tono de la URL.
        if (cfg->dtmf_enabled && ev.value(QStringLiteral("disconnect_source"))
                .toString(QStringLiteral("url")) != QStringLiteral("url")) {
            if (error) *error = QStringLiteral(
                "Fuente externa del tono de desconexión aún no disponible");
            return false;
        }
        cfg->tone_mf = ev.value(QStringLiteral("tone_type")).toString() ==
                       QStringLiteral("MF");
        cfg->dtmf_code =
            ev.value(QStringLiteral("dtmf_code")).toString(QStringLiteral("*"))
                .toUpper();
        if (cfg->dtmf_enabled && !cfg->tone_mf &&
            !valid_code(cfg->dtmf_code)) {
            if (error) *error = QStringLiteral("Secuencia DTMF inválida");
            return false;
        }
        cfg->mf_d_hz =
            qBound(5, ev.value(QStringLiteral("mf_d_hz")).toInt(50), 100);
        cfg->mf_d_seconds =
            std::max(1, ev.value(QStringLiteral("mf_d_seconds")).toInt(2));
        cfg->tone_action = ev.value(QStringLiteral("tone_action"))
            .toString(QStringLiteral("Ejecutar eventos pendientes"));
        if (cfg->tone_action == QStringLiteral("Detener retransmisión") ||
            cfg->tone_action == QStringLiteral("Activar línea de entrada") ||
            cfg->tone_action == QStringLiteral("Desactivar línea de entrada")) {
            cfg->tone_action = QStringLiteral("Sin acción");
        }
        cfg->connection_enabled =
            ev.value(QStringLiteral("connection_enabled")).toBool(false);
        if (cfg->connection_enabled && ev.value(QStringLiteral("connection_source"))
                .toString(QStringLiteral("url")) != QStringLiteral("url")) {
            if (error) *error = QStringLiteral(
                "Fuente externa del tono de conexión aún no disponible");
            return false;
        }
        cfg->connection_mf =
            ev.value(QStringLiteral("connection_type"))
                .toString(ev.value(QStringLiteral("tone_type")).toString()) ==
            QStringLiteral("MF");
        cfg->connection_code =
            ev.value(QStringLiteral("connection_code"))
                .toString(QStringLiteral("#"))
                .toUpper();
        if (cfg->connection_enabled && !cfg->connection_mf &&
            !valid_code(cfg->connection_code)) {
            if (error) {
                *error = QStringLiteral("Secuencia de conexión inválida");
            }
            return false;
        }
        cfg->mf_c_hz =
            qBound(5, ev.value(QStringLiteral("mf_c_hz")).toInt(25), 100);
        cfg->mf_c_seconds =
            std::max(1, ev.value(QStringLiteral("mf_c_seconds")).toInt(2));
        cfg->connection_wait_min = qBound(
            1, ev.value(QStringLiteral("connection_wait")).toInt(5), 1440);
        return true;
    }

    // Acción "Iniciar retransmisión", como la app actual: valida la URL,
    // sustituye la retransmisión anterior y arranca el hilo con la
    // configuración del evento.
    bool start_relay_event(const QJsonObject& ev) {
        RelayConfig cfg;
        QString relay_error;
        if (!relay_config_from_event(
                ev,
                config_object().value(QStringLiteral("audio")).toObject(),
                &cfg, &relay_error)) {
            announce(relay_error.isEmpty()
                         ? tr("Error en evento: No se pudo iniciar la "
                              "retransmisión")
                         : tr("Error en evento: %1").arg(relay_error));
            return false;
        }
        if (relay_thread_.joinable() && !relay_stop_.load() &&
            relay_url_ == cfg.url) {
            return true;   // la misma URL ya suena: se mantiene, como la app
        }
        stop_relay(true);
        relay_url_ = cfg.url;
        relay_name_ = ev.value(QStringLiteral("name")).toString();
        if (!relay_ring_) relay_ring_ = srb_capture_create(2, 6);
        if (relay_ring_) srb_capture_clear(relay_ring_);
        relay_stop_.store(false);
        relay_live_.store(false);
        relay_local_break_.store(false);
        relay_fade_req_.store(false);
        relay_pause_req_.store(false);
        relay_backup_active_ = false;
        relay_resume_after_stop_ = false;
        relay_disconnect_detector_ = cfg.dtmf_enabled;
        relay_tone_action_ = cfg.tone_action;
        relay_metadata_ =
            ev.value(QStringLiteral("event_metadata")).toBool(false);
        relay_dtmf_active_ = false;
        relay_dtmf_queue_.clear();
        {
            std::lock_guard<std::mutex> lock(relay_title_mutex_);
            relay_stream_title_.clear();
        }
        ensure_mixer();   // la mezcla de emisión lee relay_ring_
        relay_thread_ = std::thread([this, cfg] { relay_run(cfg); });
        if (ev.value(QStringLiteral("event_metadata")).toBool(false)) {
            set_emission_title(relay_name_.isEmpty() ? tr("Retransmisión")
                                                     : relay_name_);
        }
        // Grabación por evento: empieza con la retransmisión y termina
        // cuando ella para, como los owners de la app actual.
        if (ev.value(QStringLiteral("record_event")).toBool(false) &&
            !recording_.load()) {
            QString what;
            if (start_recording_local(&what)) {
                rec_event_owned_ = true;
                announce(tr("Grabación local iniciada: %1").arg(what));
                update_recording_ui();
            }
        }
        protect_event(ev, true);
        return true;
    }

    // Acción "Detener retransmisión", como la app actual: fundido de salida
    // global si suena, y al terminar reanuda el programa.
    void stop_relay_event() {
        const bool running = relay_thread_.joinable() && !relay_stop_.load();
        const QJsonObject f = fades_settings();
        const double seconds =
            (f.value(QStringLiteral("enabled")).toBool(false) &&
             relay_live_.load() && !relay_local_break_.load())
                ? std::max(0.0, f.value(QStringLiteral("out")).toDouble(3.0))
                : 0.0;
        if (seconds > 0.0 && running) {
            relay_resume_after_stop_ = true;
            relay_fade_seconds_.store(seconds);
            relay_fade_req_.store(true);
            return;   // el estado "stopped" reanuda el programa
        }
        stop_relay(false);
        relay_live_.store(false);
        resume_programme_after_relay();
    }

    // Detiene el hilo de retransmisión; con join espera a que termine.
    void stop_relay(bool join) {
        relay_stop_.store(true);
        relay_ready_.store(true);   // desbloquea la espera del ack
        if (join && relay_thread_.joinable()) relay_thread_.join();
    }

    // Pausa la retransmisión mientras suena un evento, como
    // _pause_relay_for_event de la app actual: con fundidos activos baja
    // con el fundido de salida y pausa; sin fundidos, pausa inmediata.
    void pause_relay_for_event() {
        if (!relay_live_.load() || !relay_thread_.joinable() ||
            relay_stop_.load() || relay_local_break_.load()) return;
        const QJsonObject f = fades_settings();
        const double seconds =
            f.value(QStringLiteral("enabled")).toBool(false)
                ? std::max(0.0, f.value(QStringLiteral("out")).toDouble(3.0))
                : 0.0;
        if (seconds > 0.0) {
            relay_fade_seconds_.store(seconds);
            relay_pause_req_.store(true);
        } else {
            relay_local_break_.store(true);
            if (relay_ring_) srb_capture_clear(relay_ring_);
        }
    }

    void shutdown_relay() {
        stop_relay(true);
        if (relay_ring_) {
            srb_capture_destroy(relay_ring_);
            relay_ring_ = nullptr;
        }
    }

    // Hilo de la retransmisión, como _run de PersistentURLStreamManager:
    // ffmpeg decodifica la URL a PCM flotante estéreo de 50 ms; un lector
    // llena el búfer nativo y este bucle lo consume con detector de
    // silencio, fundidos de parada/pausa y salida a los dispositivos
    // enrutados y al anillo de emisión. Sin salidas abiertas (o en pausa
    // por un evento) el pacer nativo marca el ritmo.
    void relay_run(const RelayConfig cfg) {
        const std::size_t block_frames = 2205;
        const std::size_t block_samples = block_frames * 2;
        const std::size_t block_bytes = block_samples * sizeof(float);
        const int target_blocks = std::max(1, cfg.latency_ms / 50);
        void* pacer = srb_relay_pacer_create();
        // Detectores de tonos por evento, como la app actual: el de
        // desconexión vigila toda la emisión y el de conexión retiene la
        // señal hasta oírlo o vencer el plazo.
        std::unique_ptr<RelayToneDetector> disc_det, conn_det;
        if (cfg.dtmf_enabled) {
            disc_det = cfg.tone_mf
                ? RelayToneDetector::low_mf(cfg.mf_d_hz, cfg.mf_d_seconds)
                : RelayToneDetector::dtmf(cfg.dtmf_code);
        }
        if (cfg.connection_enabled) {
            conn_det = cfg.connection_mf
                ? RelayToneDetector::low_mf(cfg.mf_c_hz, cfg.mf_c_seconds)
                : RelayToneDetector::dtmf(cfg.connection_code);
        }
        bool waiting = conn_det != nullptr;
        const auto conn_deadline =
            std::chrono::steady_clock::now() +
            std::chrono::minutes(cfg.connection_wait_min);
        bool fast_probe = true;
        bool first_attempt = true;
        while (!relay_stop_.load()) {
            if (waiting && std::chrono::steady_clock::now() >= conn_deadline) {
                break;
            }
            if (!first_attempt) {
                relay_post_state(QStringLiteral("backup"), cfg.url);
            }
            first_attempt = false;
            bool connect_fail = false;

            QProcess proc;
            QStringList args;
            args << QStringLiteral("-nostdin") << QStringLiteral("-loglevel")
                 << QStringLiteral("info") << QStringLiteral("-rw_timeout")
                 << QStringLiteral("5000000");
            if (fast_probe) {
                args << QStringLiteral("-probesize") << QStringLiteral("8192")
                     << QStringLiteral("-analyzeduration")
                     << QStringLiteral("150000")
                     << QStringLiteral("-fpsprobesize") << QStringLiteral("0");
            }
            if (!QUrl(cfg.url).password().isEmpty()) {
                // Credenciales en la URL: autenticación básica, como la app.
                args << QStringLiteral("-auth_type") << QStringLiteral("basic");
            }
            args << QStringLiteral("-i") << cfg.url << QStringLiteral("-vn")
                 << QStringLiteral("-f") << QStringLiteral("f32le")
                 << QStringLiteral("-ac") << QStringLiteral("2")
                 << QStringLiteral("-ar") << QStringLiteral("44100")
                 << QStringLiteral("pipe:1");
            proc.start(find_ffmpeg(), args);
            if (!proc.waitForStarted(8000)) {
                fast_probe = false;
                relay_cooldown();
                continue;
            }
            if (disc_det) disc_det->reset();
            if (conn_det) conn_det->reset();
            void* rb = srb_relay_create(block_frames,
                                        std::size_t(target_blocks) + 2);
            if (!rb) {
                proc.kill();
                proc.waitForFinished(3000);
                break;
            }
            std::atomic<bool> attempt_stop{false};
            // Lector del PCM y de los títulos del stream, como reader y
            // read_metadata de la app actual. Cierra el búfer al salir para
            // despertar al consumidor.
            std::thread reader([this, &proc, rb, &attempt_stop, block_samples,
                                block_bytes] {
                QByteArray pending;
                std::string meta_pending;
                bool failed = false;
                while (!failed && !attempt_stop.load() && !relay_stop_.load()) {
                    const bool ready = proc.waitForReadyRead(300);
                    if (!ready && proc.state() != QProcess::Running) break;
                    if (ready) {
                        pending.append(proc.readAllStandardOutput());
                        while (pending.size() >= qint64(block_bytes) &&
                               !attempt_stop.load() && !relay_stop_.load()) {
                            const int rc = srb_relay_put(
                                rb,
                                reinterpret_cast<const float*>(
                                    pending.constData()),
                                200);
                            if (rc == 1) {
                                pending.remove(0, qint64(block_bytes));
                            } else if (rc == -1) {
                                failed = true;
                                break;
                            }
                        }
                    }
                    // Títulos del stream (StreamTitle= / icy-title); la
                    // interfaz aún no los muestra.
                    const QByteArray err = proc.readAllStandardError();
                    meta_pending.append(err.constData(), std::size_t(err.size()));
                    std::size_t nl;
                    while ((nl = meta_pending.find('\n')) != std::string::npos) {
                        std::string line = meta_pending.substr(0, nl);
                        meta_pending.erase(0, nl + 1);
                        std::string title;
                        const std::size_t st = line.find("StreamTitle=");
                        const std::size_t ic = line.find("icy-title");
                        if (st != std::string::npos) {
                            title = line.substr(st + 12);
                        } else if (ic != std::string::npos) {
                            const std::size_t colon = line.find(':', ic);
                            if (colon != std::string::npos) {
                                title = line.substr(colon + 1);
                            }
                        }
                        const std::size_t first =
                            title.find_first_not_of(" \t\r\"';");
                        if (!title.empty() && first != std::string::npos) {
                            const std::size_t last =
                                title.find_last_not_of(" \t\r\"';");
                            title = title.substr(first, last - first + 1);
                            std::lock_guard<std::mutex> lock(relay_title_mutex_);
                            relay_stream_title_ =
                                QString::fromUtf8(title.c_str());
                        }
                    }
                    if (meta_pending.size() > 65536) {
                        meta_pending.erase(0, 32768);
                    }
                }
                proc.kill();
                proc.waitForFinished(3000);
                srb_relay_close(rb);
            });

            // Llenado inicial, como _fill_relay_buffer de la app actual:
            // con análisis rápido basta menos cola para arrancar antes.
            std::deque<std::vector<float>> initial;
            const int startup_blocks =
                (fast_probe && cfg.latency_ms <= 600)
                    ? std::min(target_blocks, 4)
                    : target_blocks;
            {
                const auto deadline =
                    std::chrono::steady_clock::now() +
                    std::chrono::seconds(fast_probe ? 8 : 15);
                std::vector<float> block(block_samples);
                while (int(initial.size()) < startup_blocks &&
                       !relay_stop_.load()) {
                    const long long remain =
                        std::chrono::duration_cast<std::chrono::milliseconds>(
                            deadline - std::chrono::steady_clock::now())
                            .count();
                    if (remain <= 0) break;
                    const int rc = srb_relay_get(
                        rb, block.data(),
                        unsigned(std::min<long long>(200, remain)));
                    if (rc == 1) {
                        initial.push_back(block);
                    } else if (rc == -1) {
                        connect_fail = true;
                        break;
                    }
                }
            }
            const bool decoded = int(initial.size()) >= startup_blocks;
            if (!relay_stop_.load() && decoded) {
                // Salidas enrutadas: las escrituras bloqueantes marcan el
                // ritmo, como NativeBlockingOutput de la app actual.
                void* outs[4] = {nullptr, nullptr, nullptr, nullptr};
                int opened = 0;
                for (int i = 0; i < 4; ++i) {
                    if (cfg.devs[i] < 0) continue;
                    char err[256] = {0};
                    outs[i] = srb_audio_output_open(cfg.devs[i], 44100.0, 2,
                                                    1024, 0.05, 1, err,
                                                    sizeof(err));
                    if (outs[i] && srb_audio_output_start(outs[i], err,
                                                          sizeof(err)) != 0) {
                        srb_audio_output_close(outs[i], 1);
                        outs[i] = nullptr;
                    }
                    if (outs[i]) ++opened;
                }
                srb_relay_pacer_reset(pacer);
                relay_ready_.store(false);
                if (!waiting) {
                    relay_post_state(QStringLiteral("live"), cfg.url);
                    if (!relay_wait_ready()) relay_stop_.store(true);
                }
                bool silent = false;
                std::size_t quiet = 0;
                std::size_t fade_frames = 0, fade_total = 0;
                std::size_t pause_frames = 0, pause_total = 0;
                while (!relay_stop_.load()) {
                    std::vector<float> block;
                    if (!initial.empty()) {
                        block = std::move(initial.front());
                        initial.pop_front();
                    } else {
                        block.assign(block_samples, 0.0f);
                        const int rc = srb_relay_get(rb, block.data(), 5000);
                        if (rc != 1) {
                            if (rc == 0 && !waiting && !relay_stop_.load()) {
                                // 5 s sin datos: se reconecta, como la app.
                                relay_post_state(QStringLiteral("silence"),
                                                 cfg.url);
                            }
                            break;
                        }
                    }
                    if (relay_stop_.load()) break;
                    // Espera del tono de conexión: la señal no sale hasta
                    // detectarlo o vencer el plazo, como la app actual.
                    if (waiting) {
                        if (std::chrono::steady_clock::now() >= conn_deadline) {
                            relay_stop_.store(true);
                            break;
                        }
                        if (!conn_det->process(block.data(), block_frames)) {
                            srb_relay_pacer_wait(pacer, block_frames, 2);
                            continue;
                        }
                        waiting = false;
                        relay_post_state(cfg.connection_mf
                                             ? QStringLiteral("connection_tone_mf")
                                             : QStringLiteral("connection_tone_dtmf"),
                                         cfg.url);
                        relay_ready_.store(false);
                        relay_post_state(QStringLiteral("live"), cfg.url);
                        if (!relay_wait_ready()) {
                            relay_stop_.store(true);
                            break;
                        }
                        srb_relay_pacer_reset(pacer);
                        continue;
                    }
                    // Tono de desconexión: vigila toda la emisión, como la
                    // app actual.
                    if (disc_det &&
                        disc_det->process(block.data(), block_frames)) {
                        relay_post_state(cfg.tone_mf
                                             ? QStringLiteral("disconnect_tone_mf")
                                             : QStringLiteral("disconnect_tone_dtmf"),
                                         cfg.url);
                    }
                    // Detector de silencio con el umbral en potencia
                    // (10 ** (db / 10)), como la app actual.
                    if (cfg.silence_enabled && !relay_local_break_.load()) {
                        const bool was = silent;
                        silent = srb_relay_silence(
                                     block.data(), block_frames,
                                     std::pow(10.0, cfg.silence_threshold / 10.0),
                                     double(cfg.silence_seconds) * 44100.0,
                                     silent ? 1 : 0, &quiet) != 0;
                        if (silent && !was) {
                            if (relay_ring_) srb_capture_clear(relay_ring_);
                            relay_post_state(QStringLiteral("silence"), cfg.url);
                        } else if (was && !silent) {
                            relay_ready_.store(false);
                            relay_post_state(QStringLiteral("live"), cfg.url);
                            if (!relay_wait_ready()) {
                                relay_stop_.store(true);
                                break;
                            }
                            srb_relay_pacer_reset(pacer);
                        }
                    }
                    if (silent) {
                        srb_relay_pacer_wait(pacer, block_frames, 0);
                        continue;
                    }
                    // Fundidos pedidos desde la interfaz: parada y pausa.
                    if (relay_fade_req_.load() && fade_total == 0) {
                        fade_total = fade_frames = std::max<std::size_t>(
                            1, std::size_t(relay_fade_seconds_.load() * 44100));
                        relay_fade_req_.store(false);
                    }
                    if (relay_pause_req_.load() && pause_total == 0) {
                        pause_total = pause_frames = std::max<std::size_t>(
                            1, std::size_t(relay_fade_seconds_.load() * 44100));
                        relay_pause_req_.store(false);
                    }
                    if (fade_total) {
                        srb_relay_fade(block.data(), block_frames,
                                       double(fade_frames), double(fade_total));
                        fade_frames = fade_frames > block_frames
                                          ? fade_frames - block_frames : 0;
                    }
                    if (pause_total) {
                        srb_relay_fade(block.data(), block_frames,
                                       double(pause_frames), double(pause_total));
                        pause_frames = pause_frames > block_frames
                                           ? pause_frames - block_frames : 0;
                    }
                    if (!relay_local_break_.load()) {
                        if (relay_ring_) {
                            srb_capture_append(relay_ring_, block.data(),
                                               block_frames);
                        }
                        for (int i = 0; i < 4; ++i) {
                            if (!outs[i]) continue;
                            if (cfg.vols[i] != 1.0) {
                                std::vector<float> scaled(block_samples);
                                srb_scale_float(scaled.data(), block.data(),
                                                block_samples,
                                                float(cfg.vols[i]));
                                srb_audio_output_write(outs[i], scaled.data(),
                                                       block_frames);
                            } else {
                                srb_audio_output_write(outs[i], block.data(),
                                                       block_frames);
                            }
                        }
                    }
                    if (opened == 0 || relay_local_break_.load()) {
                        srb_relay_pacer_wait(pacer, block_frames, 1);
                    } else {
                        // Las escrituras bloqueantes marcan el ritmo.
                        srb_relay_pacer_reset(pacer);
                    }
                    if (pause_total && pause_frames == 0) {
                        pause_total = 0;
                        relay_local_break_.store(true);
                    }
                    if (fade_total && fade_frames == 0) {
                        relay_stop_.store(true);
                        break;
                    }
                }
                for (int i = 0; i < 4; ++i) {
                    if (outs[i]) srb_audio_output_close(outs[i], 1);
                }
            } else if (!decoded && !connect_fail) {
                fast_probe = false;   // el análisis rápido no bastó
            }
            // Fin del intento: para el lector (él mata ffmpeg y cierra el
            // búfer) y limpia.
            attempt_stop.store(true);
            if (reader.joinable()) reader.join();
            srb_relay_destroy(rb);
            if (relay_ring_) srb_capture_clear(relay_ring_);
            if (!relay_stop_.load()) relay_cooldown();
        }
        if (pacer) srb_relay_pacer_destroy(pacer);
        relay_stop_.store(true);
        relay_live_.store(false);
        relay_post_state(QStringLiteral("stopped"), cfg.url);
    }

    static bool is_podcast(const QJsonObject& ev) {
        return ev.value(QStringLiteral("action")) ==
               QStringLiteral("Reproducir podcast (RSS)");
    }

    srb_podcast::Fetcher* podcast_fetcher() {
        if (!podcast_fetcher_) {
            const QDir base(QFileInfo(config_path_).absolutePath());
            podcast_fetcher_ = new srb_podcast::Fetcher(
                QDir(base.filePath(QStringLiteral("podcasts"))), this);
        }
        return podcast_fetcher_;
    }

    void prefetch_podcasts(const QDateTime& now) {
        if (podcast_prefetch_clock_.isValid() &&
            podcast_prefetch_clock_.elapsed() < 300000) return;
        podcast_prefetch_clock_.start();
        for (const QJsonObject& ev : events_) {
            if (!is_podcast(ev) || !ev.value(QStringLiteral("podcast_download")).toBool()) continue;
            const QDateTime when = next_occurrence(ev, now);
            if (when.isValid() && now.secsTo(when) <= 600) {
                podcast_fetcher()->request(QUrl(ev.value(QStringLiteral("param")).toString()), true);
            }
        }
    }

    bool prepare_podcast(QJsonObject ev) {
        if (ev.value(QStringLiteral("disabled")).toBool()) return false;
        const bool download = ev.value(QStringLiteral("podcast_download")).toBool(false);
        const QUrl feed(ev.value(QStringLiteral("param")).toString());
        if (!srb_podcast::http_url(feed)) {
            announce(tr("Error en podcast: la URL del RSS debe ser HTTP o HTTPS"));
            return false;
        }
        const bool overlay = ev.value(QStringLiteral("kind")) == QStringLiteral("Superpuesto");
        const bool immediate = ev.value(QStringLiteral("immediate")).toBool();
        const bool normal = !overlay && !immediate;
        if (overlay && scheduler_paused_) return false;
        const quint64 immediate_generation = immediate && !overlay
            ? ++podcast_immediate_generation_ : 0;
        if (!ev.contains(QStringLiteral("_queued_wall"))) {
            ev[QStringLiteral("_queued_wall")] = QDateTime::currentSecsSinceEpoch();
        }
        const QString ticket = QUuid::createUuid().toString();
        if (normal) {
            ev[QStringLiteral("_podcast_wait")] = ticket;
            pending_events_.prepend(ev);
        }
        const auto generation = podcast_event_generation_;
        podcast_fetcher()->request(feed, download,
            [this, ev, ticket, overlay, normal, generation, download,
             immediate_generation](
                const srb_podcast::Episode& episode, const QString& local_path,
                const QString& error) {
            if (generation != podcast_event_generation_ ||
                (immediate_generation && immediate_generation != podcast_immediate_generation_)) return;
            const QString path = download ? local_path : episode.url.toString(QUrl::FullyEncoded);
            const auto set_ready = [path, download, &episode](QJsonObject& target) {
                target.remove(QStringLiteral("_podcast_wait"));
                target[QStringLiteral("_podcast_path")] = path;
                target[QStringLiteral("_podcast_remote")] = !download;
                target[QStringLiteral("_podcast_seconds")] = episode.duration;
            };
            if (normal) {
                const auto it = std::find_if(pending_events_.begin(), pending_events_.end(),
                    [&ticket](const QJsonObject& queued) {
                        return queued.value(QStringLiteral("_podcast_wait")) == ticket;
                    });
                if (it == pending_events_.end()) return;
                if (event_wait_expired(*it) || !error.isEmpty()) {
                    const bool expired = event_wait_expired(*it);
                    pending_events_.erase(it);
                    announce(expired ? tr("Evento %1: tiempo de espera agotado. Evento descartado.")
                             .arg(ev.value(QStringLiteral("name")).toString())
                             : tr("Error en podcast %1: %2")
                             .arg(ev.value(QStringLiteral("name")).toString(), error));
                } else {
                    set_ready(*it);
                }
                return;
            }
            if (!error.isEmpty()) {
                announce(tr("Error en podcast %1: %2")
                             .arg(ev.value(QStringLiteral("name")).toString(), error));
                return;
            }
            QJsonObject ready = ev;
            set_ready(ready);
            if (overlay) {
                if (!scheduler_paused_) play_overlay_event(ready);
            } else if (event_lock_active_) {
                blocked_events_.append(ready);
            } else if (!scheduler_paused_ && !event_wait_expired(ready)) {
                execute_audio_event(ready);
            }
        });
        return true;
    }

    std::unique_ptr<srb_podcast::Input> start_podcast_input(
        void* player, const QJsonObject& ev, const QString& path,
        double gain, const FadeOpts& fades) {
        const bool remote = ev.value(QStringLiteral("_podcast_remote")).toBool();
        const double seconds = ev.value(QStringLiteral("_podcast_seconds")).toDouble();
        const auto hint = seconds > 0 && seconds < 48 * 3600
            ? int64_t(seconds * 44100.0) : int64_t(0);
        const QString ffmpeg = find_ffmpeg();
        if (!player || ffmpeg.isEmpty() || srb_deck_stream_load(player, hint) != 0) {
            announce(tr("Error en podcast: no se pudo preparar la reproducción"));
            return {};
        }
        srb_deck_set_fade(player, fades.in_s, fades.out_s, fades.curve);
        const QJsonObject audio = config_object().value(QStringLiteral("audio")).toObject();
        char err[256] = {};
        if (play_all_outputs(player, audio, gain, err, sizeof(err)) != 0) {
            announce(tr("Error en podcast: %1").arg(QString::fromUtf8(err)));
            return {};
        }
        try {
            auto input = std::make_unique<srb_podcast::Input>(ffmpeg, path, remote,
                player, srb_deck_stream_write, srb_deck_stream_finish);
            if (deck_poll_) deck_poll_->start(500);
            return input;
        } catch (...) {
            srb_deck_stop(player);
            announce(tr("Error en podcast: no se pudo arrancar el decodificador"));
            return {};
        }
    }

    void start_podcast_deck(const QJsonObject& ev, const QString& path, const QString& name) {
        const QJsonObject audio = config_object().value(QStringLiteral("audio")).toObject();
        const double gain = qBound(0, audio.value(QStringLiteral("principal_volume")).toInt(100), 100) / 100.0;
        apply_ducks(false);
        slots_[0].podcast_input = start_podcast_input(slots_[0].player, ev, path,
            gain, playback_fade_opts(path));
        if (slots_[0].podcast_input) {
            slots_[0].playing_path = path;
            podcast_pending_announcement_ = name.isEmpty() ? tr("Podcast") : name;
        }
    }

    bool execute_audio_event(const QJsonObject& ev) {
        const QString name = ev.value(QStringLiteral("name")).toString();
        const QString download = ev.value(QStringLiteral("_podcast_path")).toString();
        if (is_podcast(ev) && download.isEmpty()) return prepare_podcast(ev);
        if (!download.isEmpty() && find_ffmpeg().isEmpty()) {
            announce(tr("Error en podcast: decodificador no disponible"));
            return false;
        }
        const QString action = download.isEmpty()
            ? ev.value(QStringLiteral("action")).toString()
            : QStringLiteral("Reproducir Archivo de Audio...");
        // Las acciones antiguas de insertar cuentan como reproducir, como
        // play_instead_of_insert de la app actual.
        const bool is_time_ann =
            action == QStringLiteral("Insertar / Reproducir Locución Horaria");
        // Retransmisión por URL, como la app actual.
        if (action == QStringLiteral("Iniciar retransmisión")) {
            return start_relay_event(ev);
        }
        if (action == QStringLiteral("Detener retransmisión")) {
            stop_relay_event();
            return true;
        }
        const bool playable =
            is_time_ann ||
            action.contains(QStringLiteral("Reproducir Archivo")) ||
            action == QStringLiteral("Reproducir rotación (.rot)") ||
            action == QStringLiteral("Insertar pista aleatoria") ||
            action == QStringLiteral("Insertar rotación (.rot)");
        if (!playable) {
            announce(tr("Evento %1: la acción «%2» aún no está disponible en "
                        "la nueva interfaz").arg(name, action));
            return false;
        }
        const QString param = download.isEmpty()
            ? ev.value(QStringLiteral("param")).toString() : download;
        if (!is_time_ann && param.isEmpty()) return false;
        event_m3u_remaining_.clear();
        QString path;
        bool is_random = false;
        if (is_time_ann) {
            // Se resuelve en el momento de sonar, como la app actual.
            const QDateTime now = programme_now();
            path = find_time_announcement(now);
            if (path.isEmpty()) {
                announce(tr("%1 no encontrado para locución horaria")
                             .arg(time_announcement_filename(now)));
                return false;
            }
        } else if (param.endsWith(QStringLiteral(".m3u"), Qt::CaseInsensitive)) {
            QSet<QString> active;
            QStringList entries;
            QString error;
            expand_m3u_into(param, active, &entries, &error);
            while (!entries.isEmpty() && path.isEmpty()) {
                path = resolve_event_entry(entries.takeFirst(), &is_random);
            }
            if (path.isEmpty()) {
                announce(tr("Error en evento: %1")
                             .arg(error.isEmpty() ? tr("Lista vacía o inaccesible")
                                                  : error));
                return false;
            }
            event_m3u_remaining_ = entries;
        } else {
            path = resolve_event_entry(param, &is_random);
            if (path.isEmpty()) {
                announce(tr("Error en evento: Archivo inaccesible"));
                return false;
            }
        }
        // Un evento de audio pausa la retransmisión mientras suena, como
        // _pause_relay_for_event de la app actual.
        pause_relay_for_event();
        // Cursor de la lista para retomarla al terminar el evento (la app
        // actual preserva el cursor del programa mientras suena el evento).
        // Solo si sonaba la lista: con el programa parado, el evento termina
        // en silencio, sin arrancar la lista.
        int resume_row = -1;
        if (slots_[0].player && srb_deck_state(slots_[0].player) == 1) {
            resume_row = slots_[0].playing_row;
        }
        // Grabación por evento: se inicia si no hay otra en marcha y se
        // detiene cuando el evento termina de sonar en Principal, como
        // _start_event_recording/_check_event_recording de la app actual.
        if (ev.value(QStringLiteral("record_event")).toBool(false) &&
            !recording_.load()) {
            QString what;
            if (start_recording_local(&what)) {
                rec_event_owned_ = true;
                announce(tr("Grabación local iniciada: %1").arg(what));
                update_recording_ui();
            }
        }
        // La entrada de un evento nunca corta la música en seco (Rubén, dic
        // 2026): si suena música con el fundido de salida activo, baja con
        // la curva configurada y el evento empieza al completarse, como
        // _stop_decks_with_fade / _fade_out_decks_then de la app actual.
        double fade_s = 0.0;
        int fade_curve = 0;
        {
            const QJsonObject f = fades_settings();
            if (f.value(QStringLiteral("enabled")).toBool(false)) {
                fade_s = f.value(QStringLiteral("out")).toDouble(3.0);
                fade_curve = fade_curve_index(
                    f.value(QStringLiteral("curve")).toString());
            }
        }
        const int carrier = (fade_s > 0.0 && slots_[0].player &&
                             srb_deck_state(slots_[0].player) == 1 &&
                             srb_deck_fade_stop(slots_[0].player, fade_s, fade_curve) == 1) ? 0 : -1;
        cancel_xfade();
        auto start_event = [this, ev, path, name, is_random, resume_row,
                            is_time_ann, podcast = !download.isEmpty()]() {
            // El inmediato de audio corta todo, también los superpuestos
            // (Rubén, 10-12-2026); fuera de este corte no cambian.
            if (ev.value(QStringLiteral("immediate")).toBool()) {
                stop_overlay_decks();
            }
            stop_deck(0, false);
            slots_[0].playing_row = resume_row;
            if (podcast) {
                start_podcast_deck(ev, path, name);
            } else if (is_time_ann) {
                const FadeOpts tf = time_fade_opts();
                decode_and_play(0, path, QFileInfo(path).fileName(),
                                is_random, &tf);
            } else {
                decode_and_play(0, path, QFileInfo(path).fileName(),
                                is_random);
            }
            // El título del evento manda sobre el del archivo, como la app
            // actual.
            set_emission_title(name.isEmpty() ? tr("Evento") : name);
            event_podcast_playing_ = podcast;
            event_playing_ = podcast ? bool(slots_[0].podcast_input)
                : (!relay_dtmf_active_ || slots_[0].decode);
            if (event_playing_) {
                protect_event(ev);
            } else if (podcast) {
                event_podcast_playing_ = false;
                maybe_stop_event_recording();
                if (!relay_dtmf_active_) relay_local_break_.store(false);
            }
        };
        if (carrier >= 0) {
            slots_[carrier].after_fade = start_event;
            if (deck_poll_) deck_poll_->start(500);
        } else {
            start_event();
        }
        return true;
    }

    static QDateTime programme_now() {
        // El principal sincroniza el instante UTC, no la zona horaria de la estación.
        int64_t utc_us = 0;
        if (srb_chain_clock_utc_now(&utc_us, nullptr) == 3)
            return QDateTime::fromMSecsSinceEpoch(utc_us / 1000);
        if (!srb_clock_offset_us()) return QDateTime::currentDateTime();
        return QDateTime::fromMSecsSinceEpoch(srb_clock_utc_us() / 1000);
    }

    // ── Locuciones horarias y toks ───────────────────────────────────

    QJsonObject time_announcement_config() const {
        return config_object()
            .value(QStringLiteral("time_announcement")).toObject();
    }

    // Nombre del archivo del minuto en el formato configurado, como
    // _time_announcement_filename de la app actual.
    QString time_announcement_filename(const QDateTime& now) const {
        const QJsonObject ta = time_announcement_config();
        int hour = now.time().hour();
        if (ta.value(QStringLiteral("format")).toInt(24) == 12) hour %= 12;
        return QStringLiteral("h%1m%2.mp3")
            .arg(hour, 2, 10, QLatin1Char('0'))
            .arg(now.time().minute(), 2, 10, QLatin1Char('0'));
    }

    // Búsqueda tolerante de la locución del minuto, como
    // _find_time_announcement de la app actual: primero la carpeta manual,
    // luego la principal; mayúsculas, espacios, extensiones habituales y
    // nombres en formato 12 o 24 horas.
    QString find_time_announcement(const QDateTime& now) const {
        const QJsonObject ta = time_announcement_config();
        const int format24 =
            ta.value(QStringLiteral("format")).toInt(24) == 12 ? 0 : 1;
        char buf[24 * 16] = {0};
        const int count = srb_hourly_names(now.time().hour(),
                                           now.time().minute(), format24,
                                           buf, 16, 24);
        if (count <= 0) return QString();
        QStringList names;
        for (int i = 0; i < count; ++i) {
            names << QString::fromUtf8(buf + i * 16);
        }
        const QString folder = ta.value(QStringLiteral("folder")).toString();
        const QString manual =
            ta.value(QStringLiteral("manual_folder")).toString(folder);
        QStringList folders;
        for (const QString& f : {manual, folder}) {
            if (!f.isEmpty() && !folders.contains(f)) folders << f;
        }
        for (const QString& dir_path : folders) {
            const QDir dir(dir_path);
            for (const QString& name : names) {
                const QString candidate = dir.filePath(name);
                if (QFileInfo(candidate).isFile()) return candidate;
            }
            const QStringList entries = dir.entryList(QDir::Files);
            QStringList lowered;
            for (const QString& e : entries) lowered << e.toLower();
            for (const QString& name : names) {
                const QString want = name.toLower();
                int idx = lowered.indexOf(want);
                if (idx < 0) {
                    idx = lowered.indexOf(QString(want).remove(QLatin1Char(' ')));
                }
                if (idx < 0) {
                    for (int i = 0; i < lowered.size(); ++i) {
                        if (QString(lowered[i]).remove(QLatin1Char(' ')) == want) {
                            idx = i;
                            break;
                        }
                    }
                }
                if (idx >= 0) return dir.filePath(entries.at(idx));
            }
        }
        return QString();
    }

    // Índices de las reglas de exclusión que coinciden con hour:minute en
    // weekday, como native_scheduler.rules_match de la app actual (mismo
    // FFI nativo; repliegue defensivo igual que _rules_match_py).
    QList<int> rules_match(const QJsonArray& rules, int hour, int minute,
                           int weekday, const QVector<int>& def_mins) const {
        const int n = rules.size();
        QList<int> matched;
        if (n <= 0 || weekday < 0 || weekday > 6) return matched;
        std::vector<uint8_t> enabled(n, 0), days(n, 0), has_sched(n, 0);
        std::vector<int32_t> sched_off(n, 0), sched_cnt(n, 0), hours_off(n, 0),
            hours_cnt(n, 0), mins_off(n, 0), mins_cnt(n, 0);
        std::vector<int32_t> sched, hours, mins;
        for (int i = 0; i < n; ++i) {
            const QJsonObject rule = rules.at(i).toObject();
            if (rule.value(QStringLiteral("enabled")).toBool(true)) {
                enabled[i] = 1;
            }
            uint8_t mask = 0;
            for (const QJsonValue& v :
                 rule.value(QStringLiteral("days")).toArray()) {
                if (!v.isDouble()) continue;
                const int d = v.toInt(-1);
                if (d >= 0 && d <= 6) mask |= uint8_t(1u << d);
            }
            days[i] = mask;
            if (rule.contains(QStringLiteral("schedules"))) {
                has_sched[i] = 1;
                sched_off[i] = int32_t(sched.size() / 2);
                int cnt = 0;
                for (const QJsonValue& v :
                     rule.value(QStringLiteral("schedules")).toArray()) {
                    const QJsonArray pair = v.toArray();
                    if (pair.size() < 2 || !pair.at(0).isDouble() ||
                        !pair.at(1).isDouble()) {
                        continue;
                    }
                    sched.push_back(pair.at(0).toInt());
                    sched.push_back(pair.at(1).toInt());
                    ++cnt;
                }
                sched_cnt[i] = cnt;
            } else {
                hours_off[i] = int32_t(hours.size());
                for (const QJsonValue& v :
                     rule.value(QStringLiteral("hours")).toArray()) {
                    if (v.isDouble()) hours.push_back(v.toInt());
                }
                hours_cnt[i] = int32_t(hours.size()) - hours_off[i];
                mins_off[i] = int32_t(mins.size());
                if (rule.contains(QStringLiteral("minutes"))) {
                    for (const QJsonValue& v :
                         rule.value(QStringLiteral("minutes")).toArray()) {
                        if (v.isDouble()) mins.push_back(v.toInt());
                    }
                } else {
                    for (const int d : def_mins) mins.push_back(d);
                }
                mins_cnt[i] = int32_t(mins.size()) - mins_off[i];
            }
        }
        std::vector<int32_t> out(n, 0);
        int32_t dummy[1] = {0};  // el FFI no admite punteros nulos
        const int32_t rc = srb_rules_match(
            enabled.data(), days.data(), has_sched.data(), sched_off.data(),
            sched_cnt.data(), hours_off.data(), hours_cnt.data(),
            mins_off.data(), mins_cnt.data(), n,
            sched.empty() ? dummy : sched.data(),
            hours.empty() ? dummy : hours.data(),
            mins.empty() ? dummy : mins.data(),
            hour, minute, weekday, out.data(), n);
        if (rc >= 0) {
            for (int32_t i = 0; i < rc; ++i) matched << out[i];
            return matched;
        }
        // Repliegue defensivo, igual que _rules_match_py.
        for (int i = 0; i < n; ++i) {
            if (!enabled[i] || !(days[i] & uint8_t(1u << weekday))) continue;
            bool hit = false;
            if (has_sched[i]) {
                for (int32_t k = 0; k < sched_cnt[i]; ++k) {
                    if (sched[sched_off[i] * 2 + k * 2] == hour &&
                        sched[sched_off[i] * 2 + k * 2 + 1] == minute) {
                        hit = true;
                        break;
                    }
                }
            } else {
                bool hour_hit = false;
                for (int32_t k = 0; k < hours_cnt[i]; ++k) {
                    if (hours[hours_off[i] + k] == hour) hour_hit = true;
                }
                bool min_hit = false;
                for (int32_t k = 0; k < mins_cnt[i]; ++k) {
                    if (mins[mins_off[i] + k] == minute) min_hit = true;
                }
                hit = hour_hit && min_hit;
            }
            if (hit) matched << i;
        }
        return matched;
    }

    // PCM de los toks: 5 pitidos cortos (100 ms, uno por segundo) y uno
    // largo, como VirtualAudio de la app actual.
    static std::vector<float> toks_pcm(int volume_pct) {
        const double rate = 44100.0;
        const size_t short_frames = size_t(0.100 * rate);
        const size_t long_frames = short_frames * 5;
        const size_t period = size_t(rate);
        const size_t total = 5 * period + long_frames;
        std::vector<float> pcm(total * 2, 0.0f);
        const size_t ramp = std::max<size_t>(
            1, std::min<size_t>(short_frames / 2, size_t(rate * 0.005)));
        srb_time_pips(pcm.data(), total, 0, 1000.0, short_frames, long_frames,
                      period, rate, double(qBound(0, volume_pct, 100)), ramp);
        return pcm;
    }

    // Dispara los toks del sello si toca, como el bucle de toks de la app
    // actual: segundo 55 de los minutos 29 y 59 según media hora/hora, con
    // exclusiones. La nueva interfaz aún no tiene fundidos ni bloqueo de
    // eventos: suenan con su volumen configurado y sin fundido previo.
    // Deck de un evento superpuesto: suena encima del programa, como
    // _overlay_decks de la app actual.
    struct OverlayDeck {
        void* player = nullptr;
        QProcess* decode = nullptr;
        QTimer* timeout = nullptr;
        std::unique_ptr<srb_podcast::Input> podcast_input;
        bool rec_owner = false;  // la grabación del evento termina con él
    };

    // Fin de la grabación iniciada por un evento: se detiene cuando ya no
    // queda ningún dueño vivo (evento en Principal o superpuestos), como
    // _check_event_recording de la app actual.
    void maybe_stop_event_recording() {
        if (!rec_event_owned_ || !recording_.load()) return;
        if (event_playing_ && slots_[0].player &&
            srb_deck_state(slots_[0].player) == 1) {
            return;
        }
        for (const OverlayDeck* ov : overlay_decks_) {
            if (ov->rec_owner && ov->player &&
                srb_deck_state(ov->player) == 1) {
                return;
            }
        }
        rec_event_owned_ = false;
        const QString saved = stop_recording_local();
        announce(tr("Grabación local guardada: %1")
                     .arg(QFileInfo(saved).fileName()));
        update_recording_ui();
    }

    void cleanup_overlay(OverlayDeck* ov) {
        if (!ov) return;
        ov->podcast_input.reset();
        if (ov->player) {
            std::lock_guard<std::mutex> lock(podcast_overlay_mutex_);
            podcast_overlay_players_.removeAll(ov->player);
        }
        if (ov->decode) {
            ov->decode->kill();
            ov->decode->deleteLater();
            ov->decode = nullptr;
        }
        if (ov->timeout) {
            ov->timeout->stop();
            ov->timeout->deleteLater();
            ov->timeout = nullptr;
        }
        if (ov->player) {
            srb_deck_stop(ov->player);
            srb_deck_destroy(ov->player);
            ov->player = nullptr;
        }
        overlay_decks_.removeAll(ov);
        delete ov;
        maybe_stop_event_recording();
    }

    // Corte de superpuestos: por un inmediato de audio (Rubén, 10-12-2026)
    // o al detener el programa a mano, como
    // _stop_overlay_decks_for_immediate/_stop_deck de la app actual.
    void stop_overlay_decks() {
        while (!overlay_decks_.isEmpty()) {
            cleanup_overlay(overlay_decks_.first());
        }
    }

    // Evento superpuesto: suena encima del programa por un deck propio, sin
    // cortar nada, como _play_overlay_event de la app actual.
    void play_overlay_event(const QJsonObject& ev) {
        const QString name = ev.value(QStringLiteral("name")).toString();
        const QString download = ev.value(QStringLiteral("_podcast_path")).toString();
        if (is_podcast(ev) && download.isEmpty()) {
            prepare_podcast(ev);
            return;
        }
        const QString action = ev.value(QStringLiteral("action")).toString();
        QString path;
        if (!download.isEmpty()) {
            path = download;
        } else if (action ==
            QStringLiteral("Insertar / Reproducir Locución Horaria")) {
            const QDateTime now = programme_now();
            path = find_time_announcement(now);
            if (path.isEmpty()) {
                announce(tr("Error en evento superpuesto: %1 no encontrado")
                             .arg(time_announcement_filename(now)));
                return;
            }
        } else if (action.contains(QStringLiteral("Reproducir Archivo")) ||
                   action ==
                       QStringLiteral("Reproducir rotación (.rot)")) {
            const QString param =
                ev.value(QStringLiteral("param")).toString();
            if (param.endsWith(QStringLiteral(".m3u"),
                               Qt::CaseInsensitive)) {
                announce(tr("Error en evento superpuesto: las listas M3U "
                            "requieren un evento normal"));
                return;
            }
            bool is_random = false;
            path = resolve_event_entry(param, &is_random);
            if (path.isEmpty()) {
                announce(tr("Error en evento superpuesto: Archivo "
                            "inaccesible"));
                return;
            }
        } else {
            announce(tr("Error en evento superpuesto: la acción «%1» no es "
                        "compatible con superposición").arg(action));
            return;
        }
        const QString exe = find_ffmpeg();
        if (exe.isEmpty()) {
            announce(tr("Error en evento superpuesto: decodificador no "
                        "disponible"));
            return;
        }
        // Grabación por evento: termina cuando el deck superpuesto termina,
        // como los owners de la app actual.
        bool rec_owner = false;
        if (ev.value(QStringLiteral("record_event")).toBool(false) &&
            !recording_.load()) {
            QString what;
            if (start_recording_local(&what)) {
                rec_event_owned_ = true;
                rec_owner = true;
                announce(tr("Grabación local iniciada: %1").arg(what));
                update_recording_ui();
            }
        }
        // Metadatos: solo si el evento lo pide, como _send_event_metadata.
        if (ev.value(QStringLiteral("event_metadata")).toBool(false)) {
            set_emission_title(name.isEmpty() ? tr("Evento") : name);
        }
        const int volume =
            qBound(0, ev.value(QStringLiteral("overlay_volume")).toInt(80),
                   100);
        auto* ov = new OverlayDeck;
        ov->rec_owner = rec_owner;
        if (!download.isEmpty()) {
            ov->player = srb_deck_create();
            overlay_decks_.append(ov);
            ov->podcast_input = start_podcast_input(ov->player, ev, path,
                                                    volume / 100.0, FadeOpts{});
            if (!ov->podcast_input) {
                cleanup_overlay(ov);
            } else {
                std::lock_guard<std::mutex> lock(podcast_overlay_mutex_);
                podcast_overlay_players_.append(ov->player);
            }
            return;
        }
        auto* proc = new QProcess(this);
        ov->decode = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error");
        if (path.contains(QStringLiteral("://"))) {
            args << QStringLiteral("-rw_timeout")
                 << QStringLiteral("15000000");
        }
        args << QStringLiteral("-i") << path << QStringLiteral("-vn")
             << QStringLiteral("-ac") << QStringLiteral("2")
             << QStringLiteral("-ar") << QStringLiteral("44100")
             << QStringLiteral("-f") << QStringLiteral("f32le")
             << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this,
                [this, ov, proc, volume](int code, QProcess::ExitStatus) {
                    on_overlay_decoded(ov, proc, code, volume);
                });
        ov->timeout = new QTimer(this);
        ov->timeout->setSingleShot(true);
        connect(ov->timeout, &QTimer::timeout, this,
                [proc] { proc->kill(); });
        ov->timeout->start(120000);  // como la app actual: 120 s
        overlay_decks_.append(ov);
        proc->start(exe, args);
    }

    void on_overlay_decoded(OverlayDeck* ov, QProcess* proc, int code,
                            int volume) {
        if (!overlay_decks_.contains(ov) || proc != ov->decode) {
            proc->deleteLater();
            return;
        }
        ov->decode = nullptr;
        if (ov->timeout) {
            ov->timeout->stop();
            ov->timeout->deleteLater();
            ov->timeout = nullptr;
        }
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;
        if (code != 0 || out.size() < 8 || out.size() > kMaxBytes ||
            (out.size() % 8)) {
            announce(tr("Error en evento superpuesto: Archivo inaccesible"));
            cleanup_overlay(ov);
            return;
        }
        std::vector<float> pcm(size_t(out.size() / 4));
        std::memcpy(pcm.data(), out.constData(), size_t(out.size()));
        if (!ov->player) ov->player = srb_deck_create();
        if (!ov->player ||
            srb_deck_load(ov->player, pcm.data(),
                          int64_t(pcm.size() / 2)) < 0) {
            announce(tr("Error en evento superpuesto: Archivo inaccesible"));
            cleanup_overlay(ov);
            return;
        }
        // Sin fundidos propios: suenan tal cual sobre el programa, como la
        // app actual (play_track sin fade_in/fade_out).
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        char err[256] = {0};
        if (play_all_outputs(ov->player, audio, volume / 100.0, err,
                             sizeof(err)) != 0) {
            announce(tr("Error en evento superpuesto: %1")
                         .arg(QString::fromUtf8(err)));
            cleanup_overlay(ov);
            return;
        }
        if (deck_poll_) deck_poll_->start(500);
    }

    void fire_toks(const SrbEventStamp& st) {
        if (st.second != 55) return;
        const QJsonObject toks =
            time_announcement_config().value(QStringLiteral("toks")).toObject();
        if (!toks.value(QStringLiteral("enabled")).toBool(false)) return;
        const bool half = toks.value(QStringLiteral("half")).toBool(true);
        const bool whole = toks.value(QStringLiteral("hour")).toBool(true);
        if (!((st.minute == 29 && half) || (st.minute == 59 && whole))) return;
        const QJsonArray exclusions =
            toks.value(QStringLiteral("exclusions")).toArray();
        bool disabled = false, overlay = false;
        for (const int idx :
             rules_match(exclusions, st.hour, st.minute, st.weekday, {29, 59})) {
            const QString mode = exclusions.at(idx).toObject()
                .value(QStringLiteral("mode"))
                .toString(QStringLiteral("Desactivar toks horarios"));
            if (mode == QStringLiteral("Desactivar toks horarios")) {
                disabled = true;
            }
            if (mode == QStringLiteral("Reproducir en superposición")) {
                overlay = true;
            }
        }
        if (disabled) return;
        // Los toks normales no suenan durante un bloqueo de eventos, como
        // la app actual (los superpuestos sí).
        if (!overlay && event_lock_active_) return;
        disarm_toks_prefade(false);
        const int volume = toks.value(QStringLiteral("volume")).toInt(100);
        if (overlay) {
            // Superposición: suenan encima del programa por su propio deck,
            // como player_toks de la app actual.
            if (!toks_player_) return;
            std::vector<float> pcm = toks_pcm(volume);
            if (srb_deck_load(toks_player_, pcm.data(),
                              int64_t(pcm.size() / 2)) < 0) {
                return;
            }
            const FadeOpts tf = toks_fade_opts();
            srb_deck_set_fade(toks_player_, tf.in_s, tf.out_s, tf.curve);
            char err[256] = {0};
            if (play_all_outputs(
                    toks_player_,
                    config_object().value(QStringLiteral("audio")).toObject(),
                    qBound(0, volume, 100) / 100.0, err, sizeof(err)) != 0) {
                announce(tr("Error reproduciendo los tonos horarios: %1")
                             .arg(QString::fromUtf8(err)));
                return;
            }
            if (deck_poll_) deck_poll_->start(500);
            return;
        }
        // Normales: cortan el programa y suenan en Principal; la lista no se
        // reanuda sola después, como stop_principal de la app actual.
        stop_deck(0, false);
        slots_[0].playing_row = -1;
        event_m3u_remaining_.clear();
        event_playing_ = false;
        std::vector<float> pcm = toks_pcm(volume);
        const FadeOpts tf = toks_fade_opts();
        start_playback(0, pcm, tr("Tonos horarios"), false, false, volume,
                       QString(), &tf);
        toks_on_principal_ = true;
    }

    // Locución horaria automática en los minutos configurados, como
    // _start_automatic_hourly_announcement de la app actual: sin anuncio
    // hablado, corta el programa y la lista retoma su cursor al terminar.
    // Si están sonando los toks en Principal, espera a que acaben.
    void maybe_auto_time_announcement(const QDateTime& now) {
        const QJsonObject ta = time_announcement_config();
        if (!ta.value(QStringLiteral("enabled")).toBool(true)) return;
        // La locución horaria no suena durante un bloqueo de eventos, como
        // la app actual.
        if (event_lock_active_) return;
        // La locución horaria automática no interrumpe una retransmisión
        // con detector de tonos, como la app actual.
        if (relay_holds_events()) return;
        QList<int> minutes;
        if (ta.contains(QStringLiteral("minutes"))) {
            for (const QJsonValue& v :
                 ta.value(QStringLiteral("minutes")).toArray()) {
                minutes << v.toInt();
            }
        } else {
            minutes << 0;
        }
        if (!minutes.contains(now.time().minute())) return;
        QVector<int> all_minutes;
        all_minutes.reserve(60);
        for (int m = 0; m < 60; ++m) all_minutes << m;
        if (!rules_match(ta.value(QStringLiteral("exclusions")).toArray(),
                         now.time().hour(), now.time().minute(),
                         now.date().dayOfWeek() - 1, all_minutes).isEmpty()) {
            return;
        }
        if (toks_on_principal_ && slots_[0].player &&
            srb_deck_state(slots_[0].player) == 1) {
            deferred_time_ = now;
            return;
        }
        start_auto_time_announcement(now);
    }

    void start_auto_time_announcement(const QDateTime& now) {
        const QString path = find_time_announcement(now);
        if (path.isEmpty()) {
            announce(tr("%1 no encontrado para locución horaria")
                         .arg(time_announcement_filename(now)));
            return;
        }
        int resume_row = -1;
        if (slots_[0].player && srb_deck_state(slots_[0].player) == 1) {
            resume_row = slots_[0].playing_row;
        }
        stop_deck(0, false);
        slots_[0].playing_row = resume_row;
        const FadeOpts tf = time_fade_opts();
        decode_and_play(0, path, QFileInfo(path).fileName(), false, &tf);
    }

    // H: locución horaria en segundo plano, sin cortar el programa, como
    // _play_hour_background de la app actual.
    void play_hour_background() {
        const QString path = find_time_announcement(programme_now());
        if (path.isEmpty()) {
            announce(tr("Locución horaria no encontrada"));
            return;
        }
        decode_hour_background(path, QFileInfo(path).fileName());
    }

    void decode_hour_background(const QString& path, const QString& name) {
        const QString exe = find_ffmpeg();
        if (exe.isEmpty() || !hora_player_) {
            announce(tr("Locución horaria no encontrada"));
            return;
        }
        hora_pending_label_ = name;
        auto* proc = new QProcess(this);
        hora_decode_ = proc;
        QStringList args;
        args << QStringLiteral("-nostdin") << QStringLiteral("-v")
             << QStringLiteral("error") << QStringLiteral("-i") << path
             << QStringLiteral("-vn") << QStringLiteral("-ac")
             << QStringLiteral("2") << QStringLiteral("-ar")
             << QStringLiteral("44100") << QStringLiteral("-f")
             << QStringLiteral("f32le") << QStringLiteral("pipe:1");
        connect(proc,
                QOverload<int, QProcess::ExitStatus>::of(&QProcess::finished),
                this, [this, proc](int code, QProcess::ExitStatus) {
                    on_hour_decoded(proc, code);
                });
        if (!hora_timeout_) {
            hora_timeout_ = new QTimer(this);
            hora_timeout_->setSingleShot(true);
            connect(hora_timeout_, &QTimer::timeout, this, [this] {
                if (hora_decode_) hora_decode_->kill();
            });
        }
        hora_timeout_->start(120000);  // como la app actual: 120 s
        proc->start(exe, args);
    }

    void on_hour_decoded(QProcess* proc, int code) {
        if (proc != hora_decode_) {
            proc->deleteLater();
            return;
        }
        hora_decode_ = nullptr;
        if (hora_timeout_) hora_timeout_->stop();
        const QByteArray out = proc->readAllStandardOutput();
        proc->deleteLater();
        const qint64 kMaxBytes = 400ll * 1024 * 1024;
        if (code != 0 || out.size() < 8 || out.size() > kMaxBytes ||
            (out.size() % 8) || !hora_player_) {
            announce(tr("Error reproduciendo la locución horaria: %1")
                         .arg(tr("audio inválido")));
            return;
        }
        std::vector<float> pcm(size_t(out.size() / 4));
        std::memcpy(pcm.data(), out.constData(), size_t(out.size()));
        if (srb_deck_load(hora_player_, pcm.data(),
                          int64_t(pcm.size() / 2)) < 0) {
            announce(tr("Error reproduciendo la locución horaria: %1")
                         .arg(tr("audio inválido")));
            return;
        }
        {
            const FadeOpts tf = time_fade_opts();
            srb_deck_set_fade(hora_player_, tf.in_s, tf.out_s, tf.curve);
        }
        const QJsonObject audio =
            config_object().value(QStringLiteral("audio")).toObject();
        const double volume =
            audio.value(QStringLiteral("principal_volume")).toInt(100) / 100.0;
        char err[256] = {0};
        if (play_all_outputs(hora_player_, audio, volume, err, sizeof(err)) !=
            0) {
            announce(tr("Error reproduciendo la locución horaria: %1")
                         .arg(QString::fromUtf8(err)));
            return;
        }
        if (deck_poll_) deck_poll_->start(500);
    }

    void clock_tick() {
        const QDateTime now = programme_now();
        const qint64 sec = now.toSecsSinceEpoch();
        const int zone = now.offsetFromUtc();
        int64_t chain_delta = 0;
        const bool follows = srb_chain_clock_utc_now(nullptr, &chain_delta) == 3;
        const qint64 correction = follows ? std::llround(chain_delta / 1000000.0) * 1000000 + 1 : srb_clock_offset_us();
        const bool adjusted = correction != last_clock_correction_ || zone != last_clock_zone_;
        if (sec == last_event_second_ && !adjusted) return;
        const qint64 prev = adjusted ? -1 : last_event_second_;
        last_clock_correction_ = correction;
        last_clock_zone_ = zone;
        last_event_second_ = sec;
        prefetch_podcasts(now);
        ntp_repeat_guard_ = ntp_repeat_guard_ || adjusted;

        // Pre-fundido de toks (fade_stop): se arma por adelantado y la
        // música baja hasta el segundo 55, como toks_fade_deadline de la
        // app actual.
        {
            const QJsonObject toks = time_announcement_config()
                .value(QStringLiteral("toks")).toObject();
            const bool toks_due =
                toks.value(QStringLiteral("enabled")).toBool(false) &&
                ((now.time().minute() == 29 &&
                  toks.value(QStringLiteral("half")).toBool(true)) ||
                 (now.time().minute() == 59 &&
                  toks.value(QStringLiteral("hour")).toBool(true)));
            const int sec_now = now.time().second();
            bool blocked = event_lock_active_;
            if (toks_due && !blocked) {
                const QJsonArray exclusions =
                    toks.value(QStringLiteral("exclusions")).toArray();
                for (const int idx :
                     rules_match(exclusions, now.time().hour(),
                                 now.time().minute(),
                                 now.date().dayOfWeek() - 1, {29, 59})) {
                    const QString mode = exclusions.at(idx).toObject()
                        .value(QStringLiteral("mode"))
                        .toString(QStringLiteral("Desactivar toks horarios"));
                    if (mode == QStringLiteral("Desactivar toks horarios") ||
                        mode == QStringLiteral("Reproducir en superposición")) {
                        blocked = true;
                    }
                }
            }
            if (toks_due &&
                toks.value(QStringLiteral("fade_stop")).toBool(false) &&
                sec_now < 55 && !blocked) {
                if (!toks_prefade_armed_) {
                    toks_prefade_armed_ = true;
                    toks_prefade_duration_ = qBound(
                        0.0,
                        toks.value(QStringLiteral("previous_fade_duration"))
                            .toDouble(5.0),
                        55.0);
                    const double remain = 55.0 - sec_now -
                        now.time().msec() / 1000.0;
                    toks_prefade_deadline_ = std::chrono::steady_clock::now() +
                        std::chrono::milliseconds(std::int64_t(remain * 1000));
                    toks_prefade_gain_ = 1.0;
                    if (deck_poll_) deck_poll_->start(500);
                }
            } else if (!toks_due ||
                       !toks.value(QStringLiteral("fade_stop")).toBool(false) ||
                       sec_now >= 56 || blocked) {
                disarm_toks_prefade(true);
            }
        }

        // Sellos: el segundo actual y, tras un cuelgue, los segundos
        // perdidos (hasta 60, como la app actual).
        std::vector<SrbEventStamp> stamps;
        qint64 first = sec;
        if (prev > 0 && sec - prev > 1 && sec - prev <= 60) first = prev + 1;
        const auto point = std::chrono::steady_clock::now();
        const auto limit = point - std::chrono::hours(3);
        while (!recent_clock_seconds_.empty() && recent_clock_seconds_.front().second < limit)
            recent_clock_seconds_.pop_front();
        const auto seen = [this](qint64 stamp) {
            return std::any_of(recent_clock_seconds_.begin(), recent_clock_seconds_.end(),
                               [stamp](const auto& v) { return v.first == stamp; });
        };
        if (ntp_repeat_guard_ && seen(sec + zone)) return;
        for (qint64 s = first; s <= sec; ++s) {
            if (ntp_repeat_guard_ && seen(s + zone)) continue;
            recent_clock_seconds_.emplace_back(s + zone, point);
            stamps.push_back(stamp_from_epoch(s));
        }
        // Toks y locución horaria automática: como la app actual, suenan
        // aunque el planificador esté en pausa. Primero la locución
        // diferida mientras sonaban los toks.
        if (deferred_time_.isValid()) {
            const bool toks_busy = toks_on_principal_ && slots_[0].player &&
                srb_deck_state(slots_[0].player) == 1;
            if (!toks_busy) {
                const QDateTime when = deferred_time_;
                deferred_time_ = QDateTime();
                start_auto_time_announcement(when);
            }
        }
        for (const SrbEventStamp& st : stamps) fire_toks(st);
        const QString minute_key = now.toString(QStringLiteral("HH:mm"));
        if (minute_key != last_clock_minute_) {
            last_clock_minute_ = minute_key;
            maybe_auto_time_announcement(now);
        }

        check_event_lock();

        if (scheduler_paused_) return;

        if (event_lock_active_) {
            // Con el bloqueo activo, los eventos que vencen (salvo los
            // superpuestos) quedan bloqueados y se descartan al finalizar,
            // como _check_event_lock de la app actual.
            QSet<QByteArray> blocked_keys;
            for (const QJsonObject& ev : blocked_events_) {
                blocked_keys.insert(event_key(ev));
            }
            for (const int idx : due_indices(stamps)) {
                const QJsonObject ev = events_.at(idx);
                const QByteArray key = event_key(ev);
                if (blocked_keys.contains(key)) continue;
                blocked_keys.insert(key);
                if (ev.value(QStringLiteral("kind")).toString() ==
                    QStringLiteral("Superpuesto")) {
                    // Los superpuestos ignoran el bloqueo, como la app.
                    play_overlay_event(ev);
                    continue;
                }
                blocked_events_.append(ev);
                announce(tr("Evento bloqueado: %1")
                             .arg(ev.value(QStringLiteral("name")).toString()));
            }
            return;
        }

        // Un evento en espera sale cuando el programa queda libre (uno por
        // latido, como la app actual).
        while (!pending_events_.isEmpty()) {
            const QJsonObject ev = pending_events_.first();
            if (event_wait_expired(ev)) {
                pending_events_.removeFirst();
                announce(tr("Evento %1: tiempo de espera agotado. Evento "
                            "descartado.")
                             .arg(ev.value(QStringLiteral("name")).toString()));
                continue;
            }
            if (ev.contains(QStringLiteral("_podcast_wait")) ||
                programme_busy() || relay_holds_events() || relay_dtmf_active_ ||
                (is_podcast(ev) && slots_[0].decode)) break;
            pending_events_.removeFirst();
            execute_audio_event(ev);
            break;
        }

        const QVector<int> due = due_indices(stamps);
        if (due.isEmpty()) return;

        // Desduplicado contra la cola de espera, como la app actual.
        QSet<QByteArray> waiting;
        for (const QJsonObject& ev : pending_events_) {
            waiting.insert(event_key(ev));
        }
        QList<QJsonObject> immediates, normals;
        for (const int idx : due) {
            const QJsonObject ev = events_.at(idx);
            const QByteArray key = event_key(ev);
            if (waiting.contains(key)) continue;
            waiting.insert(key);
            // Los superpuestos suenan encima del programa al vencer, sin
            // cola ni espera, como la app actual.
            if (ev.value(QStringLiteral("kind")).toString() ==
                    QStringLiteral("Superpuesto")) {
                play_overlay_event(ev);
                continue;
            }
            if (ev.value(QStringLiteral("immediate")).toBool()) {
                immediates.append(ev);
            } else {
                normals.append(ev);
            }
        }

        if (!immediates.isEmpty()) {
            // Empate de inmediatos: prevalece el programado para este
            // minuto; si ninguno, el primero (regla de Rubén, 06-12-2026).
            QJsonObject winner;
            for (const QJsonObject& ev : immediates) {
                if (event_programmed_this_minute(ev, now)) {
                    winner = ev;
                    break;
                }
            }
            if (winner.isEmpty()) winner = immediates.first();
            for (const QJsonObject& ev : immediates) {
                if (ev == winner) continue;
                announce(tr("Evento %1 descartado por coincidir con %2")
                             .arg(ev.value(QStringLiteral("name")).toString())
                             .arg(winner.value(QStringLiteral("name")).toString()));
            }
            for (const QJsonObject& ev : normals) queue_pending_event(ev);
            if (!is_podcast(winner)) ++podcast_immediate_generation_;
            execute_audio_event(winner);
            return;
        }
        // Sin inmediatos: el primero sale si el programa está libre; el
        // resto espera, como la app actual.
        for (int i = 0; i < normals.size(); ++i) {
            if (i == 0 && !programme_busy() && !relay_holds_events() &&
                !relay_dtmf_active_ &&
                (pending_events_.isEmpty() ||
                 !pending_events_.first().contains(QStringLiteral("_podcast_wait")))) {
                execute_audio_event(normals.at(i));
            } else {
                queue_pending_event(normals.at(i));
            }
        }
    }

    void reload_events() {
        ++podcast_event_generation_;
        for (qsizetype i = pending_events_.size(); i > 0; --i) {
            if (is_podcast(pending_events_.at(i - 1))) pending_events_.removeAt(i - 1);
        }
        events_list_->clear();
        events_.clear();
        load_events(true);
        update_next_event_banner();
    }

    // Aviso del próximo evento, igual que la app actual: el cartel solo se
    // muestra en los 5 minutos previos y el aviso hablado respeta la
    // configuración event_warning (enabled, lead, interval).
    void update_next_event_banner() {
        if (scheduler_paused_) {
            next_event_banner_->hide();
            last_warning_key_.clear();
            return;
        }
        const QDateTime now = programme_now();
        QDateTime best;
        for (const QJsonObject& ev : events_) {
            const QDateTime when = next_occurrence(ev, now);
            if (when.isValid() && (!best.isValid() || when < best)) best = when;
        }
        if (!best.isValid()) {
            next_event_banner_->hide();
            last_warning_key_.clear();
            return;
        }
        QStringList names;
        for (const QJsonObject& ev : events_) {
            if (next_occurrence(ev, now) == best) {
                QString name = ev.value(QStringLiteral("name")).toString();
                if (name.isEmpty()) name = ev.value(QStringLiteral("action")).toString();
                if (name.isEmpty()) name = tr("Evento");
                names << name;
            }
        }
        const QString joined = names.join(QStringLiteral(", "));
        const qint64 remaining = now.secsTo(best);
        if (remaining > 0 && remaining <= 300) {
            const qint64 mins = remaining / 60;
            const qint64 secs = remaining % 60;
            const QString message = tr("Próximo evento: %1 | %2 | Faltan %3:%4")
                .arg(joined)
                .arg(best.toString(QStringLiteral("HH:mm:ss")))
                .arg(mins, 2, 10, QLatin1Char('0'))
                .arg(secs, 2, 10, QLatin1Char('0'));
            if (next_event_banner_->text() != message) {
                next_event_banner_->setText(message);
            }
            next_event_banner_->show();
        } else {
            next_event_banner_->hide();
        }
        if (!event_warning_.value(QStringLiteral("enabled")).toBool()) {
            last_warning_key_.clear();
            return;
        }
        const qint64 lead = event_warning_.value(QStringLiteral("lead")).toInt(120);
        const qint64 interval =
            event_warning_.value(QStringLiteral("interval")).toInt(30);
        if (remaining <= 0 || remaining > lead) return;
        const QString key = best.toString(Qt::ISODate) + QLatin1Char('|') + joined;
        if (key == last_warning_key_ && warning_clock_.isValid() &&
            warning_clock_.elapsed() < interval * 1000) {
            return;
        }
        last_warning_key_ = key;
        warning_clock_.start();
        nvda_.speak(tr("Próximo evento: %1, en %2")
                    .arg(joined, spoken_duration(remaining)));
    }

    QStringList categories() const {
        QStringList cats{QStringLiteral("General")};
        for (const QJsonObject& ev : events_) {
            const QString c = ev.value(QStringLiteral("category")).toString();
            if (!c.isEmpty() && !cats.contains(c)) cats << c;
        }
        cats.sort(Qt::CaseInsensitive);
        return cats;
    }

    // Vuelca events_ a config.scheduler.events y guarda la configuración en
    // disco (en path, que en uso real es config_path_). Devuelve false con el
    // motivo en error si algo falla.
    bool save_events(const QString& path, QString* error) {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) {
            *error = tr("la configuración está vacía");
            return false;
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) {
            *error = tr("no se pudo leer la configuración");
            return false;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) {
            *error = tr("la configuración no es un objeto JSON");
            return false;
        }
        QJsonObject config = doc.object();
        QJsonObject scheduler =
            config.value(QStringLiteral("scheduler")).toObject();
        QJsonArray arr;
        for (const QJsonObject& ev : events_) arr.append(ev);
        scheduler[QStringLiteral("events")] = arr;
        config[QStringLiteral("scheduler")] = scheduler;

        const QByteArray raw = QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        if (!srb_session_config_save(session_, path.toUtf8().constData(), 2,
                                     err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        const QByteArray evraw = QJsonDocument(arr).toJson(QJsonDocument::Compact);
        if (!srb_session_events_set_json(session_, evraw.constData(),
                                         static_cast<size_t>(evraw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        return true;
    }

    // Guarda la lista Principal en config.playlist (rutas), sin tocar lo
    // demás. En uso real path es config_path_.
    bool save_playlist(const QString& path, QString* error) {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) {
            *error = tr("la configuración está vacía");
            return false;
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) {
            *error = tr("no se pudo leer la configuración");
            return false;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) {
            *error = tr("la configuración no es un objeto JSON");
            return false;
        }
        QJsonObject config = doc.object();
        QJsonArray playlist;
        for (int i = 0; i < principal_list_->count(); ++i) {
            playlist.append(principal_list_->item(i)->data(Qt::UserRole).toString());
        }
        config[QStringLiteral("playlist")] = playlist;
        const QByteArray raw = QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        if (!srb_session_config_save(session_, path.toUtf8().constData(), 2,
                                     err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        return true;
    }

    // Añadir y quitar pistas en Sintonías y Auxiliar. Las listas
    // secundarias aún no se guardan en la configuración.
    void add_secondary_tracks(int deck) {
        DeckSlot& slot = slots_[deck];
        if (!slot.list) return;
        const QStringList picked = QFileDialog::getOpenFileNames(this,
            deck == 1 ? tr("Cargar audio en Sintonías")
                      : tr("Añadir pistas al Auxiliar"),
            QString(),
            tr("Audio y listas (*.mp3 *.wav *.ogg *.flac *.aac *.m4a "
               "*.alac *.aiff *.aif *.wma *.opus *.m3u)"));
        if (picked.isEmpty()) return;
        QStringList files;
        for (const QString& f : picked) {
            if (f.endsWith(QStringLiteral(".m3u"), Qt::CaseInsensitive)) {
                QString err;
                files.append(read_playlist_file(f, &err));
            } else {
                files.append(f);
            }
        }
        if (files.isEmpty()) return;
        for (const QString& f : files) {
            auto* item = make_track_item(track_label(f), f);
            slot.list->addItem(item);
        }
        // La app actual anuncia la carga en Sintonías; en el Auxiliar no.
        for (const QString& f : picked) {
            if (f.endsWith(QStringLiteral(".m3u"), Qt::CaseInsensitive)) {
                if (deck == 1) sintonias_m3u_ = true;
                if (deck == 2) auxiliar_m3u_ = true;
            }
        }
        if (deck == 1) {
            announce(tr("%1 pistas añadidas al Reproductor Sintonías")
                         .arg(files.size()));
        }
        slot.list->setCurrentRow(slot.list->count() - 1);
        slot.list->setFocus();
        save_playlist_session();
    }

    void remove_secondary_track(int deck) {
        DeckSlot& slot = slots_[deck];
        if (!slot.list) return;
        const int row = slot.list->currentRow();
        if (row < 0) return;
        const QString path =
            slot.list->item(row)->data(Qt::UserRole).toString();
        delete slot.list->takeItem(row);
        // La pista eliminada sale también de la cola, como la app actual.
        if (deck == 1) {
            for (int i = priority_queue_.size() - 1; i >= 0; --i) {
                if (priority_queue_.at(i).first == 1 &&
                    priority_queue_.at(i).second == path) {
                    priority_queue_.removeAt(i);
                }
            }
        }
        if (slot.list->count() > 0) {
            slot.list->setCurrentRow(
                row < slot.list->count() ? row : slot.list->count() - 1);
        }
        save_playlist_session();
    }

    void add_tracks() {
        const QStringList files = QFileDialog::getOpenFileNames(this,
            tr("Añadir archivos de audio"), QString(),
            tr("Audio, rotaciones y listas (*.mp3 *.wav *.ogg *.flac *.aac "
               "*.m4a *.alac *.aiff *.aif *.wma *.opus *.rot *.m3u)"));
        if (files.isEmpty()) return;
        for (const QString& f : files) {
            auto* item = make_track_item(track_label(f), f);
            principal_list_->addItem(item);
        }
        QString err;
        if (!save_playlist(config_path_, &err)) {
            announce(tr("No se pudo guardar la lista: %1").arg(err));
            return;
        }
        announce(tr("%1 pistas añadidas a la Lista Principal").arg(files.size()));
        principal_list_->setCurrentRow(principal_list_->count() - 1);
        save_playlist_session();
    }

    void remove_track() {
        const int row = principal_list_->currentRow();
        if (row < 0) {
            announce(tr("No hay ninguna pista seleccionada para eliminar"));
            return;
        }
        const QString name = principal_list_->item(row)->text();
        const QString path =
            principal_list_->item(row)->data(Qt::UserRole).toString();
        delete principal_list_->takeItem(row);
        // La pista eliminada sale también de la cola, como la app actual.
        for (int i = priority_queue_.size() - 1; i >= 0; --i) {
            if (priority_queue_.at(i).first == 0 &&
                priority_queue_.at(i).second == path) {
                priority_queue_.removeAt(i);
            }
        }
        QString err;
        if (!save_playlist(config_path_, &err)) {
            announce(tr("No se pudo guardar la lista: %1").arg(err));
            load_playlist();  // restaurar lo guardado
            return;
        }
        announce(tr("%1 eliminada de la Lista Principal").arg(name));
        save_playlist_session();
        if (principal_list_->count() > 0) {
            principal_list_->setCurrentRow(
                row < principal_list_->count() ? row : principal_list_->count() - 1);
        }
    }

    // Inserta una entrada generada (marca, URL o carpeta aleatoria) tras la
    // pista seleccionada, o al final si no hay selección, y la guarda.
    void insert_generated_entry(const QString& entry) {
        auto* item = make_track_item(track_label(entry), entry);
        const int row = principal_list_->currentRow();
        if (row < 0) {
            principal_list_->addItem(item);
        } else {
            principal_list_->insertItem(row + 1, item);
        }
        QString err;
        if (!save_playlist(config_path_, &err)) {
            announce(tr("No se pudo guardar la lista: %1").arg(err));
            delete principal_list_->takeItem(principal_list_->row(item));
            return;
        }
        principal_list_->setCurrentRow(principal_list_->row(item));
        save_playlist_session();
    }

    void add_audio_url() {
        bool ok = false;
        const QString url = QInputDialog::getText(this,
            tr("Abrir URL de audio"),
            tr("URL del archivo de audio (HTTP, HTTPS, FTP o FTPS):"),
            QLineEdit::Normal, QString(), &ok).trimmed();
        if (!ok) return;
        const QUrl parsed(url);
        const QString scheme = parsed.scheme().toLower();
        const bool valid = (scheme == QStringLiteral("http") ||
                            scheme == QStringLiteral("https") ||
                            scheme == QStringLiteral("ftp") ||
                            scheme == QStringLiteral("ftps")) &&
                           !parsed.host().isEmpty();
        if (!valid) {
            QMessageBox::warning(this, tr("URL de audio"),
                tr("Introduce una URL válida de un archivo de audio."));
            return;
        }
        insert_generated_entry(url);
        announce(tr("URL de audio añadida"));
    }

    void insert_time_announcement() {
        insert_generated_entry(QStringLiteral("[LOCUCIÓN HORARIA]"));
        announce(tr("Locución horaria insertada en la Lista Principal"));
    }

    void insert_silence() {
        QDialog dialog(this);
        dialog.setWindowTitle(tr("Generador de silencio"));
        dialog.setAccessibleName(dialog.windowTitle());
        auto* layout = new QFormLayout(&dialog);
        auto* seconds = new QLineEdit(QStringLiteral("10"), &dialog);
        seconds->setAccessibleName(tr("Duración en segundos"));
        layout->addRow(tr("Duración en segundos:"), seconds);
        layout->addRow(
            new QLabel(tr("Sin fundidos ni solapamientos"), &dialog));
        auto* buttons = new QDialogButtonBox(
            QDialogButtonBox::Ok | QDialogButtonBox::Cancel, &dialog);
        buttons->button(QDialogButtonBox::Ok)->setText(tr("Aceptar"));
        buttons->button(QDialogButtonBox::Cancel)->setText(tr("Cancelar"));
        connect(buttons, &QDialogButtonBox::accepted, &dialog, [&] {
            bool ok = false;
            const int duration = seconds->text().trimmed().toInt(&ok);
            if (!ok || duration < 1 || duration > 86400) {
                QMessageBox::warning(&dialog, tr("Duración"),
                    tr("Introduce entre 1 y 86400 segundos."));
                return;
            }
            dialog.accept();
        });
        connect(buttons, &QDialogButtonBox::rejected, &dialog,
                &QDialog::reject);
        layout->addRow(buttons);
        if (dialog.exec() != QDialog::Accepted) return;
        const int duration = seconds->text().trimmed().toInt();
        insert_generated_entry(
            QStringLiteral("[SILENCIO: %1]").arg(duration));
        announce(tr("Silencio de %1 segundos insertado en Principal, sin fundidos")
            .arg(duration));
    }

    void add_random_folder() {
        const QString folder = QFileDialog::getExistingDirectory(this,
            tr("Seleccionar carpeta para pista aleatoria"));
        if (folder.isEmpty()) return;
        insert_generated_entry(QStringLiteral("[ALEATORIA]") + folder);
        announce(tr("Pista aleatoria añadida a Principal"));
    }

    QStringList playlist_entries() const {
        QStringList entries;
        for (int i = 0; i < principal_list_->count(); ++i) {
            entries << principal_list_->item(i)->data(Qt::UserRole).toString();
        }
        return entries;
    }

    void fill_playlist(const QStringList& entries) {
        principal_list_->clear();
        for (const QString& entry : entries) {
            auto* item = make_track_item(track_label(entry), entry);
            principal_list_->addItem(item);
        }
    }

    // Sustituye la lista Principal por unas entradas (y recuerda de qué
    // archivo vienen), guardando la configuración como en cualquier cambio.
    bool replace_playlist(const QStringList& entries, const QString& path) {
        const QStringList previous = playlist_entries();
        const QString previous_file = playlist_file_;
        const QStringList previous_saved = playlist_saved_;
        fill_playlist(entries);
        QString err;
        if (!save_playlist(config_path_, &err)) {
            fill_playlist(previous);  // restaurar
            playlist_file_ = previous_file;
            playlist_saved_ = previous_saved;
            announce(tr("No se pudo guardar la lista: %1").arg(err));
            return false;
        }
        playlist_file_ = path;
        playlist_saved_ = entries;
        return true;
    }

    // Como _playlist_confirm_replace de la app actual: si hay cambios sin
    // guardar, pregunta si guardarlos antes de seguir.
    bool playlist_confirm_replace() {
        if (playlist_entries() == playlist_saved_) return true;
        const auto answer = QMessageBox::question(this,
            tr("Cambios sin guardar"),
            tr("¿Guardar la lista actual antes de continuar?"),
            QMessageBox::Save | QMessageBox::Discard | QMessageBox::Cancel,
            QMessageBox::Save);
        if (answer == QMessageBox::Save) return playlist_save();
        return answer == QMessageBox::Discard;
    }

    void playlist_new() {
        if (!playlist_confirm_replace()) return;
        if (replace_playlist({}, QString())) {
            announce(tr("Lista Principal vaciada"));
        }
    }

    void playlist_open() {
        const QString path = QFileDialog::getOpenFileName(this,
            tr("Abrir lista"), QString(),
            tr("Listas y rotaciones (*.m3u *.rot);;Listas M3U (*.m3u);;"
               "Rotaciones ROT (*.rot)"));
        if (path.isEmpty()) return;
        if (!path.toLower().endsWith(QStringLiteral(".m3u")) &&
            !path.toLower().endsWith(QStringLiteral(".rot"))) {
            QMessageBox::warning(this, tr("Abrir lista"),
                tr("Selecciona un archivo .m3u o .rot."));
            return;
        }
        if (!playlist_confirm_replace()) return;
        QString err;
        const QStringList entries = read_playlist_file(path, &err);
        if (!err.isEmpty()) {
            QMessageBox::warning(this, tr("Abrir lista"), err);
            return;
        }
        if (entries.isEmpty()) {
            QMessageBox::warning(this, tr("Abrir lista"),
                tr("Lista o rotación vacía o inaccesible."));
            return;
        }
        if (replace_playlist(entries, path)) {
            announce(tr("Lista %1, %2 pistas")
                .arg(QFileInfo(path).fileName())
                .arg(entries.size()));
        }
    }

    bool playlist_save() {
        if (playlist_file_.isEmpty()) return playlist_save_as();
        QString err;
        if (!write_playlist_file(playlist_file_, playlist_entries(), &err)) {
            QMessageBox::warning(this, tr("Guardar lista"), err);
            return false;
        }
        playlist_saved_ = playlist_entries();
        announce(tr("Lista guardada: %1")
            .arg(QFileInfo(playlist_file_).fileName()));
        return true;
    }

    bool playlist_save_as() {
        const bool rotation =
            playlist_file_.toLower().endsWith(QStringLiteral(".rot"));
        const QString filters = rotation
            ? tr("Rotación ROT (*.rot);;Lista M3U (*.m3u)")
            : tr("Lista M3U (*.m3u);;Rotación ROT (*.rot)");
        QString selected;
        QString path = QFileDialog::getSaveFileName(this,
            tr("Guardar lista como"), playlist_file_, filters, &selected);
        if (path.isEmpty()) return false;
        const QString ext = selected.contains(QStringLiteral("(*.rot)"))
            ? QStringLiteral(".rot") : QStringLiteral(".m3u");
        if (!path.toLower().endsWith(ext)) {
            if (path.toLower().endsWith(QStringLiteral(".m3u")) ||
                path.toLower().endsWith(QStringLiteral(".rot"))) {
                path.chop(4);
            }
            path += ext;
            if (QFileInfo::exists(path) &&
                QMessageBox::question(this, tr("Guardar lista"),
                    tr("¿Reemplazar el archivo existente?")) !=
                    QMessageBox::Yes) {
                return false;
            }
        }
        QString err;
        if (!write_playlist_file(path, playlist_entries(), &err)) {
            QMessageBox::warning(this, tr("Guardar lista"), err);
            return false;
        }
        playlist_file_ = path;
        playlist_saved_ = playlist_entries();
        announce(tr("Lista guardada: %1")
            .arg(QFileInfo(path).fileName()));
        return true;
    }

    static int events_in_file(const QString& path) {
        QFile f(path);
        if (!f.open(QIODevice::ReadOnly)) return -1;
        const QJsonDocument doc = QJsonDocument::fromJson(f.readAll());
        if (!doc.isObject()) return -1;
        return doc.object().value(QStringLiteral("scheduler")).toObject()
            .value(QStringLiteral("events")).toArray().size();
    }

    void add_event() {
        QJsonObject ev;
        if (!edit_event_dialog(this, ev, categories())) return;
        events_.append(ev);
        QString err;
        if (!save_events(config_path_, &err)) {
            events_.removeLast();
            announce(tr("No se pudo guardar el evento: %1").arg(err));
            return;
        }
        reload_events();
        announce(tr("Evento añadido"));
        events_list_->setCurrentRow(events_.size() - 1);
    }

    void edit_event() {
        edit_event_at(events_list_->currentRow());
    }

    void edit_event_at(int row) {
        if (row < 0 || row >= events_.size()) {
            return;  // como la app actual: sin selección no hace nada
        }
        QJsonObject ev = events_.at(row);
        if (!edit_event_dialog(this, ev, categories())) return;
        events_[row] = ev;
        QString err;
        if (!save_events(config_path_, &err)) {
            announce(tr("No se pudo guardar el evento: %1").arg(err));
            reload_events();
            return;
        }
        reload_events();
        announce(tr("Evento editado"));
        events_list_->setCurrentRow(row);
    }

    void delete_event() {
        const int row = events_list_->currentRow();
        if (row < 0 || row >= events_.size()) {
            announce(tr("Selecciona un evento para eliminar"));
            return;
        }
        const QJsonObject ev = events_.at(row);
        QString label = ev.value(QStringLiteral("name")).toString();
        if (label.isEmpty()) label = ev.value(QStringLiteral("action")).toString();
        if (label.isEmpty()) label = tr("evento %1").arg(row + 1);
        const auto answer = QMessageBox::question(this, tr("Eliminar evento"),
            tr("¿Eliminar el evento \"%1\"?").arg(label));
        if (answer != QMessageBox::Yes) return;
        events_.removeAt(row);
        QString err;
        if (!save_events(config_path_, &err)) {
            announce(tr("No se pudo guardar: %1").arg(err));
            reload_events();
            return;
        }
        reload_events();
        announce(tr("Evento eliminado"));
        if (!events_.isEmpty()) {
            events_list_->setCurrentRow(
                row < events_.size() ? row : events_.size() - 1);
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
        bool wants_edit = false;
        auto* edit_button = new QPushButton(tr("Editar evento..."), &dialog);
        edit_button->setAccessibleName(tr("Editar evento"));
        connect(edit_button, &QPushButton::clicked, &dialog,
                [&] { wants_edit = true; dialog.accept(); });
        auto* buttons = new QDialogButtonBox(QDialogButtonBox::Close, &dialog);
        buttons->setAccessibleName(tr("Cerrar detalle"));
        connect(buttons, &QDialogButtonBox::rejected, &dialog, &QDialog::accept);
        layout->addWidget(edit_button);
        layout->addWidget(buttons);
        dialog.resize(480, 320);
        dialog.exec();
        if (wants_edit) edit_event_at(row);
    }

    // Pausa o reanuda la parrilla y lo guarda en la configuración, como la
    // app actual (tecla F3).
    void toggle_scheduler_pause() {
        scheduler_paused_ = !scheduler_paused_;
        QString err;
        if (!save_scheduler_paused(config_path_, &err)) {
            scheduler_paused_ = !scheduler_paused_;  // revertir
            announce(tr("No se pudo guardar: %1").arg(err));
            return;
        }
        update_pause_button();
        update_next_event_banner();
        announce(scheduler_paused_ ? tr("Eventos programados pausados")
                                   : tr("Eventos programados reanudados"));
    }

    void update_pause_button() {
        if (!pause_button_) return;
        pause_button_->setText(scheduler_paused_ ? tr("Reanudar la parrilla")
                                                 : tr("Pausar la parrilla"));
        pause_button_->setAccessibleName(pause_button_->text());
    }

    // Guarda scheduler.paused en la configuración (sin tocar los eventos).
    bool save_scheduler_paused(const QString& path, QString* error) {
        int64_t needed = srb_session_config_json(session_, nullptr, 0);
        if (needed >= 0) {
            *error = tr("la configuración está vacía");
            return false;
        }
        std::vector<char> buf(static_cast<size_t>(-needed));
        const int64_t wrote = srb_session_config_json(session_, buf.data(), -needed);
        if (wrote < 0) {
            *error = tr("no se pudo leer la configuración");
            return false;
        }
        const QJsonDocument doc = QJsonDocument::fromJson(
            QByteArray(buf.data(), static_cast<int>(wrote)));
        if (!doc.isObject()) {
            *error = tr("la configuración no es un objeto JSON");
            return false;
        }
        QJsonObject config = doc.object();
        QJsonObject scheduler =
            config.value(QStringLiteral("scheduler")).toObject();
        scheduler[QStringLiteral("paused")] = scheduler_paused_;
        config[QStringLiteral("scheduler")] = scheduler;
        const QByteArray raw = QJsonDocument(config).toJson(QJsonDocument::Compact);
        char err[256] = {0};
        if (!srb_session_config_set_json(session_, raw.constData(),
                                         static_cast<size_t>(raw.size()),
                                         err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        if (!srb_session_config_save(session_, path.toUtf8().constData(), 2,
                                     err, sizeof(err))) {
            *error = QString::fromUtf8(err);
            return false;
        }
        return true;
    }

    void* session_;
    NvdaSpeech nvda_;
    QString config_path_;
    const bool isolated_trial_;
    QString config_status_;
    bool scheduler_paused_ = false;
    QJsonObject event_warning_;
    QString last_warning_key_;
    QElapsedTimer warning_clock_;
    QTimer* banner_timer_ = nullptr;
    QLabel* next_event_banner_ = nullptr;
    QListWidget* principal_list_ = nullptr;
    QListWidget* cart_list_ = nullptr;
    QComboBox* cart_page_ = nullptr;
    QPushButton* pause_button_ = nullptr;
    QVector<QJsonObject> pisador_pages_;
    QVector<QJsonObject> sintonia_pages_;
    int sintonia_page_ = 0;
    int pisadores_assigned_ = 0;
    QListWidget* events_list_ = nullptr;
    QVector<QJsonObject> events_;
    QString playlist_file_;
    QStringList playlist_saved_;
    QString profile_name_;
    QNetworkAccessManager* net_ = nullptr;
    QNetworkReply* update_reply_ = nullptr;
    QNetworkReply* download_reply_ = nullptr;
    // Reproducción (F6a): decks C++ de la DLL, decodificación asíncrona
    // con ffmpeg y avance automático al terminar la pista.
    struct DeckSlot {
        QListWidget* list = nullptr;
        void* player = nullptr;
        QProcess* decode = nullptr;
        QTimer* decode_timeout = nullptr;
        std::unique_ptr<srb_podcast::Input> podcast_input;
        int playing_row = -1;
        QString pending_name;
        QString pending_path;    // archivo en decodificación (para el hook de canción)
        QString playing_path;    // archivo sonando ahora, o vacío
        bool pending_random = false;
        FadeOpts pending_fades;      // fundidos forzados de la decodificación en curso
        bool pending_fades_set = false;
        // Acción diferida al completarse una parada con fundido del deck.
        std::function<void()> after_fade;
    };
    DeckSlot slots_[3];  // 0 Principal, 1 Sintonías, 2 Auxiliar
    QTimer* deck_poll_ = nullptr;
    // Reloj de la parrilla: latido, último segundo visto, eventos en espera
    // (programa ocupado) y entradas .m3u encadenadas del evento en curso.
    QTimer* clock_timer_ = nullptr;
    qint64 last_event_second_ = -1;
    qint64 last_clock_correction_ = 0;
    int last_clock_zone_ = 0;
    bool ntp_repeat_guard_ = false;
    // DNS dinámico: temporizador, caché de IP pública y próximas pasadas.
    QTimer* ddns_timer_ = nullptr;
    QString ddns_public_ip_;
    QElapsedTimer ddns_ip_age_;
    bool ddns_ip_pending_ = false;
    std::vector<std::function<void(const QString&)>> ddns_ip_callbacks_;
    QHash<int, qint64> ddns_next_run_;
    std::deque<std::pair<qint64, std::chrono::steady_clock::time_point>> recent_clock_seconds_;
    QList<QJsonObject> pending_events_;
    srb_podcast::Fetcher* podcast_fetcher_ = nullptr;
    bool event_podcast_playing_ = false;
    QString podcast_pending_announcement_;
    quint64 podcast_event_generation_ = 0;
    quint64 podcast_immediate_generation_ = 0;
    QElapsedTimer podcast_prefetch_clock_;
    QStringList event_m3u_remaining_;
    // Bloqueo de eventos: mientras dura, los eventos que vencen quedan
    // bloqueados y se descartan al finalizar, como _event_lock de la app.
    bool event_lock_active_ = false;
    bool event_lock_relay_ = false;   // el bloqueo lo puso la retransmisión
    QDateTime event_lock_deadline_;   // inválido = hasta que termine el evento
    QList<QJsonObject> blocked_events_;
    // Pre-fundido de toks (fade_stop): la música baja poco a poco hasta el
    // segundo 55, como toks_fade_deadline de la app actual.
    bool toks_prefade_armed_ = false;
    std::chrono::steady_clock::time_point toks_prefade_deadline_;
    double toks_prefade_duration_ = 0.0;
    double toks_prefade_gain_ = 1.0;
    // Fundido solapado interno de Principal: la pista siguiente se
    // decodifica con antelación y el deck la mezcla al llegar al solape.
    QProcess* xfade_decode_ = nullptr;
    QTimer* xfade_timeout_ = nullptr;
    quint64 xfade_ticket_ = 0;
    int xfade_row_ = -1;
    int xfade_pending_row_ = -1;
    QString xfade_path_;
    QString xfade_name_;
    QString xfade_failed_path_;  // pista cuyo solape falló (no reintentar)
    bool xfade_random_ = false;
    FadeOpts xfade_fades_;
    double xfade_overlap_s_ = 0.0;
    std::uint64_t xfade_gen_seen_ = 0;
    // Atenuación: tecla M (manual) y música restante bajo un pisador.
    bool manual_ducking_ = false;
    double pisador_music_ = 30.0;
    QTimer* duck_timer_ = nullptr;
    // Entradas en directo: una zona de 10 micrófonos y otra de 10 líneas. La captura la alimenta PortAudio; un hilo
    // mezcla cada bloque hacia las salidas enrutadas y hacia el bus de
    // emisión (anillo bus_ring_ que lee ensure_mixer), como la app actual.
    std::vector<std::unique_ptr<LiveInput>> inputs_;
    int input_bank_ = 0;
    QLabel* input_bank_label_ = nullptr;
    QAction* input_bank_actions_[2] = {};
    QPushButton* input_buttons_[kLiveInputCount] = {};
    std::chrono::steady_clock::time_point input_bank_notice_{};
    std::thread inputs_thread_;
    std::atomic<bool> inputs_stop_{false};
    std::mutex inputs_outs_mutex_;
    void* inputs_outs_[4] = {nullptr, nullptr, nullptr, nullptr};  // principal, master2, monitor, monitor2
    void* bus_ring_ = nullptr;
    // Retransmisión por URL, como la app actual: hilo propio con ffmpeg →
    // búfer nativo → salidas enrutadas y anillo de emisión relay_ring_.
    std::thread relay_thread_;
    std::atomic<bool> relay_stop_{false};
    std::atomic<bool> relay_live_{false};
    std::atomic<bool> relay_local_break_{false};
    std::atomic<bool> relay_ready_{false};
    std::atomic<bool> relay_fade_req_{false};
    std::atomic<bool> relay_pause_req_{false};
    std::atomic<double> relay_fade_seconds_{0.0};
    std::mutex relay_title_mutex_;
    QString relay_stream_title_;   // título del stream (aún sin mostrar)
    void* relay_ring_ = nullptr;
    QString relay_url_;
    QString relay_name_;
    bool relay_backup_active_ = false;
    bool relay_resume_after_stop_ = false;
    // Tonos de la retransmisión: detector de desconexión configurado y la
    // cadena de eventos que dispara, como la app actual.
    bool relay_disconnect_detector_ = false;
    QString relay_tone_action_;
    bool relay_metadata_ = false;
    bool relay_dtmf_active_ = false;
    QList<QJsonObject> relay_dtmf_queue_;
    std::mutex inputs_cfg_mutex_;
    QJsonObject inputs_audio_cfg_;    // foto de audio para el hilo de entradas
    std::atomic<bool> mic_open_{false};
    std::atomic<bool> voice_ducking_{false};
    std::atomic<bool> voice_ramp_pending_{false};
    qint64 voice_until_ms_ = 0;       // solo la toca el hilo de entradas
    QTimer* mute_timer_ = nullptr;
    // Preescucha (Shift+P): un deck propio en su dispositivo independiente.
    void* preview_player_ = nullptr;
    QProcess* preview_decode_ = nullptr;
    QJsonObject sintonias_active_slot_;
    QPair<int, int> sintonias_key_slot_{-1, -1};  // Loaded page and slot, not the audio path.
    bool sintonias_announce_ = false;
    // Music queue belongs to Principal (origin 0) only.
    QList<QPair<int, QString>> priority_queue_;
    // Ruta de la cola cuyo solape se está preparando (vacía si el solape
    // viene de la lista); al aplicarse el solape la entrada sale de la cola.
    QString xfade_queued_path_;
    QHash<QString, QString> last_random_;
    // Sesión de reproductores: banderas m3u, como la app actual.
    bool sintonias_m3u_ = false;
    bool auxiliar_m3u_ = false;
    // Cartuchera: un pisador a la vez.
    void* pisador_player_ = nullptr;
    void* toks_player_ = nullptr;       // toks en superposición (player_toks)
    void* hora_player_ = nullptr;       // locución en segundo plano (tecla H)
    QList<OverlayDeck*> overlay_decks_;
    std::mutex podcast_overlay_mutex_;
    QList<void*> podcast_overlay_players_;
    QProcess* hora_decode_ = nullptr;
    QTimer* hora_timeout_ = nullptr;
    QString hora_pending_label_;
    bool toks_on_principal_ = false;    // toks normales sonando en Principal
    QDateTime deferred_time_;           // locución automática diferida por toks
    QString last_clock_minute_;
    // Encoders al aire (F6c).
    QVector<std::shared_ptr<EncoderRuntime>> encoders_rt_;
    QHash<unsigned, void*> integrated_servers_;
    std::thread mixer_thread_;
    std::atomic<bool> mixer_stop_{false};

    // Grabación local: cola nativa + hilo escritor (ver rec_writer_loop).
    std::atomic<bool> recording_{false};
    bool rec_event_owned_ = false;  // la grabación la inició un evento
    bool event_playing_ = false;    // hay un evento sonando en Principal
    qint64 rec_split_frames_limit_ = 0;  // frames por archivo (0 = sin corte)
    void* rec_queue_ = nullptr;
    std::unique_ptr<RemoteServerRuntime> remote_server_;
    bool bridge_trust_open_ = false;
    // Recepciones remotas (cliente): una por ranura 1..0 y los monitores
    // activados con Shift+1..0, como _toggle_remote_monitor de la app.
    ReceiverCodecs receiver_codecs_;
    std::unique_ptr<RemoteReceiverRuntime> receivers_rt_[10];
    QSet<int> remote_monitor_slots_;

#ifdef Q_OS_WIN
    // Menús Win32 nativos (hito 5): id de comando -> acción.
    QHash<int, QAction*> menu_actions_;
    struct NativeMenuItem { HMENU parent; int id; };
    QVector<NativeMenuItem> menu_items_;
    QHash<QShortcut*, bool> menu_shortcuts_state_;
    Win32MenuFilter* menu_filter_ = nullptr;
    static constexpr int kHideHotkeyId = 1041;
    HWND hide_hotkey_window_ = nullptr;
    bool hide_recovery_ready_ = false;
    int next_menu_id_ = 1001;
#endif
    std::thread rec_writer_;
    QString rec_dir_;
    QString rec_format_ = QStringLiteral("MP3");
    int rec_bitrate_ = 192;
    QString rec_last_file_;
    QFile rec_wav_file_;
    qint64 rec_wav_bytes_ = 0;
    QProcess* rec_ffmpeg_ = nullptr;
    HANDLE rec_mp3_stdin_ = nullptr;
    QPushButton* record_button_ = nullptr;
    QAction* record_action_ = nullptr;
    std::mutex encoders_mutex_;
    // Reconexión y metadatos (F6d).
    std::thread reconnect_thread_;
    std::atomic<bool> reconnect_stop_{false};
    std::atomic<bool> reconnect_wake_{false};
    std::mutex reconnect_mutex_;
    std::condition_variable reconnect_cv_;
    QString last_music_title_;
    std::thread metadata_thread_;
    std::atomic<bool> metadata_stop_{false};
    std::mutex metadata_mutex_;
    std::condition_variable metadata_cv_;
    QString pending_title_;
    QProcess* pisador_decode_ = nullptr;
    QTimer* pisador_timeout_ = nullptr;
    QString pisador_playing_label_;
    double pisador_pending_volume_ = 1.0;
    // Presentador automático y AutoIntros: reproductor de intros (voces y
    // AutoIntros), decodificación con fondo, locución pendiente y estado
    // por locutor (espejo de new_state de presentador.py).
    void* intro_player_ = nullptr;
    QProcess* intro_decode_ = nullptr;
    QTimer* intro_timeout_ = nullptr;
    QTimer* intro_delay_timer_ = nullptr;   // retardo del AutoIntro
    QTimer* presenter_timer_ = nullptr;     // reloj del Presentador (5 s)
    void* presenter_clock_ = nullptr;       // eventos por reloj (nativo)
    IntroPending intro_pending_;
    bool intro_pending_valid_ = false;
    IntroPending intro_voice_clip_;         // la que se está decodificando
    std::vector<float> intro_voice_pcm_;    // voz a la espera del fondo
    int intro_decode_stage_ = 0;            // 0 = voz, 1 = fondo
    bool intro_ducking_ = false;            // la intro actual atenúa
    double presenter_music_ = 30.0;         // % que conserva la música
    int presenter_down_ms_ = -1;
    int presenter_up_ms_ = -1;
    bool presenter_ramp_pending_ = false;
    bool duck_was_pis_ = false;
    bool duck_was_intro_ = false;
    QString presenter_last_voice_;          // canción + clip, para no repetir
    QHash<QString, int> presenter_song_count_;
    QHash<QString, int> presenter_songs_since_;
    QHash<QString, QString> presenter_last_pick_;
    QHash<QString, int> presenter_pick_index_;
    QHash<QString, qint64> pisador_last_;
};

// Botón visible para videntes pero fuera del árbol de accesibilidad
// (petición de Rubén para "Probar pisador (en emisión)"): la interfaz se
// crea con estado invisible, que los puentes UIA/MSAA traducen a
// "offscreen", y NVDA lo omite. Además el botón no toma el foco.
#ifdef Q_OS_WIN
inline bool Win32MenuFilter::nativeEventFilter(const QByteArray& type,
                                               void* message, qintptr* result) {
    if (!w_ || !message) return false;
    auto* event = static_cast<MSG*>(message);
    if (type == "windows_dispatcher_MSG" && event->message == WM_HOTKEY)
        return w_->handle_win32_menu_message(event, result);
    if (type != "windows_generic_MSG") return false;
    return w_->handle_win32_menu_message(event, result);
}
#endif  // Q_OS_WIN

class NvdaHiddenButtonAccessible : public QAccessibleWidget {
public:
    explicit NvdaHiddenButtonAccessible(QWidget* widget)
        : QAccessibleWidget(widget, QAccessible::PushButton) {}

    QAccessible::State state() const override {
        QAccessible::State s = QAccessibleWidget::state();
        s.invisible = true;
        return s;
    }

    QString text(QAccessible::Text t) const override {
        if (t == QAccessible::Name) return QString();
        return QAccessibleWidget::text(t);
    }
};

QAccessibleInterface* nvda_hidden_button_factory(const QString& class_name,
                                                 QObject* object) {
    if (class_name == QLatin1String("QPushButton") && object &&
        object->property("srb_oculto_nvda").toBool()) {
        return new NvdaHiddenButtonAccessible(qobject_cast<QWidget*>(object));
    }
    return nullptr;
}

}  // namespace

int main(int argc, char** argv) {
    QStringList args;
    for (int i = 0; i < argc; ++i) args << QString::fromLocal8Bit(argv[i]);
    const int selftest_idx = args.indexOf(QStringLiteral("--selftest"));
    const bool selftest = selftest_idx >= 0;
    const bool trial_profile_check = args.contains(QStringLiteral("--trial-profile-check"));
    if (selftest || trial_profile_check || args.contains(QStringLiteral("--native-dependency-test"))) {
        // Antes de crear QApplication: sin pantalla en el CI.
        qputenv("QT_QPA_PLATFORM", "offscreen");
    }

    QApplication app(argc, argv);
    QApplication::setApplicationName(QStringLiteral("ServiciosRadioBroadcaster"));
#ifdef Q_OS_WIN
    // PyAV's native DLLs have transitive DLLs beside them. Keep this explicit
    // and rooted in the installed application, not inherited from PATH.
    const QDir exe_dir(QCoreApplication::applicationDirPath());
    const auto codec_dir = exe_dir.filePath(QStringLiteral("av.libs"));
    if (QFileInfo(codec_dir).isDir()) {
        const std::wstring native = QDir::toNativeSeparators(codec_dir).toStdWString();
        SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
        AddDllDirectory(native.c_str());
    }
#endif
    QAccessible::installFactory(nvda_hidden_button_factory);

    const bool native_dependency_test = args.contains(QStringLiteral("--native-dependency-test"));
    if (native_dependency_test) {
        // No scheduler, profile or device stream. Check discovery/initialization
        // only; NVDA and audio playback are verified separately by the operator.
        const QDir root(QCoreApplication::applicationDirPath());
        char error[256] = {};
        const QString ffmpeg = root.filePath(QStringLiteral("ffmpeg.exe"));
        if (!QFileInfo(ffmpeg).isFile() || !QSslSocket::supportsSsl() ||
            !srb_audio_load(nullptr, error, sizeof(error))) return 3;
        QProcess ffmpeg_probe;
        ffmpeg_probe.start(ffmpeg, {QStringLiteral("-version")});
        if (!ffmpeg_probe.waitForStarted(5000) || !ffmpeg_probe.waitForFinished(5000) ||
            ffmpeg_probe.exitStatus() != QProcess::NormalExit || ffmpeg_probe.exitCode() != 0 ||
            !ffmpeg_probe.readAllStandardOutput().contains("ffmpeg version")) return 6;
        QLibrary nvda(root.filePath(QStringLiteral("nvdaControllerClient64.dll")));
        if (!nvda.load() || !nvda.resolve("nvdaController_testIfRunning") ||
            !nvda.resolve("nvdaController_speakText")) return 4;
        RemoteServerRuntime server;
        QString codec_error;
        if (!server.load_codecs(&codec_error)) return 5;
        return 0;
    }

    QString config_path =
        QDir(QCoreApplication::applicationDirPath()).filePath(QStringLiteral("radio_config.json"));
    // --profile <nombre>: la configuración vive en la carpeta del perfil,
    // igual que en la app actual.
    const int profile_idx = args.indexOf(QStringLiteral("--profile"));
    const int data_idx = args.indexOf(QStringLiteral("--data-dir"));
    // A staged executable cannot fall back to production if launched
    // directly or if its shortcut was edited or lost.
    const bool isolated_trial = args.contains(QStringLiteral("--isolated-trial")) ||
        QFileInfo(QDir(QCoreApplication::applicationDirPath())
                      .filePath(QStringLiteral("native-trial.marker"))).exists();
    if (trial_profile_check && !isolated_trial) return 2;
    if (isolated_trial && (data_idx < 0 || profile_idx >= 0)) return 2;
    QString profile_name;
    if (profile_idx >= 0 && profile_idx + 1 < args.size()) {
        profile_name = args.at(profile_idx + 1);
        if (!valid_profile_name(profile_name)) {
            return 2;
        }
        const QString pdir = QDir(profiles_root()).filePath(profile_name);
        QDir().mkpath(pdir);
        config_path = QDir(pdir).filePath(
            QStringLiteral("radio_config.json"));
    }
    // Optional explicit data folder for a staged or copied profile. This
    // does not migrate, overwrite, or silently retarget the default profile.
    if (data_idx >= 0) {
        if (profile_idx >= 0 || data_idx + 1 >= args.size()) return 2;
        const QFileInfo dir(args.at(data_idx + 1));
        if (!dir.isDir() || !dir.isAbsolute()) return 2;
        const auto path = dir.canonicalFilePath();
        if (path.isEmpty()) return 2;
        if (isolated_trial) {
            const QFileInfo marker(QDir(path).filePath(QStringLiteral("trial-profile.marker")));
            if (!marker.isFile() || marker.isSymLink()) return 2;
        }
        qputenv("SRB_PROFILE_DIR", path.toUtf8());
        config_path = QDir(path).filePath(QStringLiteral("radio_config.json"));
    }
    // The isolated profile check exercises the real argument validation,
    // then exits before opening a session, starting a timer or loading audio.
    if (trial_profile_check) return 0;
    if (selftest && isolated_trial) return 2;
    if (selftest && selftest_idx + 1 < args.size()) {
        config_path = args.at(selftest_idx + 1);
    }

    std::unique_ptr<QLockFile> profile_lock;
    QString show_server_name;
    if (!selftest) {
#ifdef Q_OS_WIN
        const QDir folder = QFileInfo(config_path).dir();
        const auto key = QCryptographicHash::hash(folder.canonicalPath().toCaseFolded().toUtf8(),
                                                   QCryptographicHash::Sha256).toHex().left(24);
        show_server_name = QStringLiteral("srb-native-show-") + QString::fromLatin1(key);
        profile_lock = std::make_unique<QLockFile>(folder.filePath(QStringLiteral("instance.lock")));
#else
        if (isolated_trial) profile_lock = std::make_unique<QLockFile>(
            QFileInfo(config_path).dir().filePath(QStringLiteral("instance.lock")));
#endif
        if (profile_lock) profile_lock->setStaleLockTime(0);
        if (profile_lock && !profile_lock->tryLock(0)) {
            if (!show_server_name.isEmpty()) {
                QLocalSocket request;
                request.connectToServer(show_server_name);
                if (request.waitForConnected(350)) return 0;
            }
            QMessageBox::information(nullptr, QObject::tr("Servicios Radio Broadcaster"),
                QObject::tr("La carpeta del perfil está en uso o no permite escritura."));
            return 2;
        }
    }
    if (!selftest) {
        NvdaSpeech startup_speech;
        startup_speech.speak(QStringLiteral("Servicios de Radio Broadcaster iniciando"));
    }

    ShellWindow window(config_path, isolated_trial);
    window.set_profile_name(profile_name);

    if (selftest) {
        if (!playlist_keyboard_marks_selftest()) return 2;
        const QJsonObject old_exclusion{{QStringLiteral("hours"), QJsonArray{8}},
            {QStringLiteral("days"), QJsonArray{0, 3}}};
        const auto toks_schedule = srb::exclusion_minutes_of_day(old_exclusion, true);
        if (toks_schedule != QList<int>{509, 539} ||
            srb::exclusion_schedules(toks_schedule) != QJsonArray{QJsonArray{8, 29}, QJsonArray{8, 59}}) return 2;
        const auto shortcut = srb::parse_hide_shortcut(QStringLiteral("Ctrl+Shift+H"));
        if (!shortcut || shortcut->modifiers != 6 || shortcut->key != 'H' ||
            srb::parse_hide_shortcut(QStringLiteral("Ctrl+H+J"))) return 2;
        // Exe WIN32 sin consola: el resultado va a un archivo, no a stdout.
        const QString cart_result = window.pisadores_selftest();
        QFile out(QStringLiteral("srb_shell_selftest_result.txt"));
        bool ok = out.open(QIODevice::WriteOnly | QIODevice::Text);
        bool input_tests_ok = false;
        if (ok) {
            QTextStream ts(&out);
            ts << "SRB_SHELL_SELFTEST\n";
            ts << "titulo=" << window.windowTitle() << "\n";
            ts << "config=" << window.config_status_for_test() << "\n";
            ts << "eventos=" << window.events_count_for_test() << "\n";
            const QString first = window.first_event_text_for_test();
            if (!first.isEmpty()) ts << "primero=" << first << "\n";
            ts << "edicion=" << window.edit_selftest() << "\n";
            ts << "pistas=" << window.playlist_count_for_test() << "\n";
            ts << "pisadores=" << window.pisadores_count_for_test() << "\n";
            ts << "pisadores_edicion=" << cart_result << "\n";
            ts << "lista=" << window.playlist_selftest() << "\n";
            ts << "cola=" << window.cola_selftest() << "\n";
            ts << "retransmision=" << window.relay_selftest() << "\n";
            ts << "tonosretransmision=" << window.tonos_relay_selftest() << "\n";
            ts << "listas=" << window.files_selftest() << "\n";
            ts << "perfiles=" << window.profiles_selftest() << "\n";
            ts << "tonos=" << window.tone_selftest() << "\n";
            ts << "actualizaciones=" << window.updates_selftest() << "\n";
            ts << "reproduccion=" << window.playback_selftest() << "\n";
            ts << "sesion=" << window.sesion_selftest() << "\n";
            const QString audio_result = window.audio_selftest();
            ts << "audio=" << audio_result << "\n";
            ts << "oculto=" << window.nvda_hidden_selftest() << "\n";
            ts << "salida=" << window.salida_selftest() << "\n";
            ts << "atenuador=" << window.atenuador_selftest() << "\n";
            const QString input_result = window.entradas_selftest();
            ts << "entradas=" << input_result << "\n";
            input_tests_ok = audio_result == QStringLiteral("ok") && input_result == QStringLiteral("ok");
            ts << "reloj=" << window.reloj_selftest() << "\n";
            ts << "encoders=" << window.encoders_selftest() << "\n";
            ts << "grabacion=" << window.grabacion_selftest() << "\n";
            ts << "remoto=" << window.remoto_selftest() << "\n";
            ts << "recepciones=" << window.recepciones_selftest() << "\n";
            // Cálculo del próximo evento con hora fija (lunes 2026-12-07
            // 10:00): el evento diario de las 12:00 debe caer ese mismo día.
            QJsonObject probe;
            probe[QStringLiteral("name")] = QStringLiteral("Prueba");
            QJsonObject psched;
            psched[QStringLiteral("time")] = QStringLiteral("12:00");
            QJsonArray pdays;
            for (int d = 0; d < 7; ++d) pdays.append(d);
            psched[QStringLiteral("days")] = pdays;
            QJsonArray pscheds;
            pscheds.append(psched);
            probe[QStringLiteral("schedules")] = pscheds;
            const QDateTime fixed(QDate(2026, 12, 7), QTime(10, 0, 0));
            const QDateTime want(QDate(2026, 12, 7), QTime(12, 0, 0));
            ts << "proximo_prueba="
               << (next_occurrence(probe, fixed) == want ? "ok" : "fallo") << "\n";
            QDateTime real_best;
            QString real_name;
            for (const QJsonObject& ev : window.events_for_test()) {
                const QDateTime when = next_occurrence(ev, fixed);
                if (when.isValid() && (!real_best.isValid() || when < real_best)) {
                    real_best = when;
                    real_name = ev.value(QStringLiteral("name")).toString();
                }
            }
            if (real_best.isValid()) {
                ts << "proximo=" << real_name << "|"
                   << real_best.toString(Qt::ISODate) << "\n";
            }
        }
        return ok && input_tests_ok && cart_result == QStringLiteral("ok") ? 0 : 2;
    }

    window.start_hide_shortcut(show_server_name);
    window.show_at_startup();
    return QApplication::exec();
}
