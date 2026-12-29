#include "main/gauge.hpp"
#include "main/touch_test.hpp"

#include <bit>
#include <cassert>
#include <cstdio>
#include <string_view>

namespace air::test {
void draw(const Frame& view, int top, Strip& output);
}

namespace {
using namespace air::test;
using air::Strip;

void run(unsigned mapping) {
    Test test;
    std::uint64_t now{};
    auto report = [&](Point p, unsigned ms) {
        // Translate screen input back to the raw sensor axes.
        auto q = orient(p, mapping & 6);
        if (mapping & 1) {
            std::swap(q.x, q.y);
        }
        now += ms;
        test.update(q, now);
    };
    report({240,120}, 200);
    report({180,180}, 200);
    assert(test.frame().retry && test.misses() == 1);
    for (auto p : targets) {
        report(p, 250);
        const auto accepted = test.frame();
        for (int i = 0; i < 10; ++i) {
            report(p, 25);
        }
        assert(test.frame() == accepted && !accepted.retry);
    }
    assert(test.frame().step == Step::hold && test.candidates() == (1u << mapping));
    report({120,120}, 250);
    report({120,120}, 80);
    test.update({}, now += 160);
    assert(test.frame().retry && test.frame().step == Step::hold);
    report({120,120}, 250);
    for (int i = 1; i <= 10; ++i) {
        report({120,120}, 80);
    }
    assert(test.frame().step == Step::slide);
    report({189,125}, 240);
    assert(test.frame().retry);
    report({52,124}, 250);
    report({106,125}, 70);
    report({181,119}, 70);
    assert(test.frame().step == Step::colors);
    report({120,171}, 200);
    assert(test.frame().step == Step::colors);
    report({mapping ? 160 : 79,171}, 200);
    assert(test.frame().step == Step::done && test.frame().colors_ok == (mapping == 0));
    report({120,180}, 200);
    assert(test.frame().step == Step::center && !test.misses());
}

void preview() {
    constexpr int w = air::width;
    std::printf("P6\n%d %d\n255\n", 3 * w, 3 * w);
    std::array<Strip, 3> strips;
    for (int j = 0; j < 9; j += 3) {
        for (int top = 0; top < w; top += air::rows) {
            for (int k = 0; k < 3; ++k) {
                draw({static_cast<Step>(j+k), 0, false, true}, top, strips[k]);
            }
            for (int y = 0; y < air::rows; ++y) {
                for (const auto& strip : strips) {
                    for (int x = 0; x < w; ++x) {
                        const int dx = x - 120, dy = top + y - 120;
                        const auto c = dx*dx + dy*dy < 14400 ? std::byteswap(strip[y*w+x]) : 0;
                        std::putchar(((c >> 11) & 31) * 255 / 31);
                        std::putchar(((c >> 5) & 63) * 255 / 63);
                        std::putchar((c & 31) * 255 / 31);
                    }
                }
            }
        }
    }
}
}  // namespace

int main(int argc, char** argv) {
    for (unsigned transform = 0; transform < 8; ++transform) {
        run(transform);
    }
    if (argc == 2 && std::string_view(argv[1]) == "--preview") {
        preview();
    } else {
        std::puts("Touch guide passed all eight axis transforms, misses, hold, slide and both color answers.");
    }
}
