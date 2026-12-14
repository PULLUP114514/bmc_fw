#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

static inline bool bmc_usb_frame_rx(unsigned *matched, const uint8_t *bytes, size_t len,
                                    const uint8_t *frame, size_t frame_size)
{
    bool done = false;
    for (size_t i = 0; i < len; ++i) {
        if (bytes[i] == frame[*matched]) {
            if (++*matched == frame_size) {
                done = true;
                *matched = 0;
            }
        } else {
            *matched = bytes[i] == frame[0] ? 1 : 0;
        }
    }
    return done;
}

static inline bool bmc_usb_finish_rx(unsigned *matched, const uint8_t *bytes, size_t len)
{
    static const uint8_t frame[] = "\x02" "EPASS-DFU-DONE" "\x03";
    return bmc_usb_frame_rx(matched, bytes, len, frame, sizeof(frame) - 1);
}

static inline bool bmc_usb_next_rx(unsigned *matched, const uint8_t *bytes, size_t len)
{
    static const uint8_t frame[] = "\x02" "EPASS-DFU-NEXT" "\x03";
    return bmc_usb_frame_rx(matched, bytes, len, frame, sizeof(frame) - 1);
}
