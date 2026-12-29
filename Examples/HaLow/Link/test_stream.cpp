#include "stream.hpp"

#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <thread>

namespace {

using namespace std::chrono_literals;
constexpr auto host = "127.0.0.1";
constexpr std::uint32_t id = 0x01020304;

void check(bool ok, std::source_location where = std::source_location::current()) {
    if (!ok) {
        std::fprintf(stderr, "TCP test failed on line %u (errno %d)\n", where.line(), errno);
        std::exit(1);
    }
}

sockaddr_in address(std::uint16_t port) {
    sockaddr_in result{};
    result.sin_family = AF_INET;
    result.sin_port = htons(port);
    result.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    return result;
}

// Bind to loopback only. Use ephemeral ports so simultaneous checks can run.
int listen_local(std::uint16_t& port) {
    auto local = address(0);
    auto* addr = reinterpret_cast<sockaddr*>(&local);
    socklen_t size = sizeof(local);
    const int fd = socket(AF_INET, SOCK_STREAM, 0);
    check(fd >= 0 && bind(fd, addr, size) == 0 && listen(fd, 1) == 0);
    check(getsockname(fd, addr, &size) == 0);
    port = ntohs(local.sin_port);
    return fd;
}

std::uint16_t unused_port() {
    std::uint16_t port{};
    check(close(listen_local(port)) == 0);
    return port;
}

void full_exchange(std::uint32_t bytes) {
    const auto port = unused_port();
    stream::Result receiver;
    std::thread ap([&] { receiver = stream::receive(host, bytes, 2000, port); });
    stream::Result sender;
    for (int i = 0; i < 100; ++i) {
        sender = stream::send(host, id, bytes, 2000, port);
        if (sender.error != ECONNREFUSED) {
            break;
        }
        std::this_thread::sleep_for(2ms);
    }
    ap.join();
    for (const auto& result : {sender, receiver}) {
        check(!result.error && result.run == id && result.bytes == bytes);
        check(result.elapsed_us > 0 && result.elapsed_us < 2'000'000);
    }
}

int connect_local(std::uint16_t port) {
    const auto local = address(port);
    for (int i = 0; i < 100; ++i) {
        const int fd = socket(AF_INET, SOCK_STREAM, 0);
        check(fd >= 0);
        if (connect(fd, reinterpret_cast<const sockaddr*>(&local), sizeof(local)) == 0) {
            return fd;
        }
        check(errno == ECONNREFUSED && close(fd) == 0);
        std::this_thread::sleep_for(2ms);
    }
    std::exit(2);
}

// Independent wire fixture. First five bytes for run 0x01020304, then FIN.
constexpr std::array<unsigned char, 17> sample{
    'T', 'C', 'P', '1', 1, 2, 3, 4, 0, 0, 0, 5, 4, 2, 0, 2, 0
};
constexpr std::array<unsigned char, 12> ack{'A', 'C', 'K', '1', 1, 2, 3, 4, 0, 0, 0, 5};

void verify_receiver(std::size_t length, int expected_error, unsigned verified,
                     bool corrupt = false, bool finish = true) {
    const auto port = unused_port();
    stream::Result result;
    std::thread ap([&] { result = stream::receive(host, 5, finish ? 1500 : 250, port); });
    const int fd = connect_local(port);
    std::array<unsigned char, sample.size() + 1> request{};
    std::copy(sample.begin(), sample.end(), request.begin());
    check(length >= 7 && length <= request.size());
    if (corrupt) {
        request[15] ^= 1;
    }
    check(send(fd, request.data(), 7, 0) == 7);
    const auto tail = length - 7;
    check(send(fd, request.data() + 7, tail, 0) == static_cast<ssize_t>(tail));
    if (finish) {
        check(shutdown(fd, SHUT_WR) == 0);
    }
    ap.join();
    check(result.error == expected_error && result.bytes == verified && result.run == id);
    auto reply = ack;
    reply.fill(0);
    if (!expected_error) {
        check(recv(fd, reply.data(), reply.size(), MSG_WAITALL) == std::ssize(ack) && reply == ack);
    }
    check(recv(fd, reply.data(), reply.size(), 0) == 0); // No ACK on failure.
    check(close(fd) == 0);
}

void stalled_peer() {
    // The listening kernel accepts the handshake but nobody drains the socket.
    std::uint16_t port{};
    const int listener = listen_local(port);
    constexpr auto bytes = 128U * 1024 * 1024;
    const auto result = stream::send(host, id, bytes, 250, port);
    check(close(listener) == 0);
    check(result.error == ETIMEDOUT && result.bytes > 0 && result.bytes < bytes);
    check(result.elapsed_us >= 200'000 && result.elapsed_us < 1'000'000);
}

void verify_sender(int expected_error) {
    std::uint16_t port{};
    const int listener = listen_local(port);
    std::thread ap([&] {
        const int fd = accept(listener, nullptr, nullptr);
        check(fd >= 0);
        std::array<unsigned char, sample.size()> data{};
        check(recv(fd, data.data(), data.size(), MSG_WAITALL) == std::ssize(sample) && data == sample);
        check(recv(fd, data.data(), 1, 0) == 0);
        if (expected_error == EPROTO) {
            auto stale = ack;
            stale[7] ^= 1;
            check(send(fd, stale.data(), stale.size(), 0) == std::ssize(stale));
        } else if (expected_error == ETIMEDOUT) {
            std::this_thread::sleep_for(500ms);
        }
        check(close(fd) == 0);
    });
    const auto result = stream::send(host, id, 5, 250, port);
    ap.join();
    check(close(listener) == 0);
    check(result.error == expected_error && result.bytes == 5 && result.run == id);
    if (expected_error == ETIMEDOUT) {
        check(result.elapsed_us >= 200'000 && result.elapsed_us < 500'000);
    }
}

}  // namespace

int main() {
    check(stream::send(host, id, 0).error == EINVAL);
    check(stream::receive(host, 1, 0).error == EINVAL);
    check(stream::receive(host, 1, 50, unused_port()).error == ETIMEDOUT);
    full_exchange(262144);
    full_exchange(3073);
    verify_receiver(17, 0, 5);
    verify_receiver(14, ECONNRESET, 2);
    verify_receiver(18, EPROTO, 5);
    verify_receiver(17, EBADMSG, 3, true);
    verify_receiver(17, ETIMEDOUT, 5, false, false);
    verify_sender(ECONNRESET);
    verify_sender(EPROTO);
    verify_sender(ETIMEDOUT);
    stalled_peer();
}
