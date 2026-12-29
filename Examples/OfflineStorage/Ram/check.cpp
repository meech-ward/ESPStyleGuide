#include "ram.hpp"

#include <cassert>

using namespace offline;

constexpr Sample sample(std::uint32_t n) {
    return {0xaabbccdd11223344, 5'000ULL * n, 7, n, -45'000, 100'000, 777};
}

int main() {
    constexpr auto record = sample(UINT32_MAX);
    static_assert(decode(encode(record)) == record);
    for (unsigned bit = 0; bit < 384; ++bit) {
        auto data = encode(record);
        data[bit / 8] ^= std::byte(1 << (bit % 8));
        assert(decode(data) == std::unexpected(Error::corrupt));
    }
    Ram<3> fifo;
    assert(fifo.open() && fifo.oldest() == Next{std::nullopt});
    assert(fifo.append(sample(0)) == std::unexpected(Error::invalid));
    assert(fifo.acknowledge(record.id()) == std::unexpected(Error::stale));
    assert(fifo.append(sample(1)) && fifo.append(sample(2)));
    for (unsigned n = 1; n <= 10'000; ++n) {
        assert(fifo.append(sample(n + 2)));
        assert(fifo.append(sample(n + 3)) == std::unexpected(Error::full));
        assert(fifo.size() == 3 && fifo.oldest() == Next{sample(n)});
        assert(fifo.acknowledge(sample(n+1).id()) == std::unexpected(Error::stale));
        assert(fifo.acknowledge({1, n}) == std::unexpected(Error::stale));
        assert(fifo.acknowledge(sample(n).id()));
        assert(fifo.acknowledge(sample(n).id()) == std::unexpected(Error::stale));
    }
    assert(fifo.size() == 2);
    Ram<3> reset;
    assert(reset.open() && reset.size() == 0);
}
