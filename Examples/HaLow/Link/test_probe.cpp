// Use the same socket implementations as firmware, entirely on IPv4 loopback.
#include "probe.hpp"

#include <arpa/inet.h>
#include <sys/poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <span>
#include <thread>

namespace {
using namespace std::chrono_literals;
constexpr auto host = "127.0.0.1";
using Packet = std::array<unsigned char, 8>;

void check(bool ok, std::source_location location = std::source_location::current()) {
    if (!ok) {
        std::printf("UDP TEST fail_line=%u errno=%d\n", static_cast<unsigned>(location.line()), errno);
        std::fflush(stdout);
#ifdef ESP_PLATFORM
        std::abort();
#else
        std::exit(1);
#endif
    }
}

struct Endpoint {
    int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    sockaddr_in address{};

    Endpoint() {
        check(fd >= 0);
        address.sin_family = AF_INET;
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        socklen_t size = sizeof(address);
        check(bind(fd, reinterpret_cast<sockaddr*>(&address), size) == 0);
        check(getsockname(fd, reinterpret_cast<sockaddr*>(&address), &size) == 0);
    }
    Endpoint(const Endpoint&) = delete;
    Endpoint& operator=(const Endpoint&) = delete;
    ~Endpoint() { check(close(fd) == 0); }

    std::uint16_t port() const { return ntohs(address.sin_port); }

    bool ready(int ms) const {
        pollfd input{fd, POLLIN, 0};
        const int count = poll(&input, 1, ms);
        check(count >= 0);
        return count == 1;
    }

    sockaddr_in expect(const Packet& expected) const {
        check(ready(2000));
        sockaddr_in peer{};
        socklen_t size = sizeof(peer);
        std::array<unsigned char, 128> buffer{};
        const auto n = recvfrom(fd, buffer.data(), buffer.size(), MSG_DONTWAIT,
                                reinterpret_cast<sockaddr*>(&peer), &size);
        check(n == std::ssize(expected) && std::equal(expected.begin(), expected.end(), buffer.begin()));
        return peer;
    }

    void send_to(const sockaddr_in& target, std::span<const unsigned char> data) const {
        const auto n = sendto(fd, data.data(), data.size(), 0,
                              reinterpret_cast<const sockaddr*>(&target), sizeof(target));
        check(n == std::ssize(data));
    }
};

constexpr Packet packet(unsigned char seq) {
    return {1, 2, 3, 4, 0, 0, 0, seq};
}

void verify_filter() {
    const Endpoint peer;
    const Endpoint other;
    std::thread server([&] {
        for (unsigned char n = 1; n <= 5; ++n) {
            const auto request = packet(n);
            const auto client = peer.expect(request);
            if (n == 2) {
                // Leave room in lwIP's six-slot UDP mailbox. We want to
                // exercise the input filter, not a full receiver queue.
                const auto inject = [&](std::span<const unsigned char> data) {
                    std::this_thread::sleep_for(20ms);
                    peer.send_to(client, data);
                };
                other.send_to(client, request);
                inject(Packet{0, 0, 0, 1, 0, 0, 0, n});
                inject(packet(1));
                inject(std::span(request).first(0));
                inject(std::span(request).first(7));
                std::array<unsigned char, 128> oversized{};
                std::copy(request.begin(), request.end(), oversized.begin());
                inject(std::span(oversized).first(9));
                inject(oversized);
                continue;
            }
            if (n == 3) {
                peer.send_to(client, packet(2));
            }
            if (n < 5) {
                peer.send_to(client, request);
            }
            if (n == 4) {
                peer.send_to(client, request);
            }
        }
    });
    const auto result = probe::measure(host, 0x01020304, 5, 400, 0, peer.port());
    server.join();
    check(result.sent == 5 && result.matched == 3 && result.lost == 2);
    check(result.ignored == 8 && result.errors == 0 && result.error == 0);
}

void verify_deadline() {
    const Endpoint peer;
    std::thread server([&] {
        const auto client = peer.expect(packet(1));
        // The true echo is late. Incorrect packets would keep a relative timeout alive.
        for (int n = 0; n < 12; ++n) {
            peer.send_to(client, packet(2));
            std::this_thread::sleep_for(30ms);
        }
        peer.send_to(client, packet(1));
    });
    const auto result = probe::measure(host, 0x01020304, 1, 150, 0, peer.port());
    server.join();
    check(result.sent == 1 && result.matched == 0 && result.lost == 1);
    check(result.ignored > 0 && result.errors == 0 && result.error == 0);
}

void verify_server() {
    // Use a separate socket for startup. A late reply to a repeated
    // readiness check must not look like an echo of a malformed packet.
    const Endpoint startup;
    const Endpoint client;
    const auto ap = Endpoint{}.address;  // Release this ephemeral port before serve binds it.
    const auto port = ntohs(ap.sin_port);
    std::thread server([&] { check(probe::serve(port, host, 1400) == 0); });
    for (int attempt = 0; attempt < 10; ++attempt) {
        startup.send_to(ap, packet(1));
        if (startup.ready(40)) {
            break;
        }
    }
    check(startup.expect(packet(1)).sin_port == ap.sin_port);
    check(probe::serve(port, host, 1) == EADDRINUSE);
    client.send_to(ap, std::array<unsigned char, 7>{});
    client.send_to(ap, std::array<unsigned char, 9>{});
    check(!client.ready(50));
    const auto result = probe::measure(host, 0xfedcba98, 3, 150, 10, port);
    check(result.sent == 3 && result.matched == 3 && result.lost == 0);
    check(result.ignored == 0 && result.errors == 0 && result.error == 0);
    server.join();
    check(probe::serve(port, host, 1) == 0);
}

}  // namespace

#ifdef ESP_PLATFORM
void verify_probe();

void verify_probe() {
#else
int main() {
#endif
    check(probe::serve(0, host, 1) == EINVAL);
    check(probe::measure(nullptr, 1).error == EINVAL);
    check(probe::measure("example.invalid", 1).error == EINVAL);
    check(probe::measure(host, 1, 0).error == EINVAL);
    check(probe::measure(host, 1, 1, 0).error == EINVAL);
    verify_filter();
    verify_deadline();
    verify_server();
}
