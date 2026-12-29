#pragma once

#include <cstddef>

namespace retry {

struct Stats {
    std::size_t bytes{};
    unsigned allocated{};
    unsigned freed{};
    unsigned peak{};
};

extern Stats frames;
[[nodiscard]] bool check_lifetimes();

}  // namespace retry
