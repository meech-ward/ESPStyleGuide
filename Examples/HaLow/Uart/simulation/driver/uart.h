#pragma once
#include <cstddef>
constexpr int UART_NUM_1 = 1;
constexpr int UART_DATA = 0;
struct uart_event_t { int type; };
int uart_read_bytes(int port, void* dst, std::size_t size, unsigned ticks);
int uart_write_bytes(int port, const void* src, std::size_t size);
