idf_component_register(SRCS "main.cpp"
    PRIV_REQUIRES esp_app_format esp_driver_usb_serial_jtag esp_hw_support esp_system esp_timer vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
