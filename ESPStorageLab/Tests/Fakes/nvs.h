#pragma once

#include <esp_err.h>
#include <cstdint>

// Only the declarations the host test needs. Target builds use ESP-IDF's nvs.h.
using nvs_handle_t = std::uint32_t;
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
enum nvs_type_t { NVS_TYPE_U8 = 0x01, NVS_TYPE_I32 = 0x14 };

constexpr int NVS_KEY_NAME_MAX_SIZE = 16;
constexpr int NVS_NS_NAME_MAX_SIZE = 16;
constexpr esp_err_t ESP_ERR_NVS_NOT_INITIALIZED = 0x1101;
constexpr esp_err_t ESP_ERR_NVS_NOT_FOUND = 0x1102;
constexpr esp_err_t ESP_ERR_NVS_TYPE_MISMATCH = 0x1103;
constexpr esp_err_t ESP_ERR_NVS_INVALID_HANDLE = 0x1107;

extern "C" esp_err_t nvs_open(const char* name, nvs_open_mode_t mode, nvs_handle_t* out);
extern "C" void nvs_close(nvs_handle_t handle);
extern "C" esp_err_t nvs_get_u8(nvs_handle_t handle, const char* key, std::uint8_t* out);
extern "C" esp_err_t nvs_find_key(nvs_handle_t handle, const char* key, nvs_type_t* out);
