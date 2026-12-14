#pragma once
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <zlib.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_INVALID_SIZE 1
#define ESP_ERR_INVALID_STATE 2
#define ESP_ERR_NO_MEM 3
#define ESP_ERR_INVALID_CRC 4
#define ESP_ERR_INVALID_ARG 5
#define ESP_PARTITION_TYPE_DATA 1
#define ESP_PARTITION_MMAP_DATA 0
#define pdTRUE 1
typedef int *SemaphoreHandle_t;
typedef int esp_partition_mmap_handle_t;
typedef struct { uint32_t address, size; } esp_partition_t;
typedef struct { uint8_t app_elf_sha256[32]; } esp_app_desc_t;
const esp_app_desc_t *esp_app_get_description(void);
SemaphoreHandle_t xSemaphoreCreateMutex(void);
int xSemaphoreTake(SemaphoreHandle_t, unsigned);
void xSemaphoreGive(SemaphoreHandle_t);
const esp_partition_t *esp_partition_find_first(int, int, const char *);
esp_err_t esp_partition_register_external(void *, unsigned, unsigned, const char *, int, int, const esp_partition_t **);
esp_err_t esp_partition_read(const esp_partition_t *, size_t, void *, size_t);
esp_err_t esp_partition_write(const esp_partition_t *, size_t, const void *, size_t);
esp_err_t esp_partition_erase_range(const esp_partition_t *, size_t, size_t);
esp_err_t esp_partition_mmap(const esp_partition_t *, size_t, size_t, int, const void **, esp_partition_mmap_handle_t *);
static inline uint32_t esp_rom_crc32_le(uint32_t seed, const uint8_t *bytes, size_t size)
{
    return (uint32_t)crc32(seed, bytes, size);
}
