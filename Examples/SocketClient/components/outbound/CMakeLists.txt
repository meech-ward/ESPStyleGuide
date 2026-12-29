idf_component_register(SRCS "outbound.cpp" INCLUDE_DIRS "include"
    PRIV_REQUIRES tcp_transport esp_timer bench_wifi lwip)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)

# Keep __FILE__ stable for consumers outside the component's project.
if(CONFIG_APP_REPRODUCIBLE_BUILD)
    target_compile_options(${COMPONENT_LIB} PRIVATE
        "-fmacro-prefix-map=${CMAKE_CURRENT_LIST_DIR}=./components/outbound")
endif()
