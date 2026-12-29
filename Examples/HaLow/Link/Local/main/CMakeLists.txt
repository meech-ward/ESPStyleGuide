idf_component_register(SRCS "local.cpp" "../../probe.cpp" "../../test_probe.cpp"
                       PRIV_REQUIRES esp_app_format esp_netif lwip pthread esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
