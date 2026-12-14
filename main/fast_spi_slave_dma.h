#pragma once

#include "fast_spi_slave.h"
#include "hal/dma_types.h"

_Static_assert(FAST_SPI_SLAVE_MAX_SIZE <= 4092 && FAST_SPI_SLAVE_MAX_SIZE % 4 == 0,
               "one word-aligned RX descriptor");
_Static_assert(FAST_SPI_SLAVE_MAX_SIZE > FAST_SPI_SLAVE_FRAME_SIZE &&
               FAST_SPI_SLAVE_MAX_SIZE <= 2 * FAST_SPI_SLAVE_FRAME_SIZE,
               "one legacy buffer supplies all TX padding");

static inline __attribute__((always_inline)) void fast_spi_set_tx_desc(
    dma_descriptor_t *desc, const uint8_t *data, size_t size, dma_descriptor_t *next)
{
    const uint32_t control = (uint32_t)size | ((uint32_t)size << 12) |
        (next ? 0u : 1u << 30) | (1u << 31);
    __builtin_memcpy(&desc->dw0, &control, sizeof(control));
    desc->buffer = (void *)data;
    desc->next = next;
}

static inline __attribute__((always_inline)) void fast_spi_set_tx_chain(
    dma_descriptor_t desc[2], const uint8_t *data, bool extended, const uint8_t *padding)
{
    if (extended) {
        fast_spi_set_tx_desc(desc, data, FAST_SPI_SLAVE_MAX_SIZE, NULL);
    } else {
        fast_spi_set_tx_desc(desc + 1, padding, FAST_SPI_SLAVE_MAX_SIZE - FAST_SPI_SLAVE_FRAME_SIZE, NULL);
        fast_spi_set_tx_desc(desc, data, FAST_SPI_SLAVE_FRAME_SIZE, desc + 1);
    }
}

static inline __attribute__((always_inline)) size_t fast_spi_received_bits(size_t bits)
{
    if (bits == FAST_SPI_SLAVE_MAX_SIZE * 8 - 1 || bits == FAST_SPI_SLAVE_FRAME_SIZE * 8 - 1)
        ++bits;
    return bits;
}
