get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
set(https "${examples}/HttpsSample/main")
idf_component_register(SRCS "main.cpp" "${https}/transfer.cpp"
    PRIV_INCLUDE_DIRS "${https}" "${examples}/RoomMonitor/main"
    PRIV_REQUIRES bench_wifi esp_driver_usb_serial_jtag esp_http_client esp_timer lwip mbedtls esp_hw_support)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror "-ffile-prefix-map=${examples}=Examples")
target_add_binary_data(${COMPONENT_LIB} "${CMAKE_BINARY_DIR}/ca.pem" TEXT RENAME_TO test_ca)
