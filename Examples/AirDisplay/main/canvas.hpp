#pragma once

#include "gauge.hpp"
#include <bit>
#include <cstdlib>

namespace air::art {
using Ink = std::uint16_t;

// RGB565 in the byte order sent over SPI.
constexpr Ink color(unsigned rgb) {
    return std::byteswap(static_cast<Ink>(((rgb >> 8) & 0xf800) |
                                           ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 31)));
}
inline constexpr auto background = color(0x071923);
inline constexpr auto track = color(0x23414F);
inline constexpr auto white = color(0xF0F7F0);
inline constexpr auto secondary = color(0x9AB9C6);
inline constexpr auto warn = color(0xFFBA66);
inline constexpr auto mint = color(0x6FF0C4);
inline constexpr auto peach = color(0xFF9978);
inline constexpr auto sky = color(0x75CBFF);

struct Point { int x, y; };

// 49 dots span 270 degrees. Generate the arc once at compile time.
inline constexpr auto positions = [] {
    std::array<Point, 49> points{};
    double x = -75.66, y = 75.66;
    for (auto& p : points) {
        p = {static_cast<int>(120 + x), static_cast<int>(120 + y)};
        const auto previous = x;
        x = x * 0.99518473 - y * 0.09801714;
        y = previous * 0.09801714 + y * 0.99518473;
    }
    return points;
}();

// Five columns per glyph, low bit at the top of the seven-row cap height.
constexpr std::uint8_t letters[][5] = {
    {126,9,9,9,126}, {127,73,73,73,54}, {62,65,65,65,34}, {127,65,65,34,28},
    {127,73,73,73,65}, {127,9,9,9,1}, {62,65,73,73,122}, {127,8,8,8,127},
    {65,65,127,65,65}, {32,64,65,63,1}, {127,8,20,34,65}, {127,64,64,64,64},
    {127,2,12,2,127}, {127,4,8,16,127}, {62,65,65,65,62}, {127,9,9,9,6},
    {62,65,81,33,94}, {127,9,25,41,70}, {38,73,73,73,50}, {1,1,127,1,1},
    {63,64,64,64,63}, {31,32,64,32,31}, {127,32,24,32,127}, {99,20,8,20,99},
    {3,4,120,4,3}, {97,81,73,69,67},
    {62,65,65,65,62}, {0,66,127,64,0}, {98,81,73,73,70}, {34,65,73,73,54},
    {24,20,18,127,16}, {39,69,69,69,57}, {62,73,73,73,50}, {1,113,9,5,3},
    {54,73,73,73,54}, {38,73,73,73,62},
    {99,19,8,100,99}, {0,0,0,0,0}
};

struct Canvas {
    int top;
    Strip& pixels;

    void box(int x, int y, int w, int h, Ink ink) {
        const int left = std::max(0, x);
        const int right = std::min(width, x + w);
        if (left >= right) {
            return;
        }
        for (int line = std::max(y, top); line < std::min(top + rows, y + h); ++line) {
            std::fill_n(pixels.begin() + (line - top) * width + left, right - left, ink);
        }
    }

    void dot(int x, int y, int radius, Ink ink) {
        for (int dy = -radius; dy <= radius; ++dy) {
            int n = radius;
            while (n * n + dy * dy > radius * radius + radius / 2) {
                --n;
            }
            box(x - n, y + dy, 2 * n + 1, 1, ink);
        }
    }

    void caption(std::string_view s, int y, Ink ink, int scale = 2) {
        if (y >= top + rows || y + scale * 7 <= top) {
            return;
        }
        int x = (width - (static_cast<int>(s.size()) * 6 - 1) * scale) / 2;
        for (char ch : s) {
            const int glyph = ch >= 'A' && ch <= 'Z' ? ch - 'A' :
                              ch >= '0' && ch <= '9' ? 26 + ch - '0' : ch == '%' ? 36 : 37;
            for (auto col : letters[glyph]) {
                for (int bit = 0; bit < 7; ++bit) {
                    if (col & (1 << bit)) {
                        box(x, y + bit * scale, scale, scale, ink);
                    }
                }
                x += scale;
            }
            x += scale;
        }
    }

    void path(int x, std::initializer_list<Point> points, Ink ink) {
        auto previous = *points.begin();
        for (auto p : points) {
            const int dx = p.x - previous.x;
            const int dy = p.y - previous.y;
            const int steps = std::max(std::abs(dx), std::abs(dy));
            if (std::min(previous.y, p.y) + 70 < top + rows && std::max(previous.y, p.y) + 76 >= top) {
                for (int i = 1; i <= steps; ++i) {
                    dot(x + previous.x + i * dx / steps, 73 + previous.y + i * dy / steps, 3, ink);
                }
            }
            previous = p;
        }
    }

    void digit(int x, char ch, Ink ink) {
        switch (ch) {
            case '0': path(x, {{12,0},{18,1},{23,6},{24,12},{24,36},{23,42},{18,47},{12,48},
                               {6,47},{1,42},{0,36},{0,12},{1,6},{6,1},{12,0}}, ink); break;
            case '1': path(x, {{1,8},{12,0},{12,48}}, ink); break;
            case '2': path(x, {{0,8},{3,3},{10,0},{16,0},{22,4},{24,10},{23,16},{19,22},
                               {1,42},{0,48},{24,48}}, ink); break;
            case '3': path(x, {{0,4},{8,0},{16,0},{22,4},{24,10},{23,18},{17,23},{9,23},
                               {17,23},{23,28},{24,37},{22,43},{15,48},{8,48},{0,44}}, ink); break;
            case '4': path(x, {{18,48},{18,0},{0,30},{0,33},{25,33}}, ink); break;
            case '5': path(x, {{23,0},{3,0},{1,21},{10,19},{17,20},{23,25},{24,33},{23,41},
                               {17,47},{10,48},{4,47},{0,44}}, ink); break;
            case '6': path(x, {{21,1},{13,0},{6,4},{1,14},{0,32},{1,41},{7,47},{15,48},
                               {22,44},{24,36},{23,27},{17,21},{9,20},{1,25}}, ink); break;
            case '7': path(x, {{0,0},{24,0},{6,48}}, ink); break;
            case '8': path(x, {{12,23},{4,20},{1,13},{2,5},{8,0},{16,0},{22,5},{23,13},
                               {20,20},{12,23},{3,27},{0,35},{2,43},{8,48},{16,48},{22,43},
                               {24,35},{21,27},{12,23}}, ink); break;
            case '9': path(x, {{3,47},{11,48},{18,44},{23,34},{24,16},{23,7},{17,1},
                               {9,0},{2,4},{0,12},{1,21},{7,27},{15,28},{23,23}}, ink); break;
            case '-': path(x, {{0,24},{16,24}}, ink); break;
            case '.': dot(x, 120, 4, ink); break;
        }
    }

    void number(std::string_view text, Ink ink) {
        if (top > 124 || top + rows <= 70) {
            return;
        }
        const auto advance = [](char c) { return c == '.' ? 15 : c == '-' ? 29 : c == '1' ? 25 : 38; };
        int span = 0;
        for (char c : text) {
            span += advance(c);
        }
        int x = (width - span) / 2 + 7;
        for (char c : text) {
            digit(x, c, ink);
            x += advance(c);
        }
    }
};

}  // namespace air::art
