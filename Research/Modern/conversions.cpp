// Keep the success and failure constructors distinct at a status-returning C boundary.
#include <concepts>
#include <cstdint>
#include <expected>
#include <optional>

namespace {
using Byte = std::uint8_t;
enum class Source : Byte { saved, fallback };
struct Aggregate {
    Byte value;
    Source source;
};
struct Level {
    Byte value;
    Source source;
    explicit constexpr Level(Byte v, Source s) : value{v}, source{s} {}
};

constexpr int failure = 0x1103;
constexpr std::expected<std::optional<Byte>, int> bare = failure;
static_assert(bare && **bare == 3);
using Result = std::expected<Aggregate, int>;
static_assert(!std::convertible_to<int, Result>);
constexpr Result direct{failure};
static_assert(direct && direct->value == 3 && direct->source == Source::saved);

using Checked = std::expected<Level, int>;
static_assert(!std::constructible_from<Checked, int>);
static_assert(!std::default_initializable<Checked>);
static_assert(std::constructible_from<Checked, Level>);
constexpr Checked rejected = std::unexpected(failure);
static_assert(!rejected && rejected.error() == failure);
}  // namespace
