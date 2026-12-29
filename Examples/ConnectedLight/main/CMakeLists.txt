idf_component_register(SRCS "main.cpp" "ble.cpp" "device.cpp"
    PRIV_REQUIRES outbound bench_wifi bt esp_driver_gpio esp_http_server esp_timer esp_hw_support)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
