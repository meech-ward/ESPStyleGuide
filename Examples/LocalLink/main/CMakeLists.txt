idf_component_register(SRCS "main.cpp" PRIV_REQUIRES bench_wifi esp_wifi esp_netif esp_event)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
