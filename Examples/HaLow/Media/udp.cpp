#include "udp.hpp"
#include "signal.hpp"

#ifdef ESP_PLATFORM
#include <sdkconfig.h>
#include <sys/poll.h>
#else
#include <poll.h>
#endif
#ifndef CONFIG_HALOW_AP_MODE
#include "capture.hpp"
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

namespace datagram {
namespace {

using namespace std::chrono;
using Clock = steady_clock;
using media_signal::Payload;
using media_signal::Word;
using media_signal::update;

constexpr Word audio = 0x41554432;  // AUD2
constexpr Word video = 0x4a504732;  // JPG2
constexpr Word finish = 0x454e4432; // END2
constexpr Word summary = 0x41434b32; // ACK2
constexpr unsigned chunk = 1152;
constexpr unsigned capacity = chunk * 10;
constexpr unsigned blocks = 500;
constexpr unsigned pictures = 50;

// A record travels as big-endian words followed by the payload. The last
// word checks the preceding header and this fragment. A separate CRC covers
// the entire JPEG so fragments from different images cannot silently mix.
using Header = std::array<Word, 7>; // kind, run, seq, image size, fragment index, image CRC, CRC
using Report = std::array<Word, 8>; // audio, video, bytes, late audio/video, gaps in us, bad CRCs
static_assert(sizeof(Header) == 28 && sizeof(Report) == 32);

struct Packet {
    std::array<std::uint8_t, sizeof(Header) + chunk + 1> bytes; // detect overlong datagrams
    Header header{};
    Payload payload;

    bool parse(std::size_t n) {
        if (n < sizeof(Header) || n == bytes.size()) {
            return false;
        }
        std::memcpy(header.data(), bytes.data(), sizeof(Header));
        payload = std::span{bytes}.subspan(sizeof(Header), n - sizeof(Header));
        for (auto& word : header) {
            word = ntohl(word);
        }
        return header[6] == update(update(0, Payload{bytes}.first(24)), payload);
    }

    bool send_to(int fd, const sockaddr_in& target, Header fields, Payload data = {}) {
        for (auto& word : fields) {
            word = htonl(word);
        }
        std::memcpy(bytes.data(), fields.data(), 24);
        const auto crc = htonl(update(update(0, Payload{bytes}.first(24)), data));
        std::memcpy(bytes.data() + 24, &crc, sizeof(crc));
        if (!data.empty()) {
            std::memcpy(bytes.data() + sizeof(Header), data.data(), data.size());
        }
        const auto n = sizeof(Header) + data.size();
        return sendto(fd, bytes.data(), n, MSG_DONTWAIT, reinterpret_cast<const sockaddr*>(&target),
                      sizeof(target)) == static_cast<ssize_t>(n);
    }
};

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

bool same_peer(const sockaddr_in& a, const sockaddr_in& b) {
    return a.sin_port == b.sin_port && a.sin_addr.s_addr == b.sin_addr.s_addr;
}

struct Trial {
    Pacing pacing{};
    Packet packet{};
    sockaddr_in peer{};
    Word run{};
    Report counts{};
    Clock::time_point started{};

    // Return the next packet length, zero on timeout or a negative errno.
    int next(int fd, sockaddr_in& from, Clock::time_point deadline) {
        for (;;) {
            const auto left = ceil<milliseconds>(deadline - Clock::now());
            if (left <= 0ms) {
                return 0;
            }
            pollfd input{fd, POLLIN, 0};
            const int ready = poll(&input, 1, static_cast<int>(left.count()));
            if (ready < 0 && errno != EINTR) {
                return -errno;
            }
            if (ready <= 0) {
                continue;
            }
            if (!(input.revents & POLLIN)) {
                return -EIO;
            }
            socklen_t size = sizeof(from);
            const auto n = recvfrom(fd, packet.bytes.data(), packet.bytes.size(), MSG_DONTWAIT,
                                    reinterpret_cast<sockaddr*>(&from), &size);
            if (Clock::now() >= deadline) {
                return 0;
            }
            if (n > 0) {
                return n;
            }
            if (n < 0 && errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK) {
                return -errno;
            }
        }
    }
};

#ifdef CONFIG_HALOW_AP_MODE
constexpr auto role = "ap";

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

struct Receiver {
    std::array<bool, blocks> heard{};
    std::array<Clock::time_point, pictures> shown{};
    Clock::time_point epoch{};
    Track sound{}, images{};
    Word bytes{}, bad{};
    unsigned late{};
    unsigned current{};
    unsigned mask{};
    Word size{}, crc{};

    void accept(const Packet& packet, Clock::time_point now) {
        const auto [kind, run, seq, length, index, checksum, check] = packet.header;
        const auto payload = packet.payload;
        if (kind == audio && seq < blocks && !heard[seq] && !length && !index && !checksum) {
            if (!std::ranges::equal(payload, media_signal::tone(seq))) {
                ++bad;
                return;
            }
            if (!sound.count) {
                epoch = now - seq * 20ms; // Correct for missing initial blocks.
            }
            heard[seq] = true;
            late += now > epoch + seq * 20ms + 200ms;
            sound.complete(now);
            bytes += payload.size();
            return;
        }

        // One bounded reassembly slot. Evict an incomplete older JPEG when
        // a newer one starts. Reordering within the active JPEG is harmless.
        static std::array<std::uint8_t, capacity> slot;
        if (kind != video || seq >= pictures || seq < current || length < 4 || length > capacity ||
            index >= 10 || index * chunk >= length ||
            payload.size() != std::min<Word>(chunk, length - index * chunk)) {
            return;
        }
        if (!mask || seq > current) {
            current = seq;
            size = length;
            crc = checksum;
            mask = 0;
        }
        if (size != length || crc != checksum || (mask & (1U << index))) {
            return;
        }
        std::memcpy(slot.data() + index * chunk, payload.data(), payload.size());
        mask |= 1U << index;
        if (mask != (1U << ((size + chunk - 1) / chunk)) - 1) {
            return;
        }
        const auto image = Payload{slot}.first(size);
        if (media_signal::jpeg(image) && update(0, image) == crc) {
            shown[current] = now;
            images.complete(now);
            bytes += size;
        } else {
            ++bad;
        }
        ++current;
        mask = 0;
    }

    Report report() const {
        Word late_frames{};
        for (unsigned i = 0; i < shown.size(); ++i) {
            if (shown[i] != Clock::time_point{} && shown[i] > epoch + i * 200ms + 200ms) {
                ++late_frames;
            }
        }
        return {sound.count, images.count, bytes, late, late_frames, static_cast<Word>(sound.gap.count()),
                static_cast<Word>(images.gap.count()), bad};
    }
};

int exchange(int fd, const sockaddr_in& address, Trial& trial) {
    if (bind(fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) < 0) {
        return errno;
    }
    Receiver receiver;
    auto deadline = Clock::now() + 7s;
    bool finishing{};
    for (;;) {
        sockaddr_in from{};
        const int n = trial.next(fd, from, deadline);
        if (n < 0) {
            return -n;
        }
        if (!n) {
            break;
        }
        if (trial.started != Clock::time_point{} && !same_peer(from, trial.peer)) {
            continue;
        }
        if (!trial.packet.parse(n)) {
            ++receiver.bad;
            continue;
        }
        const auto& h = trial.packet.header;
        const auto now = Clock::now();
        // A late packet from the previous trial must not select the peer.
        if (trial.run != h[1]) {
            continue;
        }
        if (trial.started == Clock::time_point{}) {
            if (h[0] != audio && h[0] != video) {
                continue;
            }
            trial.started = now;
            deadline = now + 12s;
            trial.peer = from;
        }
        if (h[0] == finish && trial.packet.payload.empty() && !finishing) {
            deadline = std::min(deadline, now + 250ms);
            finishing = true;
        }
        receiver.accept(trial.packet, now);
    }
    trial.counts = receiver.report();
    if (!receiver.sound.count) {
        return ETIMEDOUT; // No audio clock reference.
    }
    auto wire = trial.counts;
    for (auto& word : wire) {
        word = htonl(word);
    }
    bool sent{};
    for (unsigned i = 0; i < 4; ++i) {
        if (i) {
            std::this_thread::sleep_for(50ms);
        }
        sent |= trial.packet.send_to(fd, trial.peer, {summary, trial.run},
                                     {reinterpret_cast<const std::uint8_t*>(wire.data()), sizeof(wire)});
    }
    return sent ? 0 : EIO;
}

#else
constexpr auto role = "station";

int exchange(int fd, const sockaddr_in& address, Trial& trial) {
    unsigned audio_sent{}, video_sent{}, fragments{};
    trial.started = Clock::now();
    for (unsigned frame = 0; frame < pictures; ++frame) {
        Payload image;
        Word crc{};
        unsigned sent{};
        for (unsigned slot = 0; slot < 10; ++slot) {
            const Word seq = frame * 10 + slot;
            const auto due = trial.started + seq * 20ms;
            std::this_thread::sleep_until(due);
            if (Clock::now() >= due + 20ms) {
                continue;
            }
            audio_sent += trial.packet.send_to(fd, address, {audio, trial.run, seq}, media_signal::tone(seq));
            if (!slot) {
                image = capture::frame();
                if (image.size() <= capacity && media_signal::jpeg(image)) {
                    crc = update(0, image);
                }
            }
            if (image.size() > capacity || !media_signal::jpeg(image) || sent >= image.size()) {
                continue;
            }
            // Keep fragment identity independent of the transmit slot.
            // For five fragments compare slots 0 through 4 with 0, 2, 4, 6, 8.
            const Word index = sent / chunk;
            const auto parts = (image.size() + chunk - 1) / chunk;
            const auto scheduled = trial.pacing == Pacing::spread ? index * 10 / parts : index;
            if (scheduled != slot || Clock::now() >= due + 20ms) {
                continue;
            }
            const auto data = image.subspan(sent, std::min<std::size_t>(chunk, image.size() - sent));
            if (trial.packet.send_to(fd, address, {video, trial.run, frame, static_cast<Word>(image.size()),
                                                   index, crc}, data)) {
                ++fragments;
                sent += data.size();
                video_sent += sent == image.size();
            }
        }
        if (!image.empty()) {
            capture::release();
        }
    }
    std::printf("UDP SENT run=%" PRIu32 " audio=%u video=%u fragments=%u\n",
                trial.run, audio_sent, video_sent, fragments);

    const auto deadline = trial.started + 14s;
    while (Clock::now() < deadline) {
        trial.packet.send_to(fd, address, {finish, trial.run});
        const auto until = std::min(deadline, Clock::now() + 100ms);
        sockaddr_in from{};
        const int n = trial.next(fd, from, until);
        if (n < 0) {
            return -n;
        }
        if (n <= 0 || !same_peer(address, from) || !trial.packet.parse(n)) {
            continue;
        }
        const auto& fields = trial.packet.header;
        if (fields[0] != summary || fields[1] != trial.run || trial.packet.payload.size() != sizeof(Report)) {
            continue;
        }
        Report report{};
        std::memcpy(report.data(), trial.packet.payload.data(), sizeof(report));
        for (auto& word : report) {
            word = ntohl(word);
        }
        if (!report[0] || report[0] > audio_sent || report[1] > video_sent ||
            report[3] > report[0] || report[4] > report[1] ||
            report[2] < 640 * report[0] + 4 * report[1] || report[2] > 640 * report[0] + capacity * report[1]) {
            continue;
        }
        trial.counts = report;
        return 0;
    }
    return ETIMEDOUT;
}
#endif

stream::Result measure(const char* host, Word run, Pacing pacing) {
    Trial trial;
    trial.pacing = pacing;
    trial.run = run;
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(42225);
    Socket socket;
    int error{};
    if (socket.fd < 0 || fcntl(socket.fd, F_SETFL, O_NONBLOCK) < 0) {
        error = errno;
    } else if (!host || inet_pton(AF_INET, host, &address.sin_addr) != 1) {
        error = EINVAL;
    } else {
        error = exchange(socket.fd, address, trial);
    }
    const auto elapsed = trial.started == Clock::time_point{} ? 0LL :
                         static_cast<long long>(duration_cast<microseconds>(Clock::now() - trial.started).count());
    if (error) {
        std::printf("UDP FAILED role=%s run=%" PRIu32 " elapsed_us=%lld error=%d\n", role, run, elapsed, error);
        return {.run = run, .elapsed_us = elapsed, .error = error};
    }
    const auto [sound, images, bytes, late, late_frames, gap, frame_gap, bad] = trial.counts;
    std::printf("UDP END role=%s run=%" PRIu32 " audio=%" PRIu32 " video=%" PRIu32 " bytes=%" PRIu32
                " audio_lost=%u video_lost=%u audio_late=%" PRIu32 " video_late=%" PRIu32
                " audio_gap_us=%" PRIu32 " video_gap_us=%" PRIu32 " bad=%" PRIu32 " elapsed_us=%lld error=%d\n",
                role, trial.run, sound, images, bytes, static_cast<unsigned>(blocks - sound),
                static_cast<unsigned>(pictures - images), late, late_frames, gap, frame_gap, bad, elapsed, error);
    return {.run = trial.run, .bytes = bytes, .elapsed_us = elapsed, .error = error};
}

}  // namespace

#ifdef CONFIG_HALOW_AP_MODE
stream::Result receive(const char* local, std::uint32_t run) {
    return measure(local, run, Pacing::consecutive);
}
#else
stream::Result send(const char* peer, std::uint32_t run, Pacing pacing) {
    return measure(peer, run, pacing);
}
#endif
}  // namespace datagram
