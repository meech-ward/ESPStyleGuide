#include "air_ble_observer.hpp"
#include "subscriber.hpp"
#include "../../Control/Ble/main/role.hpp"

#include <cassert>
#include <string_view>

namespace {
std::string_view trial;
unsigned commands{};
bool full{};
}

bool bench::try_initialize_role() { return trial != "queue"; }
bool bench::try_start_role(std::uint8_t) { return trial != "worker"; }

int esp_nimble_enable(void* host) {
    assert(host);
    assert(trial != "queue");
    if (trial == "host") return ESP_ERR_NO_MEM;
    if (trial != "timeout") ble_hs_cfg.sync_cb();
    return ESP_OK;
}

bool bench::try_command(std::string_view line) {
    assert(line == (commands % 2 ? "STOP" : "WATCH 0123abcd"));
    ++commands;
    return !full;
}

int main(int argc, char** argv) {
    assert(argc == 2);
    trial = argv[1];
    assert(!subscriber::watch("0123abcd") && !subscriber::stop());
    const auto status = subscriber::start();
    assert(subscriber::start() == ESP_ERR_INVALID_STATE);
    if (trial == "timeout") {
        assert(status == ESP_ERR_TIMEOUT);
        ble_hs_cfg.sync_cb();  // Late completion after start() returned.
    } else if (trial == "ready") {
        assert(status == ESP_OK);
        ble_hs_cfg.sync_cb();  // NimBLE re-synchronized after a reset.
    } else {
        assert(status == ESP_ERR_NO_MEM);
    }
    assert(!subscriber::watch("123"));
    assert(!subscriber::watch("0123abcz"));
    assert(!commands);
    full = true;
    assert(!subscriber::watch("0123abcd"));
    assert(!subscriber::stop());
    full = false;
    assert(subscriber::watch("0123abcd") == (trial == "ready"));
    assert(subscriber::stop() == (trial == "ready"));
    assert(commands == (trial == "ready" ? 4u : 0u));

    const auto before = subscriber::stats();
    assert(!before.notifications && !before.sequence);
    bench::observe(1, 8, 42, 3, 3456);
    const auto after = subscriber::stats();
    assert(after.subscriptions == 1 && after.notifications == 8 && after.sequence == 42);
    assert(after.drops == 3 && after.stack_left == 3456);
}
