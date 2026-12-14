#include "ble_crypto.h"
#include <stdlib.h>
#include <string.h>

#ifdef ESP_PLATFORM
#include "esp_random.h"
#else
#include <openssl/core_names.h>
#include <openssl/ec.h>
#include <openssl/evp.h>
#include <openssl/param_build.h>
#include <openssl/rand.h>
#endif

bool ble_ct_equal(const void *a, const void *b, size_t len)
{
    const volatile uint8_t *pa = (const volatile uint8_t *)a;
    const volatile uint8_t *pb = (const volatile uint8_t *)b;
    uint8_t diff = 0;
    for (size_t i = 0; i < len; ++i)
        diff |= (uint8_t)(pa[i] ^ pb[i]);
    return diff == 0;
}

void ble_zeroize(void *ptr, size_t len)
{
    volatile uint8_t *p = (volatile uint8_t *)ptr;
    while (len--) *p++ = 0;
}

#ifdef ESP_PLATFORM

bool ble_crypto_init(void)
{
    return psa_crypto_init() == PSA_SUCCESS;
}

void ble_crypto_random(uint8_t *out, size_t len)
{
    esp_fill_random(out, len);
}

bool ble_crypto_sha256(const uint8_t *data, size_t len, uint8_t out[32])
{
    size_t out_len = 0;
    return psa_hash_compute(PSA_ALG_SHA_256, data ? data : (const uint8_t *)"", len,
                            out, 32, &out_len) == PSA_SUCCESS && out_len == 32;
}

bool ble_crypto_p256_keygen(ble_crypto_p256_key_t *key, uint8_t pub65[65])
{
    if (!key || !pub65) return false;
    ble_crypto_p256_destroy(key);
    psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attr, PSA_KEY_TYPE_ECC_KEY_PAIR(PSA_ECC_FAMILY_SECP_R1));
    psa_set_key_bits(&attr, 256);
    psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_DERIVE);
    psa_set_key_algorithm(&attr, PSA_ALG_ECDH);
    psa_key_id_t id = 0;
    psa_status_t st = psa_generate_key(&attr, &id);
    psa_reset_key_attributes(&attr);
    if (st != PSA_SUCCESS) return false;
    size_t pub_len = 0;
    st = psa_export_public_key(id, pub65, 65, &pub_len);
    if (st != PSA_SUCCESS || pub_len != 65 || pub65[0] != 0x04) {
        psa_destroy_key(id);
        return false;
    }
    key->id = id;
    key->valid = true;
    return true;
}

bool ble_crypto_p256_validate_pub(const uint8_t pub65[65])
{
    if (!pub65 || pub65[0] != 0x04) return false;
    psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attr, PSA_KEY_TYPE_ECC_PUBLIC_KEY(PSA_ECC_FAMILY_SECP_R1));
    psa_set_key_bits(&attr, 256);
    psa_set_key_usage_flags(&attr, 0);
    psa_key_id_t id = 0;
    psa_status_t st = psa_import_key(&attr, pub65, 65, &id);
    psa_reset_key_attributes(&attr);
    if (st != PSA_SUCCESS) return false;
    psa_destroy_key(id);
    return true;
}

bool ble_crypto_p256_ecdh(const ble_crypto_p256_key_t *key,
                          const uint8_t peer_pub65[65], uint8_t z32[32])
{
    if (!key || !key->valid || !peer_pub65 || peer_pub65[0] != 0x04 || !z32)
        return false;
    size_t z_len = 0;
    return psa_raw_key_agreement(PSA_ALG_ECDH, key->id, peer_pub65, 65,
                                 z32, 32, &z_len) == PSA_SUCCESS && z_len == 32;
}

void ble_crypto_p256_destroy(ble_crypto_p256_key_t *key)
{
    if (key && key->valid) {
        psa_destroy_key(key->id);
        key->id = 0;
        key->valid = false;
    }
}

bool ble_crypto_aes128_gcm_seal(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *plain, size_t plain_len,
                                uint8_t *out_ct_and_tag)
{
    if (!key16 || !nonce12 || !out_ct_and_tag) return false;
    psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attr, PSA_KEY_TYPE_AES);
    psa_set_key_bits(&attr, 128);
    psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_ENCRYPT);
    psa_set_key_algorithm(&attr, PSA_ALG_GCM);
    psa_key_id_t kid = 0;
    psa_status_t st = psa_import_key(&attr, key16, 16, &kid);
    psa_reset_key_attributes(&attr);
    if (st != PSA_SUCCESS) return false;
    size_t out_len = 0;
    st = psa_aead_encrypt(kid, PSA_ALG_GCM, nonce12, 12,
                          aad ? aad : (const uint8_t *)"", aad_len,
                          plain ? plain : (const uint8_t *)"", plain_len,
                          out_ct_and_tag, plain_len + 16, &out_len);
    psa_destroy_key(kid);
    return st == PSA_SUCCESS && out_len == plain_len + 16;
}

bool ble_crypto_aes128_gcm_open(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *in_ct_and_tag, size_t in_len,
                                uint8_t *plain)
{
    if (!key16 || !nonce12 || !in_ct_and_tag || in_len < 16) return false;
    psa_key_attributes_t attr = PSA_KEY_ATTRIBUTES_INIT;
    psa_set_key_type(&attr, PSA_KEY_TYPE_AES);
    psa_set_key_bits(&attr, 128);
    psa_set_key_usage_flags(&attr, PSA_KEY_USAGE_DECRYPT);
    psa_set_key_algorithm(&attr, PSA_ALG_GCM);
    psa_key_id_t kid = 0;
    psa_status_t st = psa_import_key(&attr, key16, 16, &kid);
    psa_reset_key_attributes(&attr);
    if (st != PSA_SUCCESS) return false;
    size_t out_len = 0;
    uint8_t dummy = 0;
    st = psa_aead_decrypt(kid, PSA_ALG_GCM, nonce12, 12,
                          aad ? aad : (const uint8_t *)"", aad_len,
                          in_ct_and_tag, in_len,
                          plain ? plain : &dummy, in_len - 16, &out_len);
    psa_destroy_key(kid);
    return st == PSA_SUCCESS && out_len == in_len - 16;
}

#else

bool ble_crypto_init(void)
{
    return true;
}

void ble_crypto_random(uint8_t *out, size_t len)
{
    if (len) (void)RAND_bytes(out, (int)len);
}

bool ble_crypto_sha256(const uint8_t *data, size_t len, uint8_t out[32])
{
    unsigned int out_len = 0;
    return EVP_Digest(data ? data : (const uint8_t *)"", len, out, &out_len,
                      EVP_sha256(), NULL) == 1 && out_len == 32;
}

static EVP_PKEY *import_p256_pub(const uint8_t pub65[65])
{
    if (!pub65 || pub65[0] != 0x04) return NULL;
    OSSL_PARAM_BLD *bld = OSSL_PARAM_BLD_new();
    if (!bld) return NULL;
    EVP_PKEY *pkey = NULL;
    EVP_PKEY_CTX *ctx = NULL;
    OSSL_PARAM *params = NULL;
    if (OSSL_PARAM_BLD_push_utf8_string(bld, OSSL_PKEY_PARAM_GROUP_NAME, "prime256v1", 0) &&
        OSSL_PARAM_BLD_push_octet_string(bld, OSSL_PKEY_PARAM_PUB_KEY, pub65, 65) &&
        (params = OSSL_PARAM_BLD_to_param(bld)) != NULL &&
        (ctx = EVP_PKEY_CTX_new_from_name(NULL, "EC", NULL)) != NULL &&
        EVP_PKEY_fromdata_init(ctx) == 1 &&
        EVP_PKEY_fromdata(ctx, &pkey, EVP_PKEY_PUBLIC_KEY, params) == 1) {
        EVP_PKEY_CTX *chk = EVP_PKEY_CTX_new_from_pkey(NULL, pkey, NULL);
        if (!chk || EVP_PKEY_public_check(chk) != 1) {
            EVP_PKEY_free(pkey);
            pkey = NULL;
        }
        EVP_PKEY_CTX_free(chk);
    }
    EVP_PKEY_CTX_free(ctx);
    OSSL_PARAM_free(params);
    OSSL_PARAM_BLD_free(bld);
    return pkey;
}

bool ble_crypto_p256_keygen(ble_crypto_p256_key_t *key, uint8_t pub65[65])
{
    if (!key || !pub65) return false;
    ble_crypto_p256_destroy(key);
    EVP_PKEY *pkey = EVP_EC_gen("P-256");
    if (!pkey) return false;
    size_t pub_len = 0;
    if (EVP_PKEY_get_octet_string_param(pkey, OSSL_PKEY_PARAM_ENCODED_PUBLIC_KEY,
                                        pub65, 65, &pub_len) != 1 ||
        pub_len != 65 || pub65[0] != 0x04) {
        EVP_PKEY_free(pkey);
        return false;
    }
    key->pkey = pkey;
    key->valid = true;
    return true;
}

bool ble_crypto_p256_validate_pub(const uint8_t pub65[65])
{
    EVP_PKEY *peer = import_p256_pub(pub65);
    if (!peer) return false;
    EVP_PKEY_free(peer);
    return true;
}

bool ble_crypto_p256_ecdh(const ble_crypto_p256_key_t *key,
                          const uint8_t peer_pub65[65], uint8_t z32[32])
{
    if (!key || !key->valid || !key->pkey || !peer_pub65 || !z32) return false;
    EVP_PKEY *peer = import_p256_pub(peer_pub65);
    if (!peer) return false;
    EVP_PKEY_CTX *ctx = EVP_PKEY_CTX_new((EVP_PKEY *)key->pkey, NULL);
    size_t z_len = 32;
    bool ok = ctx && EVP_PKEY_derive_init(ctx) == 1 &&
              EVP_PKEY_derive_set_peer(ctx, peer) == 1 &&
              EVP_PKEY_derive(ctx, z32, &z_len) == 1 && z_len == 32;
    EVP_PKEY_CTX_free(ctx);
    EVP_PKEY_free(peer);
    return ok;
}

void ble_crypto_p256_destroy(ble_crypto_p256_key_t *key)
{
    if (key && key->valid) {
        EVP_PKEY_free((EVP_PKEY *)key->pkey);
        key->pkey = NULL;
        key->valid = false;
    }
}

bool ble_crypto_aes128_gcm_seal(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *plain, size_t plain_len,
                                uint8_t *out_ct_and_tag)
{
    if (!key16 || !nonce12 || !out_ct_and_tag) return false;
    EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
    if (!ctx) return false;
    int len = 0, total = 0;
    bool ok = EVP_EncryptInit_ex(ctx, EVP_aes_128_gcm(), NULL, NULL, NULL) == 1 &&
              EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, 12, NULL) == 1 &&
              EVP_EncryptInit_ex(ctx, NULL, NULL, key16, nonce12) == 1;
    if (ok && aad_len)
        ok = EVP_EncryptUpdate(ctx, NULL, &len, aad, (int)aad_len) == 1;
    if (ok && plain_len) {
        ok = EVP_EncryptUpdate(ctx, out_ct_and_tag, &len, plain, (int)plain_len) == 1;
        total += len;
    }
    if (ok) {
        ok = EVP_EncryptFinal_ex(ctx, out_ct_and_tag + total, &len) == 1;
        total += len;
    }
    if (ok)
        ok = (size_t)total == plain_len &&
             EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, 16, out_ct_and_tag + plain_len) == 1;
    EVP_CIPHER_CTX_free(ctx);
    return ok;
}

bool ble_crypto_aes128_gcm_open(const uint8_t key16[16], const uint8_t nonce12[12],
                                const uint8_t *aad, size_t aad_len,
                                const uint8_t *in_ct_and_tag, size_t in_len,
                                uint8_t *plain)
{
    if (!key16 || !nonce12 || !in_ct_and_tag || in_len < 16) return false;
    size_t ct_len = in_len - 16;
    EVP_CIPHER_CTX *ctx = EVP_CIPHER_CTX_new();
    if (!ctx) return false;
    int len = 0, total = 0;
    uint8_t dummy = 0;
    uint8_t *dst = plain ? plain : &dummy;
    bool ok = EVP_DecryptInit_ex(ctx, EVP_aes_128_gcm(), NULL, NULL, NULL) == 1 &&
              EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, 12, NULL) == 1 &&
              EVP_DecryptInit_ex(ctx, NULL, NULL, key16, nonce12) == 1;
    if (ok && aad_len)
        ok = EVP_DecryptUpdate(ctx, NULL, &len, aad, (int)aad_len) == 1;
    if (ok && ct_len) {
        ok = EVP_DecryptUpdate(ctx, dst, &len, in_ct_and_tag, (int)ct_len) == 1;
        total += len;
    }
    if (ok)
        ok = EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, 16,
                                 (void *)(in_ct_and_tag + ct_len)) == 1;
    if (ok) {
        ok = EVP_DecryptFinal_ex(ctx, dst + total, &len) == 1;
        total += len;
    }
    EVP_CIPHER_CTX_free(ctx);
    return ok && (size_t)total == ct_len;
}

#endif

bool ble_crypto_hmac_sha256(const uint8_t *key, size_t key_len,
                            const uint8_t *msg, size_t msg_len, uint8_t out[32])
{
    uint8_t k_block[64] = {0};
    if (key_len > 64) {
        if (!ble_crypto_sha256(key, key_len, k_block)) return false;
    } else if (key_len) {
        memcpy(k_block, key, key_len);
    }
    uint8_t *inner = malloc(64 + msg_len);
    if (!inner) { ble_zeroize(k_block, sizeof(k_block)); return false; }
    uint8_t outer[64 + 32];
    for (unsigned i = 0; i < 64; ++i) {
        inner[i] = (uint8_t)(k_block[i] ^ 0x36u);
        outer[i] = (uint8_t)(k_block[i] ^ 0x5cu);
    }
    if (msg_len) memcpy(inner + 64, msg, msg_len);
    bool ok = ble_crypto_sha256(inner, 64 + msg_len, outer + 64) &&
              ble_crypto_sha256(outer, sizeof(outer), out);
    ble_zeroize(inner, 64 + msg_len);
    free(inner);
    ble_zeroize(outer, sizeof(outer));
    ble_zeroize(k_block, sizeof(k_block));
    return ok;
}

bool ble_crypto_hkdf_sha256(const uint8_t *salt, size_t salt_len,
                            const uint8_t *ikm, size_t ikm_len,
                            const uint8_t *info, size_t info_len,
                            uint8_t *okm, size_t okm_len)
{
    if (!okm || !okm_len || okm_len > 255u * 32u) return false;
    uint8_t zero_salt[32] = {0};
    uint8_t prk[32];
    if (!ble_crypto_hmac_sha256(salt && salt_len ? salt : zero_salt,
                                salt && salt_len ? salt_len : 32,
                                ikm, ikm_len, prk))
        return false;
    uint8_t t[32];
    size_t t_len = 0, written = 0;
    uint8_t *buf = malloc(32 + info_len + 1);
    if (!buf) { ble_zeroize(prk, sizeof(prk)); return false; }
    bool ok = true;
    for (uint8_t counter = 1; written < okm_len; ++counter) {
        if (t_len) memcpy(buf, t, t_len);
        if (info_len) memcpy(buf + t_len, info, info_len);
        buf[t_len + info_len] = counter;
        if (!ble_crypto_hmac_sha256(prk, 32, buf, t_len + info_len + 1, t)) {
            ok = false;
            break;
        }
        t_len = 32;
        size_t take = okm_len - written < 32 ? okm_len - written : 32;
        memcpy(okm + written, t, take);
        written += take;
    }
    ble_zeroize(buf, 32 + info_len + 1);
    free(buf);
    ble_zeroize(t, sizeof(t));
    ble_zeroize(prk, sizeof(prk));
    return ok;
}
