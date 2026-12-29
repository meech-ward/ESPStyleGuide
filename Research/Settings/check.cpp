// Extend the read-only stand-ins from ESPStorageLab for this writer.
#include <nvs.h>
constexpr esp_err_t ESP_ERR_INVALID_ARG = 0x102;
constexpr esp_err_t ESP_ERR_NVS_REMOVE_FAILED = 0x1108;
extern "C" esp_err_t nvs_set_u8(nvs_handle_t, const char*, std::uint8_t);
extern "C" esp_err_t nvs_commit(nvs_handle_t);

#include "main/panel.hpp"

#include <cstdio>
#include <cstdlib>
#include <string_view>

namespace {

using brightness::Level;
using brightness::Source;

enum class Failure { none, open, setter, commit };
Failure failure{};
unsigned opens{}, sets{}, commits{}, closes{};
int written = -1;

void require(bool ok) {
    if (!ok) {
        std::abort();
    }
}

void check_failure(Failure stage, esp_err_t error, bool uncertain) {
    failure = stage;
    opens = sets = commits = closes = 0;
    Panel panel{Level{25, Source::saved}};
    require(panel.change(0) == std::unexpected(error));
    require(panel.applied() == Level{25, Source::saved} && panel.uncertain() == uncertain);
    require(opens == 1 && sets == unsigned(stage != Failure::open));
    require(commits == unsigned(stage == Failure::commit) && closes == sets);

    // A subsequent edit can proceed after a rejected open. A potentially
    // changed partition must be reconciled before this owner accepts edits.
    failure = Failure::none;
    if (uncertain) {
        require(panel.change(42) == std::unexpected(ESP_ERR_INVALID_STATE));
        require(opens == 1 && panel.uncertain() && panel.applied().value == 25);
    } else {
        require(panel.change(42).has_value());
        require(opens == 2 && panel.applied() == Level{42, Source::saved});
    }
}

}  // namespace

extern "C" esp_err_t nvs_open(const char* name, nvs_open_mode_t mode, nvs_handle_t* out) {
    require(std::string_view{name} == "display" && mode == NVS_READWRITE && out);
    ++opens;
    if (failure == Failure::open) {
        return ESP_ERR_NVS_NOT_INITIALIZED;
    }
    *out = 7;
    return ESP_OK;
}

extern "C" esp_err_t nvs_set_u8(nvs_handle_t handle, const char* key, std::uint8_t value) {
    require(handle == 7 && std::string_view{key} == "brightness");
    ++sets;
    written = value;
    return failure == Failure::setter ? ESP_ERR_NVS_REMOVE_FAILED : ESP_OK;
}

extern "C" esp_err_t nvs_commit(nvs_handle_t handle) {
    require(handle == 7 && commits < sets);
    ++commits;
    return failure == Failure::commit ? ESP_FAIL : ESP_OK;
}

extern "C" void nvs_close(nvs_handle_t handle) {
    require(handle == 7 && closes < sets);
    ++closes;
}

int main() {
    Panel panel{Level{64, Source::fallback}};
    for (int invalid : {-1, 256}) {
        require(panel.change(invalid) == std::unexpected(ESP_ERR_INVALID_ARG));
        require(panel.applied() == Level{64, Source::fallback} && !panel.uncertain() && !opens);
    }
    for (int value : {64, 0, 255}) {
        require(panel.change(value).has_value() && !panel.uncertain());
        require(panel.applied() == Level{static_cast<std::uint8_t>(value), Source::saved});
        require(written == value && opens == sets && commits == sets && closes == sets);
    }
    check_failure(Failure::open, ESP_ERR_NVS_NOT_INITIALIZED, false);
    check_failure(Failure::setter, ESP_ERR_NVS_REMOVE_FAILED, true);
    check_failure(Failure::commit, ESP_FAIL, true);
    std::puts("Writer passed range, saved default, zero, maximum, open, set, commit and retry checks.");
}
