idf_component_register(SRCS "main.cpp" PRIV_INCLUDE_DIRS "${CMAKE_BINARY_DIR}")
if(NOT EXISTS "${CMAKE_BINARY_DIR}/choice.hpp")
    file(WRITE "${CMAKE_BINARY_DIR}/choice.hpp" "#define USE_GUARD 1\n")
endif()
