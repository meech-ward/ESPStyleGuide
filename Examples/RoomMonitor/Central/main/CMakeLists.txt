idf_component_register(SRCS "main.cpp" "central.cpp"
    PRIV_REQUIRES bt nvs_flash esp_timer esp_driver_usb_serial_jtag esp_app_format)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
