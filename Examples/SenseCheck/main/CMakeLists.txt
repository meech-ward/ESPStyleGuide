idf_component_register(SRCS "main.cpp" "camera.cpp" "microphone.cpp"
    PRIV_REQUIRES esp_timer esp_driver_gpio esp_driver_i2s esp_driver_usb_serial_jtag
                  esp_psram esp_app_format spi_flash vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
