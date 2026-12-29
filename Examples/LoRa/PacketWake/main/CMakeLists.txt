set(driver "${CMAKE_CURRENT_LIST_DIR}/../../Pair/.build/sx126x_driver/src")
idf_component_register(SRCS "main.cpp" "../../Pair/main/bus.cpp" "../../Pair/main/radio.cpp" "${driver}/sx126x.c"
    PRIV_INCLUDE_DIRS "../../Pair/main" "${driver}"
    PRIV_REQUIRES esp_app_format esp_driver_gpio esp_driver_spi esp_driver_usb_serial_jtag vfs esp_rom esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
if(NOT (WIO_CARRIER STREQUAL "b2b" AND IDF_TARGET STREQUAL "esp32s3") AND
   NOT (WIO_CARRIER STREQUAL "header" AND IDF_TARGET STREQUAL "esp32c6"))
    message(FATAL_ERROR "Use build.sh to select the XIAO and Wio carrier")
endif()
