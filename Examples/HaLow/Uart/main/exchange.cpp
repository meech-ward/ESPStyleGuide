#include "exchange.hpp"

#include "decoder.hpp"
#include "packet.hpp"

#include <driver/uart.h>
#include <esp_timer.h>

#include <array>
#include <charconv>
#include <cinttypes>
#include <cstdio>
#include <expected>

namespace wnb {
namespace {
using Time = std::int64_t;  // Monotonic microseconds from esp_timer.
constexpr auto radio = UART_NUM_1;
constexpr Time second = 1'000'000;
constexpr unsigned rounds = 20;

template <typename T>
bool hex(std::string_view text, T& value) {
    const auto end = text.data() + text.size();
    const auto result = std::from_chars(text.data(), end, value, 16);
    return result.ec == std::errc{} && result.ptr == end;
}

bool address(std::string_view text, Mac& bytes) {
    for (std::size_t i = 0; i < bytes.size(); ++i) {
        if (!hex(text.substr(i * 2, 2), bytes[i])) {
            return false;
        }
    }
    return bytes != Mac{} && !(bytes[0] & 1);
}

// All waits share an absolute deadline. A partial frame at timeout makes
// the stream ambiguous. Only a clean, idle timeout allows an application retry.
class Reader {
public:
    explicit Reader(QueueHandle_t events) : events_(events) {}

    std::expected<Event, esp_err_t> next(Time deadline) {
        while (esp_timer_get_time() < deadline) {
            if (cursor_ == size_) {
                uart_event_t event{};
                while (xQueueReceive(events_, &event, 0) == pdTRUE) {
                    if (event.type != UART_DATA) {
                        return std::unexpected(ESP_FAIL);
                    }
                }
                const auto n = uart_read_bytes(radio, input_.data(), input_.size(), 1);
                if (n < 0) {
                    return std::unexpected(ESP_FAIL);
                }
                if (n == 0) {
                    continue;
                }
                cursor_ = 0;
                size_ = n;
            }
            const auto decoded = decoder_.push(input_[cursor_++]);
            if (!decoded) {
                return std::unexpected(ESP_ERR_INVALID_RESPONSE);
            }
            if (*decoded) {
                if (esp_timer_get_time() >= deadline) {
                    return std::unexpected(ESP_ERR_INVALID_RESPONSE);
                }
                return **decoded;
            }
        }
        return std::unexpected(decoder_.partial() ? ESP_ERR_INVALID_RESPONSE : ESP_ERR_TIMEOUT);
    }

private:
    QueueHandle_t events_;
    Decoder decoder_;
    std::array<char, 128> input_{};
    int cursor_{};
    int size_{};
};

// The two OKs acknowledge different stages of one local transaction.
// Never retry an ambiguous write. The modem might still expect binary data.
esp_err_t write_stage(Reader& reader, unsigned stage, std::string_view bytes) {
    if (uart_write_bytes(radio, bytes.data(), bytes.size()) != static_cast<int>(bytes.size())) {
        return ESP_FAIL;
    }
    const auto deadline = esp_timer_get_time() + second;
    for (;;) {
        const auto response = reader.next(deadline);
        if (!response) {
            std::printf("WIRE wait stage=%u error=%d\n", stage, response.error());
            return response.error();
        }
        if (response->kind == Event::Kind::frame || response->data == "ERROR") {
            std::printf("WIRE unexpected stage=%u frame=%d\n", stage, response->kind == Event::Kind::frame);
            return ESP_ERR_INVALID_RESPONSE;
        }
        if (response->data == "OK") {
            return ESP_OK;
        }
    }
}

esp_err_t send(Reader& reader, const Link& link, unsigned seq, bool reply) {
    const auto packet = make_packet(link, seq, reply);
    char command[32]{};
    const int n = std::snprintf(command, sizeof(command), "AT+TXDATA=%zu\n", packet.size);
    if (!packet.size || n <= 0 || static_cast<std::size_t>(n) >= sizeof(command)) {
        return ESP_ERR_INVALID_SIZE;
    }
    if (auto err = write_stage(reader, 1, command); err != ESP_OK) {
        return err;
    }
    return write_stage(reader, 2, {packet.bytes.data(), packet.size});
}

// A receiver can see a repeated request for the last completed sequence.
// A sender only accepts the reply to its current request.
std::expected<unsigned, esp_err_t> receive(Reader& reader, const Link& link, unsigned seq,
                                           bool reply, Time deadline) {
    for (;;) {
        const auto event = reader.next(deadline);
        if (!event) {
            return std::unexpected(event.error());
        }
        if (event->kind == Event::Kind::line) {
            if (event->data == "ERROR" || event->data == "OK") {
                return std::unexpected(ESP_ERR_INVALID_RESPONSE);
            }
            continue;
        }
        if (matches(event->data, link, seq, reply)) {
            return seq;
        }
        if (!reply && seq > 1 && matches(event->data, link, seq - 1, false)) {
            return seq - 1;
        }
        std::printf("WIRE ignored seq=%u bytes=%zu\n", seq, event->data.size());
    }
}

esp_err_t ping(Reader& reader, const Link& link) {
    for (unsigned seq = 1; seq <= rounds; ++seq) {
        for (unsigned attempt = 1;; ++attempt) {
            const auto started = esp_timer_get_time();
            if (auto err = send(reader, link, seq, false); err != ESP_OK) {
                return err;
            }
            std::printf("WIRE accepted seq=%u try=%u bytes=%zu\n", seq, attempt, frame_size(seq));
            const auto reply = receive(reader, link, seq, true, started + second);
            const auto elapsed = esp_timer_get_time() - started;
            if (reply) {
                std::printf("WIRE reply seq=%u us=%" PRId64 "\n", seq, elapsed);
                break;
            }
            if (reply.error() != ESP_ERR_TIMEOUT || attempt >= 2) {
                return reply.error();
            }
            std::printf("WIRE retry seq=%u us=%" PRId64 "\n", seq, elapsed);
            vTaskDelay(pdMS_TO_TICKS(170));
        }
        vTaskDelay(pdMS_TO_TICKS(40));
    }
    return ESP_OK;
}

esp_err_t echo(Reader& reader, const Link& link, bool faults) {
    unsigned next = 1;
    auto deadline = esp_timer_get_time() + 6 * second;
    for (;;) {
        const auto received = receive(reader, link, next, false, deadline);
        if (!received) {
            // Stay available through the sender's last retry, then stop.
            if (next == rounds + 1 && received.error() == ESP_ERR_TIMEOUT) {
                return ESP_OK;
            }
            return received.error();
        }
        const unsigned seq = *received;
        const bool repeat = seq < next;
        std::printf("WIRE %s seq=%u bytes=%zu\n", repeat ? "repeat" : "request", seq, frame_size(seq));
        if (!repeat) {
            ++next;
            deadline = esp_timer_get_time() + (seq == rounds ? 2 : 6) * second;
        }
        if (faults && !repeat && (seq == 7 || seq == rounds)) {
            std::printf("WIRE drop seq=%u\n", seq);
            continue;
        }
        // Give the modem the same turnaround time in both directions.
        vTaskDelay(pdMS_TO_TICKS(40));
        if (faults && !repeat && seq == 11) {
            // Send an old reply of the same size just before the real one.
            if (auto err = send(reader, link, 6, true); err != ESP_OK) {
                return err;
            }
            std::puts("WIRE stale seq=6");
            vTaskDelay(pdMS_TO_TICKS(60));
        }
        if (auto err = send(reader, link, seq, true); err != ESP_OK) {
            return err;
        }
        std::printf("WIRE echoed seq=%u\n", seq);
    }
}
}  // namespace

esp_err_t exchange(QueueHandle_t events, std::string_view command) {
    // PING|ECHO|DROP <run:8> <local:12> <peer:12>
    Link link{};
    const auto action = command.substr(0, 4);
    if ((action != "PING" && action != "ECHO" && action != "DROP") ||
        command.size() != 39 || command[4] != ' ' || command[13] != ' ' || command[26] != ' ' ||
        !hex(command.substr(5, 8), link.run) || !link.run ||
        !address(command.substr(14, 12), link.local) || !address(command.substr(27), link.peer) ||
        link.local == link.peer) {
        return ESP_ERR_INVALID_ARG;
    }
    Reader reader{events};
    std::printf("WIRE start role=%.4s run=%08" PRIx32 "\n", action.data(), link.run);
    return action == "PING" ? ping(reader, link) : echo(reader, link, action == "DROP");
}

}  // namespace wnb
