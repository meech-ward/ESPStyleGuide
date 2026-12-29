#include "main/decoder.hpp"

#include <cstdio>
#include <cstdlib>
#include <source_location>
#include <string>

namespace {
using namespace std::string_view_literals;
using namespace wnb;

void check(bool condition, std::source_location where = std::source_location::current()) {
    if (!condition) {
        std::fprintf(stderr, "UART decoder check failed at line %u\n", where.line());
        std::exit(1);
    }
}

void incomplete(Decoder& decoder, std::string_view chunk) {
    for (char byte : chunk) {
        const auto event = decoder.push(byte);
        check(event && !*event && decoder.partial());
    }
}

void complete(Decoder& decoder, char last, Event::Kind kind, std::string_view bytes) {
    const auto event = decoder.push(last);
    check(event && *event && !decoder.partial());
    check((*event)->kind == kind && (*event)->data == bytes);
}

void split_reads() {
    Decoder decoder;
    check(!decoder.partial());
    for (char byte : "\n\r\n"sv) {
        const auto event = decoder.push(byte);
        check(event && !*event);
    }
    check(!decoder.partial());
    incomplete(decoder, "+CONNE");
    incomplete(decoder, "CTED\r");
    complete(decoder, '\n', Event::Kind::line, "+CONNECTED");
    // Two synthetic six-byte addresses, the observed HI type and a ten-byte payload.
    constexpr auto frame = "\x02\0\0\0\0\x01\x02\0\0\0\0\x02HIprobeC6y56"sv;
    static_assert(frame.size() == 24);
    incomplete(decoder, "+RXDA");
    incomplete(decoder, "TA:2");
    incomplete(decoder, "4\r\n");
    incomplete(decoder, frame.substr(0, 23));
    complete(decoder, frame.back(), Event::Kind::frame, frame);

    // No separator between consecutive frames or between a frame and a reply.
    constexpr auto binary = "\0OK\r\n+RXDATA:15\r\n\xff\n"sv;
    for (int i = 0; i < 2; ++i) {
        incomplete(decoder, "+RXDATA:" + std::to_string(binary.size()) + "\n");
        incomplete(decoder, binary.substr(0, binary.size() - 1));
        complete(decoder, '\n', Event::Kind::frame, binary);
    }
    incomplete(decoder, "OK");
    complete(decoder, '\n', Event::Kind::line, "OK");
}

void boundaries() {
    Decoder decoder;
    const std::string line(192, 'x');
    for (auto ending : {""sv, "\r"sv}) {
        incomplete(decoder, line);
        incomplete(decoder, ending);
        complete(decoder, '\n', Event::Kind::line, line);
    }
    std::string frame;
    for (int i = 0; i < 512; ++i) {
        frame.push_back(static_cast<char>(i));
        if (frame.size() >= 14) {
            incomplete(decoder, "+RXDATA:" + std::to_string(frame.size()) + "\r\n");
            incomplete(decoder, std::string_view{frame}.substr(0, frame.size() - 1));
            complete(decoder, frame.back(), Event::Kind::frame, frame);
        }
    }
}

void reject(std::string_view prefix, char last, Error reason) {
    Decoder decoder;
    incomplete(decoder, prefix);
    const auto event = decoder.push(last);
    check(!event && event.error() == reason && decoder.partial());
    for (char byte : "OK\r\n+RXDATA:14\r\n12345678901234\n"sv) {
        const auto more = decoder.push(byte);
        check(!more && more.error() == reason && decoder.partial());
    }
}

void failures() {
    reject(std::string(192, 'x'), '!', Error::line_too_long);
    reject(std::string(192, 'x') + "\r", '\r', Error::line_too_long);
    for (auto header : {"+RXDATA"sv, "+RXDATA="sv, "noise+RXDATA:14"sv, "+RXDATA:"sv,
                        "+RXDATA:0"sv, "+RXDATA:13"sv, "+RXDATA:513"sv, "+RXDATA:18446744073709551616"sv,
                        "+RXDATA:-14"sv, "+RXDATA:+14"sv, "+RXDATA: 14"sv, "+RXDATA:14 "sv,
                        "+RXDATA:14\0"sv, "+RXDATA:14\r\r"sv, "+RXDATA:14junk"sv}) {
        reject(header, '\n', Error::bad_header);
    }
}
}  // namespace

int main() {
    split_reads();
    boundaries();
    failures();
    std::printf("WNB decoder passed split replies, 14–512 byte frames and sticky errors. Host state %zu bytes.\n",
                sizeof(Decoder));
}
