#pragma once

#include <coroutine>
#include <cstddef>
#include <cstdint>
#include <optional>

namespace retry {

enum class Step : std::uint8_t { idle, connect, wait, ready, exhausted, no_memory };

struct Action {
    std::uint32_t run{};
    Step step{};
    std::uint8_t attempt{};
    std::uint16_t delay_ms{};

    bool operator==(const Action&) const = default;

    [[nodiscard]] bool pending() const {
        return step == Step::connect || step == Step::wait;
    }
};

// One task owns the workflow. Each start replaces the previous run.
// Copy the requested action into the callback. An empty result means stale.
class Direct {
public:
    [[nodiscard]] Action start(std::uint32_t run);
    [[nodiscard]] std::optional<Action> complete(Action request, bool connected);
    void cancel();

private:
    Action current{};
};

class Suspended {
public:
    Suspended() = default;
    Suspended(const Suspended&) = delete;
    Suspended& operator=(const Suspended&) = delete;
    ~Suspended();

    [[nodiscard]] Action start(std::uint32_t run);
    [[nodiscard]] std::optional<Action> complete(Action request, bool connected);
    void cancel();

private:
    struct Promise;
    using Handle = std::coroutine_handle<Promise>;
    struct Job {
        using promise_type = Promise;
        Handle handle;
    };

    static Job retry(std::uint32_t run);
    Handle active{};
};

// Separate allocation probe so counting and failure injection stay out of the comparison.
void* allocate_frame(std::size_t bytes) noexcept;
void release_frame(void* frame) noexcept;

}  // namespace retry
