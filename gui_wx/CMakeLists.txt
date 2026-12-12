# Prueba de concepto wxWidgets del editor de eventos (gui_wx).
# Opcional e independiente: no forma parte del build principal ni sustituye
# al prototipo Qt. Requiere wxWidgets 3.2+ instalado; en Windows, usar el
# paquete oficial o vcpkg (wxwidgets).
cmake_minimum_required(VERSION 3.16)
project(srb_wx_event_editor CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(wxWidgets 3.2 COMPONENTS core base QUIET)
if (NOT wxWidgets_FOUND)
    message(STATUS "wxWidgets no encontrado: se omite srb_wx_event_editor (prueba opcional)")
    return()
endif ()

include(${wxWidgets_USE_FILE})
add_executable(srb_wx_event_editor srb_event_editor_wx.cpp)
target_link_libraries(srb_wx_event_editor PRIVATE ${wxWidgets_LIBRARIES})
