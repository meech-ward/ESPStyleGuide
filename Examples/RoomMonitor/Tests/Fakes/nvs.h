#pragma once
#include <cstdint>

using nvs_handle_t = unsigned;
enum nvs_open_mode_t { NVS_READONLY, NVS_READWRITE };
enum nvs_type_t { NVS_TYPE_U16, NVS_TYPE_STR };
enum { ESP_OK, ESP_ERR_NVS_NOT_FOUND, ESP_ERR_NVS_TYPE_MISMATCH, ESP_ERR_INVALID_STATE };

int nvs_open_from_partition(const char*, const char*, nvs_open_mode_t, nvs_handle_t*);
int nvs_get_u16(nvs_handle_t, const char*, std::uint16_t*);
int nvs_find_key(nvs_handle_t, const char*, nvs_type_t*);
int nvs_set_u16(nvs_handle_t, const char*, std::uint16_t);
int nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);
