#pragma once
#include <cstddef>
constexpr int MALLOC_CAP_INTERNAL = 1;
constexpr int MALLOC_CAP_8BIT = 2;
constexpr std::size_t heap_caps_get_free_size(int) { return 1000; }
constexpr std::size_t heap_caps_get_minimum_free_size(int) { return 900; }
constexpr std::size_t heap_caps_get_largest_free_block(int) { return 800; }
