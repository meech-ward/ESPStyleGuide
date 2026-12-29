idf_component_register(SRCS "main.cpp" "receiver.cpp"
    PRIV_REQUIRES esp_driver_uart esp_app_format esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
if(GNSS_GAP)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE GNSS_GAP=1)
endif()
