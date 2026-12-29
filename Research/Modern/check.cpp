#include "firmware/main/brightness.hpp"
#include "firmware/main/decimal.hpp"

#include <algorithm>
#include <array>
#include <atomic>
#include <ranges>
#include <functional>
#include <bit>
#include <chrono>
#include <concepts>
#include <cstdio>
#include <limits>
#include <optional>
#include <source_location>
#include <span>
#include <type_traits>
#include <utility>
#include <variant>

#ifdef ESP_PLATFORM
#include "esp_check.h"
#if __cplusplus > 202302L
#include <flat_map>
#include <numeric>

// Exercise the installed library in the chip's default C++26 mode.
static_assert(std::saturate_cast<std::uint8_t>(256) == 255);
static_assert(std::add_sat<std::uint8_t>(250, 10) == 255);
static_assert(std::same_as<std::flat_map<int, unsigned>::mapped_type, unsigned>);
#endif
using Status = esp_err_t;
constexpr Status failure = ESP_ERR_INVALID_ARG;

// Compile-only negative example. ESP_RETURN_ON_ERROR returns a plain int.
// Logging itself is not constexpr, so the assertions below isolate conversion.
[[maybe_unused]] std::expected<int, Status> wrong_macro(Status rc) {
    ESP_RETURN_ON_ERROR(rc, "probe", "example failure");
    return 42;
}
#else
using Status = int;
constexpr Status failure = 0x102;
#endif

using Count = std::expected<int, Status>;
using Saved = std::expected<std::optional<std::uint8_t>, Status>;
constexpr Count wrong() { return failure; }
constexpr Count correct() { return std::unexpected(failure); }
constexpr Saved wrong_lookup() { return failure; }
static_assert(wrong().has_value() && *wrong() == failure);
static_assert(!correct() && correct().error() == failure);
static_assert(wrong_lookup().has_value() && wrong_lookup()->has_value());
static_assert(**wrong_lookup() == static_cast<std::uint8_t>(failure));

#ifdef ESP_PLATFORM
// These named symbols are measured in check.o, never linked into firmware.
extern "C" {
unsigned char bytes_status[sizeof(Status)];
unsigned char bytes_optional_u8[sizeof(std::optional<std::uint8_t>)];
unsigned char bytes_expected_u8[sizeof(std::expected<std::uint8_t, Status>)];
unsigned char bytes_expected_optional_u8[sizeof(Saved)];
unsigned char bytes_expected_void[sizeof(std::expected<void, Status>)];
unsigned char bytes_expected_byte_error[sizeof(std::expected<std::uint8_t, std::uint8_t>)];
}
#endif

using namespace std::chrono_literals;
enum class Channel : std::uint8_t { air, water };
struct Sample {
    Channel channel;
    std::uint16_t millivolts;
    std::chrono::milliseconds age;
    constexpr bool operator==(const Sample&) const = default;
};

[[nodiscard]] constexpr std::optional<Sample>
fresh_snapshot(std::span<const Sample> samples, Channel channel) {
    const auto found = std::ranges::find(samples, channel, &Sample::channel);
    if (found == samples.end() || found->age > 250ms) return std::nullopt;
    return *found;  // Return a snapshot. The span belongs to the caller.
}

// One entry per channel.
constexpr std::array snapshots{
    Sample{.channel = Channel::air, .millivolts = 0, .age = 50ms},
    Sample{.channel = Channel::water, .millivolts = 3100, .age = 500ms},
};
static_assert(fresh_snapshot(snapshots, Channel::air) == snapshots[0]);
static_assert(!fresh_snapshot(snapshots, Channel::water));
static_assert(!fresh_snapshot({}, Channel::air));
static_assert(std::optional<int>{}.or_else([] { return std::optional{42}; }) == 42);
static_assert(fresh_snapshot(snapshots, Channel::air)
    .transform([](const Sample& s) { return s.millivolts; }).value_or(99) == 0);

enum class Fault { stale, broken };
using Reply = std::variant<Sample, Fault>;
constexpr auto visit_sample = [](const auto& value) {
    if constexpr (std::same_as<std::remove_cvref_t<decltype(value)>, Sample>) {
        return value.millivolts == 0;
    } else {
        return false;
    }
};
static_assert(std::visit(visit_sample, Reply{snapshots[0]}));
static_assert(!std::visit(visit_sample, Reply{Fault::broken}));

[[nodiscard]] constexpr std::expected<void, Fault> check_age(Sample sample) {
    if (sample.age > 250ms) return std::unexpected(Fault::stale);
    return {};
}
static_assert(check_age(snapshots[0]).has_value());
static_assert(check_age(snapshots[1]).transform_error([](Fault) { return 17; }).error() == 17);
static_assert(std::to_underlying(Channel::water) == 1);
static_assert(std::byteswap(std::uint16_t{0x1234}) == 0x3412);
static_assert(std::in_range<std::uint8_t>(255) && !std::in_range<std::uint8_t>(256));
static_assert(std::source_location::current().line() > 0);

static_assert(std::ranges::is_sorted(snapshots, {}, &Sample::channel));
static_assert(std::ranges::adjacent_find(snapshots, {}, &Sample::channel) == snapshots.end());
static_assert(std::is_trivially_copyable_v<Sample>);

#ifdef ESP_PLATFORM
// These probes target the ESP compiler/library. The host has a different STL.
static_assert(std::atomic<std::uint32_t>::is_always_lock_free);
static_assert(!std::atomic<std::uint64_t>::is_always_lock_free);
static_assert(std::ranges::contains(snapshots, Channel::air, &Sample::channel));
static_assert(std::ranges::fold_left(std::array{1, 2, 3}, 0, std::plus{}) == 6);
static_assert(std::ranges::size(std::views::zip(snapshots, std::array{0})) == 1);
static_assert(std::ranges::size(snapshots | std::views::slide(2)) == 1);
static_assert(std::ranges::size(snapshots | std::views::enumerate) == 2);
static_assert(std::ranges::size(snapshots | std::views::chunk(1)) == 2);
#endif

#ifdef HOST_CHECK
int main() {
    using namespace percentage;
    struct Case {
        std::string_view field;
        Error error;
        Level level = 0;
    };
    constexpr Case cases[] = {
        {"0", Error::ok, 0}, {"1", Error::ok, 3}, {"50", Error::ok, 128},
        {"100", Error::ok, 255}, {"099", Error::ok, 252}, {"101", Error::out_of_range},
        {"4294967296", Error::out_of_range}, {"-1", Error::malformed}, {" 1", Error::malformed},
        {"+5", Error::malformed}, {"2x", Error::malformed}, {"", Error::malformed},
        {std::string_view{"3\0", 2}, Error::malformed},
    };
    for (const auto& test : cases) {
        Level level{17};
        const auto status = with_status(test.field, level);
        const auto direct = with_direct(test.field);
        const auto guard = with_guard(test.field);
        const auto chain = with_chain(test.field);
        if (status != test.error || direct != guard || guard != chain) {
            return 1;
        }
        if (test.error == Error::ok) {
            if (!guard || *guard != test.level || level != test.level) return 2;
        } else if (guard || guard.error() != test.error || level != 17) return 3;
    }
    for (const auto value : {0u, 9u, 10u, 42u, 65535u, std::numeric_limits<unsigned>::max()}) {
        decimal::Buffer a{}, b{}, c{};
        const int length = decimal::chars(value, a);
        if (length <= 0 || decimal::print(value, b) != length || decimal::format(value, c) != length) return 4;
        if (std::string_view(a) != b || std::string_view(a) != c) return 5;
    }
    std::puts("13 parser cases and 6 formatting cases agree. Compile-time checks passed.");
}
#endif
