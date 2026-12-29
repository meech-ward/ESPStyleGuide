get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
set(sensor "${examples}/Control/Wifi/main")
set(https "${examples}/HttpsSample/main")
set(archive "archive.cpp")
if(ROOM_PROFILE STREQUAL "durable" OR ROOM_PROFILE STREQUAL "durable-trace")
    set(archive "durable.cpp" "${examples}/OfflineStorage/FlashRing/flash_ring.cpp")
endif()
idf_component_register(
    SRCS "main.cpp" "settings.cpp" "web.cpp" "ble.cpp" ${archive}
         "${sensor}/sample.cpp" "${https}/transfer.cpp"
    PRIV_INCLUDE_DIRS "." "${examples}/OfflineStorage/Common" "${examples}/OfflineStorage/FlashRing" "${sensor}" "${https}"
    PRIV_REQUIRES esp_partition air_reading bench_wifi bt nvs_flash esp_http_server esp_http_client
                  esp_app_format esp_timer esp_driver_gpio esp_driver_i2c esp_hw_support lwip esp_wifi esp_event
                  esp_driver_usb_serial_jtag mbedtls)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror "-ffile-prefix-map=${examples}=Examples")
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_BINARY_DIR}/ca.pem" TEXT RENAME_TO test_ca)
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_CURRENT_LIST_DIR}/index.html" TEXT RENAME_TO dashboard)
