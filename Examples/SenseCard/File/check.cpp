#include "main/trial.hpp"

#include <cassert>
#include <cstring>
#include <string_view>

namespace {

using trial::Block;
using trial::Request;
constexpr auto bytes = trial::blocks * sizeof(Block);
std::array<Block, trial::blocks> image;
Block data;

void commands() {
    trial::Console console;
    const auto send = [&](std::string_view line) {
        for (const auto c : line) {
            assert(console.accept(c) == Request::none);
        }
        return console.accept('\n');
    };
    assert(send("") == Request::none);
    assert(send("HELLO\r") == Request::hello);
    for (const auto line : {"CREATE", "CREATE DISPOSABLE ", "CREATE DISPOSABLE\rextra",
                            "CREATE DISPOSABLE file.bin", "CREATE DISPOSABLE_____________________"}) {
        assert(send(line) == Request::refused);
    }
    assert(send("CREATE DISPOSABLE\r") == Request::create);
    assert(send("CREATE DISPOSABLE") == Request::refused);
    assert(send("HELLO") == Request::hello);
}

struct Card {
    std::string_view fault{};
    bool cleanup_faults{};
    bool bus{}, mounted{}, exists{}, synced{}, opened{};
    unsigned writes{}, reads{};
    std::int64_t time{};

    int start_bus() {
        assert(!bus);
        bus = fault != "bus";
        return bus ? 0 : 1;
    }
    int mount() {
        assert(bus && !mounted);
        mounted = fault != "mount";
        return mounted ? 0 : 2;
    }
    int unmount() {
        assert(mounted && !opened);
        mounted = false;
        return fault == "unmount" || cleanup_faults ? 3 : 0;
    }
    int free_bus() {
        assert(bus && !mounted);
        bus = false;
        return fault == "release" || cleanup_faults ? 4 : 0;
    }
    std::int64_t now_us() { return time += 123; }

    int open(int flags) {
        assert(mounted && !opened);
        if (flags == O_RDONLY) {
            assert(synced && writes == trial::blocks);
            if (fault == "reopen") {
                errno = ENOENT;
                return -1;
            }
        } else {
            assert(flags == (O_WRONLY | O_CREAT | O_EXCL));
            if (exists) {
                errno = EEXIST;
                return -1;
            }
            exists = true;
        }
        opened = true;
        return 7;
    }
    int write(const Block& chunk) {
        assert(opened && exists && !synced && writes < trial::blocks);
        if (writes == 1 && fault == "write") {
            errno = ENOSPC;
            return -1;
        }
        if (writes == 1 && fault == "short_write") {
            return 512;
        }
        for (unsigned page = 0; page < 16; ++page) {
            assert(chunk[256 * page] == writes);
            assert(chunk[256 * page + 1] == std::uint8_t(writes + page + 1));
        }
        image[writes++] = chunk;
        return chunk.size();
    }
    int sync() {
        assert(opened && !synced && writes == trial::blocks);
        if (fault == "sync") {
            errno = EIO;
            return -1;
        }
        synced = true;
        return 0;
    }
    int close() {
        assert(opened);
        opened = false;
        if (cleanup_faults || fault == (reads ? "close_read" : "close_write")) {
            errno = EBADF;
            return -1;
        }
        return 0;
    }
    int read(void* out, std::size_t count) {
        assert(opened && synced);
        if (reads == trial::blocks) {
            assert(count == 1);
            if (fault == "eof") {
                errno = EIO;
                return -1;
            }
            return fault == "extra" ? 1 : 0;
        }
        assert(count == sizeof(Block));
        if (reads == 1 && fault == "read") {
            errno = EIO;
            return -1;
        }
        if (reads == 1 && fault == "short_read") {
            return 0;
        }
        if (fault == "sector" && reads == 0) {
            std::memcpy(image[0].data() + 512, image[34].data(), 512);
        }
        if (fault == "mismatch" && reads == trial::blocks - 1) {
            image.back().back() ^= 0x80;
        }
        std::memcpy(out, image[reads++].data(), count);
        return count;
    }
};

void complete_then_existing() {
    Card card;
    trial::Record record;
    assert(trial::run(card, data, record));
    assert(!card.bus && card.synced && card.reads == trial::blocks);
    assert(record.accepted == bytes && record.verified == bytes && record.sync_us == 123);
    for (const auto us : record.write_us) {
        assert(us == 123);
    }
    for (const auto us : record.read_us) {
        assert(us == 123);
    }
    Card next{.exists = true};
    trial::Record second;
    const auto status = trial::run(next, data, second);
    assert(!status && std::string_view(status.error().step) == "create" && status.error().code == EEXIST);
    assert(!next.bus && !next.reads && !next.writes && !second.verified && second.sync_us == -1);
}

void failures() {
    for (const std::string_view step : {"bus", "mount", "write", "short_write", "sync", "close_write",
                                        "reopen", "read", "short_read", "mismatch", "eof", "extra",
                                        "close_read", "unmount", "release"}) {
        Card card{.fault = step};
        trial::Record record;
        const auto status = trial::run(card, data, record);
        assert(!status && status.error().step == (step == "extra" ? "eof" : step));
        assert(!card.bus && !card.mounted && !card.opened);
        if (step == "write" || step == "short_write") {
            assert(record.accepted == sizeof(Block) + (step == "write" ? 0 : 512));
            assert(record.sync_us == -1 && !card.synced && !card.reads);
        }
        if (step == "sync" || step == "close_write" || step == "reopen") {
            assert(record.accepted == bytes && !card.reads);
        }
        if (step == "mismatch") {
            assert(record.verified == bytes - sizeof(Block));
        }
    }
    Card swapped{.fault = "sector"};
    trial::Record damaged;
    const auto read = trial::run(swapped, data, damaged);
    assert(!read && std::string_view(read.error().step) == "mismatch" && damaged.verified == 0);
    Card card{.fault = "write", .cleanup_faults = true};
    trial::Record record;
    const auto result = trial::run(card, data, record);
    assert(!result && result.error().code == ENOSPC && !card.bus);
    assert(record.close_errno == EBADF && record.unmount == 3 && record.release == 4);
}

}  // namespace

int main() {
    commands();
    complete_then_existing();
    failures();
}
