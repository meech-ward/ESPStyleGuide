#include "device.hpp"
#include <outbound.hpp>

#include <driver/gpio.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>

namespace light {
namespace {
constexpr auto led = GPIO_NUM_15;
Controller light;
unsigned web_session{};
#if CONFIG_LIGHT_EXPERIMENT
Timing timing;
#endif
portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;

// Expire and commit at one decision time. If an old lit command expired,
// issue OFF even when a new ON arrives in the same turn. A pair of writes
// does not guarantee a visible dark interval.
class Access {
public:
    Access() {
        portENTER_CRITICAL(&lock);
        us = esp_timer_get_time();
        time = Time{us / 1000};
        const auto before = light.state();
        on_ = before.percent() != 0;
        light.expire(time);
        if (before.command && !light.state().command) {
#if CONFIG_LIGHT_EXPERIMENT
            ++(on_ ? timing.expired_on : timing.expired_zero);
#endif
            apply();
        }
    }

    ~Access() {
        apply();
        portEXIT_CRITICAL(&lock);
    }
    Access(const Access&) = delete;
    Access& operator=(const Access&) = delete;

    Time time;
    std::int64_t us;

private:
    bool on_;

    void apply() {
        const bool on = light.state().percent() != 0;
        if (on != on_) {
            ESP_ERROR_CHECK(gpio_set_level(led, !on));
            on_ = on;
#if CONFIG_LIGHT_EXPERIMENT
            timing.edge(on, esp_timer_get_time());
#endif
        }
    }
};

}  // namespace

void offline() {
    const Access access;
    if (web_session) {
#if CONFIG_LIGHT_EXPERIMENT
        const auto s = light.state();
        timing.web_cutoffs += s.owner.source == Source::web && s.percent() != 0;
#endif
        light.disconnect({Source::web, web_session});
        web_session = 0;
    }
}

Time now() { return Time{esp_timer_get_time() / 1000}; }

bool connect(Peer peer) {
    const Access access;
    if (peer.source == Source::web && !outbound::current(peer.session)) {
        return false;
    }
    const auto accepted = light.connect(peer);
    if (accepted && peer.source == Source::web) {
        web_session = peer.session;
    }
    return accepted;
}

void disconnect(Peer peer) {
    const Access access;
    light.disconnect(peer);
    if (peer.source == Source::web && web_session == peer.session) {
        web_session = 0;
    }
}

std::expected<void, control::Rejection> set(Peer peer, control::Request input, Time received) {
    const Access access;
    if (peer.source == Source::web && !outbound::current(peer.session)) {
        return std::unexpected(control::Rejection::old_connection);
    }
    const auto applied = light.set(peer, input, received, access.time);
#if CONFIG_LIGHT_EXPERIMENT
    if (applied && peer.source == Source::ble) {
        timing.accepted(peer, input.sequence, access.us);
    }
#endif
    return applied;
}

Observation observe() {
    // The timer owns expiry between commands. This read must observe state
    // and the actual output at the same point, even at the 250 ms boundary.
    portENTER_CRITICAL(&lock);
    const Observation observation{light.state(), gpio_get_level(led) == 0};
    portEXIT_CRITICAL(&lock);
    return observation;
}

void initialize_output() {
    ESP_ERROR_CHECK(gpio_set_level(led, 1));
    ESP_ERROR_CHECK(gpio_set_direction(led, GPIO_MODE_INPUT_OUTPUT));
}

void tick() {
    const Access access;
#if CONFIG_LIGHT_EXPERIMENT
    timing.tick(access.us);
#endif
}

#if CONFIG_LIGHT_EXPERIMENT
Timing counters() {
    portENTER_CRITICAL(&lock);
    const auto copy = timing;
    portEXIT_CRITICAL(&lock);
    return copy;
}
#endif
}  // namespace light
