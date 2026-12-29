#include "stream.hpp"
#include "signal.hpp"

#ifdef ESP_PLATFORM
#include <sdkconfig.h>
#include <sys/poll.h>
#else
#include <poll.h>
#endif
#ifndef CONFIG_HALOW_AP_MODE
#include "capture.hpp"
#include <netinet/tcp.h>
#endif

#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <thread>

namespace stream {
namespace {

using namespace std::chrono;
using Clock = steady_clock;
using Word = std::uint32_t;
using Payload = std::span<const std::uint8_t>;

// Big-endian four-word headers. One audio block every 20 ms, then a
// JPEG when due. This fixed order also gives both tracks their timestamps.
using Header = std::array<Word, 4>;
static_assert(sizeof(Header) == 16);
constexpr Word start = 0x41563031; // AV01, run, fps, blocks
constexpr Word audio = 0x41554431; // AUD1, sequence, length, running payload CRC32
constexpr Word video = 0x4a504731; // JPG1, sequence, length, running payload CRC32
constexpr Word ack = 0x41434b31;   // ACK1, run, total payload bytes, CRC32
constexpr unsigned blocks = 500;
constexpr unsigned max_jpeg = 16384;

bool supported(unsigned fps) {
    return fps == 1 || fps == 2 || fps == 5 || fps == 10 || fps == 25;
}

using media_signal::jpeg;
using media_signal::tone;
using media_signal::update;

struct Track {
    unsigned count{};
    Clock::time_point last{};
    microseconds gap{};

    void complete(Clock::time_point now) {
        if (count) {
            gap = std::max(gap, duration_cast<microseconds>(now - last));
        }
        last = now;
        ++count;
    }
};

struct Trial {
    Result result;
    unsigned fps{};
    Writes writes{};
    Word crc{};
    Track sound{};
    Track pictures{};
    Clock::time_point first_audio{};
    microseconds buffer{};

    void complete(bool picture, unsigned length, Word checksum) {
        const auto now = Clock::now();
        if (picture) {
            pictures.complete(now);
        } else {
            if (!sound.count) {
                first_audio = now;
            }
            const auto due = first_audio + sound.count * 20ms;
            buffer = std::max(buffer, duration_cast<microseconds>(now - due));
            sound.complete(now);
        }
        result.bytes += length;
        crc = checksum;
    }
};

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

    int configure() const {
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
};

struct Connection {
    int fd;
    Clock::time_point deadline;

    int wait_for(short events) const {
        for (;;) {
            const auto left = ceil<milliseconds>(deadline - Clock::now());
            if (left <= 0ms) {
                return ETIMEDOUT;
            }
            pollfd socket{fd, events, 0};
            const int ready = poll(&socket, 1, static_cast<int>(std::min(left, 1000ms).count()));
            if (ready > 0) {
                return Clock::now() < deadline ? 0 : ETIMEDOUT;
            }
            if (ready < 0 && errno != EINTR) {
                return errno;
            }
        }
    }

    // Ask for exactly size bytes. With eof=true only a clean FIN succeeds.
    int transfer(std::size_t size, short events, auto operation, bool eof = false) const {
        std::size_t used{};
        while (used < size) {
            if (Clock::now() >= deadline) {
                return ETIMEDOUT;
            }
            const auto n = operation(used, size - used);
            if (n == 0) {
                return eof ? 0 : ECONNRESET;
            }
            if (n > 0) {
                if (eof) {
                    return EPROTO;
                }
                used += n;
                continue;
            }
            if (errno == EINTR) {
                continue;
            }
            if (errno != EAGAIN && errno != EWOULDBLOCK) {
                return errno;
            }
            if (const int error = wait_for(events)) {
                return error;
            }
        }
        return 0;
    }

    int write_all(Payload bytes) const {
        return transfer(bytes.size(), POLLOUT, [&](auto offset, auto size) {
#if defined(MSG_NOSIGNAL) && !defined(ESP_PLATFORM)
            return ::send(fd, bytes.data() + offset, size, MSG_NOSIGNAL);
#else
            return ::send(fd, bytes.data() + offset, size, 0);
#endif
        });
    }

    int read_all(std::span<std::uint8_t> bytes, bool eof = false) const {
        return transfer(bytes.size(), POLLIN, [&](auto offset, auto size) {
            return recv(fd, bytes.data() + offset, size, 0);
        }, eof);
    }

    int finish() const {
        std::uint8_t extra{};
        return read_all({&extra, 1}, true);
    }

    int write_header(const Header& words) const {
        return write_all({reinterpret_cast<const std::uint8_t*>(words.data()), sizeof(words)});
    }

    int read_header(Header& words) const {
        return read_all({reinterpret_cast<std::uint8_t*>(words.data()), sizeof(words)});
    }
};

#ifdef CONFIG_HALOW_AP_MODE
constexpr auto role = "ap";

int receive_packet(Connection peer, Trial& trial, bool picture) {
    // One receiver, one owner. Keep the bounded JPEG slot off the task stack.
    static std::array<std::uint8_t, max_jpeg> storage;
    Header header{};
    if (const int error = peer.read_header(header)) {
        return error;
    }
    const auto seq = picture ? trial.pictures.count : trial.sound.count;
    const auto length = ntohl(header[2]);
    if (ntohl(header[0]) != (picture ? video : audio) || ntohl(header[1]) != seq ||
        (picture ? length < 4 || length > storage.size() : length != tone(0).size())) {
        return EPROTO;
    }
    const auto bytes = std::span{storage}.first(length);
    if (const int error = peer.read_all(bytes)) {
        return error;
    }
    const auto crc = update(trial.crc, bytes);
    if (crc != ntohl(header[3]) ||
        !(picture ? jpeg(bytes) : std::ranges::equal(bytes, tone(seq)))) {
        return EBADMSG;
    }
    trial.complete(picture, length, crc);
    observe(trial.result.run, picture, seq, bytes);
    return 0;
}

int exchange(Connection peer, Trial& trial) {
    Header request{};
    if (const int error = peer.read_header(request)) {
        return error;
    }
    trial.result.run = ntohl(request[1]);
    trial.fps = ntohl(request[2]);
    if (ntohl(request[0]) != start || !supported(trial.fps) || ntohl(request[3]) != blocks) {
        return EPROTO;
    }
    for (unsigned i = 0; i < blocks; ++i) {
        if (const int error = receive_packet(peer, trial, false)) {
            return error;
        }
        if (i % (50 / trial.fps) == 0) {
            if (const int error = receive_packet(peer, trial, true)) {
                return error;
            }
        }
    }
    if (const int error = peer.finish()) {
        return error;
    }
    return peer.write_header({htonl(ack), htonl(trial.result.run), htonl(trial.result.bytes), htonl(trial.crc)});
}
#else
constexpr auto role = "station";

// This bench uses a 1,440-byte lwIP MSS. The application controls the
// size of writes. TCP still chooses segment boundaries on the wire.
struct Writer {
    Connection peer;
    Writes mode;
    std::array<std::uint8_t, 1440> buffer;
    std::size_t used{};

    int flush() {
        const int error = peer.write_all(std::span{buffer}.first(used));
        used = 0;
        return error;
    }

    int append(Payload bytes) {
        while (!bytes.empty()) {
            const auto size = std::min(buffer.size() - used, bytes.size());
            std::memcpy(buffer.data() + used, bytes.data(), size);
            used += size;
            bytes = bytes.subspan(size);
            if (used == buffer.size()) {
                if (const int error = flush()) {
                    return error;
                }
            }
        }
        return 0;
    }

    int record(const Header& header, Payload bytes) {
        if (mode == Writes::split || mode == Writes::immediate) {
            if (const int error = peer.write_header(header)) {
                return error;
            }
            return peer.write_all(bytes);
        }
        if (const int error = append({reinterpret_cast<const std::uint8_t*>(header.data()), sizeof(header)})) {
            return error;
        }
        if (const int error = append(bytes)) {
            return error;
        }
        return mode == Writes::joined ? flush() : 0;
    }
};

int send_packet(Writer& writer, Trial& trial, bool picture, Payload bytes) {
    const auto seq = picture ? trial.pictures.count : trial.sound.count;
    const auto crc = update(trial.crc, bytes);
    const Header header{htonl(picture ? video : audio), htonl(seq), htonl(bytes.size()), htonl(crc)};
    if (const int error = writer.record(header, bytes)) {
        return error;
    }
    trial.complete(picture, bytes.size(), crc);
    return 0;
}

int send_picture(Writer& writer, Trial& trial) {
    const auto until = std::min(writer.peer.deadline, Clock::now() + 250ms);
    while (Clock::now() < until) {
        const auto bytes = capture::frame();
        if (bytes.empty()) {
            std::this_thread::sleep_for(2ms);
            continue;
        }
        struct Release {
            ~Release() { capture::release(); }
        } release;
        if (bytes.size() > max_jpeg) {
            return EMSGSIZE;
        }
        if (!jpeg(bytes)) {
            return EBADMSG;
        }
        return send_packet(writer, trial, true, bytes);
    }
    return ENODATA;
}

int exchange(Connection peer, Trial& trial) {
    const Header request{htonl(start), htonl(trial.result.run), htonl(trial.fps), htonl(blocks)};
    if (const int error = peer.write_header(request)) {
        return error;
    }
    Writer writer{peer, trial.writes, {}};
    const auto epoch = Clock::now();
    for (unsigned i = 0; i < blocks; ++i) {
        std::this_thread::sleep_until(std::min(peer.deadline, epoch + i * 20ms));
        if (const int error = send_packet(writer, trial, false, tone(i))) {
            return error;
        }
        if (i % (50 / trial.fps) == 0) {
            if (const int error = send_picture(writer, trial)) {
                return error;
            }
        }
    }
    if (const int error = writer.flush()) {
        return error;
    }
    if (shutdown(peer.fd, SHUT_WR) < 0) {
        return errno;
    }
    Header reply{};
    if (const int error = peer.read_header(reply)) {
        return error;
    }
    const Header expected{htonl(ack), htonl(trial.result.run), htonl(trial.result.bytes), htonl(trial.crc)};
    return reply == expected ? peer.finish() : EPROTO;
}
#endif

int connected(Connection peer, Trial& trial) {
    const auto begin = Clock::now();
    const int error = exchange(peer, trial);
    const auto end = Clock::now();
    trial.result.elapsed_us = duration_cast<microseconds>(end - begin).count();
    return end >= peer.deadline ? ETIMEDOUT : error;
}

int run(const char* host, std::uint16_t port, unsigned timeout_ms, Trial& trial) {
    const auto deadline = Clock::now() + milliseconds{timeout_ms};
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(port);
    if (!host || !port || !timeout_ms || inet_pton(AF_INET, host, &address.sin_addr) != 1) {
        return EINVAL;
    }
    const auto* target = reinterpret_cast<const sockaddr*>(&address);
    Socket socket{::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)};
    if (const int error = socket.configure()) {
        return error;
    }
#ifdef CONFIG_HALOW_AP_MODE
    const int yes = 1;
    if (setsockopt(socket.fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) < 0 ||
        bind(socket.fd, target, sizeof(address)) < 0 || listen(socket.fd, 1) < 0) {
        return errno;
    }
    for (;;) {
        if (const int error = Connection{socket.fd, deadline}.wait_for(POLLIN)) {
            return error;
        }
        Socket client{accept(socket.fd, nullptr, nullptr)};
        if (client.fd < 0 && (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)) {
            continue;
        }
        if (const int error = client.configure()) {
            return error;
        }
        return connected({client.fd, deadline}, trial);
    }
#else
    if (!supported(trial.fps)) {
        return EINVAL;
    }
    const int yes = 1;
    if (trial.writes == Writes::immediate &&
        setsockopt(socket.fd, IPPROTO_TCP, TCP_NODELAY, &yes, sizeof(yes)) < 0) {
        return errno;
    }
    const Connection peer{socket.fd, deadline};
    if (connect(socket.fd, target, sizeof(address)) < 0) {
        if (errno != EINPROGRESS) {
            return errno;
        }
        if (const int error = peer.wait_for(POLLOUT)) {
            return error;
        }
        int error{};
        socklen_t length = sizeof(error);
        if (getsockopt(socket.fd, SOL_SOCKET, SO_ERROR, &error, &length) < 0 || error) {
            return error ? error : errno;
        }
    }
    return connected(peer, trial);
#endif
}

Result measure(const char* host, std::uint16_t port, unsigned timeout_ms, Trial trial) {
    trial.result.error = run(host, port, timeout_ms, trial);
    const auto& result = trial.result;
    std::printf("MEDIA END role=%s run=%" PRIu32 " fps=%u audio=%u video=%u bytes=%" PRIu32
                " crc=%" PRIu32 " elapsed_us=%lld audio_gap_us=%lld video_gap_us=%lld buffer_us=%lld error=%d\n",
                role, result.run, trial.fps, trial.sound.count, trial.pictures.count, result.bytes, trial.crc,
                static_cast<long long>(result.elapsed_us), static_cast<long long>(trial.sound.gap.count()),
                static_cast<long long>(trial.pictures.gap.count()), static_cast<long long>(trial.buffer.count()),
                result.error);
    return result;
}

}  // namespace

#ifdef CONFIG_HALOW_AP_MODE
Result receive(const char* local, unsigned timeout_ms, std::uint16_t port) {
    return measure(local, port, timeout_ms, Trial{});
}
#else
Result send(const char* peer, std::uint32_t run, unsigned fps, unsigned timeout_ms, std::uint16_t port,
            Writes writes) {
    return measure(peer, port, timeout_ms, Trial{.result = {.run = run}, .fps = fps, .writes = writes});
}
#endif

}  // namespace stream
