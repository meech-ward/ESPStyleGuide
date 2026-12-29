#pragma once

// Only the IDF entry points used by web.cpp. The target build checks the SDK signatures.
#include <cstddef>
#include <cstdint>

using esp_err_t = int;
inline constexpr int ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_INVALID_SIZE = 0x104;
inline constexpr unsigned MALLOC_CAP_INTERNAL = 1, MALLOC_CAP_8BIT = 2;
inline std::int64_t esp_timer_get_time() { return 8'400'000; }
inline unsigned heap_caps_get_free_size(unsigned) { return 60000; }
inline unsigned heap_caps_get_minimum_free_size(unsigned) { return 44000; }
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 1800; }

using httpd_handle_t = void*;
struct httpd_config_t {
    unsigned stack_size, max_open_sockets, recv_wait_timeout, send_wait_timeout;
    bool lru_purge_enable;
};
inline httpd_config_t HTTPD_DEFAULT_CONFIG() { return {}; }
struct httpd_req_t {
    httpd_handle_t handle;
    void* user_ctx;
    int method;
};
using Handler = esp_err_t (*)(httpd_req_t*);
struct httpd_uri_t {
    const char* uri;
    int method;
    Handler handler;
    void* user_ctx;
    bool is_websocket;
    Handler ws_post_handshake_cb;
};
inline constexpr int HTTP_GET = 1, HTTPD_400_BAD_REQUEST = 400;
esp_err_t httpd_start(httpd_handle_t*, const httpd_config_t*);
esp_err_t httpd_stop(httpd_handle_t);
esp_err_t httpd_register_uri_handler(httpd_handle_t, const httpd_uri_t*);
esp_err_t httpd_resp_set_type(httpd_req_t*, const char*);
esp_err_t httpd_resp_set_hdr(httpd_req_t*, const char*, const char*);
esp_err_t httpd_resp_send(httpd_req_t*, const char*, std::size_t);
esp_err_t httpd_resp_send_err(httpd_req_t*, int, const char*);

inline constexpr int HTTPD_WS_CLIENT_WEBSOCKET = 2, HTTPD_WS_TYPE_TEXT = 1;
inline constexpr int HTTPD_WS_TYPE_BINARY = 2, HTTPD_WS_TYPE_PONG = 10, MSG_DONTWAIT = 0x40;
struct httpd_ws_frame_t {
    int type;
    bool final;
    std::uint8_t* payload;
    std::size_t len;
};
using httpd_send_func_t = int (*)(httpd_handle_t, int, const char*, std::size_t, int);
esp_err_t httpd_sess_set_send_override(httpd_handle_t, int, httpd_send_func_t);
inline int httpd_req_to_sockfd(httpd_req_t*) { return 7; }
int httpd_ws_get_fd_info(httpd_handle_t, int);
esp_err_t httpd_ws_recv_frame(httpd_req_t*, httpd_ws_frame_t*, std::size_t);
esp_err_t httpd_ws_send_frame(httpd_req_t*, httpd_ws_frame_t*);
int send(int, const char*, std::size_t, int);
