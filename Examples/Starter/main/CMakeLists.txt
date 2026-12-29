idf_component_register(SRCS "main.cpp"
    PRIV_REQUIRES bootloader_support esp_app_format esp_driver_usb_serial_jtag spi_flash vfs)
