#include "choice.hpp"
#include "brightness.hpp"
#include "decimal.hpp"

namespace {
#if defined(USE_STATUS) || defined(USE_DIRECT) || defined(USE_GUARD) || defined(USE_CHAIN)
// Three independently read bytes allow both syntax errors and input above 100.
volatile char input[] = {'0', '5', '0'};
#else
volatile unsigned input = 50;
#endif
volatile unsigned output;
}

extern "C" void app_main() {
    // The same observable input and sink keep the operation in the final ELF.
#if defined(USE_STATUS) || defined(USE_DIRECT) || defined(USE_GUARD) || defined(USE_CHAIN)
    using namespace percentage;
    const char data[] = {input[0], input[1], input[2]};
    const std::string_view field{data, sizeof data};
#if defined(USE_STATUS)
    Level level{};
    const auto status = with_status(field, level);
    output = status == Error::ok ? level : 256u + static_cast<unsigned>(status);
#else
#if defined(USE_CHAIN)
    const auto level = with_chain(field);
#elif defined(USE_DIRECT)
    const auto level = with_direct(field);
#else
    const auto level = with_guard(field);
#endif
    output = level ? *level : 256u + static_cast<unsigned>(level.error());
#endif
#else
    decimal::Buffer buffer{};
#if defined(USE_CHARS)
    const auto size = decimal::chars(input, buffer);
#elif defined(USE_PRINT)
    const auto size = decimal::print(input, buffer);
#elif defined(USE_FORMAT)
    const auto size = decimal::format(input, buffer);
#else
#error Select a measurement case
#endif
    unsigned checksum = 0;
    for (int i = 0; i < size; ++i) checksum = 31u * checksum + static_cast<unsigned>(buffer[i]);
    output = checksum;
#endif
}
