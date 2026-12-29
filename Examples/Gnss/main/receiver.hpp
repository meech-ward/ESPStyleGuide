#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>

namespace gnss {

enum class State { waiting, no_fix, estimated, fix, timeout };

struct Counts {
    unsigned reports{};
    unsigned fixes{};
    unsigned repeats{};
    unsigned rejected{};
    unsigned other{};
};

// One owner feeds arbitrary UART chunks and reads status on the same monotonic clock.
class Receiver {
public:
    static constexpr std::int64_t timeout_ms = 3'000;

    explicit Receiver(std::int64_t now_ms) : last_report_ms_{now_ms} {}

    void feed(std::string_view bytes, std::int64_t now_ms);
    [[nodiscard]] State state(std::int64_t now_ms) const;
    [[nodiscard]] Counts counts() const { return counts_; }

private:
    void finish(std::string_view line, std::int64_t now_ms);

    std::array<char, 128> line_{};
    std::size_t used_{};
    std::int64_t started_ms_{};
    std::int64_t last_report_ms_;
    std::optional<unsigned> fix_second_;
    State state_ = State::waiting;
    Counts counts_{};
};

}  // namespace gnss
