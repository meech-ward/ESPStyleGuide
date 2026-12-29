set(control "${CMAKE_CURRENT_LIST_DIR}/../../main")
set(https "${CMAKE_CURRENT_LIST_DIR}/../../../../HttpsSample/main")
idf_component_register(SRCS "upload.cpp" "${CMAKE_BINARY_DIR}/control.cpp" "${https}/transfer.cpp"
                            "${control}/sample.cpp" "${control}/ble_latest.cpp"
    PRIV_INCLUDE_DIRS "." "${control}" "${https}"
    PRIV_REQUIRES air_reading bench_wifi bt nvs_flash esp_http_server esp_timer
                  esp_driver_gpio esp_driver_i2c esp_hw_support lwip esp_wifi esp_event
                  esp_driver_usb_serial_jtag esp_http_client mbedtls)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_BINARY_DIR}/ca.pem" TEXT RENAME_TO test_ca)

# The BLE publisher and HTTPS transfer live outside IDF's project prefix.
get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../../../.." ABSOLUTE)
target_compile_options(${COMPONENT_LIB} PRIVATE "-ffile-prefix-map=${examples}=Examples")
