#include "main/plan.hpp"

#include <array>
#include <cstdint>
#include <string_view>

using namespace wake;

constexpr bool commands() {
    const auto normal = parse("RUN 00000001");
    const auto reverse = parse("REVERSE 000000ff");
    if (!reverse || !reverse->reverse || reverse->damage || reverse->id != 255) {
        return false;
    }
    const auto damage = parse("DAMAGE ffffffff");
    if (!normal || normal->id != 1 || normal->damage || !damage || !damage->damage ||
        damage->id != UINT32_MAX) {
        return false;
    }
    for (std::string_view invalid : {"", "RUN", "RUN 00000000", "RUN +0000001", "RUN ABCDEF12",
                                     "RUN fffffff", "RUN aaaaaaaa ", "DAMAGE 0000000z", "SHOW"}) {
        if (parse(invalid)) {
            return false;
        }
    }
    return true;
}

constexpr bool checkpoints() {
    for (auto id : std::array<std::uint32_t, 3>{1, 0x57414b31, UINT32_MAX}) {
        for (std::uint32_t i = 0; i < deep_us.size(); ++i) {
            const auto current = arm(id, i);
            if (!current.valid()) {
                return false;
            }
            for (unsigned bit = 0; bit < 32; ++bit) {
                const auto mask = std::uint32_t{1} << bit;
                if (Pending{id ^ mask, i, current.guard}.valid() ||
                    Pending{id, i ^ mask, current.guard}.valid() ||
                    Pending{id, i, current.guard ^ mask}.valid()) {
                    return false;
                }
            }
        }
    }
    return !arm(0, 0).valid() && !arm(1, deep_us.size()).valid() && !arm(1, UINT32_MAX).valid();
}

static_assert(commands());
static_assert(checkpoints());
int main() {}
