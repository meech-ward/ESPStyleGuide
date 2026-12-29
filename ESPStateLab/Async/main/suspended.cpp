#include "retry.hpp"

#include <cstdlib>

namespace retry {

struct Suspended::Promise {
    Action current{};
    bool connected{};

    static void* operator new(std::size_t bytes) noexcept { return allocate_frame(bytes); }
    static void operator delete(void* frame) noexcept { release_frame(frame); }
    static Job get_return_object_on_allocation_failure() noexcept { return {}; }
    Job get_return_object() { return {Handle::from_promise(*this)}; }

    std::suspend_never initial_suspend() noexcept { return {}; }
    std::suspend_always final_suspend() noexcept { return {}; }
    void unhandled_exception() { std::abort(); }
    void return_value(Action result) { current = result; }

    struct Reply {
        bool& connected;

        bool await_ready() const noexcept { return false; }
        void await_suspend(Handle) const noexcept {}
        bool await_resume() const noexcept { return connected; }
    };

    Reply yield_value(Action request) {
        current = request;
        return {connected};
    }
};

Suspended::Job Suspended::retry(std::uint32_t run) {
    for (std::uint8_t attempt = 1; attempt <= 3; ++attempt) {
        if (co_yield Action{run, Step::connect, attempt}) {
            co_return Action{run, Step::ready, attempt};
        }
        if (attempt < 3) {
            co_yield Action{run, Step::wait, attempt, static_cast<std::uint16_t>(250 * attempt)};
        }
    }
    co_return Action{run, Step::exhausted, 3};
}

Action Suspended::start(std::uint32_t run) {
    cancel();
    active = retry(run).handle;
    return active ? active.promise().current : Action{run, Step::no_memory};
}

std::optional<Action> Suspended::complete(Action request, bool connected) {
    if (!active || request != active.promise().current) {
        return std::nullopt;
    }
    active.promise().connected = connected;
    active.resume();
    const auto result = active.promise().current;
    if (active.done()) {
        cancel();
    }
    return result;
}

void Suspended::cancel() {
    if (active) {
        active.destroy();
        active = {};
    }
}

Suspended::~Suspended() {
    cancel();
}

}  // namespace retry
