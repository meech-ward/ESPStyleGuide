#include "command.hpp"

#include <radio.hpp>
#include <store.hpp>

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>

namespace {
using namespace receipt;
using delivery::Kind;
using delivery::Ledger;
using delivery::Outbox;
using pairlab::Result;

long long now_ms() {
    return esp_timer_get_time() / 1000;
}

void show(const Outbox& queue) {
    std::printf("RCP state first=%" PRIu32 " used=%" PRIu32 "\n", queue.first, queue.used);
}

void show(const Ledger& ledger) {
    std::printf("RCP state last=%" PRIu32 " sum=%" PRIu32 "\n", ledger.last, ledger.sum);
}

[[noreturn]] void restart(const char* point) {
    std::printf("RCP cut after=%s id=4\n", point);
    std::fflush(stdout);
    vTaskDelay(pdMS_TO_TICKS(100));
    esp_restart();
}

// Only a seed replaces the previous series. A save failure may have changed
// storage, so discard RAM and require a new boot before the next command.
Result<void> commit(const auto& candidate) {
    const auto status = delivery::save(encode(candidate));
    if (status != ESP_OK) {
        std::printf("RCP storage error=%d\n", status);
        return std::unexpected("save");
    }
    return {};
}

Result<void> seed(const Command& command) {
    if (command.side == Side::rx) {
        return commit(Ledger{.run = command.run});
    }
    Outbox queue{.run = command.run};
    for (auto value : command.values) {
        if (!offer(queue, value)) {
            return std::unexpected("offer");
        }
    }
    return commit(queue);
}

Result<bool> acknowledged(wio::Bus& bus, delivery::Reading reading) {
    const auto sent = pairlab::transmit(bus, {Kind::data, reading});
    if (!sent) {
        return std::unexpected(sent.error());
    }
    const auto limit = now_ms() + 400;
    for (;;) {
        const auto left = limit - now_ms();
        if (left <= 0) {
            return false;
        }
        const auto rx = pairlab::receive(bus, static_cast<unsigned>(left));
        if (!rx) {
            return std::unexpected(rx.error());
        }
        const auto& heard = *rx;
        if (heard && heard->packet.kind == Kind::ack && heard->packet.reading == reading &&
            now_ms() < limit) {
            return true;
        }
    }
}

Result<void> send_batch(wio::Bus& bus, Outbox queue, Mode mode) {
    if (mode != Mode::resume) {
        const auto original = encode(queue);
        if (offer(queue, 1) || encode(queue) != original) {
            return std::unexpected("overflow");
        }
        std::puts("RCP overflow refused=1");
    }
    while (const auto reading = front(queue)) {
        for (unsigned attempt = 1; attempt <= 3; ++attempt) {
            const auto start = now_ms();
            const auto result = acknowledged(bus, *reading);
            if (!result) {
                return std::unexpected(result.error());
            }
            if (!*result) {
                std::printf("RCP missed id=%" PRIu32 " try=%u ms=%lld\n",
                            reading->id, attempt, now_ms() - start);
                if (mode == Mode::cut && reading->id == 4) {
                    restart("miss");
                }
                if (attempt == 3) {
                    show(queue);  // Still pending. Only RESUME may retry this batch.
                    return {};
                }
                continue;
            }
            std::printf("RCP ack id=%" PRIu32 " value=%" PRIu32 " ms=%lld\n",
                        reading->id, reading->value, now_ms() - start);
            if (mode == Mode::cut && reading->id == 4) {
                restart("ack");
            }
            auto next = queue;
            if (!confirm(next, *reading)) {
                return std::unexpected("confirm");
            }
            if (const auto saved = commit(next); !saved) {
                return saved;
            }
            queue = next;
            vTaskDelay(pdMS_TO_TICKS(80));
            break;
        }
    }
    show(queue);
    return {};
}

Result<void> collect(wio::Bus& bus, Ledger ledger, Mode mode) {
    auto limit = now_ms() + 8'000;
    for (unsigned replies = 0; replies < 24;) {
        const auto left = limit - now_ms();
        if (left <= 0) {
            break;
        }
        const auto rx = pairlab::receive(bus, static_cast<unsigned>(std::min(left, 1'000LL)));
        if (!rx) {
            return std::unexpected(rx.error());
        }
        const auto& heard = *rx;
        if (!heard || heard->packet.kind != Kind::data) {
            continue;
        }
        const auto reading = heard->packet.reading;
        auto next = ledger;
        const auto action = accept(next, reading);
        if (action == delivery::Action::reject) {
            continue;
        }
        if (action == delivery::Action::applied) {
            if (const auto saved = commit(next); !saved) {
                return saved;
            }
            ledger = next;
            if (ledger.last == 8) {
                limit = std::min(limit, now_ms() + 1'500);
            }
        }
        std::printf("RCP %s id=%" PRIu32 " value=%" PRIu32 " sum=%" PRIu32 "\n",
                    action == delivery::Action::applied ? "apply" : "repeat",
                    ledger.last, ledger.value, ledger.sum);
        if (mode == Mode::cut && ledger.last == 4) {
            restart("commit");
        }
        vTaskDelay(pdMS_TO_TICKS(50));
        if (const auto sent = pairlab::transmit(bus, {Kind::ack, reading}); !sent) {
            return sent;
        }
        ++replies;
    }
    show(ledger);
    return {};
}

Result<void> run(wio::Bus& bus, const Command& command) {
    if (command.mode == Mode::seed || command.mode == Mode::cut) {
        if (const auto written = seed(command); !written) {
            return written;
        }
    }
    const auto image = delivery::load();
    if (!image) {
        std::printf("RCP storage error=%d\n", image.error());
        return std::unexpected("load");
    }
    if (command.side == Side::tx) {
        const auto queue = delivery::outbox(*image);
        if (!queue || queue->run != command.run || queue->first + queue->used != 9 ||
            !std::ranges::all_of(queue->values, [](auto value) { return value <= 1; })) {
            return std::unexpected("outbox");
        }
        show(*queue);
        if (command.mode == Mode::inspect) {
            return {};
        }
        return send_batch(bus, *queue, command.mode);
    }
    const auto ledger = delivery::ledger(*image);
    if (!ledger || ledger->run != command.run || ledger->last > 8 ||
        ledger->value > 1 || ledger->sum > ledger->last) {
        return std::unexpected("ledger");
    }
    show(*ledger);
    if (command.mode == Mode::inspect) {
        return {};
    }
    return collect(bus, *ledger, command.mode);
}

Command wait_for_command() {
    std::array<char, 32> line{};
    std::size_t length{};
    bool invalid{};
    for (;;) {
        char c{};
        if (usb_serial_jtag_read_bytes(&c, 1, portMAX_DELAY) != 1) {
            continue;
        }
        if (c != '\n') {
            if (length == line.size() || c < ' ' || c > '~') {
                invalid = true;
            } else {
                line[length++] = c;
            }
            continue;
        }
        if (!invalid && length) {
            if (const auto command = parse({line.data(), length})) {
                std::printf("RCP begin %.*s\n", int(length), line.data());
                return *command;
            }
        }
        if (invalid || length) {
            std::puts("RCP rejected");
        }
        length = 0;
        invalid = false;
    }
}
}  // namespace

extern "C" void app_main() {
    usb_serial_jtag_driver_config_t console{.tx_buffer_size = 2048, .rx_buffer_size = 256};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&console));
    usb_serial_jtag_vfs_use_driver();
    static wio::Bus bus;
    ESP_ERROR_CHECK(bus.open());
    if (const auto setup = pairlab::configure(bus); !setup) {
        std::printf("RCP failed stage=%s sdk=%d\n", setup.error(), bus.error());
        return;
    }
    if (const auto status = delivery::open_store(); status != ESP_OK) {
        std::printf("RCP failed stage=open sdk=%d\n", status);
        return;
    }
    if (esp_reset_reason() == ESP_RST_SW) {
        std::puts("RCP restarted reason=software");
    }
    std::printf("RCP ready chip=%s elf=", CONFIG_IDF_TARGET);
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", unsigned(byte));
    }
    std::puts("");
    const auto result = run(bus, wait_for_command());
    if (!result) {
        std::printf("RCP failed stage=%s sdk=%d\n", result.error(), bus.error());
        return;
    }
    std::printf("RCP end stack=%u\n", unsigned(uxTaskGetStackHighWaterMark(nullptr)));
}
