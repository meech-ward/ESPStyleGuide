# IDF needs the dependencies before Kconfig chooses the source files.
if(CONFIG_BT_NIMBLE_ENABLED)
    set(extra_sources "ble_latest.cpp")
endif()
idf_component_register(SRCS "main.cpp" "sample.cpp" ${extra_sources}
    PRIV_REQUIRES air_reading bench_wifi bt nvs_flash esp_http_server esp_timer
                  esp_driver_gpio esp_driver_i2c esp_hw_support lwip esp_wifi esp_event)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)

if(CONFIG_CONTROL_TEST_FAULTS)
    target_sources(${COMPONENT_LIB} PRIVATE "../Recovery/faults.cpp")
    target_link_options(${COMPONENT_LIB} INTERFACE
        "-Wl,--wrap=scd4x_read_measurement" "-Wl,--wrap=ble_gatts_notify_custom")
endif()

if(CONFIG_CONTROL_TEST_NACK)
    target_sources(${COMPONENT_LIB} PRIVATE "../Recovery/nack.cpp")
    target_link_options(${COMPONENT_LIB} INTERFACE
        "-Wl,--wrap=scd4x_read_measurement" "-Wl,--wrap=scd4x_deinit" "-Wl,--wrap=i2c_master_transmit")
endif()
