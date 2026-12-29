#include "canvas.hpp"
#include "touch_test.hpp"

namespace air::test {
namespace {
using namespace art;
constexpr auto gold = color(0xFFCA64);
constexpr auto halo = color(0x443829);
constexpr auto sea = color(0x15504E);

void pill(Canvas& c, int x, int y, int w, int h, Ink ink) {
    const int r = h / 2;
    c.box(x + r, y - r, w - h, h + 1, ink);
    c.dot(x + r, y, r, ink);
    c.dot(x + w - r, y, r, ink);
}

void aim(Canvas& c, Point p, bool retry) {
    auto ink = retry ? peach : gold;
    c.dot(p.x, p.y, 30, halo);
    c.dot(p.x, p.y, 26, ink);
    c.dot(p.x, p.y, 23, background);
    c.dot(p.x, p.y, 16, ink);
    c.dot(p.x, p.y, 4, background);
}

void progress(Canvas& c, int y, int active) {
    for (int i = 0; i < 8; ++i) {
        c.dot(64 + i * 16, y, i == active ? 5 : 3, i == active ? gold : i < active ? mint : track);
    }
}
}  // namespace

void draw(const Frame& view, int top, Strip& output) {
    using namespace art;
    Canvas c{top, output};
    output.fill(background);
    // Keep the thin rim just inside the circular cutout.
    c.dot(120, 120, 115, track);
    c.dot(120, 120, 113, background);
    const int step = static_cast<int>(view.step);
    if (step < 5) {
        const bool high = view.step == Step::top;
        const bool low = view.step == Step::bottom;
        progress(c, high ? 188 : 34, step);
        c.caption(view.retry ? "TRY AGAIN" : "TAP THE DOT", high ? 97 : 56, view.retry ? peach : white, 2);
        constexpr std::array names{"CENTER", "TOP", "RIGHT", "BOTTOM", "LEFT"};
        c.caption(names[step], high ? 140 : low ? 112 : 176, secondary);
        aim(c, targets[step], view.retry);
    } else if (view.step == Step::hold) {
        progress(c, 34, step);
        c.caption(view.retry ? "HOLD AGAIN" : "HOLD THE DOT", 56, white, 2);
        aim(c, {120, 120}, false);
        for (int i = 0; i < 10; ++i) {
            c.dot(66 + 12 * i, 169, 4, i < view.progress ? mint : track);
        }
        c.caption("UNTIL FULL", 190, secondary);
    } else if (view.step == Step::slide) {
        progress(c, 34, step);
        c.caption("SLIDE RIGHT", 57, white, 2);
        pill(c, 52, 124, 136, 10, track);
        const int x = 52 + 136 * view.progress / 10;
        if (x >= 62) {
            pill(c, 52, 124, x - 52, 10, mint);
        }
        c.dot(188, 124, 21, mint);
        c.dot(188, 124, 18, background);
        for (int i = -8; i <= 8; ++i) {
            c.dot(192 - std::abs(i), 124 + i, 2, mint);
        }
        aim(c, {x, 124}, view.retry);
        c.caption(view.retry ? "TRY SLOWLY" : "FROM THE DOT", 177, secondary);
    } else if (view.step == Step::colors) {
        progress(c, 31, step);
        c.caption("COLOR CHECK", 46, white);
        c.box(39, 69, 50, 30, color(0xFF0000));
        c.box(95, 69, 50, 30, color(0x00FF00));
        c.box(151, 69, 50, 30, color(0x0000FF));
        c.caption("RED GREEN BLUE", 109, white);
        c.caption("IN THIS ORDER", 128, secondary);
        pill(c, 39, 171, 76, 40, mint);
        pill(c, 125, 171, 76, 40, peach);
        c.caption("YES     NO", 164, background);
    } else {
        const auto ink = view.colors_ok ? mint : peach;
        c.dot(120, 57, 24, sea);
        for (int i = 0; i <= 9; ++i) {
            c.dot(107 + i, 56 + i, 3, mint);
        }
        for (int i = 0; i <= 16; ++i) {
            c.dot(116 + i, 65 - i, 3, mint);
        }
        c.caption("TOUCH OK", 96, white, 3);
        c.caption(view.colors_ok ? "COLORS OK" : "CHECK COLORS", 129, ink);
        pill(c, 54, 178, 132, 38, track);
        c.caption("REPEAT", 171, white);
    }
}
}  // namespace air::test
