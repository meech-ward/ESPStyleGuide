#pragma once

#include "service.hpp"

namespace room {

class Settings final : public Store {
public:
    [[nodiscard]] Lookup restore() override;
    [[nodiscard]] Save write(std::uint16_t ppm) override;
private:
    enum class Mount { closed, ready, recover };
    Mount mount_{Mount::closed};
    [[nodiscard]] int prepare();
};

}  // namespace room
