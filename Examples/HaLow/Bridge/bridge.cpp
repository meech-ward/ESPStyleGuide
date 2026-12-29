#include "../Link/probe.hpp"
#include "../Link/stream.hpp"

#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>

#include <charconv>
#include <cstdint>
#include <cstdio>
#include <random>
#include <string_view>

namespace {

// The two senders use the OS route. Check its source without sending a probe.
// This is a preflight check. It cannot pin a route that changes during the run.
bool expected_route(const char* local, const char* peer, std::uint16_t port) {
    sockaddr_in destination{}, source{};
    in_addr expected{};
    destination.sin_family = AF_INET;
    destination.sin_port = htons(port);
    if (inet_pton(AF_INET, peer, &destination.sin_addr) != 1 ||
        inet_pton(AF_INET, local, &expected) != 1) {
        return false;
    }
    const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (fd < 0) {
        return false;
    }
    socklen_t n = sizeof(source);
    const bool ok = connect(fd, reinterpret_cast<sockaddr*>(&destination), sizeof(destination)) == 0 &&
                    getsockname(fd, reinterpret_cast<sockaddr*>(&source), &n) == 0 &&
                    source.sin_addr.s_addr == expected.s_addr;
    close(fd);
    return ok;
}

int usage() {
    std::fputs("Usage: bridge udp|tcp listen|send ethernet|ethernet-long\n"
               "       bridge udp|tcp listen|send loopback PORT\n", stderr);
    return 2;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 4 && argc != 5) {
        return usage();
    }
    const std::string_view protocol{argv[1]}, role{argv[2]}, network{argv[3]};
    const bool tcp = protocol == "tcp";
    const bool listen = role == "listen";
    const bool local = network == "loopback";
    const bool extended = network == "ethernet-long";
    if ((!tcp && protocol != "udp") || (!listen && role != "send") ||
        (local ? argc != 5 : (!extended && network != "ethernet") || argc != 4)) {
        return usage();
    }
    std::uint16_t port = tcp ? 42223 : 42222;
    if (local) {
        const std::string_view input{argv[4]};
        const auto [end, error] = std::from_chars(input.begin(), input.end(), port);
        if (error != std::errc{} || end != input.end() || port < 1024) {
            return usage();
        }
    }

    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    const char* receiver = local ? "127.0.0.1" : "192.0.2.1";
    const char* sender = local ? "127.0.0.1" : "192.0.2.2";
    if (!listen && !expected_route(sender, receiver, port)) {
        std::fprintf(stderr, "Expected a route to %s from %s\n", receiver, sender);
        return 1;
    }

    if (tcp) {
        const auto bytes = extended ? 4U * 1024 * 1024 : 256U * 1024;
        const auto budget = local ? 2000U : 30000U;
        const auto result = listen ? stream::receive(receiver, bytes, budget, port)
                                   : stream::send(receiver, std::random_device{}(), bytes, budget, port);
        return result.error || result.bytes != bytes;
    }
    if (listen) {
        const int error = probe::serve(port, receiver, local ? 1500 : (extended ? 75000 : 45000));
        std::printf("UDP STOP error=%d\n", error);
        return error != 0;
    }
    const auto count = local ? 5U : (extended ? 60U : 20U);
    const auto result = probe::measure(receiver, std::random_device{}(), count,
                                       local ? 150 : 750, local ? 20 : 100, port);
    return result.errors || result.matched != count;
}
