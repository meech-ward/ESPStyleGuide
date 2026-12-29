idf_component_register(SRCS "main.cpp" PRIV_REQUIRES brightness)
# Keep both clients linked without reading storage at boot.
target_link_options(${COMPONENT_LIB} INTERFACE
    "LINKER:--undefined=preview_startup"
    "LINKER:--undefined=show_brightness")
