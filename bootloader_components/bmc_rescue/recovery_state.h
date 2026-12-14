#pragma once

#include <stdint.h>

#define BMC_RECOVERY_FAILED_BOOTS 3u
#define BMC_RECOVERY_STATE_MAGIC 0xb3c10000u

/* Low nibble tracks C3 app boot crashes (handled by bootloader ROM rescue);
 * high nibble tracks D1s APP READY failures (handled by BMC gear rescue). */
static inline uint32_t bmc_recovery_encode_pair(unsigned c3_attempts, unsigned d1s_attempts)
{
    unsigned raw = ((d1s_attempts & 0x0fu) << 4) | (c3_attempts & 0x0fu);
    return BMC_RECOVERY_STATE_MAGIC | (raw << 8) | ((raw ^ 0xffu) & 0xffu);
}

static inline uint32_t bmc_recovery_encode(unsigned attempts)
{
    return bmc_recovery_encode_pair(attempts, 0);
}

static inline unsigned bmc_recovery_decode_raw(uint32_t state)
{
    unsigned raw = (state >> 8) & 0xffu;
    if ((state & 0xffff0000u) != BMC_RECOVERY_STATE_MAGIC ||
        (state & 0xffu) != (raw ^ 0xffu))
        return 0;
    return raw;
}

static inline unsigned bmc_recovery_decode(uint32_t state)
{
    return bmc_recovery_decode_raw(state) & 0x0fu;
}

static inline unsigned bmc_recovery_decode_d1s(uint32_t state)
{
    return (bmc_recovery_decode_raw(state) >> 4) & 0x0fu;
}
