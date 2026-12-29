// Each invocation is a fresh boot in the test's temporary directory.
#include "exchange.hpp"
#include "store.hpp"

#include <unistd.h>

#include <cstdio>
#include <string_view>

namespace delivery {
#ifdef CONFIG_HALOW_AP_MODE
constexpr auto path = "ap.image";
constexpr auto pending = "ap.pending";
#else
constexpr auto path = "station.image";
constexpr auto pending = "station.pending";
#endif

esp_err_t open_store() {
    return ESP_OK;
}

std::expected<Image, esp_err_t> load() {
    auto* file = std::fopen(path, "rb");
    if (!file) {
        return std::unexpected(ESP_FAIL);
    }
    Image image{};
    const bool exact = std::fread(&image, sizeof(image), 1, file) == 1 &&
                       std::fgetc(file) == EOF && !std::ferror(file);
    if (std::fclose(file) || !exact) {
        return std::unexpected(ESP_FAIL);
    }
    return image;
}

// Model a process restart between completed writes. This cannot test flash
// behavior or loss of power during an NVS commit.
esp_err_t save(const Image& image) {
    auto* file = std::fopen(pending, "wb");
    if (!file) {
        return ESP_FAIL;
    }
    const bool written = std::fwrite(&image, sizeof(image), 1, file) == 1;
    return std::fclose(file) || !written || std::rename(pending, path) ? ESP_FAIL : ESP_OK;
}
}  // namespace delivery

int main(int argc, char** argv) {
    if (argc != 3) {
        return 2;
    }
    std::setvbuf(stdout, nullptr, _IONBF, 0);
    const std::string_view command{argv[1]}, mode{argv[2]};
    if (telemetry::prepare(12345, command == "seed") != ESP_OK) {
        return 1;
    }
    if (mode == "inspect") {
        return 0;
    }
    if (telemetry::exchange(mode == "faults") != ESP_OK) {
        return 1;
    }
    // A held or drained application stays booted until the fixture resets it.
    sleep(30);
    return 0;
}
