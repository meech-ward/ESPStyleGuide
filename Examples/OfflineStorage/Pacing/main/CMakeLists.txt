get_filename_component(examples "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)
set(storage "${CMAKE_CURRENT_LIST_DIR}/../..")
idf_component_register(SRCS main.cpp "${storage}/FlashRing/flash_ring.cpp"
    PRIV_INCLUDE_DIRS "${storage}/Common" "${storage}/FlashRing"
    PRIV_REQUIRES vfs esp_partition esp_timer esp_driver_usb_serial_jtag esp_app_format)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror "-ffile-prefix-map=${examples}=Examples")
target_link_options(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=vTaskDelay")
