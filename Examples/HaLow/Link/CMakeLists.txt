if(HALOW_BENCH_TCP)
    set(transport stream.cpp)
else()
    set(transport probe.cpp)
endif()
idf_component_register(SRCS "link.cpp" "radio.c" "${transport}" INCLUDE_DIRS "."
    PRIV_REQUIRES halow nvs_flash esp_wifi esp_driver_usb_serial_jtag
                  esp_netif esp_event esp_timer esp_hw_support esp_app_format lwip vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
if(HALOW_BENCH_TCP)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE HALOW_BENCH_TCP=1)
endif()
