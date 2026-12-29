#include "receipt.hpp"

#include <psa/crypto.h>

namespace receipt {
namespace {
constexpr auto algorithm = PSA_ALG_HMAC(PSA_ALG_SHA_256);

// Volatile import for this isolated exercise. Include import and destruction
// in the measured work, and never report success after failed cleanup.
auto with_key(const Key& bytes, psa_key_usage_t use, auto operation) {
    mbedtls_svc_key_id_t id{};
    using Outcome = decltype(operation(id));
    psa_key_attributes_t attributes = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attributes, PSA_KEY_TYPE_HMAC);
    psa_set_key_bits(&attributes, 256);
    psa_set_key_usage_flags(&attributes, use);
    psa_set_key_algorithm(&attributes, algorithm);
    const auto status = psa_import_key(&attributes, bytes.data(), bytes.size(), &id);
    psa_reset_key_attributes(&attributes);
    if (status != PSA_SUCCESS) {
        return Outcome{std::unexpected(Error::crypto)};
    }
    auto result = operation(id);
    if (psa_destroy_key(id) != PSA_SUCCESS) {
        return Outcome{std::unexpected(Error::crypto)};
    }
    return result;
}
}  // namespace

Result<Tag> sign(const Key& key, const Body& body) {
    return with_key(key, PSA_KEY_USAGE_SIGN_MESSAGE, [&](auto id) -> Result<Tag> {
        Tag tag{};
        std::size_t size{};
        if (psa_mac_compute(id, algorithm, body.data(), body.size(), tag.data(), tag.size(), &size)
                != PSA_SUCCESS || size != tag.size()) {
            return std::unexpected(Error::crypto);
        }
        return tag;
    });
}

Result<bool> verify(const Key& key, const Body& body, const Tag& tag) {
    return with_key(key, PSA_KEY_USAGE_VERIFY_MESSAGE, [&](auto id) -> Result<bool> {
        const auto status = psa_mac_verify(id, algorithm, body.data(), body.size(), tag.data(), tag.size());
        if (status == PSA_ERROR_INVALID_SIGNATURE) {
            return false;
        }
        if (status != PSA_SUCCESS) {
            return std::unexpected(Error::crypto);
        }
        return true;
    });
}
}  // namespace receipt
