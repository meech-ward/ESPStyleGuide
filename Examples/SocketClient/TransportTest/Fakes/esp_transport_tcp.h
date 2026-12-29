#pragma once

using esp_transport_handle_t = int*;
esp_transport_handle_t esp_transport_tcp_init();
int esp_transport_destroy(esp_transport_handle_t);
int esp_transport_connect(esp_transport_handle_t, const char*, int, int);
int esp_transport_read(esp_transport_handle_t, char*, int, int);
int esp_transport_poll_read(esp_transport_handle_t, int);
