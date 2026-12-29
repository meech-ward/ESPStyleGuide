#pragma once

#include "controls.hpp"

namespace display {
[[nodiscard]] Snapshot read();

#if defined(DIRECT)
[[nodiscard]] Result change(Edit edit);
#else
[[nodiscard]] bool offer(Request request);
[[nodiscard]] std::optional<Completion> step();
#endif
}  // namespace display
