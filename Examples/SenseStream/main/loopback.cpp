#include "sdkconfig.h"

#if CONFIG_SENSE_STREAM_LOOPBACK
#include "capture.hpp"

#include <driver/usb_serial_jtag.h>
#include <driver/usb_serial_jtag_vfs.h>
#include <esp_app_desc.h>
#include <esp_event.h>
#include <esp_netif.h>
#include <esp_random.h>
#include <esp_timer.h>
#include <freertos/task.h>
#include <lwip/sockets.h>

#include <algorithm>
#include <array>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <string_view>
#include <esp_heap_caps.h>
#include <charconv>
#include <climits>

namespace {
// A local receiver on the same chip as the server. Use the normal lwIP path
// right through accept, send, receive, closing the socket and driver teardown.
struct Client {
    int fd;
    bool ws;
    ~Client() {
        if (fd >= 0) {
            close(fd);
        }
    }

    [[nodiscard]] bool exact(void* destination, std::size_t size) const {
        auto* pos = static_cast<std::uint8_t*>(destination);
        while (size) {
            const auto n = recv(fd, pos, size, 0);
            if (n <= 0) {
                return false;
            }
            pos += n;
            size -= n;
        }
        return true;
    }

    [[nodiscard]] bool line(char* output, std::size_t capacity) const {
        for (std::size_t i = 0; i + 1 < capacity; ++i) {
            if (!exact(&output[i], 1)) {
                return false;
            }
            if (output[i] == '\n') {
                output[i + 1] = '\0';
                return true;
            }
        }
        return false;
    }

    [[nodiscard]] bool open() const {
        sockaddr_in loop{};
        loop.sin_family = AF_INET;
        loop.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        loop.sin_port = htons(ws ? 8124 : 8123);
        const struct timeval timeout{6, 0};
        const int yes = 1;
        if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) ||
            setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) ||
            setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes)) ||
            connect(fd, reinterpret_cast<const sockaddr*>(&loop), sizeof(loop))) {
            return false;
        }
        if (!ws) {
            return true;
        }
        // The fixed RFC 6455 handshake vector is for 127.0.0.1 only.
        constexpr char request[] = "GET /stream HTTP/1.1\r\nHost: 127.0.0.1:8124\r\n"
                                   "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                                   "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                                   "Sec-WebSocket-Version: 13\r\n\r\n";
        char header[256]{};
        if (send(fd, request, sizeof(request) - 1, 0) != sizeof(request) - 1 ||
            !line(header, sizeof(header)) || !std::string_view(header).starts_with("HTTP/1.1 101 ")) {
            return false;
        }
        bool accepted = false;
        for (int i = 0; i < 12 && line(header, sizeof(header)); ++i) {
            if (std::string_view(header) == "\r\n") {
                return accepted;
            }
            accepted |= std::string_view(header).contains("s3pPLMBiTxaQ9kYGzzhZRbK+xOo=");
        }
        return false;
    }

    [[nodiscard]] bool command(std::uint8_t value) const {
        if (!ws) {
            return send(fd, &value, 1, 0) == 1;
        }
        std::uint8_t data[7]{0x82, 0x81};
        esp_fill_random(data + 2, 4);
        data[6] = value ^ data[2];
        return send(fd, data, sizeof(data), 0) == sizeof(data);
    }

    [[nodiscard]] bool close_handshake() const {
        if (!ws) {
            return true;
        }
        std::uint8_t notice[2]{};
        if (!exact(notice, 2) || notice[0] != 0x88 || notice[1] != 0) {
            return false;
        }
        std::uint8_t reply[6]{0x88, 0x80};
        esp_fill_random(reply + 2, 4);
        if (send(fd, reply, sizeof(reply), 0) != sizeof(reply)) {
            return false;
        }
        // IDF may echo the empty CLOSE before releasing its socket. Drain
        // to EOF so a normal test never resets a connection with unread data.
        std::uint8_t echo[3]{};
        std::size_t used{};
        while (used < sizeof(echo)) {
            const auto n = recv(fd, echo + used, sizeof(echo) - used, 0);
            if (n < 0) {
                return false;
            }
            if (n == 0) {
                return used == 0 || (used == 2 && echo[0] == 0x88 && echo[1] == 0);
            }
            used += n;
        }
        return false;
    }

    [[nodiscard]] std::size_t ws_size() const {
        std::uint8_t header[2]{};
        if (!exact(header, 2) || header[0] != 0x82 || header[1] > 127) {
            return 0;
        }
        if (header[1] < 126) {
            return header[1];
        }
        std::uint8_t extended[8]{};
        const unsigned n = header[1] == 126 ? 2 : 8;
        if (!exact(extended, n)) {
            return 0;
        }
        std::uint64_t size{};
        for (unsigned i = 0; i < n; ++i) {
            size = (size << 8) | extended[i];
        }
        return size <= frame_bytes ? size : 0;
    }

    [[nodiscard]] bool header(char* data, std::size_t capacity) const {
        if (!ws) {
            return line(data, capacity);
        }
        const auto length = ws_size();
        if (!length || length >= capacity || !exact(data, length)) {
            return false;
        }
        data[length] = 0;
        return data[length - 1] == '\n';
    }
};

struct Trial {
    const char* name;
    char mode;
    unsigned grant;
    unsigned pause_ms{};
};

constexpr Trial trials[]{
    {"AUDIO", 'A', 160}, {"VIDEO", 'V', 1}, {"FOUR", 'V', 4},
    {"BRIEF", 'B', 4, 100}, {"PAUSE", 'B', 4, 500}, {"LONG", 'L', 4, 2000},
    {"TAIL", 'A', 4}, {"SLOW", 'V', 160}, {"CANCEL", 'B', 4}, {"BOTH", 'B', 160},
};

struct Track {
    unsigned next{};
    unsigned count{};
    unsigned max_age_us{};
    unsigned bytes{};
};

[[nodiscard]] bool check(const Trial& trial, const Track& video,
                         const Track& audio, std::string_view summary) {
    auto field = [summary](std::string_view name) {
        const auto pos = summary.find(name);
        unsigned value{};
        if (pos == std::string_view::npos ||
            std::from_chars(summary.begin() + pos + name.size(), summary.end(), value).ec != std::errc{}) {
            return UINT_MAX;
        }
        return value;
    };
    const auto n = trial.mode == 'L' ? 2 : 1;
    const auto frames = trial.mode == 'A' ? 0 : frame_count * n;
    const auto blocks = trial.mode == 'V' ? 0 : block_count * n;
    const auto drops = field(" dropped=");
    const auto replaced = field(" replaced=");
    return field(" camera=") == 0 && field(" mic=") == 0 && field(" dma=") == 0 &&
           field(" slots=") == slot_count && field(" acquired=") == frames &&
           field(" returned=") == frames && field(" blocks=") == blocks &&
           field(" video=") == video.count && field(" audio=") == audio.count &&
           video.next <= frames && audio.next <= blocks &&
           replaced == frames - video.count && drops == blocks - audio.count &&
           (trial.pause_ms < 500 || (drops && replaced)) &&
           (std::string_view(trial.name) != "TAIL" || (audio.next == fifo_blocks && audio.count == fifo_blocks));
}

[[nodiscard]] bool run(const Trial& trial, bool ws, std::uint8_t* buffer) {
    std::printf("LOOP transport=%s case=%s\n", ws ? "ws" : "tcp", trial.name);
    Client client{socket(AF_INET, SOCK_STREAM, IPPROTO_TCP), ws};
    char line[512]{};
    probe = Probe::starting;
    if (!client.open() || !client.command(trial.mode) ||
        !client.header(line, sizeof(line)) || std::string_view(line) != "BEGIN\n") {
        std::printf("LOOP failed at begin errno=%d\n", errno);
        return false;
    }
    const auto started = esp_timer_get_time();
    const std::string_view name = trial.name;
    if (name == "TAIL") {
        vTaskDelay(pdMS_TO_TICKS(2650));
    }
    unsigned remaining{};
    Track video{}, audio{};
    std::int64_t resumed{}, recovery{};
    const auto deadline = started + 25'000'000;
    for (unsigned index = 0; index <= 280 && esp_timer_get_time() < deadline; ++index) {
        if (name == "EARLY" || name == "WARM" || (name == "CANCEL" && index == 24)) {
            if (name == "WARM") {
                while (probe != Probe::warming && esp_timer_get_time() - started < 5'000'000) {
                    vTaskDelay(1);
                }
                if (probe != Probe::warming) {
                    return false;
                }
            }
            const auto closing = esp_timer_get_time();
            const auto status = close(client.fd);
            client.fd = -1;
            while (probe != Probe::joined && probe != Probe::failed &&
                   esp_timer_get_time() - closing < 5'000'000) {
                vTaskDelay(1);
            }
            std::printf("SINK cancelled video=%u audio=%u before_us=%" PRId64 " close_us=%" PRId64 "\n",
                        video.count, audio.count, closing - started, esp_timer_get_time() - closing);
            return status == 0 && probe == Probe::joined;
        }
        if (!remaining) {
            if (trial.pause_ms && index == 32) {
                vTaskDelay(pdMS_TO_TICKS(trial.pause_ms));
                resumed = esp_timer_get_time();
            }
            if (!client.command(trial.grant)) {
                return false;
            }
            remaining = trial.grant;
        }
        if (name == "SLOW" && index == 4) {
            vTaskDelay(pdMS_TO_TICKS(500));
        }
        if (!client.header(line, sizeof(line))) {
            std::printf("LOOP failed at header index=%u errno=%d\n", index, errno);
            return false;
        }
        if (std::string_view(line).starts_with("END ")) {
            std::printf("SINK video=%u audio=%u jpeg_bytes=%u pcm_bytes=%u video_age=%u audio_age=%u"
                        " recovery_us=%" PRId64 " elapsed_us=%" PRId64 " stack=%u\n",
                        video.count, audio.count, video.bytes, audio.bytes, video.max_age_us, audio.max_age_us,
                        recovery, esp_timer_get_time() - started,
                        static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
            return (!trial.pause_ms || recovery) && check(trial, video, audio, line) &&
                   client.close_handshake();
        }
        char type{};
        unsigned seq{}, age{}, size{};
        if (std::sscanf(line, "%c %u %u %u", &type, &seq, &age, &size) != 4 ||
            size < 4 || size > frame_bytes || (ws && client.ws_size() != size) ||
            !client.exact(buffer, size)) {
            std::printf("LOOP failed at data index=%u\n", index);
            return false;
        }
        if (type == 'V') {
            if (buffer[0] != 0xff || buffer[1] != 0xd8 ||
                buffer[size - 2] != 0xff || buffer[size - 1] != 0xd9) {
                return false;
            }
            if (resumed && !recovery) {
                recovery = esp_timer_get_time() - resumed;
            }
        } else {
            constexpr std::int16_t tone[]{0, 1531, 2828, 3696, 4000, 3696, 2828, 1531,
                                          0, -1531, -2828, -3696, -4000, -3696, -2828, -1531};
            if (type != 'A' || size != block_samples * 2) {
                return false;
            }
            for (unsigned j = 0; j < size; j += sizeof(tone)) {
                if (std::memcmp(buffer + j, tone, sizeof(tone))) {
                    return false;
                }
            }
        }
        auto& track = type == 'A' ? audio : video;
        if (seq < track.next || seq >= 200) {
            return false;
        }
        track.next = seq + 1;
        ++track.count;
        track.bytes += size;
        track.max_age_us = std::max(track.max_age_us, age);
        --remaining;
    }
    return false;
}

void identify() {
    std::printf("LOOP elf=");
    for (auto byte : esp_app_get_description()->app_elf_sha256) {
        std::printf("%02x", static_cast<unsigned>(byte));
    }
    std::putchar('\n');
}

void execute(std::string_view command, std::uint8_t* buffer) {
    if (command == "HELLO") {
        identify();
        return;
    }
    const bool ws = command == "WS" || command.starts_with("WS ");
    if (command.starts_with("WS ")) {
        command.remove_prefix(3);
    }
    // These optional probes keep the normal CHECK and WS suites unchanged.
    if (command == "EARLY" || command == "WARM") {
        const Trial trial{command == "EARLY" ? "EARLY" : "WARM", 'B', 0};
        std::puts(run(trial, ws, buffer) ? "LOOP END PASS" : "LOOP END FAIL");
        return;
    }
    bool ok = true;
    bool matched{};
    for (const auto& trial : trials) {
        if (command == "CHECK" || command == "WS" || command == trial.name) {
            matched = true;
            if (!run(trial, ws, buffer)) {
                std::printf("LOOP failed case=%s\n", trial.name);
                ok = false;
            }
            // Let the server see the closed socket before the next grant.
            vTaskDelay(pdMS_TO_TICKS(250));
        }
    }
    std::puts(ok && matched ? "LOOP END PASS" : "LOOP END FAIL");
}

void console(void*) {
    auto* buffer = static_cast<std::uint8_t*>(heap_caps_malloc(frame_bytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
    if (!buffer) {
        std::puts("LOOP no PSRAM");
        vTaskDelete(nullptr);
        return;
    }
    vTaskDelay(pdMS_TO_TICKS(300));
    identify();
    char command[24]{};
    unsigned used{};
    while (true) {
        char ch{};
        if (usb_serial_jtag_read_bytes(&ch, 1, pdMS_TO_TICKS(500)) != 1) {
            continue;
        }
        if (ch == '\n' || ch == '\r') {
            if (used && used <= sizeof(command)) {
                execute({command, used}, buffer);
                std::fflush(stdout);
            }
            used = 0;
        } else if (used < sizeof(command)) {
            command[used++] = ch;
        } else {
            used = sizeof(command) + 1;
        }
    }
}
}  // namespace

void start_loopback() {
    usb_serial_jtag_driver_config_t usb{.tx_buffer_size = 2048, .rx_buffer_size = 128};
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&usb));
    usb_serial_jtag_vfs_use_driver();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (xTaskCreate(console, "loopback", 8192, nullptr, 3, nullptr) != pdPASS) {
        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }
}
#endif
