idf_component_register(SRCS "main.cpp"
    PRIV_REQUIRES esp_app_format esp_driver_gpio esp_driver_spi esp_rom esp_timer)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror)
if(NOT (WIO_CARRIER STREQUAL "b2b" AND IDF_TARGET STREQUAL "esp32s3") AND
   NOT (WIO_CARRIER STREQUAL "header" AND IDF_TARGET STREQUAL "esp32c6"))
    message(FATAL_ERROR "Use build.sh to select the XIAO and Wio carrier")
endif()
