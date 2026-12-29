# Stage verified sources with prepare.py before configuring the littlefs profile.
get_filename_component(lfs "${CMAKE_CURRENT_LIST_DIR}/../../../work/bench/room-live/littlefs/littlefs-2.11.3" ABSOLUTE)
idf_component_register(SRCS "little_fs.cpp" "${lfs}/lfs.c" "${lfs}/lfs_util.c"
                       INCLUDE_DIRS "." "../Common" "${lfs}"
                       REQUIRES esp_partition)
target_compile_definitions(${COMPONENT_LIB} PUBLIC LFS_NO_MALLOC LFS_NO_DEBUG LFS_NO_WARN LFS_NO_ERROR)
