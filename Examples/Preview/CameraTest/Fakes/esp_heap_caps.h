#pragma once
#include <cstddef>
enum { MALLOC_CAP_SPIRAM = 1, MALLOC_CAP_8BIT = 2 };
void* heap_caps_malloc(std::size_t bytes, unsigned caps);
void heap_caps_free(void* buffer);
