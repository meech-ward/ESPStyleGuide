#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <expected>
#include <memory>
#include <span>
#include <string_view>
#include <thread>

namespace {
using namespace std::chrono;
using Clock = steady_clock;
using Deadline = Clock::time_point;
using Word = std::uint32_t;
using Bytes = std::span<unsigned char>;
constexpr Word chunk = 64 * 1024;
constexpr Word size = 4 * 1024 * 1024;
static_assert(size % chunk == 0);
using Block = std::array<unsigned char, chunk>;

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

int nonblocking(int fd) {
    return fd < 0 || fcntl(fd, F_SETFL, O_NONBLOCK) < 0 ? errno : 0;
}

int wait_for(int fd, short events, Deadline until) {
    for (;;) {
        const auto left = ceil<milliseconds>(until - Clock::now());
        if (left <= 0ms) {
            return ETIMEDOUT;
        }
        pollfd p{fd, events, 0};
        const auto ready = poll(&p, 1, static_cast<int>(left.count()));
        if (ready > 0) {
            return Clock::now() < until ? 0 : ETIMEDOUT;
        }
        if (ready < 0 && errno != EINTR) {
            return errno;
        }
    }
}

int dial(int fd, const sockaddr_in& peer, Deadline until) {
    if (connect(fd, reinterpret_cast<const sockaddr*>(&peer), sizeof(peer)) == 0) {
        return 0;
    }
    if (errno != EINPROGRESS) {
        return errno;
    }
    if (int error = wait_for(fd, POLLOUT, until)) {
        return error;
    }
    int error{};
    socklen_t length = sizeof(error);
    return getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &length) < 0 ? errno : error;
}

enum class Action { send, receive };

int transfer(int fd, Action action, Bytes bytes, Deadline until) {
    const bool writing = action == Action::send;
    while (!bytes.empty()) {
        if (Clock::now() >= until) {
            return ETIMEDOUT;
        }
        const auto n = writing ? send(fd, bytes.data(), bytes.size(), 0)
                               : recv(fd, bytes.data(), bytes.size(), 0);
        if (n > 0) {
            bytes = bytes.subspan(static_cast<std::size_t>(n));
        } else if (n == 0) {
            return ECONNRESET;
        } else if (errno == EAGAIN || errno == EWOULDBLOCK) {
            if (int error = wait_for(fd, writing ? POLLOUT : POLLIN, until)) {
                return error;
            }
        } else if (errno != EINTR) {
            return errno;
        }
    }
    return 0;
}

// One fixed file size and one outstanding block. No struct layout on the wire.
enum class Kind : Word { start = 1, checkpoint, data, ack, finish };
using Header = std::array<Word, 3>;
static_assert(sizeof(Header) == 12);

Bytes wire(Header& header) {
    return {reinterpret_cast<unsigned char*>(header.data()), sizeof(header)};
}

int tell(int fd, Kind kind, Word id, Word value, Deadline until) {
    Header header{htonl(static_cast<Word>(kind)), htonl(id), htonl(value)};
    return transfer(fd, Action::send, wire(header), until);
}

std::expected<Word, int> read_value(int fd, Kind kind, Word id, Deadline until) {
    Header header{};
    if (int error = transfer(fd, Action::receive, wire(header), until)) {
        return std::unexpected(error);
    }
    if (ntohl(header[0]) != static_cast<Word>(kind) || ntohl(header[1]) != id) {
        return std::unexpected(EPROTO);
    }
    return ntohl(header[2]);
}

int expect(int fd, Kind kind, Word id, Word wanted, Deadline until) {
    const auto value = read_value(fd, kind, id, until);
    if (!value) {
        return value.error();
    }
    return *value == wanted ? 0 : EPROTO;
}

unsigned char pattern(Word id, Word position) {
    return static_cast<unsigned char>((id >> ((position % 4) * 8)) ^
                                      (position >> 16) ^ (position >> 8) ^ position);
}

// Only complete, verified chunks advance the checkpoint. A storage failure
// ends the job. This temporary file survives TCP reconnects within one process.
class Destination {
public:
    Destination(int fd, Word id) : fd_{fd}, id_{id} {}

    Word offset() const {
        return verified_;
    }

    int append(const Block& bytes) {
        if (verified_ >= size || !matches(bytes, verified_)) {
            return EBADMSG;
        }
        if (pwrite(fd_, bytes.data(), chunk, verified_) != chunk) {
            return EIO;
        }
        verified_ += chunk;
        return 0;
    }

    int verify(Block& scratch) const {
        if (verified_ != size || lseek(fd_, 0, SEEK_END) != size) {
            return EIO;
        }
        for (Word offset = 0; offset < size; offset += chunk) {
            if (pread(fd_, scratch.data(), chunk, offset) != chunk || !matches(scratch, offset)) {
                return EIO;
            }
        }
        return 0;
    }

private:
    bool matches(const Block& bytes, Word offset) const {
        for (Word i = 0; i < chunk; ++i) {
            if (bytes[i] != pattern(id_, offset + i)) {
                return false;
            }
        }
        return true;
    }

    int fd_;
    Word id_;
    Word verified_{};
};

struct Job {
    Word id;
    bool loss;
    Deadline end;

    Deadline limit() const {
        return std::min(end, Clock::now() + 3s);
    }
};

int receive_file(int fd, const Job& job, Destination& file) {
    auto until = job.limit();
    if (int error = expect(fd, Kind::start, job.id, size, until)) {
        return error;
    }
    std::printf("RX OPEN offset=%u\n", file.offset());
    if (int error = tell(fd, Kind::checkpoint, job.id, file.offset(), until)) {
        return error;
    }
    Block bytes;
    while (file.offset() < size) {
        until = job.limit();
        if (int error = expect(fd, Kind::data, job.id, file.offset(), until)) {
            return error;
        }
        if (int error = transfer(fd, Action::receive, bytes, until)) {
            return error;
        }
        if (int error = file.append(bytes)) {
            return error;
        }
        if (file.offset() == size) {
            if (int error = file.verify(bytes)) {
                return error;
            }
            std::puts("RX VERIFIED bytes=4194304");
        }
        std::printf("RX COMMIT offset=%u\n", file.offset());
        if (job.loss && (file.offset() == size / 2 || file.offset() == size)) {
            std::printf("RX OMIT offset=%u\n", file.offset());
            return ECONNRESET;
        }
        if (int error = tell(fd, Kind::ack, job.id, file.offset(), until)) {
            return error;
        }
    }
    return expect(fd, Kind::finish, job.id, size, job.limit());
}

struct Progress {
    Word confirmed{};
    Word offered{};
    bool cut{};
};

int send_file(int fd, const Job& job, Progress& sent) {
    auto until = job.limit();
    if (int error = tell(fd, Kind::start, job.id, size, until)) {
        return error;
    }
    const auto offset = read_value(fd, Kind::checkpoint, job.id, until);
    if (!offset) {
        return offset.error();
    }
    // With one outstanding chunk, the only legitimate advance after
    // reconnect is the end of the last full chunk offered on this job.
    if (*offset != sent.confirmed && *offset != sent.offered) {
        return EPROTO;
    }
    std::printf("TX OPEN confirmed=%u offered=%u offset=%u\n", sent.confirmed, sent.offered, *offset);
    sent.confirmed = *offset;
    Block bytes;
    while (sent.confirmed < size) {
        until = job.limit();
        for (Word i = 0; i < chunk; ++i) {
            bytes[i] = pattern(job.id, sent.confirmed + i);
        }
        if (int error = tell(fd, Kind::data, job.id, sent.confirmed, until)) {
            return error;
        }
        if (job.loss && !sent.cut && sent.confirmed == size / 4) {
            sent.cut = true;
            if (int error = transfer(fd, Action::send, Bytes{bytes}.first(chunk / 2), until)) {
                return error;
            }
            std::printf("TX CUT offset=%u partial=%u\n", sent.confirmed, chunk / 2);
            return ECONNRESET;
        }
        if (int error = transfer(fd, Action::send, bytes, until)) {
            return error;
        }
        sent.offered = sent.confirmed + chunk;
        if (int error = expect(fd, Kind::ack, job.id, sent.offered, until)) {
            return error;
        }
        sent.confirmed = sent.offered;
        std::printf("TX ACK offset=%u\n", sent.confirmed);
    }
    return tell(fd, Kind::finish, job.id, size, job.limit());
}

bool transient(int error) {
    return error == ECONNRESET || error == EPIPE || error == ETIMEDOUT ||
           error == ECONNREFUSED || error == ENETUNREACH || error == EHOSTUNREACH;
}

int serve(int fd, sockaddr_in local, const Job& job) {
    std::unique_ptr<std::FILE, decltype(&std::fclose)> storage{std::tmpfile(), std::fclose};
    if (!storage) {
        return errno;
    }
    Destination file{fileno(storage.get()), job.id};
    const int yes = 1;
    socklen_t length = sizeof(local);
    if (setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, sizeof(yes)) < 0 ||
        bind(fd, reinterpret_cast<sockaddr*>(&local), length) < 0 || listen(fd, 2) < 0 ||
        getsockname(fd, reinterpret_cast<sockaddr*>(&local), &length) < 0) {
        return errno;
    }
    std::printf("RX READY id=%u port=%u\n", job.id, ntohs(local.sin_port));
    for (;;) {
        if (int error = wait_for(fd, POLLIN, job.end)) {
            return error;
        }
        Socket connection{accept(fd, nullptr, nullptr)};
        if (connection.fd < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) {
            continue;
        }
        if (int error = nonblocking(connection.fd)) {
            return error;
        }
        const int error = receive_file(connection.fd, job, file);
        if (!transient(error)) {
            return error;
        }
        std::printf("RX RETRY offset=%u error=%d\n", file.offset(), error);
    }
}

int send_once(sockaddr_in local, sockaddr_in peer, const Job& job, Progress& sent) {
    Socket connection{socket(AF_INET, SOCK_STREAM, 0)};
    if (int error = nonblocking(connection.fd)) {
        return error;
    }
    if (bind(connection.fd, reinterpret_cast<sockaddr*>(&local), sizeof(local)) < 0) {
        return errno;
    }
    if (int error = dial(connection.fd, peer, job.limit())) {
        return error;
    }
    return send_file(connection.fd, job, sent);
}

int upload(sockaddr_in local, sockaddr_in peer, const Job& job) {
    Progress sent;
    std::printf("TX START id=%u\n", job.id);
    while (Clock::now() < job.end) {
        const int error = send_once(local, peer, job, sent);
        if (!transient(error)) {
            return error;
        }
        std::printf("TX RETRY confirmed=%u offered=%u error=%d\n", sent.confirmed, sent.offered, error);
        std::this_thread::sleep_until(std::min(job.end, Clock::now() + 250ms));
    }
    return ETIMEDOUT;
}

bool parse(std::string_view input, Word& value) {
    const auto result = std::from_chars(input.data(), input.data() + input.size(), value);
    return result.ec == std::errc{} && result.ptr == input.end();
}
}  // namespace

int main(int argc, char** argv) {
    if (argc != 6) {
        std::fputs("Usage: resume listen|send loopback|ethernet PORT ID clean|loss\n", stderr);
        return 2;
    }
    const std::string_view role{argv[1]}, network{argv[2]}, mode{argv[5]};
    const bool loopback = network == "loopback";
    const bool receiver = role == "listen";
    Word port{}, id{};
    if ((!receiver && role != "send") || (!loopback && network != "ethernet") ||
        !parse(argv[3], port) || port > 65535 || (port < 1024 && !(receiver && loopback && !port)) ||
        (!loopback && port != 42226) || !parse(argv[4], id) || !id || (mode != "clean" && mode != "loss")) {
        return 2;
    }
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    std::signal(SIGPIPE, SIG_IGN);
    sockaddr_in server{}, client{};
    server.sin_family = client.sin_family = AF_INET;
    server.sin_port = htons(static_cast<std::uint16_t>(port));
    if (inet_pton(AF_INET, loopback ? "127.0.0.1" : "192.0.2.1", &server.sin_addr) != 1 ||
        inet_pton(AF_INET, loopback ? "127.0.0.1" : "192.0.2.2", &client.sin_addr) != 1) {
        return 2;
    }
    const auto start = Clock::now();
    const Job job{.id = id, .loss = mode == "loss", .end = start + 75s};
    int error{};
    if (receiver) {
        Socket listener{socket(AF_INET, SOCK_STREAM, 0)};
        error = nonblocking(listener.fd);
        if (!error) {
            error = serve(listener.fd, server, job);
        }
    } else {
        error = upload(client, server, job);
    }
    const auto elapsed = duration_cast<microseconds>(Clock::now() - start);
    std::printf("%s END id=%u elapsed_us=%lld error=%d\n", receiver ? "RX" : "TX", id,
                static_cast<long long>(elapsed.count()), error);
    return error != 0;
}
