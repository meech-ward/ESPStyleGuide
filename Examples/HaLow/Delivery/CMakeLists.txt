idf_component_register(SRCS "main.cpp" "radio.c" "delivery.cpp" "exchange.cpp" "store.cpp" INCLUDE_DIRS "."
    PRIV_REQUIRES halow nvs_flash esp_rom esp_wifi esp_driver_usb_serial_jtag
                  esp_netif esp_event esp_timer esp_hw_support esp_app_format lwip vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
