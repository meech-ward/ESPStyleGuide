cmake_minimum_required(VERSION 3.22)
set(EXTRA_COMPONENT_DIRS
    "${CMAKE_CURRENT_LIST_DIR}/../../ESPStateLab/components/recording"
    "${CMAKE_CURRENT_LIST_DIR}/../../ESPStorageLab/components/brightness")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)
project(esp_labs_board)
if(NOT IDF_TARGET STREQUAL "esp32s3")
    message(FATAL_ERROR "This fixture uses the ESP32-S3 USB Serial/JTAG console and two cores.")
endif()
