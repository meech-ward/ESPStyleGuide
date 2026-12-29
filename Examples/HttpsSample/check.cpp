#include "main/protocol.hpp"

#include <cassert>
#include <cstdio>

int main() {
    using namespace telemetry;
    assert(clock_seconds("CLOCK 1780000000") == 1'780'000'000);
    for (auto bad : {"", "TIME 1780000000", "CLOCK 1680000000", "CLOCK 4294967296", "CLOCK +780000000",
                     "CLOCK 1780000000 ", "CLOCK 178000000x", "CLOCK 17800000000"}) {
        assert(!clock_seconds(bad));
    }
    assert(response(200, 1, false));
    assert(response(200, 16, false));
    for (auto n : {-1LL, 0LL, 17LL, 128LL, 9'000'000'000LL}) {
        assert(response(200, n, false) == std::unexpected(Failure::size));
    }
    assert(response(200, 8, true) == std::unexpected(Failure::size));
    assert(response(503, 5, false) == std::unexpected(Failure::busy));
    for (auto code : {0, 100, 204, 302, 400, 404, 500}) {
        assert(response(code, 8, false) == std::unexpected(Failure::status));
    }
    for (auto error : {Failure::busy, Failure::timeout}) {
        assert(retry(error, 1));
        assert(!retry(error, 2));
    }
    for (auto error : {Failure::setup, Failure::open, Failure::certificate, Failure::write, Failure::headers,
                       Failure::size, Failure::status, Failure::reply}) {
        assert(!retry(error, 1));
    }
    std::puts("HTTPS policy passed. Clock, response length, status, retry and verification refusal.");
}
