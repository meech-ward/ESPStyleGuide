cmake_minimum_required(VERSION 3.22)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)
set(PROJECT_VER "1")
project(room_preload)

# Match RoomMonitor's durable profile without linking a network stack.
file(SHA256 "${CMAKE_BINARY_DIR}/receiver.pem" ca_digest)
string(SHA256 receiver "telemetry.test/${ca_digest}")
string(SUBSTRING "${receiver}" 0 16 destination)
idf_component_get_property(preload main COMPONENT_LIB)
target_compile_definitions(${preload} PRIVATE "ROOM_DESTINATION=0x${destination}ULL")
