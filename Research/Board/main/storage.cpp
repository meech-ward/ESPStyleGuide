#include "batches.hpp"
#include "reference.h"
#include <brightness/load.hpp>
#include <brightness/lookup.hpp>
#include <nvs.h>
#include <nvs_handle.hpp>

#include <cstdint>
#include <cstdio>

namespace {

constexpr char space[] = "display";
constexpr char key[] = "brightness";
constexpr std::uint8_t fallback = 64;
constexpr std::uint8_t fixture = 173;

// The vendor C++ API returns a unique_ptr and reports errors through esp_err_t.
// Match the C and lab policies for first use, type checks and other failures.
esp_err_t native_load(setting_t& out) {
    esp_err_t status{};
    auto handle = nvs::open_nvs_handle(space, NVS_READONLY, &status);
    if (!handle) {
        if (status == ESP_ERR_NVS_NOT_FOUND) {
            out = {fallback, false};
            return ESP_OK;
        }
        return status == ESP_OK ? ESP_ERR_INVALID_STATE : status;
    }
    std::uint8_t value{};
    status = handle->get_item(key, value);
    if (status == ESP_OK) {
        out = {value, true};
    } else if (status == ESP_ERR_NVS_NOT_FOUND) {
        nvs_type_t type{};
        status = handle->find_key(key, type);
        if (status == ESP_ERR_NVS_NOT_FOUND) {
            out = {fallback, false};
            return ESP_OK;
        }
        if (status == ESP_OK) {
            return type == NVS_TYPE_U8 ? ESP_ERR_INVALID_STATE : ESP_ERR_NVS_TYPE_MISMATCH;
        }
    }
    return status;
}

bool verify(const char* stage, setting_t wanted, esp_err_t error = ESP_OK) {
    setting_t plain{25, false};
    setting_t native{25, false};
    const auto c_status = load_reference(fallback, &plain);
    const auto cpp_status = native_load(native);
    const auto lab = brightness::load(fallback);
    const bool lab_ok = error == ESP_OK
        ? lab && lab->value == wanted.value && (lab->source == brightness::Source::saved) == wanted.saved
        : !lab && lab.error() == error;
    if (c_status != error || cpp_status != error || !lab_ok ||
        plain.value != wanted.value || plain.saved != wanted.saved ||
        native.value != wanted.value || native.saved != wanted.saved) {
        std::printf("NVS_FAIL stage=%s c=%d cpp=%d lab=%d\n", stage, c_status, cpp_status,
                    lab ? ESP_OK : lab.error());
        return false;
    }
    std::printf("NVS case=%s value=%u saved=%u error=%d\n", stage,
                static_cast<unsigned>(wanted.value), static_cast<unsigned>(wanted.saved), error);
    return true;
}

bool check_writes(nvs_handle_t h) {
    if (!verify("missing_key", {fallback, false})) {
        return false;
    }
    const auto write = [&](std::uint8_t value, const char* stage) {
        return nvs_set_u8(h, key, value) == ESP_OK && nvs_commit(h) == ESP_OK &&
               verify(stage, {value, true});
    };
    if (!write(0, "off") || !write(fallback, "saved_default") ||
        nvs_set_i32(h, key, 513) != ESP_OK || nvs_commit(h) != ESP_OK) {
        return false;
    }
    std::uint8_t untouched = 25;
    const auto status = nvs_get_u8(h, key, &untouched);
    std::printf("RAW mismatch=%d byte=%u\n", status, static_cast<unsigned>(untouched));
    if (status != ESP_ERR_NVS_NOT_FOUND || untouched != 25 ||
        !verify("wrong_type", {25, false}, ESP_ERR_NVS_TYPE_MISMATCH)) {
        return false;
    }
    return write(fixture, "committed");
}

bool benchmark_open() {
    return batches::compare("open", nullptr, 128, {
        [](const void*, unsigned) {
            setting_t out{};
            return load_reference(fallback, &out) == ESP_OK && out.saved && out.value == fixture;
        },
        [](const void*, unsigned) {
            setting_t out{};
            return native_load(out) == ESP_OK && out.saved && out.value == fixture;
        },
        [](const void*, unsigned) {
            const auto out = brightness::load(fallback);
            return out && out->source == brightness::Source::saved && out->value == fixture;
        }
    });
}

struct Handles {
    nvs_handle_t c;
    nvs::NVSHandle& cpp;
};

bool benchmark_held(nvs_handle_t h) {
    esp_err_t status{};
    auto cpp = nvs::open_nvs_handle(space, NVS_READONLY, &status);
    if (!cpp || status != ESP_OK) {
        return false;
    }
    const Handles handles{h, *cpp};
    return batches::compare("held", &handles, 256, {
        [](const void* data, unsigned) {
            std::uint8_t value{};
            return nvs_get_u8(static_cast<const Handles*>(data)->c, key, &value) == ESP_OK &&
                   value == fixture;
        },
        [](const void* data, unsigned) {
            std::uint8_t value{};
            return static_cast<const Handles*>(data)->cpp.get_item(key, value) == ESP_OK &&
                   value == fixture;
        },
        [](const void* data, unsigned) {
            const auto value = brightness::lookup(static_cast<const Handles*>(data)->c);
            return value && *value == fixture;
        }
    });
}

}  // namespace

// The only write path. Refuse to modify an existing display namespace.
bool prepare_storage() {
    nvs_handle_t h{};
    const auto opened = nvs_open(space, NVS_READONLY, &h);
    if (opened == ESP_OK) {
        nvs_close(h);
    }
    if (opened != ESP_ERR_NVS_NOT_FOUND) {
        std::printf("NVS_FAIL stage=requires_blank_namespace status=%d\n", opened);
        return false;
    }
    if (!verify("first_boot", {fallback, false}) || nvs_open(space, NVS_READWRITE, &h) != ESP_OK) {
        return false;
    }
    const bool ok = check_writes(h);
    nvs_close(h);
    return ok;
}

bool check_storage() {
    if (!verify("persisted", {fixture, true}) || !benchmark_open()) {
        return false;
    }
    nvs_handle_t h{};
    if (nvs_open(space, NVS_READONLY, &h) != ESP_OK) {
        return false;
    }
    const bool ok = benchmark_held(h);
    nvs_close(h);
    return ok;
}
