idf_component_register(SRCS "main.cpp" "exchange.cpp"
    PRIV_REQUIRES esp_app_format esp_timer esp_driver_uart esp_driver_usb_serial_jtag vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
