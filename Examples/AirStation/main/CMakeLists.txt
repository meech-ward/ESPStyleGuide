idf_component_register(SRCS "main.cpp" PRIV_REQUIRES air_reading esp_driver_i2c esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
