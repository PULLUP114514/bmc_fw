#include "../main/ble_crypto.h"
#include "../main/ble_sec.h"
#include "../main/identity.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

char boot_model[EPASS_MODEL_MAX + 1] = "ArkEPassNext R0.6";

static uint32_t get_be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static void put_le32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

static uint32_t get_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static bool decode_b64url_16(const char *s, uint8_t out[16])
{
    static const char alpha[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    if (strlen(s) != 22) return false;
    uint32_t bits = 0;
    unsigned rem = 0, idx = 0;
    for (unsigned i = 0; i < 22; ++i) {
        const char *p = strchr(alpha, s[i]);
        if (!p) return false;
        bits = (bits << 6) | (uint32_t)(p - alpha);
        rem += 6;
        if (rem >= 8) {
            rem -= 8;
            if (idx < 16) out[idx++] = (uint8_t)((bits >> rem) & 0xffu);
        }
    }
    return idx == 16;
}

typedef struct {
    uint8_t bond_id[8];
    uint8_t ltk[32];
    uint8_t k_c2s[16], k_s2c[16], salt[4];
} client_session_t;

static void client_pair(uint32_t conn_id, uint64_t now_ms, const uint8_t dev_mac[6],
                        uint8_t mode, const char *client_name,
                        const uint8_t *ticket16, const uint8_t *prev_bond_id,
                        bool confirm_nc, bool confirm_rescue,
                        client_session_t *out_sess)
{
    ble_crypto_p256_key_t csk = {0};
    uint8_t pk_c[65];
    assert(ble_crypto_p256_keygen(&csk, pk_c));

    uint8_t init[96];
    size_t nlen = strlen(client_name);
    init[0] = BLE_AUTH_OP_PAIR_INIT;
    init[1] = 1;
    init[2] = mode;
    memcpy(init + 3, pk_c, 65);
    init[68] = (uint8_t)nlen;
    memcpy(init + 69, client_name, nlen);

    uint8_t reply[BLE_SEC_AUTH_MAX];
    size_t rlen = ble_sec_auth_write(conn_id, now_ms, init, 69 + nlen, reply, sizeof(reply));
    assert(rlen == 99 && reply[0] == BLE_AUTH_OP_PAIR_COMMIT && reply[1] == mode);
    uint8_t pk_s[65], cs[32];
    memcpy(pk_s, reply + 2, 65);
    memcpy(cs, reply + 67, 32);

    uint8_t nc[16];
    ble_crypto_random(nc, 16);
    uint8_t nonce_pkt[17];
    nonce_pkt[0] = BLE_AUTH_OP_PAIR_NONCE;
    memcpy(nonce_pkt + 1, nc, 16);
    rlen = ble_sec_auth_write(conn_id, now_ms, nonce_pkt, sizeof(nonce_pkt), reply, sizeof(reply));
    assert(rlen == 17 && reply[0] == BLE_AUTH_OP_PAIR_REVEAL);
    uint8_t ns[16];
    memcpy(ns, reply + 1, 16);

    /* Verify commitment C_S */
    uint8_t cbuf[19 + 65 + 65 + 16], calc_cs[32];
    memcpy(cbuf, "epass-ble-commit-v1", 19);
    memcpy(cbuf + 19, pk_s, 65);
    memcpy(cbuf + 84, pk_c, 65);
    memcpy(cbuf + 149, ns, 16);
    assert(ble_crypto_sha256(cbuf, sizeof(cbuf), calc_cs));
    assert(memcmp(calc_cs, cs, 32) == 0);

    /* Derive OKM */
    uint8_t z[32];
    assert(ble_crypto_p256_ecdh(&csk, pk_s, z));
    ble_crypto_p256_destroy(&csk);

    uint8_t salt[32], ikm[48];
    memcpy(salt, nc, 16);
    memcpy(salt + 16, ns, 16);
    memcpy(ikm, z, 32);
    size_t ikm_len = 32;
    if (mode == BLE_PAIR_MODE_QR) {
        assert(ticket16 != NULL);
        memcpy(ikm + 32, ticket16, 16);
        ikm_len = 48;
    }
    uint8_t info[17 + 1 + 6 + 65 + 65];
    memcpy(info, "epass-ble-pair-v1", 17);
    info[17] = mode;
    memcpy(info + 18, dev_mac, 6);
    memcpy(info + 24, pk_c, 65);
    memcpy(info + 89, pk_s, 65);
    uint8_t okm[100];
    assert(ble_crypto_hkdf_sha256(salt, 32, ikm, ikm_len, info, sizeof(info), okm, sizeof(okm)));

    uint8_t k_conf[32];
    memcpy(out_sess->ltk, okm, 32);
    memcpy(out_sess->k_c2s, okm + 32, 16);
    memcpy(out_sess->k_s2c, okm + 48, 16);
    memcpy(k_conf, okm + 64, 32);
    memcpy(out_sess->salt, okm + 96, 4);

    uint8_t mac_msg[8 + 16 + 16], tag_c[32];
    memcpy(mac_msg, "PAIR-C2S", 8);
    memcpy(mac_msg + 8, nc, 16);
    memcpy(mac_msg + 24, ns, 16);
    assert(ble_crypto_hmac_sha256(k_conf, 32, mac_msg, sizeof(mac_msg), tag_c));

    uint8_t conf_pkt[25] = {0};
    conf_pkt[0] = BLE_AUTH_OP_PAIR_CONFIRM;
    if (prev_bond_id) memcpy(conf_pkt + 1, prev_bond_id, 8);
    memcpy(conf_pkt + 9, tag_c, 16);
    rlen = ble_sec_auth_write(conn_id, now_ms, conf_pkt, sizeof(conf_pkt), reply, sizeof(reply));
    if (mode == BLE_PAIR_MODE_QR) {
        assert(rlen == 26 && reply[0] == BLE_AUTH_OP_PAIR_STATUS && reply[1] == 0x00);
    } else if (mode == BLE_PAIR_MODE_NC) {
        assert(rlen == 2 && reply[0] == BLE_AUTH_OP_PAIR_STATUS && reply[1] == 0x01);
        /* Verify 6-digit NC code matches SPI ble-pair-status */
        uint8_t ncbuf[15 + 6 + 65 + 65 + 16 + 16], nchash[32];
        memcpy(ncbuf, "epass-ble-nc-v1", 15);
        memcpy(ncbuf + 15, dev_mac, 6);
        memcpy(ncbuf + 21, pk_c, 65);
        memcpy(ncbuf + 86, pk_s, 65);
        memcpy(ncbuf + 151, nc, 16);
        memcpy(ncbuf + 167, ns, 16);
        assert(ble_crypto_sha256(ncbuf, sizeof(ncbuf), nchash));
        uint32_t expected_code = get_be32(nchash) % 1000000u;

        char st[256];
        assert(ble_sec_command(false, conn_id, now_ms, "ble-pair-status", st, sizeof(st), NULL) == 0);
        char code_needle[32];
        snprintf(code_needle, sizeof(code_needle), "\"code\":\"%06lu\"", (unsigned long)expected_code);
        assert(strstr(st, code_needle) != NULL);

        const char *sid_p = strstr(st, "\"session_id\":");
        assert(sid_p != NULL);
        unsigned long sid = strtoul(sid_p + 13, NULL, 10);
        char confirm_cmd[64];
        snprintf(confirm_cmd, sizeof(confirm_cmd), "ble-pair-confirm %lu %d", sid, confirm_nc ? 1 : 0);
        assert(ble_sec_command(false, conn_id, now_ms, confirm_cmd, st, sizeof(st), NULL) == 0);

        uint32_t tconn = 0;
        assert(ble_sec_poll(now_ms + 10, &tconn, reply, sizeof(reply), &rlen));
        assert(tconn == conn_id);
        if (!confirm_nc) {
            assert(rlen == 2 && reply[0] == BLE_AUTH_OP_ERROR && reply[1] == BLE_AUTH_ERR_USER_REJECTED);
            return;
        }
        assert(rlen == 26 && reply[0] == BLE_AUTH_OP_PAIR_STATUS && reply[1] == 0x00);
    } else if (mode == BLE_PAIR_MODE_RESCUE) {
        assert(rlen == 2 && reply[0] == BLE_AUTH_OP_PAIR_STATUS && reply[1] == 0x01);
        uint32_t tconn = 0;
        if (confirm_rescue) {
            assert(ble_sec_note_rescue_key(now_ms + 500, &tconn, reply, sizeof(reply), &rlen));
            assert(tconn == conn_id && rlen == 26 && reply[0] == BLE_AUTH_OP_PAIR_STATUS && reply[1] == 0x00);
        } else {
            assert(ble_sec_poll(now_ms + 16000, &tconn, reply, sizeof(reply), &rlen));
            assert(tconn == conn_id && rlen == 2 && reply[0] == BLE_AUTH_OP_ERROR && reply[1] == BLE_AUTH_ERR_TIMEOUT);
            return;
        }
    }
    memcpy(out_sess->bond_id, reply + 2, 8);
    uint8_t s2c_msg[8 + 8 + 16 + 16], tag_s[32];
    memcpy(s2c_msg, "PAIR-S2C", 8);
    memcpy(s2c_msg + 8, out_sess->bond_id, 8);
    memcpy(s2c_msg + 16, nc, 16);
    memcpy(s2c_msg + 32, ns, 16);
    assert(ble_crypto_hmac_sha256(k_conf, 32, s2c_msg, sizeof(s2c_msg), tag_s));
    assert(memcmp(tag_s, reply + 10, 16) == 0);
}

static bool client_resume(uint32_t conn_id, uint64_t now_ms, const uint8_t dev_mac[6],
                          client_session_t *sess, uint8_t *out_err)
{
    ble_crypto_p256_key_t csk = {0};
    uint8_t pk_c[65], nc[16];
    assert(ble_crypto_p256_keygen(&csk, pk_c));
    ble_crypto_random(nc, 16);

    uint8_t req[91];
    req[0] = BLE_AUTH_OP_RESUME_INIT;
    req[1] = 1;
    memcpy(req + 2, sess->bond_id, 8);
    memcpy(req + 10, nc, 16);
    memcpy(req + 26, pk_c, 65);

    uint8_t reply[BLE_SEC_AUTH_MAX];
    size_t rlen = ble_sec_auth_write(conn_id, now_ms, req, sizeof(req), reply, sizeof(reply));
    if (rlen == 2 && reply[0] == BLE_AUTH_OP_ERROR) {
        ble_crypto_p256_destroy(&csk);
        if (out_err) *out_err = reply[1];
        return false;
    }
    assert(rlen == 103 && reply[0] == BLE_AUTH_OP_RESUME_ACK && reply[1] == 0);
    uint8_t salt4[4], ns[16], pk_s[65], tag_s[16];
    memcpy(salt4, reply + 2, 4);
    memcpy(ns, reply + 6, 16);
    memcpy(pk_s, reply + 22, 65);
    memcpy(tag_s, reply + 87, 16);

    uint8_t z[32];
    assert(ble_crypto_p256_ecdh(&csk, pk_s, z));
    ble_crypto_p256_destroy(&csk);

    uint8_t hsalt[32], ikm[64], info[19 + 6 + 8 + 65 + 65 + 4], okm[64];
    memcpy(hsalt, nc, 16);
    memcpy(hsalt + 16, ns, 16);
    memcpy(ikm, z, 32);
    memcpy(ikm + 32, sess->ltk, 32);
    memcpy(info, "epass-ble-resume-v1", 19);
    memcpy(info + 19, dev_mac, 6);
    memcpy(info + 25, sess->bond_id, 8);
    memcpy(info + 33, pk_c, 65);
    memcpy(info + 98, pk_s, 65);
    memcpy(info + 163, salt4, 4);
    assert(ble_crypto_hkdf_sha256(hsalt, 32, ikm, 64, info, sizeof(info), okm, 64));

    uint8_t mac_msg[3 + 16 + 16], calc_s[32], calc_c[32];
    memcpy(mac_msg, "S2C", 3);
    memcpy(mac_msg + 3, nc, 16);
    memcpy(mac_msg + 19, ns, 16);
    assert(ble_crypto_hmac_sha256(okm + 32, 32, mac_msg, sizeof(mac_msg), calc_s));
    assert(memcmp(calc_s, tag_s, 16) == 0);

    memcpy(mac_msg, "C2S", 3);
    assert(ble_crypto_hmac_sha256(okm + 32, 32, mac_msg, sizeof(mac_msg), calc_c));
    uint8_t fin[17];
    fin[0] = BLE_AUTH_OP_RESUME_FIN;
    memcpy(fin + 1, calc_c, 16);
    rlen = ble_sec_auth_write(conn_id, now_ms, fin, sizeof(fin), reply, sizeof(reply));
    assert(rlen == 2 && reply[0] == BLE_AUTH_OP_AUTH_OK && reply[1] == 0);

    memcpy(sess->k_c2s, okm, 16);
    memcpy(sess->k_s2c, okm + 16, 16);
    memcpy(sess->salt, salt4, 4);
    return true;
}

int main(void)
{
    const uint8_t mac[6] = {0x00, 0x11, 0x22, 0x33, 0x44, 0x55};
    ble_sec_test_reset_nvs();
    ble_sec_test_set_unix_time(1760000000u);
    assert(ble_sec_init(mac));

    char id[13], defname[11], scan[30];
    bool complete = false;
    ble_sec_device_id(id);
    ble_sec_default_name(defname);
    assert(strcmp(id, "001122334455") == 0);
    assert(strcmp(defname, "EPASS-4455") == 0);
    ble_sec_scan_name(scan, &complete);
    assert(strcmp(scan, "EPASS-4455") == 0 && complete);

    /* Custom UTF-8 alias + >29B UTF-8 safe truncation */
    char resp[512];
    assert(ble_sec_command(false, 0, 1000, "ble-name-set 莫斯提马的通行证", resp, sizeof(resp), NULL) == 0);
    ble_sec_scan_name(scan, &complete);
    assert(strcmp(scan, "莫斯提马的通行证") == 0 && complete);
    assert(ble_sec_command(false, 0, 1000, "ble-name-set 一二三四五六七八九十", resp, sizeof(resp), NULL) == 0);
    ble_sec_scan_name(scan, &complete);
    /* 10 Chinese chars = 30B > 29B -> truncated cleanly to 9 chars = 27B */
    assert(strlen(scan) == 27 && !complete && ble_sec_valid_utf8_text(scan, strlen(scan)));
    /* Reject control characters */
    assert(ble_sec_command(false, 0, 1000, "ble-name-set bad\nname", resp, sizeof(resp), NULL) != 0);
    assert(ble_sec_command(false, 0, 1000, "ble-name-set 莫斯提马的通行证", resp, sizeof(resp), NULL) == 0);

    /* HELLO on connect */
    ble_sec_on_connect(1, 247);
    uint8_t hello[BLE_SEC_AUTH_MAX];
    size_t hlen = ble_sec_auth_read(1, 1000, hello, sizeof(hello));
    hello[hlen] = 0;
    assert(strstr((char *)hello, "\"id\":\"001122334455\"") != NULL);
    assert(strstr((char *)hello, "\"name\":\"莫斯提马的通行证\"") != NULL);
    assert(strstr((char *)hello, "\"model\":\"ArkEPassNext R0.6\"") != NULL);
    assert(strstr((char *)hello, "\"platform\":\"srgncity\"") != NULL);
    assert(strstr((char *)hello, "\"pairable\":false") != NULL);

    /* MODE_QR pairing */
    assert(ble_sec_command(false, 1, 2000, "ble-pair-open", resp, sizeof(resp), NULL) == 0);
    const char *tp = strstr(resp, "\"ticket\":\"");
    assert(tp != NULL);
    char ticket_str[23];
    memcpy(ticket_str, tp + 10, 22);
    ticket_str[22] = 0;
    uint8_t ticket16[16];
    assert(decode_b64url_16(ticket_str, ticket16));

    client_session_t s_qr = {0};
    client_pair(1, 2500, mac, BLE_PAIR_MODE_QR, "Pixel 6", ticket16, NULL, false, false, &s_qr);
    assert(ble_sec_is_authenticated(1));
    uint8_t active_bond[8];
    assert(ble_sec_active_bond(1, active_bond) && !memcmp(active_bond, s_qr.bond_id, 8));
    assert(!ble_sec_active_bond(2, active_bond));

    /* Test AEAD C->S + S->C + cross-characteristic replay rejection */
    uint8_t plain_in[] = "status";
    uint8_t nonce[12] = {0x00, 4, 0, 0, s_qr.salt[0], s_qr.salt[1], s_qr.salt[2], s_qr.salt[3], 1, 0, 0, 0};
    uint8_t aad[6] = {0x00, 4, 1, 0, 0, 0};
    uint8_t pkt[64];
    put_le32(pkt, 1);
    assert(ble_crypto_aes128_gcm_seal(s_qr.k_c2s, nonce, aad, 6, plain_in, 6, pkt + 4));
    /* Replaying chr 4 packet onto chr 2 must fail! */
    uint8_t out_plain[64];
    size_t out_len = 0;
    assert(!ble_sec_open(1, 2, pkt, 6 + BLE_SEC_AEAD_OVERHEAD, out_plain, sizeof(out_plain), &out_len));
    /* Opening on chr 4 succeeds */
    assert(ble_sec_open(1, 4, pkt, 6 + BLE_SEC_AEAD_OVERHEAD, out_plain, sizeof(out_plain), &out_len));
    assert(out_len == 6 && memcmp(out_plain, "status", 6) == 0);
    /* Replay same seq=1 must fail */
    assert(!ble_sec_open(1, 4, pkt, 6 + BLE_SEC_AEAD_OVERHEAD, out_plain, sizeof(out_plain), &out_len));

    /* Server -> Client seal + decrypt on chr 3 (UART) & seq increment */
    uint8_t spkt[64];
    size_t spkt_len = 0;
    assert(ble_sec_seal(1, 3, (const uint8_t *)"hello", 5, spkt, sizeof(spkt), &spkt_len));
    assert(spkt_len == 25 && get_le32(spkt) == 1);
    uint8_t snonce[12] = {0x01, 3, 0, 0, s_qr.salt[0], s_qr.salt[1], s_qr.salt[2], s_qr.salt[3], 1, 0, 0, 0};
    uint8_t saad[6] = {0x01, 3, 1, 0, 0, 0};
    assert(ble_crypto_aes128_gcm_open(s_qr.k_s2c, snonce, saad, 6, spkt + 4, spkt_len - 4, out_plain));
    assert(memcmp(out_plain, "hello", 5) == 0);

    /* Disconnect & RESUME (1.5 RTT) */
    ble_sec_on_disconnect();
    assert(!ble_sec_is_authenticated(1));
    assert(!ble_sec_active_bond(1, active_bond));
    ble_sec_on_connect(2, 247);
    assert(client_resume(2, 3000, mac, &s_qr, NULL));
    assert(ble_sec_is_authenticated(2));
    assert(ble_sec_active_bond(2, active_bond) && !memcmp(active_bond, s_qr.bond_id, 8));

    /* MODE_NC reject + confirm */
    ble_sec_on_disconnect();
    ble_sec_on_connect(3, 247);
    assert(ble_sec_command(false, 3, 4000, "ble-pair-open", resp, sizeof(resp), NULL) == 0);
    client_session_t s_nc = {0};
    client_pair(3, 4100, mac, BLE_PAIR_MODE_NC, "Chrome Linux", NULL, NULL, false, false, &s_nc);
    assert(!ble_sec_is_authenticated(3));
    client_pair(3, 4200, mac, BLE_PAIR_MODE_NC, "Chrome Linux", NULL, NULL, true, false, &s_nc);
    assert(ble_sec_is_authenticated(3));

    /* MODE_RESCUE timeout + physical key confirm */
    ble_sec_on_disconnect();
    ble_sec_on_connect(4, 247);
    ble_sec_set_runtime_flags(true, false);
    client_session_t s_res = {0};
    client_pair(4, 5000, mac, BLE_PAIR_MODE_RESCUE, "epntool-pc", NULL, NULL, false, false, &s_res);
    assert(!ble_sec_is_authenticated(4));
    client_pair(4, 25000, mac, BLE_PAIR_MODE_RESCUE, "epntool-pc", NULL, NULL, false, true, &s_res);
    assert(ble_sec_is_authenticated(4));

    /* 8-slot LRU eviction: we have 3 bonds; add 6 more -> 1st (s_qr) evicted unless refreshed! */
    /* Refresh s_qr first so s_nc becomes oldest! */
    ble_sec_on_disconnect();
    ble_sec_on_connect(5, 247);
    assert(client_resume(5, 30000, mac, &s_qr, NULL));
    for (unsigned i = 0; i < 6; ++i) {
        ble_sec_on_disconnect();
        ble_sec_on_connect(10 + i, 247);
        char cname[24];
        snprintf(cname, sizeof(cname), "dev-%u", i);
        client_session_t tmp = {0};
        client_pair(10 + i, 40000 + i * 1000, mac, BLE_PAIR_MODE_RESCUE, cname, NULL, NULL, false, true, &tmp);
    }
    /* s_nc should now be evicted; s_qr should still resume! */
    ble_sec_flush_nvs();
    assert(ble_sec_init(mac)); /* simulate reboot & NVS reload */
    ble_sec_on_connect(20, 247);
    uint8_t err = 0;
    assert(!client_resume(20, 50000, mac, &s_nc, &err) && err == BLE_AUTH_ERR_UNKNOWN_BOND);
    assert(client_resume(20, 50100, mac, &s_qr, NULL));

    /* Rate limit after 5 failed resumes */
    ble_sec_on_disconnect();
    ble_sec_on_connect(21, 247);
    for (unsigned i = 0; i < 5; ++i) {
        err = 0;
        assert(!client_resume(21, 60000 + i, mac, &s_nc, &err) && err == BLE_AUTH_ERR_UNKNOWN_BOND);
    }
    err = 0;
    assert(!client_resume(21, 60100, mac, &s_qr, &err) && err == BLE_AUTH_ERR_RATE_LIMITED);
    assert(client_resume(21, 63000, mac, &s_qr, NULL));

    /* ble-unpair all sets disconnect_after */
    bool disc = false;
    assert(ble_sec_command(true, 21, 63100, "ble-unpair all", resp, sizeof(resp), &disc) == 0 && disc);

    puts("ble_sec_host: HELLO, UTF-8 alias, QR/NC/RESCUE pair, RESUME PFS, AEAD replay, 8-slot LRU, NVS reload, rate-limit PASS");
    return 0;
}
