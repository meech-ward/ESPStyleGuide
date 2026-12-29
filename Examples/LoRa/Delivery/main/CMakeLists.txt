get_filename_component(pair "${CMAKE_CURRENT_LIST_DIR}/../../Pair/main" ABSOLUTE)
get_filename_component(saved "${CMAKE_CURRENT_LIST_DIR}/../../../HaLow/Delivery" ABSOLUTE)
set(driver "${CMAKE_CURRENT_LIST_DIR}/../.build/sx126x_driver/src")
idf_component_register(SRCS "main.cpp" "${pair}/bus.cpp" "${pair}/radio.cpp" "${driver}/sx126x.c"
                            "${saved}/delivery.cpp" "${saved}/store.cpp"
    PRIV_INCLUDE_DIRS "." "${pair}" "${driver}" "${saved}"
    PRIV_REQUIRES esp_app_format esp_driver_gpio esp_driver_spi esp_driver_usb_serial_jtag vfs
                  esp_rom esp_timer nvs_flash esp_system)
# Select this application's <protocol.hpp> before the radio adapter's directory.
# Map both shared source directories just like IDF maps this app for reproducible builds.
target_compile_options(${COMPONENT_LIB} PRIVATE
    "-ffile-prefix-map=${pair}=/WIO_PAIR" "-ffile-prefix-map=${saved}=/DELIVERY")
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
if(NOT (WIO_CARRIER STREQUAL "b2b" AND IDF_TARGET STREQUAL "esp32s3") AND
   NOT (WIO_CARRIER STREQUAL "header" AND IDF_TARGET STREQUAL "esp32c6"))
    message(FATAL_ERROR "Use build.sh to select the XIAO and Wio carrier")
endif()
