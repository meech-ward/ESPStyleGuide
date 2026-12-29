if(IDF_TARGET STREQUAL "esp32c6")
    set(sources peripheral.cpp "../../Control/Wifi/main/sample.cpp")
    set(dependencies air_reading esp_driver_i2c esp_driver_gpio)
elseif(IDF_TARGET STREQUAL "esp32s3")
    set(sources central.cpp)
else()
    message(FATAL_ERROR "Use the 4 MB C6 publisher or 8 MB S3 Sense subscriber")
endif()
idf_component_register(SRCS "../../Control/Ble/main/main.cpp" ${sources}
    PRIV_REQUIRES bt nvs_flash esp_timer esp_app_format esp_driver_usb_serial_jtag esp_hw_support ${dependencies})
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
# Two sources live outside the AirBle project. Map their debug paths and
# __FILE__ so the image and its ELF digest do not depend on the checkout.
get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
target_compile_options(${COMPONENT_LIB} PRIVATE "-ffile-prefix-map=${examples}=Examples")
