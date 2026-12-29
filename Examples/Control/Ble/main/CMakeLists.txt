if(IDF_TARGET STREQUAL "esp32c6")
    set(role peripheral.cpp)
elseif(IDF_TARGET STREQUAL "esp32s3")
    set(role central.cpp)
else()
    message(FATAL_ERROR "Use the XIAO C6 peripheral or the XIAO S3 Plus central")
endif()

idf_component_register(SRCS "main.cpp" "${role}"
    PRIV_REQUIRES bt nvs_flash esp_timer esp_driver_gpio esp_driver_usb_serial_jtag esp_app_format)

if(CONTROL_BENCH)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE CONTROL_BENCH=1)
endif()
