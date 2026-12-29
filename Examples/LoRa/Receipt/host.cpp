#include "receipt.hpp"

#include <cstddef>
#include <expected>

#include <openssl/crypto.h>
#include <openssl/evp.h>
#include <openssl/opensslv.h>

#if !defined(OPENSSL_VERSION_MAJOR) || OPENSSL_VERSION_MAJOR < 3
#error "The receipt host checks require OpenSSL 3 or newer."
#endif

namespace receipt {

std::expected<Tag, Error> sign(const Key& key, const Body& body) {
    Tag tag{};
    std::size_t written{};
    const auto result = EVP_Q_mac(nullptr, "HMAC", nullptr, "SHA256", nullptr,
                                  key.data(), key.size(), body.data(), body.size(),
                                  tag.data(), tag.size(), &written);
    if (!result || written != tag.size()) {
        return std::unexpected(Error::crypto);
    }
    return tag;
}

std::expected<bool, Error> verify(const Key& key, const Body& body, const Tag& tag) {
    const auto computed = sign(key, body);
    if (!computed) {
        return std::unexpected(computed.error());
    }
    return CRYPTO_memcmp(computed->data(), tag.data(), tag.size()) == 0;
}

}  // namespace receipt
