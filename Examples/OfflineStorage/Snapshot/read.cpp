#include "flash_ring.hpp"
#include "partition.hpp"

#include <cstdio>
#include <filesystem>
#include <format>
#include <fstream>
#include <iterator>
#include <string>
#include <system_error>

namespace {

bool load(const char* path) {
    std::error_code error;
    if (!std::filesystem::is_regular_file(path, error)) {
        return false;
    }
    std::ifstream file{path, std::ios::binary};
    auto& bytes = snapshot::image;
    return file.read(reinterpret_cast<char*>(bytes.data()), bytes.size()) &&
           file.peek() == std::ifstream::traits_type::eof() && !file.bad();
}

int fail(const char* message) {
    std::fprintf(stderr, "Snapshot: %s\n", message);
    return 1;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2 || !load(argv[1])) {
        return fail("expected one readable 262144-byte outbox file");
    }
    offline::FlashRing ring;
    if (!ring.open()) {
        return fail("FlashRing could not recover this outbox");
    }

    // Nothing reaches stdout until every pending head has been read and retired in RAM.
    std::string csv = "destination,boot,sequence,time_ms,ppm,temp_mc,rh_milli\n";
    const auto pending = ring.size();
    for (unsigned i = 0; i < pending; ++i) {
        const auto head = ring.oldest();
        if (!head || !*head) {
            return fail("could not read a pending sample");
        }
        const auto& row = **head;
        std::format_to(std::back_inserter(csv), "{:016x},{:016x},{},{},{},{},{}\n",
                       row.destination, row.boot, row.sequence, row.time_ms, row.ppm, row.temp_mc, row.rh_milli);
        if (!ring.acknowledge(row.id())) {
            return fail("could not advance through the RAM copy");
        }
    }
    if (ring.size() || !ring.open() || ring.size()) {
        return fail("RAM copy did not reopen empty");
    }
    if (std::fwrite(csv.data(), 1, csv.size(), stdout) != csv.size() || std::fflush(stdout)) {
        return fail("could not write CSV");
    }
}
