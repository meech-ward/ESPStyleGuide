idf_component_register(SRCS "main.cpp" "camera.cpp" "subscriber.cpp" "preview.cpp"
        "../../AirBle/main/central.cpp"
    PRIV_INCLUDE_DIRS "."
    PRIV_REQUIRES bench_wifi esp_http_server esp_timer esp_psram lwip esp_app_format
                  bt nvs_flash esp_hw_support esp_event esp_netif)
target_compile_definitions(${COMPONENT_LIB} PRIVATE AIR_BLE_OBSERVE=1)
get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror "-ffile-prefix-map=${examples}=Examples")
