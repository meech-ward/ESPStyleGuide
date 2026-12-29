#pragma once

#include <algorithm>
#include <cstdint>
#include <expected>
#include <optional>

namespace air {

enum class State { setup, waiting, live, stale, offline, invalid, sensor };

struct Sample {
    std::uint64_t boot;
    unsigned sequence;
    unsigned ppm;
    int temp_mc;
    unsigned rh_milli;

    bool operator==(const Sample&) const = default;
};

struct Report {
    std::optional<Sample> sample;
    std::uint64_t age_ms;
    int error;
};

struct Snapshot {
    std::optional<Sample> sample;
    State status{State::setup};
    std::uint64_t since_ms{};
    std::uint64_t initial_age_ms{};

    [[nodiscard]] std::uint64_t age(std::uint64_t now_ms) const {
        constexpr std::uint64_t day = 86'400'000;
        const auto elapsed = now_ms - std::min(now_ms, since_ms);
        return std::min(day, std::min(day, initial_age_ms) + std::min(day, elapsed));
    }

    [[nodiscard]] State state(std::uint64_t now_ms) const {
        return status == State::live && age(now_ms) >= 12'000 ? State::stale : status;
    }

    void update(const std::expected<Report, State>& result, std::uint64_t requested_ms) {
        if (!result) {
            status = result.error();
            return;
        }
        if (!result->sample) {
            // A valid EMPTY is authoritative, even if a rebooted sensor failed.
            *this = Snapshot{.sample = {}, .status = result->error ? State::sensor : State::waiting,
                             .since_ms = requested_ms};
            return;
        }
        const auto& incoming = *result->sample;
        status = result->error ? State::sensor : State::live;
        if (sample && incoming.boot == sample->boot && incoming.sequence <= sample->sequence) {
            if (incoming != *sample) {
                status = State::invalid;
                return;
            }
            // Polling the same sample can increase its age, never refresh it.
            initial_age_ms = std::max(age(requested_ms), result->age_ms);
        } else {
            initial_age_ms = result->age_ms;
        }
        since_ms = requested_ms;
        sample = incoming;
    }
};

}  // namespace air
