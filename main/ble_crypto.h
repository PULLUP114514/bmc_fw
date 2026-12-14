#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef ESP_PLATFORM
#include "psa/crypto.h"
typedef struct {
    psa_key_id_t id;
    bool valid;
} ble_crypto_p256_key_t;
#else
typedef struct {
    void *pkey;
    bool valid;
} ble_crypto_p256_key_t;
#endif

bool ble_crypto_init(void);
void ble_crypto_random(uint8_t *out, size_t len);
bool ble_crypto_sha256(const uint8_t *data, size_t len, uint8_t out[32]);
bool ble_crypto_hmac_sha256(const uint8_t *key, size_t key_len,
                            const uint8_t *msg, size_t msg_len, uint8_t out[32]);
bool ble_crypto_hkdf_sha256(const uint8_t *salt, size_t salt_len,
                            const uint8_t *ikm, size_t ikm_len,
                            const uint8_t *info, size_t info_len,
                            uint8_t *okm, size_t okm_len);

bool ble_crypto_p256_keygen(ble_crypto_p256_key_t *key, uint8_t pub65[65]);
bool ble_crypto_p256_validate_pub(const uint8_t pub65[65]);
bool ble_crypto_p256_ecdh(const ble_crypto_p256_key_t *key,
                          const uint8_t peer_pub65[65], uint8_t z32[32]);
void ble_crypto_p256_destroy(ble_crypto_p256_key_t *key);

bool ble_crypto_aes128_gcm_seal(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *plain, size_t plain_len,
                                uint8_t *out_ct_and_tag);
bool ble_crypto_aes128_gcm_open(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *in_ct_and_tag, size_t in_len,
                                uint8_t *plain);

bool ble_ct_equal(const void *a, const void *b, size_t len);
void ble_zeroize(void *ptr, size_t len);
