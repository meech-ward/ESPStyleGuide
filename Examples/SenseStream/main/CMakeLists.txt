idf_component_register(SRCS "camera.cpp" "microphone.cpp" "main.cpp" "viewer.cpp" "loopback.cpp"
    PRIV_REQUIRES bench_wifi esp_http_server esp_driver_i2s esp_timer esp_psram lwip
                  esp_driver_usb_serial_jtag vfs esp_app_format esp_event esp_netif esp_hw_support)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
