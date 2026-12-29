#pragma once

#include <array>
#include <cstdint>

namespace nap {
enum class Retention : std::uint8_t { cold = 0, warm = 4 };
enum class Modem : std::uint8_t { gfsk = 0, lora = 1 };

struct Trial {
    Retention retention;
    Modem before;

    [[nodiscard]] constexpr Modem expected() const {
        return retention == Retention::warm ? before : Modem::gfsk;
    }
};

inline constexpr std::array trials{
    Trial{Retention::warm, Modem::lora},
    Trial{Retention::cold, Modem::lora},
    Trial{Retention::warm, Modem::gfsk},
    Trial{Retention::cold, Modem::gfsk},
};
}  // namespace nap
