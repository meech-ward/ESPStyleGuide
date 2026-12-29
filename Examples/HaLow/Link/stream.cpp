#include "stream.hpp"

#include <arpa/inet.h>
#include <fcntl.h>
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
#include <expected>
#include <span>

namespace stream {
namespace {

using namespace std::chrono;
using Clock = steady_clock;
using Buffer = std::span<unsigned char>;

struct Socket {
    const int fd;
    explicit Socket(int value) : fd{value} {}
    Socket(const Socket&) = delete;
    Socket& operator=(const Socket&) = delete;
    ~Socket() {
        if (fd >= 0) {
            close(fd);
        }
    }
};

int configure(int fd) {
    if (fd < 0 || fcntl(fd, F_SETFL, O_NONBLOCK) < 0) {
        return errno;
    }
#ifdef SO_NOSIGPIPE
    const int yes = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes)) < 0) {
        return errno;
    }
#endif
    return 0;
}

int wait_for(int fd, short events, Clock::time_point deadline) {
    for (;;) {
        const auto left = ceil<milliseconds>(deadline - Clock::now());
        if (left <= 0ms) {
            return ETIMEDOUT;
        }
        pollfd socket{fd, events, 0};
        const int ready = poll(&socket, 1, static_cast<int>(std::min(left, 1000ms).count()));
        if (ready > 0) {
            // Let the socket operation report EOF or the precise error.
            return Clock::now() < deadline ? 0 : ETIMEDOUT;
        }
        if (ready < 0 && errno != EINTR) {
            return errno;
        }
    }
}

enum class Direction { read, write };

std::expected<std::size_t, int> transfer(int fd, Direction direction, Buffer buffer,
                                         Clock::time_point deadline) {
    const bool write = direction == Direction::write;
#if defined(MSG_NOSIGNAL) && !defined(ESP_PLATFORM)
    constexpr int flags = MSG_NOSIGNAL;
#else
    constexpr int flags = 0;
#endif
    while (Clock::now() < deadline) {
        const auto n = write ? ::send(fd, buffer.data(), buffer.size(), flags)
                             : recv(fd, buffer.data(), buffer.size(), 0);
        if (n >= 0) {
            if (write && !n) {
                return std::unexpected(EPIPE);
            }
            return static_cast<std::size_t>(n);
        }
        if (errno == EINTR) {
            continue;
        }
        if (errno != EAGAIN && errno != EWOULDBLOCK) {
            return std::unexpected(errno);
        }
        if (const int error = wait_for(fd, write ? POLLOUT : POLLIN, deadline)) {
            return std::unexpected(error);
        }
    }
    return std::unexpected(ETIMEDOUT);
}

// Both records carry run and length in network byte order. A reflected
// request cannot stand in for the acknowledgement.
using Record = std::array<std::uint32_t, 3>;
static_assert(sizeof(Record) == 12);

int record(int fd, Direction direction, Record& words, Clock::time_point deadline) {
    Buffer data{reinterpret_cast<unsigned char*>(words.data()), sizeof(words)};
    while (!data.empty()) {
        const auto n = transfer(fd, direction, data, deadline);
        if (!n || !*n) {
            return n.error_or(ECONNRESET);
        }
        data = data.subspan(*n);
    }
    return 0;
}

unsigned char pattern(std::uint32_t run, std::uint32_t offset) {
    return static_cast<unsigned char>((run >> (8 * (offset & 3))) ^ offset ^
                                      (offset >> 8) ^ (offset >> 16) ^ (offset >> 24));
}

int exchange(int fd, Direction direction, std::uint32_t bytes, Clock::time_point deadline,
             Result& result) {
    const bool sending = direction == Direction::write;
    constexpr std::uint32_t start = 0x54435031; // TCP1
    constexpr std::uint32_t ack = 0x41434b31;   // ACK1
    Record header{htonl(start), htonl(result.run), htonl(bytes)};
    if (const int error = record(fd, direction, header, deadline)) {
        return error;
    }
    result.run = ntohl(header[1]);
    if (ntohl(header[0]) != start || ntohl(header[2]) != bytes) {
        return EPROTO;
    }

    std::array<unsigned char, 1024> block;
    while (result.bytes < bytes) {
        const auto size = std::min<std::size_t>(block.size(), bytes - result.bytes);
        if (sending) {
            for (std::size_t i = 0; i < size; ++i) {
                block[i] = pattern(result.run, result.bytes + i);
            }
        }
        const auto n = transfer(fd, direction, Buffer{block}.first(size), deadline);
        if (!n || !*n) {
            return n.error_or(ECONNRESET);
        }
        if (!sending) {
            for (std::size_t i = 0; i < *n; ++i) {
                if (block[i] != pattern(result.run, result.bytes + i)) {
                    result.bytes += i;
                    return EBADMSG;
                }
            }
        }
        result.bytes += *n;
    }

    // Sender half-closes. The receiver waits for EOF so a valid prefix with
    // extra bytes cannot earn an ACK.
    Record expected{htonl(ack), htonl(result.run), htonl(bytes)};
    if (sending) {
        if (shutdown(fd, SHUT_WR) < 0) {
            return errno;
        }
        Record reply{};
        if (const int error = record(fd, Direction::read, reply, deadline)) {
            return error;
        }
        if (reply != expected) {
            return EPROTO;
        }
    }
    const auto extra = transfer(fd, Direction::read, block, deadline);
    if (!extra || *extra != 0) {
        return extra.error_or(EPROTO);
    }
    return sending ? 0 : record(fd, Direction::write, expected, deadline);
}

int connected(int fd, Direction direction, std::uint32_t bytes, Clock::time_point deadline,
              Result& result) {
    const auto start = Clock::now();
    const int error = exchange(fd, direction, bytes, deadline, result);
    const auto end = Clock::now();
    result.elapsed_us = duration_cast<microseconds>(end - start).count();
    return end >= deadline ? ETIMEDOUT : error;
}

int run(const char* host, std::uint16_t port, Direction direction, std::uint32_t bytes,
        unsigned timeout_ms, Result& result) {
    const auto deadline = Clock::now() + milliseconds{timeout_ms};
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    if (!host || !port || !bytes || !timeout_ms || inet_pton(AF_INET, host, &address.sin_addr) != 1) {
        return EINVAL;
    }
    const auto* target = reinterpret_cast<const sockaddr*>(&address);
    Socket socket{::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)};
    if (const int error = configure(socket.fd)) {
        return error;
    }

    if (direction == Direction::write) {
        if (connect(socket.fd, target, sizeof(address)) < 0) {
            if (errno != EINPROGRESS) {
                return errno;
            }
            if (const int error = wait_for(socket.fd, POLLOUT, deadline)) {
                return error;
            }
            int error{};
            socklen_t length = sizeof(error);
            if (getsockopt(socket.fd, SOL_SOCKET, SO_ERROR, &error, &length) < 0 || error) {
                return error ? error : errno;
            }
        }
        return connected(socket.fd, direction, bytes, deadline, result);
    }

    const int yes = 1;
    if (setsockopt(socket.fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) < 0 ||
        bind(socket.fd, target, sizeof(address)) < 0 || listen(socket.fd, 1) < 0) {
        return errno;
    }
    for (;;) {
        if (const int error = wait_for(socket.fd, POLLIN, deadline)) {
            return error;
        }
        Socket client{accept(socket.fd, nullptr, nullptr)};
        if (client.fd < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) {
            continue;
        }
        if (const int error = configure(client.fd)) {
            return error;
        }
        return connected(client.fd, direction, bytes, deadline, result);
    }
}

Result measure(const char* host, std::uint16_t port, Direction direction, std::uint32_t id,
               std::uint32_t bytes, unsigned timeout_ms) {
    Result result{.run = id};
    result.error = run(host, port, direction, bytes, timeout_ms, result);
    std::printf("TCP END role=%s run=%" PRIu32 " bytes=%" PRIu32 " expected=%" PRIu32
                " elapsed_us=%lld error=%d\n", direction == Direction::write ? "station" : "ap",
                result.run, result.bytes, bytes, static_cast<long long>(result.elapsed_us), result.error);
    return result;
}

}  // namespace

Result send(const char* peer, std::uint32_t run, std::uint32_t bytes, unsigned timeout_ms,
            std::uint16_t port) {
    return measure(peer, port, Direction::write, run, bytes, timeout_ms);
}

Result receive(const char* local, std::uint32_t bytes, unsigned timeout_ms, std::uint16_t port) {
    return measure(local, port, Direction::read, 0, bytes, timeout_ms);
}

}  // namespace stream
