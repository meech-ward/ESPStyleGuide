#include <brightness/load.hpp>
#include <brightness/lookup.hpp>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <type_traits>

extern "C" void preview_startup();
extern "C" void show_brightness();

namespace {

using brightness::Level;
using brightness::Source;
using Loaded = std::expected<Level, esp_err_t>;

static_assert(!std::is_constructible_v<Level, esp_err_t>);
static_assert(!std::is_constructible_v<Loaded, esp_err_t>);
static_assert(!std::is_default_constructible_v<Level>);

constexpr nvs_handle_t settings = 47;
constexpr esp_err_t missing = ESP_ERR_NVS_NOT_FOUND;
constexpr std::uint8_t fallback = 37;  // The two example clients use 64.

struct Responses {
    esp_err_t open = ESP_OK;
    esp_err_t read = ESP_OK;
    std::uint8_t value = 0;
    esp_err_t probe = missing;
    nvs_type_t type = NVS_TYPE_U8;
};

struct Case {
    const char* name;
    Responses sdk;
    Loaded expected;
};

constexpr Case cases[] = {
    {"saved zero", {.value = 0}, Level{0, Source::saved}},
    {"saved maximum", {.value = 255}, Level{255, Source::saved}},
    {"saved default", {.value = 64}, Level{64, Source::saved}},
    {"missing key", {.read = missing}, Level{fallback, Source::fallback}},
    {"first boot", {.open = missing}, Level{fallback, Source::fallback}},
    {"uninitialized", {.open = ESP_ERR_NVS_NOT_INITIALIZED},
     std::unexpected(ESP_ERR_NVS_NOT_INITIALIZED)},
    {"wrong type", {.read = missing, .probe = ESP_OK, .type = NVS_TYPE_I32},
     std::unexpected(ESP_ERR_NVS_TYPE_MISMATCH)},
    {"direct mismatch", {.read = ESP_ERR_NVS_TYPE_MISMATCH},
     std::unexpected(ESP_ERR_NVS_TYPE_MISMATCH)},
    {"probe failed", {.read = missing, .probe = ESP_FAIL}, std::unexpected(ESP_FAIL)},
    {"inconsistent byte", {.read = missing, .probe = ESP_OK, .type = NVS_TYPE_U8},
     std::unexpected(ESP_ERR_INVALID_STATE)},
    {"invalid handle", {.read = ESP_ERR_NVS_INVALID_HANDLE},
     std::unexpected(ESP_ERR_NVS_INVALID_HANDLE)},
    {"read failed", {.read = ESP_FAIL}, std::unexpected(ESP_FAIL)},
};

const Case* current;
std::string calls;

void require(bool ok, const char* check) {
    if (!ok) {
        std::fprintf(stderr, "%s failed for %s (calls: %s)\n", check, current->name, calls.c_str());
        std::exit(1);
    }
}

void check_calls(const char* expected) {
    require(calls == expected, expected);
    calls.clear();
}

void check_borrowed(const Case& test) {
    const auto result = brightness::lookup(settings);
    if (!test.expected) {
        require(!result && result.error() == test.expected.error(), "borrowed error");
    } else if (test.expected->source == Source::saved) {
        require(result && *result == test.expected->value, "borrowed value");
    } else {
        require(result && !result->has_value(), "borrowed miss");
    }
    check_calls(test.sdk.read == missing ? "read probe" : "read");
}

}  // namespace

extern "C" esp_err_t nvs_open(const char* name, nvs_open_mode_t mode, nvs_handle_t* out) {
    require(name && std::strcmp(name, "display") == 0 && mode == NVS_READONLY && out, "open");
    calls += "open";
    if (current->sdk.open == ESP_OK) {
        *out = settings;
    }
    return current->sdk.open;
}

extern "C" void nvs_close(nvs_handle_t handle) {
    require(handle == settings, "close");
    calls += " close";
}

extern "C" esp_err_t nvs_get_u8(nvs_handle_t handle, const char* key, std::uint8_t* out) {
    require(handle == settings && key && std::strcmp(key, "brightness") == 0 && out, "read");
    calls += calls.empty() ? "read" : " read";
    if (current->sdk.read == ESP_OK) {
        *out = current->sdk.value;
    }
    return current->sdk.read;
}

extern "C" esp_err_t nvs_find_key(nvs_handle_t handle, const char* key, nvs_type_t* out) {
    require(handle == settings && key && std::strcmp(key, "brightness") == 0 && out, "probe");
    calls += " probe";
    if (current->sdk.probe == ESP_OK) {
        *out = current->sdk.type;
    }
    return current->sdk.probe;
}

int main() {
    for (const auto& test : cases) {
        current = &test;
        const char* expected_calls = "open";
        if (test.sdk.open == ESP_OK) {
            check_borrowed(test);
            expected_calls = test.sdk.read == missing ? "open read probe close" : "open read close";
        }
        require(brightness::load(fallback) == test.expected, "load");
        check_calls(expected_calls);
        preview_startup();
        check_calls(expected_calls);
        show_brightness();
        check_calls(expected_calls);
    }
}
