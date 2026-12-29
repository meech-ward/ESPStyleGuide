#pragma once

// Only the calls made by archive.cpp. A real IDF build checks the actual SDK signatures.
#include <arpa/inet.h>
#include <cstddef>
#include <cstdint>

using esp_err_t = int;
inline constexpr int ESP_OK = 0, ESP_ERR_NO_MEM = 0x101, ESP_ERR_INVALID_STATE = 0x103;
inline constexpr int pdPASS = 1, MBEDTLS_ERR_X509_CERT_VERIFY_FAILED = -0x2700;
inline constexpr unsigned MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2, portMAX_DELAY = ~0u;
using QueueHandle_t = struct Queue*;
using Task = void (*)(void*);

QueueHandle_t xQueueCreate(unsigned length, std::size_t bytes);
int xQueueSend(QueueHandle_t queue, const void* item, unsigned wait);
int xQueueReceive(QueueHandle_t queue, void* item, unsigned wait);
unsigned uxQueueMessagesWaiting(QueueHandle_t queue);
void vQueueDelete(QueueHandle_t queue);
int xTaskCreate(Task task, const char*, unsigned, void*, unsigned, void*);
void vTaskDelay(unsigned ticks);
std::uint32_t bench_wifi_source();
std::uint32_t bench_wifi_generation() noexcept;

inline unsigned pdMS_TO_TICKS(unsigned ms) { return ms / 10; }
inline std::int64_t simulated_us{};
inline std::int64_t esp_timer_get_time() { return simulated_us; }
inline std::size_t heap_caps_get_minimum_free_size(unsigned) { return 0; }
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 0; }

using esp_http_client_handle_t = struct Client*;
inline constexpr int HTTP_TRANSPORT_OVER_SSL = 2, HTTP_METHOD_PUT = 4;
struct esp_http_client_config_t {
    const char *host, *path, *common_name, *cert_pem;
    int port, transport_type, method, timeout_ms;
    bool disable_auto_redirect;
};
Client* esp_http_client_init(const esp_http_client_config_t*);
int esp_http_client_set_header(Client*, const char*, const char*);
int esp_http_client_open(Client*, int);
void esp_http_client_get_and_clear_last_tls_error(Client*, int*, int*);
int esp_http_client_write(Client*, const char*, int);
std::int64_t esp_http_client_fetch_headers(Client*);
int esp_http_client_get_status_code(Client*);
bool esp_http_client_is_chunked_response(Client*);
int esp_http_client_read_response(Client*, char*, int);
bool esp_http_client_is_complete_data_received(Client*);
void esp_http_client_cleanup(Client*);
