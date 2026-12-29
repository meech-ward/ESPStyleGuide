#include "batches.hpp"
#include "brightness.hpp"

namespace {
using percentage::Error;
struct Sample {
    std::string_view text;
    unsigned output;
};
constexpr unsigned code(Error e) {
    return 256u + static_cast<unsigned>(e);
}
constexpr Sample inputs[] = {
    {"0", 0}, {"1", 3}, {"050", 128}, {"100", 255}, {"099", 252},
    {"101", code(Error::out_of_range)}, {"4294967296", code(Error::out_of_range)},
    {"-1", code(Error::malformed)}, {" 1", code(Error::malformed)}, {"+5", code(Error::malformed)},
    {"2x", code(Error::malformed)}, {"", code(Error::malformed)},
    {std::string_view{"3\0", 2}, code(Error::malformed)}
};

template<unsigned Count>
bool status(const void* data, unsigned index) {
    const auto& item = static_cast<const Sample*>(data)[index % Count];
    std::uint8_t level{};
    const auto error = percentage::with_status(item.text, level);
    return (error == Error::ok ? level : code(error)) == item.output;
}

template<unsigned Count, auto Parse>
bool expected(const void* data, unsigned index) {
    const auto& item = static_cast<const Sample*>(data)[index % Count];
    const auto result = Parse(item.text);
    return (result ? *result : code(result.error())) == item.output;
}
template<unsigned Count>
bool check(const char* name, unsigned repeats) {
    return batches::compare<4>(name, inputs, Count * repeats,
                               {status<Count>, expected<Count, percentage::with_direct>,
                                expected<Count, percentage::with_guard>,
                                expected<Count, percentage::with_chain>});
}
}  // namespace

bool check_parser() {
    // The first five fields are valid. The complete corpus contains eight failures.
    return check<5>("valid", 2560) && check<std::size(inputs)>("mixed", 1024);
}
