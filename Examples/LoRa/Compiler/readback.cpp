#include <algorithm>
#include <array>
#include <expected>

using Bytes = std::array<unsigned char, 3>;
struct Failure {
    const char* stage;
    int code;
};

// Compile only. No SDK headers, hardware access or implementation of these calls.
extern int read_radio(unsigned char* rx);
extern void fail(const char* stage, int code);
extern void show(unsigned char x, unsigned char y, unsigned char z);

static std::expected<Bytes, Failure> readback(bool with_type) {
    unsigned char rx[3]{};
    const auto code = read_radio(rx);
    if (code) {
        return std::unexpected(Failure{"read", code});
    }
    const auto count = with_type ? 3 : 2;
#ifdef RETURN_BYTES
    Bytes bytes{};
    std::copy_n(rx, count, bytes.begin());
#else
    std::expected<Bytes, Failure> bytes;
    std::copy_n(rx, count, bytes->begin());
#endif
    return bytes;
}

void test(bool with_type) {
    const auto value = readback(with_type);
    if (!value) {
        fail(value.error().stage, value.error().code);
        return;
    }
    show((*value)[0], (*value)[1], (*value)[2]);
}
