#include <brightness/lookup.hpp>
#include <brightness/load.hpp>

namespace brightness {
namespace {

constexpr char name_space[] = "display";
constexpr char key[] = "brightness";
static_assert(sizeof(name_space) <= NVS_NS_NAME_MAX_SIZE);
static_assert(sizeof(key) <= NVS_KEY_NAME_MAX_SIZE);

// A second miss confirms absence. A stored byte needs only the read.
esp_err_t read_byte(nvs_handle_t settings, std::uint8_t& saved) {
    const auto status = nvs_get_u8(settings, key, &saved);
    if (status != ESP_ERR_NVS_NOT_FOUND) {
        return status;
    }

    // IDF 6.1.1 also reports NOT_FOUND when a different type owns the key.
    nvs_type_t type{};
    const auto found = nvs_find_key(settings, key, &type);
    if (found != ESP_OK) {
        return found;
    }
    return type == NVS_TYPE_U8 ? ESP_ERR_INVALID_STATE : ESP_ERR_NVS_TYPE_MISMATCH;
}

}  // namespace

std::expected<std::optional<std::uint8_t>, esp_err_t> lookup(nvs_handle_t settings) {
    std::uint8_t saved{};
    const auto status = read_byte(settings, saved);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        return std::nullopt;
    }
    if (status != ESP_OK) {
        return std::unexpected(status);
    }
    return saved;
}

std::expected<Level, esp_err_t> load(std::uint8_t fallback) {
    nvs_handle_t handle{};
    const auto opened = nvs_open(name_space, NVS_READONLY, &handle);
    if (opened == ESP_ERR_NVS_NOT_FOUND) {
        return Level{fallback, Source::fallback};
    }
    if (opened != ESP_OK) {
        return std::unexpected(opened);
    }
    std::uint8_t saved{};
    const auto status = read_byte(handle, saved);
    nvs_close(handle);
    if (status == ESP_ERR_NVS_NOT_FOUND) {
        return Level{fallback, Source::fallback};
    }
    if (status != ESP_OK) {
        return std::unexpected(status);
    }
    return Level{saved, Source::saved};
}

}  // namespace brightness
