#include "probe.hpp"

#include <arpa/inet.h>
#ifdef ESP_PLATFORM
#include <sys/poll.h>
#else
#include <poll.h>
#endif
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <expected>
#include <thread>

namespace probe {
namespace {

using Clock = std::chrono::steady_clock;
using namespace std::chrono;
using Packet = std::array<std::uint32_t, 2>;
static_assert(sizeof(Packet) == 8);

struct Socket {
    const int fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    Socket() = default;
    Socket(const Socket&) = delete;
    Socket& operator=(const Socket&) = delete;
    ~Socket() {
        if (fd >= 0) {
            close(fd);
        }
    }
};

bool endpoint(sockaddr_in& address, const char* host, std::uint16_t port) {
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    return host && port && inet_pton(AF_INET, host, &address.sin_addr) == 1;
}

struct Datagram {
    Packet words{};
    sockaddr_in from{};
    Clock::time_point received{};
};

// True means an exact eight-byte packet, false means timeout. Rejected
// packets and interrupted waits share the original deadline.
std::expected<bool, int> receive(int fd, Datagram& packet, Clock::time_point deadline,
                                 unsigned& ignored, const Packet* expected = nullptr) {
    while (true) {
        const auto left = ceil<milliseconds>(deadline - Clock::now());
        if (left <= 0ms) {
            return false;
        }
        pollfd input{fd, POLLIN, 0};
        const int ready = poll(&input, 1, static_cast<int>(std::min(left, 1000ms).count()));
        if (ready < 0) {
            if (errno == EINTR) {
                continue;
            }
            return std::unexpected(errno);
        }
        if (!ready) {
            continue;
        }
        if (!(input.revents & POLLIN)) {
            return std::unexpected(EIO);
        }
        // One extra byte rejects a datagram with a valid prefix and trailing data.
        std::array<unsigned char, sizeof(Packet) + 1> bytes{};
        socklen_t size = sizeof(packet.from);
        const auto n = recvfrom(fd, bytes.data(), bytes.size(), MSG_DONTWAIT,
                                reinterpret_cast<sockaddr*>(&packet.from), &size);
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) {
                continue;
            }
            return std::unexpected(errno);
        }
        packet.received = Clock::now();
        if (n != static_cast<ssize_t>(sizeof(Packet)) || packet.received >= deadline) {
            ++ignored;
            continue;
        }
        std::memcpy(packet.words.data(), bytes.data(), sizeof(Packet));
        if (expected && packet.words != *expected) {
            ++ignored;
            continue;
        }
        return true;
    }
}

void request(int fd, std::uint32_t run, unsigned seq, unsigned timeout_ms, Summary& totals) {
    const Packet words{htonl(run), htonl(seq)};
    const auto start = Clock::now();
    const auto deadline = start + milliseconds{timeout_ms};
    const auto sent = send(fd, words.data(), sizeof(words), MSG_DONTWAIT);
    int error{};
    unsigned ignored{};
    const char* state;
    Clock::time_point end;
    if (sent != static_cast<ssize_t>(sizeof(words))) {
        error = sent < 0 ? errno : EIO;
        state = "send";
        end = Clock::now();
    } else {
        ++totals.sent;
        Datagram reply;
        const auto result = receive(fd, reply, deadline, ignored, &words);
        if (result && *result) {
            end = reply.received;
            ++totals.matched;
            state = "ok";
        } else {
            end = Clock::now();
            ++totals.lost;
            error = result.error_or(0);
            state = error ? "receive" : "timeout";
        }
    }
    const auto elapsed = duration_cast<microseconds>(end - start);
    if (error) {
        ++totals.errors;
        totals.error = error;
    }
    totals.ignored += ignored;
    std::printf("UDP REPLY run=%" PRIu32 " seq=%u state=%s elapsed_us=%lld ignored=%u error=%d\n",
                run, seq, state, static_cast<long long>(elapsed.count()), ignored, error);
}

}  // namespace

Summary measure(const char* peer, std::uint32_t run, unsigned count, unsigned timeout_ms,
                unsigned gap_ms, std::uint16_t port) {
    std::printf("UDP START run=%" PRIu32 " count=%u timeout_ms=%u gap_ms=%u\n",
                run, count, timeout_ms, gap_ms);
    Summary totals;
    sockaddr_in destination{};
    Socket station;
    if (station.fd < 0) {
        totals.error = errno;
    } else if (!count || !timeout_ms || !endpoint(destination, peer, port)) {
        totals.error = EINVAL;
    } else if (connect(station.fd, reinterpret_cast<sockaddr*>(&destination), sizeof(destination)) < 0) {
        totals.error = errno;
    }
    if (totals.error) {
        ++totals.errors;
    } else {
        for (unsigned i = 0; i < count; ++i) {
            if (i && gap_ms) {
                std::this_thread::sleep_for(milliseconds{gap_ms});
            }
            request(station.fd, run, i + 1, timeout_ms, totals);
        }
    }
    std::printf("UDP END run=%" PRIu32 " sent=%u matched=%u lost=%u ignored=%u errors=%u error=%d\n",
                run, totals.sent, totals.matched, totals.lost, totals.ignored, totals.errors, totals.error);
    return totals;
}

int serve(std::uint16_t port, const char* local, unsigned duration_ms) {
    sockaddr_in address{};
    if (!endpoint(address, local, port)) {
        return EINVAL;
    }
    Socket ap;
    if (ap.fd < 0 || bind(ap.fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) < 0) {
        return errno;
    }
    std::puts("UDP READY");
    const auto deadline = duration_ms ? Clock::now() + milliseconds{duration_ms} : Clock::time_point::max();
    unsigned ignored{};
    Datagram message;
    while (true) {
        const auto received = receive(ap.fd, message, deadline, ignored);
        if (!received) {
            return received.error();
        }
        if (!*received) {
            return 0;
        }
        const auto sent = sendto(ap.fd, message.words.data(), sizeof(Packet), MSG_DONTWAIT,
                                 reinterpret_cast<sockaddr*>(&message.from), sizeof(message.from));
        if (sent != static_cast<ssize_t>(sizeof(Packet))) {
            const int error = sent < 0 ? errno : EIO;
            std::printf("UDP ECHO_ERROR error=%d\n", error);
            continue;
        }
        std::printf("UDP ECHO run=%" PRIu32 " seq=%" PRIu32 "\n",
                    static_cast<std::uint32_t>(ntohl(message.words[0])),
                    static_cast<std::uint32_t>(ntohl(message.words[1])));
    }
}

}  // namespace probe
