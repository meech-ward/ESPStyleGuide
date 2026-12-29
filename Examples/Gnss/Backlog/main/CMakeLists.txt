idf_component_register(SRCS "main.cpp" "../../main/receiver.cpp"
    PRIV_INCLUDE_DIRS "../../main"
    PRIV_REQUIRES esp_driver_uart esp_app_format esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
