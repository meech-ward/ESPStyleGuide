#include "bench_wifi.h"
#include "panel.hpp"
#include "latest.hpp"
#ifdef AIR_REUSE
#include "reuse.hpp"
#endif

#include <esp_heap_caps.h>
#include <esp_http_client.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/task.h>
#include <lwip/sockets.h>

#include <cinttypes>
#include <cstdio>
#include <type_traits>

namespace {
using namespace air;

struct Update {
    std::uint32_t address;
    Snapshot snapshot;
    unsigned polls{};
};
static_assert(std::is_trivially_copyable_v<Update>);
QueueHandle_t updates;

std::uint64_t now_ms() {
    return static_cast<std::uint64_t>(esp_timer_get_time() / 1000);
}

void receive(void*) {
    while (true) {
        const auto address = bench_wifi_source();
        if (!address) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        char ip[INET_ADDRSTRLEN]{};
        if (!inet_ntop(AF_INET, &address, ip, sizeof(ip))) {
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }
        esp_http_client_config_t config{};
        config.host = ip;
        config.port = AIR_PORT;
        config.path = "/latest";
        config.transport_type = HTTP_TRANSPORT_OVER_TCP;
        config.timeout_ms = 1200;
        config.disable_auto_redirect = true;
#ifdef AIR_REUSE
        ReuseTrial trial;
        config.user_data = &trial;
        config.event_handler = ReuseTrial::on_event;
#endif
        auto client = esp_http_client_init(&config);
        Update update{address, {}};
        while (address == bench_wifi_source()) {
            const auto started = now_ms();
            if (client) {
#ifdef AIR_TIMING
                // Balance early and late polls. Each request starts a new TCP connection.
                constexpr int timeouts[]{1200, 2000, 2000, 1200};
                const auto timeout = timeouts[update.polls % 4];
                ESP_ERROR_CHECK(esp_http_client_set_timeout_ms(client, timeout));
#endif
#ifdef AIR_REUSE
                const auto row = trial.poll(client, update.polls + 1, update.snapshot, started);
                row.print(config.timeout_ms);
                const bool keep = row.kept;
#else
                const auto report = fetch(client);
                update.snapshot.update(report, started);
                constexpr bool keep = false;
#endif
#ifdef AIR_TIMING
                std::printf("POLL n=%u timeout_ms=%d elapsed_ms=%" PRIu64 " result=%s\n",
                            update.polls + 1, timeout, now_ms() - started,
                            report ? "ok" : label(report.error()));
#endif
                if (finish_fetch(client, keep) != ESP_OK) {
                    esp_http_client_cleanup(client);
                    client = nullptr;
                }
            } else {
                update.snapshot.status = State::offline;
            }
            ++update.polls;
            xQueueOverwrite(updates, &update);
            vTaskDelay(pdMS_TO_TICKS(1000));
            if (!client) {
                break;
            }
        }
        if (client) {
            esp_http_client_cleanup(client);
        }
    }
}

}  // namespace

extern "C" void app_main() {
    const auto panel = start_panel();
    // Draw even if the bench is still waiting for USB provisioning.
    std::uint32_t fingerprint{};
    std::int64_t render_us{};
    std::optional<View> previous;
    const auto redraw = [&](const View& view) {
        if (previous == view) {
            return;
        }
        const auto started = esp_timer_get_time();
        const auto status = render(view, fingerprint);
        render_us = esp_timer_get_time() - started;
        if (status != ESP_OK) {
            std::printf("DISPLAY halted error=%s\n", esp_err_to_name(status));
            // Keep task and DMA memory alive for any late completion.
            vTaskSuspend(nullptr);
        }
        previous = view;
    };
    redraw(make_view({}, Page::co2, 0));
    const auto startup_us = render_us;
    ESP_ERROR_CHECK(bench_wifi_start());
    updates = xQueueCreate(1, sizeof(Update));
    TaskHandle_t worker{};
    if (!updates || xTaskCreate(receive, "latest", 6144, nullptr, 4, &worker) != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    Dial dial;
    Update current{};
    std::uint64_t next_log{};
    while (true) {
        const bool tapped = dial.touch(touched());
        const auto address = bench_wifi_source();
        if (address != current.address) {
            current = Update{address, {}};
            if (address) {
                // Early USB output can precede enumeration. Report the startup
                // measurements when the operator selects the source.
                std::printf("DISPLAY ready mode=%s port=%d strip=%zu\n",
                            panel.active ? "spi" : "headless", AIR_PORT, sizeof(Strip));
                std::printf("DISPLAY startup touch=%s rtc=%s draw_us=%" PRId64 "\n",
                            esp_err_to_name(panel.touch_probe),
                            panel.clock_probe ? esp_err_to_name(*panel.clock_probe) : "unchecked",
                            startup_us);
                current.snapshot.status = State::waiting;
            }
        }
        Update incoming;
        const bool received = xQueueReceive(updates, &incoming, 0) && incoming.address == address;
        if (received) {
            current = incoming;
        }
        const auto now = now_ms();
        const auto view = make_view(current.snapshot, dial.page, now);
        redraw(view);
        if (received || tapped || now >= next_log) {
#ifdef AIR_TRACE
            const auto sample = view.sample.value_or(Sample{});
#endif
            std::printf("DISPLAY state=%s seq=%u age_s=%u page=%d draw_us=%" PRId64
                        " hash=%08" PRIx32 " stack=%u worker=%u heap=%zu dma=%zu poll=%u"
#ifdef AIR_TRACE
                        " boot=%016" PRIx64 " ppm=%u temp_mc=%d rh_milli=%u"
#endif
                        "\n",
                        label(view.state), view.sample ? view.sample->sequence : 0, view.age_s,
                        static_cast<int>(dial.page), render_us, panel.active ? 0 : fingerprint,
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)),
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(worker)),
                        heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
                        heap_caps_get_largest_free_block(MALLOC_CAP_DMA), current.polls
#ifdef AIR_TRACE
                        , sample.boot, sample.ppm, sample.temp_mc, sample.rh_milli
#endif
            );
            next_log = now + 1500;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
