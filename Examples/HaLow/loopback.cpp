// Both endpoints stay on the host. Use a fixed deadline across malformed and late replies.
#include <arpa/inet.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <span>

namespace {
using namespace std::chrono_literals;
using Clock = std::chrono::steady_clock;
using Packet = std::array<std::uint8_t, 8>;

void require(bool ok, std::source_location where = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "Loopback check failed at line %u\n", where.line());
        std::exit(1);
    }
}

constexpr Packet request(std::uint32_t run, std::uint32_t number) {
    Packet bytes{};
    for (int i = 0; i < 4; ++i) {
        bytes[i] = run >> (24 - i * 8);
        bytes[i + 4] = number >> (24 - i * 8);
    }
    return bytes;
}
static_assert(request(0x01020304, 0x05060708) == Packet{1, 2, 3, 4, 5, 6, 7, 8});

int endpoint(sockaddr_in& address) {
    const int fd = socket(AF_INET, SOCK_DGRAM, 0);
    require(fd >= 0);
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    socklen_t size = sizeof(address);
    require(bind(fd, reinterpret_cast<sockaddr*>(&address), size) == 0);
    require(getsockname(fd, reinterpret_cast<sockaddr*>(&address), &size) == 0);
    return fd;
}

void transmit(int fd, std::span<const std::uint8_t> bytes) {
    require(send(fd, bytes.data(), bytes.size(), 0) == std::ssize(bytes));
}

bool received(int fd, const Packet& expected, Clock::time_point deadline) {
    while (true) {
        const auto remaining = std::chrono::ceil<std::chrono::milliseconds>(deadline - Clock::now());
        if (remaining <= 0ms) {
            return false;
        }
        pollfd socket{fd, POLLIN, 0};
        const int ready = poll(&socket, 1, static_cast<int>(remaining.count()));
        require(ready >= 0);
        if (!ready) {
            return false;
        }
        // One extra byte distinguishes an oversized datagram with a valid prefix.
        std::array<std::uint8_t, Packet{}.size() + 1> data{};
        const auto count = recv(fd, data.data(), data.size(), MSG_DONTWAIT);
        require(count >= 0);
        if (Clock::now() < deadline && count == std::ssize(expected) &&
            std::equal(expected.begin(), expected.end(), data.begin())) {
            return true;
        }
    }
}
} // namespace

int main() {
    sockaddr_in station{}, access_point{};
    const int sender = endpoint(station);
    const int peer = endpoint(access_point);
    require(connect(sender, reinterpret_cast<sockaddr*>(&access_point), sizeof(access_point)) == 0);
    require(connect(peer, reinterpret_cast<sockaddr*>(&station), sizeof(station)) == 0);

    constexpr std::uint32_t run = 17;
    constexpr int total = 5;
    int replies = 0;
    for (int n = 1; n <= total; ++n) {
        const Packet sent = request(run, n);
        const auto deadline = Clock::now() + 150ms;
        transmit(sender, sent);
        pollfd readable{peer, POLLIN, 0};
        require(poll(&readable, 1, 1000) == 1);
        Packet incoming{};
        require(recv(peer, incoming.data(), incoming.size(), MSG_DONTWAIT) == std::ssize(incoming));
        require(incoming == sent);
        if (n == 2) {
            transmit(peer, request(run - 1, n));
            transmit(peer, request(run, n - 1));
            transmit(peer, std::span{incoming}.first(7));
            std::array<std::uint8_t, 9> longer{};
            std::copy(incoming.begin(), incoming.end(), longer.begin());
            transmit(peer, longer);
        } else if (n != total) {
            if (n == 3) {
                transmit(peer, request(run, 2)); // Late reply before the matching one.
            }
            transmit(peer, incoming);
            if (n == 4) {
                transmit(peer, incoming); // This duplicate must not count for 5.
            }
        }
        const bool matched = received(sender, sent, deadline);
        require(matched == (n != 2 && n != total));
        replies += matched;
    }
    require(close(sender) == 0);
    require(close(peer) == 0);
    std::printf("UDP loopback sent=%d matched=%d lost=%d (expected loss at 2 and 5)\n",
                total, replies, total - replies);
}
