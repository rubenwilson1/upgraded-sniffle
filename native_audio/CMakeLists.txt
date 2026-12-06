cmake_minimum_required(VERSION 3.16)
project(srb_audio LANGUAGES CXX)
find_package(Threads REQUIRED)
add_library(srb_audio SHARED mixer.cpp bus.cpp remote_router.cpp remote_mix.cpp engine.cpp cycle_driver.cpp bridge.cpp bridge_http.cpp media_probe.cpp vst_orchestrator.cpp channel_fx.cpp encoder_session.cpp audio_io.cpp scheduler.cpp json.cpp srb_session.cpp deck_player.cpp)
target_link_libraries(srb_audio PRIVATE Threads::Threads)
if(WIN32)
    target_link_libraries(srb_audio PRIVATE ws2_32)
endif()
target_compile_features(srb_audio PRIVATE cxx_std_17)
set_target_properties(srb_audio PROPERTIES CXX_VISIBILITY_PRESET hidden)

# FASE 5b — Esqueleto de la GUI en C++ (solo cuando Qt6 Widgets está
# disponible, p. ej. en el runner de Windows vía PySide6). Los demás
# trabajos de CI no lo necesitan y no instalan Qt.
find_package(Qt6 COMPONENTS Widgets Network QUIET)
if (Qt6Widgets_FOUND AND Qt6Network_FOUND)
    qt_standard_project_setup()
    qt_add_executable(srb_shell ../gui/srb_shell.cpp)
    target_link_libraries(srb_shell PRIVATE Qt6::Widgets Qt6::Network srb_audio)
    set_target_properties(srb_shell PROPERTIES WIN32_EXECUTABLE TRUE)
    if (MSVC)
        target_compile_options(srb_shell PRIVATE /utf-8)
    endif ()
endif ()
