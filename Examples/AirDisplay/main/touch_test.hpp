#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <optional>

namespace air::test {
struct Point {
    int x;
    int y;
    bool operator==(const Point&) const = default;
};

inline constexpr std::array<Point, 5> targets{{{120,120}, {120,42}, {198,120}, {120,198}, {42,120}}};
inline constexpr int radius = 28;
inline constexpr unsigned hold_ms = 800;
inline constexpr unsigned release_ms = 140;
enum class Step { center, top, right, bottom, left, hold, slide, colors, done };

struct Frame {
    Step step{};
    int progress{};
    bool retry{};
    bool colors_ok{};
    bool operator==(const Frame&) const = default;
};

constexpr Point orient(Point p, unsigned transform) {
    if (transform & 1) {
        std::swap(p.x, p.y);
    }
    if (transform & 2) {
        p.x = 239 - p.x;
    }
    if (transform & 4) {
        p.y = 239 - p.y;
    }
    return p;
}

constexpr int distance2(Point a, Point b) {
    const int dx = a.x - b.x;
    const int dy = a.y - b.y;
    return dx * dx + dy * dy;
}

// First three hits narrow the eight possible axis arrangements. Bottom,
// left, hold and slide then use only the surviving arrangement.
class Test {
public:
    [[nodiscard]] Frame frame() const { return view_; }
    [[nodiscard]] unsigned candidates() const { return candidates_; }
    [[nodiscard]] unsigned misses() const { return misses_; }
    [[nodiscard]] auto hits() const { return hits_; }
    [[nodiscard]] unsigned transform() const {
        unsigned index{};
        while (!(candidates_ & (1u << index))) {
            ++index;
        }
        return index;
    }

    // A single owner supplies monotonic time even while no finger is present.
    void update(std::optional<Point> raw, std::uint64_t now) {
        if (down_ && now - last_ >= release_ms) {
            if (tracking_) {
                miss();
            }
            down_ = false;
            tracking_ = false;
        }
        if (!raw || raw->x < 0 || raw->x >= 240 || raw->y < 0 || raw->y >= 240) {
            return;
        }
        const bool first = !down_;
        down_ = true;
        last_ = now;
        if (!first && !tracking_) {
            return;
        }
        auto p = orient(*raw, transform());
        const auto index = static_cast<unsigned>(view_.step);
        if (index < targets.size()) {
            unsigned matches{};
            for (unsigned i = 0; i < 8; ++i) {
                if ((candidates_ & (1u << i)) && distance2(orient(*raw, i), targets[index]) <= radius * radius) {
                    matches |= 1u << i;
                }
            }
            if (matches) {
                candidates_ = matches;
                hits_[index] = *raw;
                advance();
            } else {
                miss();
            }
        } else if (view_.step == Step::hold) {
            if (distance2(p, targets[0]) > radius * radius) {
                miss();
                return;
            }
            if (first) {
                since_ = now;
                tracking_ = true;
                view_.retry = false;
            }
            if (now - since_ >= hold_ms) {
                advance();
            } else {
                view_.progress = static_cast<int>((now - since_) * 10 / hold_ms);
            }
        } else if (view_.step == Step::slide) {
            if (first) {
                if (distance2(p, {52, 124}) > radius * radius) {
                    miss();
                    return;
                }
                tracking_ = true;
                view_.retry = false;
            }
            if (p.y < 88 || p.y > 160) {
                miss();
                return;
            }
            if (!first && p.x >= 177 && view_.progress >= 3) {
                advance();
            } else if (p.x < 177) {
                view_.progress = std::clamp((p.x - 52) * 10 / 136, 0, 9);
            }
        } else if (view_.step == Step::colors) {
            if (p.y >= 147 && p.y < 198 && p.x >= 37 && p.x <= 202 && (p.x < 115 || p.x >= 125)) {
                view_ = {Step::done, 0, false, p.x < 115};
            }
        } else if (p.y >= 152 && p.y < 203 && p.x >= 54 && p.x < 186) {
            *this = Test{};
            down_ = true;
            last_ = now;
        }
    }

private:
    void advance() {
        view_ = {static_cast<Step>(static_cast<int>(view_.step) + 1)};
        tracking_ = false;
    }
    void miss() {
        ++misses_;
        view_.retry = true;
        view_.progress = 0;
        tracking_ = false;
    }
    Frame view_{};
    std::array<Point, targets.size()> hits_{};
    unsigned candidates_{0xff};
    unsigned misses_{};
    bool down_{};
    bool tracking_{};
    std::uint64_t since_{};
    std::uint64_t last_{};
};
}  // namespace air::test
