idf_component_register(SRCS "main.cpp"
    PRIV_REQUIRES esp_driver_spi esp_driver_sdspi sdmmc esp_driver_usb_serial_jtag
                  esp_timer spi_flash esp_psram esp_app_format vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
