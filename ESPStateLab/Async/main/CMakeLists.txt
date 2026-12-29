idf_component_register(SRCS "direct.cpp" "suspended.cpp" "checks.cpp" "main.cpp"
                       PRIV_REQUIRES esp_app_format esp_timer)
set_source_files_properties(suspended.cpp PROPERTIES
    COMPILE_OPTIONS "-fdump-tree-optimized=${CMAKE_BINARY_DIR}/suspended.optimized")
