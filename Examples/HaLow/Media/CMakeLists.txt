if(NOT CONFIG_HALOW_AP_MODE)
    set(camera_sources capture.cpp)
    set(camera_requires esp_driver_i2s)
endif()
idf_component_register(SRCS link.cpp radio.c media.cpp stream.cpp udp.cpp ${camera_sources} INCLUDE_DIRS "."
    PRIV_REQUIRES halow nvs_flash esp_rom esp_wifi esp_driver_usb_serial_jtag
                  esp_netif esp_event esp_timer esp_hw_support esp_app_format lwip vfs
                  esp_psram ${camera_requires})
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
target_compile_definitions(${COMPONENT_LIB} PRIVATE HALOW_BENCH_MEDIA=1)
