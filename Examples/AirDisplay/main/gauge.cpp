#include "canvas.hpp"
#include <cstdio>

namespace air {
using namespace art;

const char* label(State state) {
    switch (state) {
        case State::setup: return "SET SOURCE";
        case State::waiting: return "WAITING";
#ifdef AIR_DEMO
        case State::live: return "DEMO";
#else
        case State::live: return "LIVE";
#endif
        case State::stale: return "STALE";
        case State::offline: return "OFFLINE";
        case State::invalid: return "BAD DATA";
        case State::sensor: return "SENSOR";
    }
    return "UNKNOWN";
}

void draw(const View& view, int top, Strip& output) {
    Canvas c{top, output};
    output.fill(background);
    const auto index = static_cast<int>(view.page);
    constexpr std::array titles{"CO2", "TEMPERATURE", "HUMIDITY"};
    constexpr std::array units{"PPM", "DEG C", "% RH"};
    constexpr std::array palette{mint, peach, sky};
    const bool live = view.state == State::live;
    const auto ink = live ? palette[index] : secondary;
    int level = -1;
    char value[12] = "--";
    if (view.sample) {
        const auto& s = *view.sample;
        if (view.page == Page::co2) {
            std::snprintf(value, sizeof(value), "%u", s.ppm);
            level = static_cast<int>(s.ppm) * 48 / 2000;
        } else {
            const bool temperature = view.page == Page::temperature;
            const int milli = temperature ? s.temp_mc : static_cast<int>(s.rh_milli);
            const int tenth = (std::abs(milli) + 50) / 100;
            std::snprintf(value, sizeof(value), "%s%d.%d", milli < 0 && tenth ? "-" : "", tenth / 10, tenth % 10);
            level = temperature ? (milli + 10'000) * 48 / 50'000 : milli * 48 / 100'000;
        }
        level = std::clamp(level, 0, 48);
    }
    for (int i = 0; i <= 48; ++i) {
        const auto p = positions[i];
        if (p.y + 5 >= top && p.y - 5 < top + rows) {
            c.dot(p.x, p.y, i == level ? 5 : 2, i <= level ? ink : track);
        }
    }
    c.caption(titles[index], 40, ink);
    c.number(value, live ? white : secondary);
    c.caption(units[index], 139, secondary);
    char status[24];
    if (view.sample) {
        if (view.age_s < 60) {
            std::snprintf(status, sizeof(status), "%s %uS", label(view.state), view.age_s);
        } else if (view.age_s < 3600) {
            std::snprintf(status, sizeof(status), "%s %uM", label(view.state), view.age_s / 60);
        } else {
            std::snprintf(status, sizeof(status), "%s %uH", label(view.state), view.age_s / 3600);
        }
    } else {
        std::snprintf(status, sizeof(status), "%s", label(view.state));
    }
    c.caption(status, 174, live ? ink : warn);
    for (int i = 0; i < 3; ++i) {
        c.dot(104 + 16 * i, 209, i == index ? 4 : 3, i == index ? palette[index] : track);
    }
}

}  // namespace air
