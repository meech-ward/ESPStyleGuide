idf_component_register(SRCS "bench_wifi.cpp" INCLUDE_DIRS "include"
    PRIV_REQUIRES esp_wifi esp_netif esp_event esp_driver_gpio esp_driver_usb_serial_jtag
                  esp_app_format nvs_flash esp_timer lwip)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
