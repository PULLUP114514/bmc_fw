#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum {
    BLE_SEC_MAX_BONDS = 8,
    BLE_SEC_ALIAS_MAX = 32,
    BLE_SEC_AEAD_OVERHEAD = 20,
    BLE_SEC_MAX_PLAINTEXT = 224,
    BLE_SEC_CONTROL_PLAIN_MAX = 492,
    BLE_SEC_AUTH_MAX = 288,

    EPASS_ATT_ERR_AUTH_REQUIRED = 0x80,
    EPASS_ATT_ERR_AEAD_FAILED = 0x81,

    BLE_ADV_FLAG_PAIRABLE = 0x01,
    BLE_ADV_FLAG_RESCUE = 0x02,
    BLE_ADV_FLAG_APP_READY = 0x04,
    BLE_ADV_FLAG_HAS_ALIAS = 0x08,

    BLE_AUTH_OP_HELLO = 0x01,
    BLE_AUTH_OP_RESUME_INIT = 0x10,
    BLE_AUTH_OP_RESUME_ACK = 0x11,
    BLE_AUTH_OP_RESUME_FIN = 0x12,
    BLE_AUTH_OP_AUTH_OK = 0x13,
    BLE_AUTH_OP_PAIR_INIT = 0x20,
    BLE_AUTH_OP_PAIR_COMMIT = 0x21,
    BLE_AUTH_OP_PAIR_NONCE = 0x22,
    BLE_AUTH_OP_PAIR_REVEAL = 0x23,
    BLE_AUTH_OP_PAIR_CONFIRM = 0x24,
    BLE_AUTH_OP_PAIR_STATUS = 0x25,
    BLE_AUTH_OP_ERROR = 0x7f,

    BLE_PAIR_MODE_QR = 0x01,
    BLE_PAIR_MODE_NC = 0x02,
    BLE_PAIR_MODE_RESCUE = 0x03,

    BLE_AUTH_ERR_PAIRING_CLOSED = 0x01,
    BLE_AUTH_ERR_RESCUE_INACTIVE = 0x02,
    BLE_AUTH_ERR_AUTH_FAILED = 0x03,
    BLE_AUTH_ERR_UNKNOWN_BOND = 0x04,
    BLE_AUTH_ERR_USER_REJECTED = 0x05,
    BLE_AUTH_ERR_TIMEOUT = 0x06,
    BLE_AUTH_ERR_RATE_LIMITED = 0x07,
    BLE_AUTH_ERR_BAD_PACKET = 0x08,
};

bool ble_sec_init(const uint8_t bt_mac[6]);
void ble_sec_set_runtime_flags(bool rescue_mode, bool app_ready);
void ble_sec_on_connect(uint32_t conn_id, uint16_t mtu);
void ble_sec_on_mtu(uint32_t conn_id, uint16_t mtu);
void ble_sec_on_disconnect(void);

bool ble_sec_is_authenticated(uint32_t conn_id);
bool ble_sec_active_bond(uint32_t conn_id, uint8_t id[8]);
bool ble_sec_need_fast_adv(void);
uint8_t ble_sec_adv_flags(void);
void ble_sec_device_id(char out[13]);
void ble_sec_default_name(char out[11]);
bool ble_sec_get_alias(char out[BLE_SEC_ALIAS_MAX + 1]);
bool ble_sec_has_alias(void);
void ble_sec_scan_name(char out[30], bool *is_complete);
bool ble_sec_take_adv_dirty(void);

bool ble_sec_valid_utf8_text(const char *s, size_t len);
size_t ble_sec_utf8_truncate(const char *s, size_t max_bytes, char *out);

/* Auth characteristic (0x0a) handling. */
size_t ble_sec_auth_read(uint32_t conn_id, uint64_t now_ms, uint8_t *out, size_t capacity);
size_t ble_sec_auth_write(uint32_t conn_id, uint64_t now_ms, const uint8_t *in, size_t len,
                          uint8_t *reply, size_t reply_cap);

/* Periodic tick for pair window / NC / rescue button timeouts and async notify generation.
 * Returns true and fills reply/reply_len when an async 0x0a notification should be pushed. */
bool ble_sec_poll(uint64_t now_ms, uint32_t *target_conn_id,
                  uint8_t *notify_buf, size_t notify_cap, size_t *notify_len);

/* Physical power-key short press during Gear Rescue confirms pending MODE_RESCUE pairing. */
bool ble_sec_note_rescue_key(uint64_t now_ms, uint32_t *target_conn_id,
                             uint8_t *notify_buf, size_t notify_cap, size_t *notify_len);

/* Data-plane AEAD for characteristics 0x02..0x09. */
bool ble_sec_open(uint32_t conn_id, uint8_t chr_id, const uint8_t *pkt, size_t pkt_len,
                  uint8_t *plain, size_t plain_cap, size_t *plain_len);
bool ble_sec_seal(uint32_t conn_id, uint8_t chr_id, const uint8_t *plain, size_t plain_len,
                  uint8_t *pkt, size_t pkt_cap, size_t *pkt_len);

/* SPI / authenticated BLE control commands ("ble-*").
 * from_ble == false means local SPI (D1s UI / epnbmc).
 * Returns 0 on success, negative error code on failure.
 * Sets *disconnect_after = true if the active BLE connection's bond was revoked. */
int ble_sec_command(bool from_ble, uint32_t active_conn_id, uint64_t now_ms,
                    const char *cmd, char *response, size_t capacity,
                    bool *disconnect_after);

void ble_sec_flush_nvs(void);

#ifndef ESP_PLATFORM
void ble_sec_test_reset_nvs(void);
void ble_sec_test_set_unix_time(uint32_t unix_s);
#endif
