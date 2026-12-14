#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#define APP_OTA_MAGIC 0x31555042u
#define APP_OTA_SIZE 2052u
#define APP_OTA_PAYLOAD 2016u
#define APP_OTA_TARGET_BMC 7u
#define APP_OTA_STAGE_BMC 3u
#define APP_OTA_FAST_CAP 0x3241544fu
#define APP_OTA_FAST_POLL 0x5041544fu
#define APP_OTA_FAST_FETCH 0x4641544fu
#define APP_OTA_FAST_ACK 0x4141544fu
#define APP_OTA_FAST_NACK 0x4e41544fu
#define APP_OTA_FAST_DATA 14u
#define APP_OTA_FAST_MAX 3u
typedef struct {
    uint32_t magic, session, seq, offset, durable, crc;
} app_ota_fast_control_t;
typedef struct {
    uint32_t magic, op, session, seq, offset, length, arg, status;
    uint8_t payload[APP_OTA_PAYLOAD];
    uint32_t crc;
} app_ota_frame_t;
typedef struct {
    uint32_t magic, session, acknowledged_seq, consumed, durable, state, error, stage;
} app_ota_status_t;
uint32_t app_ota_crc(const void *bytes, size_t len);
uint32_t app_ota_fast_frame_crc(const app_ota_frame_t *f, uint32_t first, uint32_t last);
bool app_ota_valid(const app_ota_frame_t *f);
void app_ota_seal(app_ota_frame_t *f);
bool app_ota_upload_valid(const app_ota_frame_t *f, const app_ota_status_t *s,
                          uint32_t total, uint32_t target);
