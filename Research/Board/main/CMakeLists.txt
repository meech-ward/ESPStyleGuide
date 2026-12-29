set(control "${CMAKE_CURRENT_LIST_DIR}/../../Measure/main")
set(parser "${CMAKE_CURRENT_LIST_DIR}/../../Modern/firmware/main")
idf_component_register(SRCS "main.cpp" "recorder.cpp" "storage.cpp" "parse.cpp" "delivery.cpp"
                            "${control}/reference.c" "${CMAKE_CURRENT_LIST_DIR}/../../Native/probe.cpp"
                       PRIV_INCLUDE_DIRS "${control}" "${parser}"
                       PRIV_REQUIRES brightness recording nvs_flash spi_flash esp_timer esp_driver_usb_serial_jtag
                                     esp_app_format vfs)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wextra -Werror)
if(CONFIG_APP_REPRODUCIBLE_BUILD)
    # The SDK maps its components and this project, but the controls live in sibling directories.
    foreach(review IN ITEMS Modern Measure Native)
        get_filename_component(dir "${CMAKE_CURRENT_LIST_DIR}/../../${review}" ABSOLUTE)
        target_compile_options(${COMPONENT_LIB} PRIVATE "-fdebug-prefix-map=${dir}=/Research/${review}")
    endforeach()
endif()
if(LABS_PROFILE STREQUAL "selective")
    set_source_files_properties(parse.cpp recorder.cpp PROPERTIES COMPILE_OPTIONS "-O2")
    set_source_files_properties(main.cpp PROPERTIES COMPILE_DEFINITIONS "LABS_SELECTIVE=1")
endif()
