idf_component_register(SRCS "main.cpp" "transfer.cpp"
    PRIV_REQUIRES bench_wifi esp_driver_usb_serial_jtag esp_http_client esp_timer lwip mbedtls)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_BINARY_DIR}/ca.pem" TEXT RENAME_TO test_ca)
