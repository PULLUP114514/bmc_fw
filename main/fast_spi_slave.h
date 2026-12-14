#pragma once

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define FAST_SPI_SLAVE_FRAME_SIZE 2052u
#define FAST_SPI_SLAVE_MAX_SIZE 4056u

/* Runs in IRAM ISR context; NULL retains the current TX frame. */
typedef const uint8_t *(*fast_spi_slave_done_cb_t)(size_t bitlen, void *ctx, bool *extended_tx);

/* RX must span MAX_SIZE in aligned DMA RAM; the callback and its callees run in IRAM. */
esp_err_t fast_spi_slave_init(uint8_t *rx_frame, fast_spi_slave_done_cb_t done, void *ctx);
/* Initial TX also supplies safe padding for short buffers and must remain immutable. */
esp_err_t fast_spi_slave_arm(const uint8_t *tx_frame);
/* Keep the master in reset while releasing the peripheral and its pins. */
void fast_spi_slave_deinit(void);

esp_err_t fast_spi_slave_pause(void);
