#pragma once

#include <brightness/load.hpp>
#include <nvs.h>

#include <cstdint>
#include <expected>
#include <utility>

// One owner serializes changes. The LED follows applied(), including on failure.
class Panel {
public:
    explicit Panel(brightness::Level initial) : applied_{initial} {}

    [[nodiscard]] brightness::Level applied() const { return applied_; }
    [[nodiscard]] bool uncertain() const { return uncertain_; }

    [[nodiscard]] std::expected<void, esp_err_t> change(int requested) {
        if (uncertain_) {
            return std::unexpected(ESP_ERR_INVALID_STATE);
        }
        if (!std::in_range<std::uint8_t>(requested)) {
            return std::unexpected(ESP_ERR_INVALID_ARG);
        }

        nvs_handle_t handle{};
        const auto opened = nvs_open("display", NVS_READWRITE, &handle);
        if (opened != ESP_OK) {
            return std::unexpected(opened);
        }

        const auto value = static_cast<std::uint8_t>(requested);
        const auto set = nvs_set_u8(handle, "brightness", value);
        const auto status = set == ESP_OK ? nvs_commit(handle) : set;
        nvs_close(handle);

        if (status != ESP_OK) {
            // Even the setter can fail after writing. Reconcile at restart.
            uncertain_ = true;
            return std::unexpected(status);
        }
        applied_ = brightness::Level{value, brightness::Source::saved};
        return {};
    }

private:
    brightness::Level applied_;
    bool uncertain_{};
};

// Start accepting edits only after storage has selected a usable value.
[[nodiscard]] inline std::expected<Panel, esp_err_t> restore_panel() {
    return brightness::load(64).transform([](auto level) { return Panel{level}; });
}
