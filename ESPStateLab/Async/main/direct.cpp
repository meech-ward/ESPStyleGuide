#include "retry.hpp"

namespace retry {

Action Direct::start(std::uint32_t run) {
    current = {run, Step::connect, 1};
    return current;
}

std::optional<Action> Direct::complete(Action request, bool connected) {
    if (!current.pending() || request != current) {
        return std::nullopt;
    }

    const auto [run, step, attempt, delay] = current;
    if (step == Step::wait) {
        current = {run, Step::connect, static_cast<std::uint8_t>(attempt + 1)};
    } else if (connected) {
        current = {run, Step::ready, attempt};
    } else if (attempt == 3) {
        current = {run, Step::exhausted, attempt};
    } else {
        current = {run, Step::wait, attempt, static_cast<std::uint16_t>(250 * attempt)};
    }
    return current;
}

void Direct::cancel() {
    current = {};
}

}  // namespace retry
