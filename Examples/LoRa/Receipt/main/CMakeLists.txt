get_filename_component(saved "${CMAKE_CURRENT_LIST_DIR}/../../../HaLow/Delivery" ABSOLUTE)
idf_component_register(SRCS "main.cpp" "psa.cpp" "${saved}/delivery.cpp"
    PRIV_INCLUDE_DIRS "." "${saved}"
    PRIV_REQUIRES mbedtls esp_app_format esp_timer heap esp_system)
target_compile_options(${COMPONENT_LIB} PRIVATE
    "-ffile-prefix-map=${saved}=/DELIVERY" -Wall -Wextra -Werror)
if(NOT (WIO_CARRIER STREQUAL "b2b" AND IDF_TARGET STREQUAL "esp32s3") AND
   NOT (WIO_CARRIER STREQUAL "header" AND IDF_TARGET STREQUAL "esp32c6"))
    message(FATAL_ERROR "Use build.sh to select the XIAO and Wio carrier")
endif()
