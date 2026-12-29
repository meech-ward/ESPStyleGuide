#include <arpa/inet.h>
#include <bench_wifi.h>
#include <esp_timer.h>
#include <sdkconfig.h>

#include <chrono>
#include <cstdint>

#if !CONFIG_IDF_TARGET_LINUX || !CONFIG_ESP_HTTP_CLIENT_ENABLE_HTTPS || !CONFIG_MBEDTLS_HAVE_TIME_DATE || CONFIG_ESP_TLS_INSECURE
#error "The loopback probe needs the IDF linux target with verified TLS"
#endif

std::uint32_t bench_wifi_source() { return htonl(INADDR_LOOPBACK); }
bool bench_wifi_online() noexcept { return true; }
std::uint32_t bench_wifi_generation() noexcept { return 2; }

// The IDF linux component only supplies esp_timer.h. This clock feeds the worker log.
extern "C" std::int64_t esp_timer_get_time() {
    using namespace std::chrono;
    return duration_cast<microseconds>(steady_clock::now().time_since_epoch()).count();
}
