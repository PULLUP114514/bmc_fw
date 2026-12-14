#include "bat_load.h"

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef ESP_PLATFORM
#include "esp_attr.h"
#include "esp_rom_crc.h"
#include "esp_system.h"
#else
#define RTC_NOINIT_ATTR
#endif

enum { WINDOW = 4, SETTLE = 2, MAX_EXTRA_MA = 220, DELTA_MA = 340 - 165 };

/* Each entry covers a combination, since streaming includes Wi-Fi and
 * changes the BLE scan policy. Adding independent costs would count it twice. */
typedef struct {
    uint8_t extra_ma[BAT_LOAD_APP_OFF];
    int8_t pwm_error_mv;
} calibration_t;

static RTC_NOINIT_ATTR calibration_t learned;
#ifdef ESP_PLATFORM
static RTC_NOINIT_ATTR uint32_t retained_crc;

static uint32_t calibration_crc(void)
{
    return esp_rom_crc32_le(0x42415401u, (const uint8_t *)&learned, sizeof(learned));
}
#endif

typedef struct {
    int pwm, mv;
    unsigned flags;
} level_t;

static struct {
    level_t before, current;
    int window[WINDOW];
    unsigned count;
    bool pending;
} samples;

void bat_load_interrupt(void)
{
    memset(&samples, 0, sizeof(samples));
}

void bat_load_init(void)
{
    bat_load_interrupt();
#ifdef ESP_PLATFORM
    if (esp_reset_reason() == ESP_RST_DEEPSLEEP && retained_crc == calibration_crc()) return;
#endif
    memset(&learned, 0, sizeof(learned));
}

static int backlight_ma(int pwm)
{
    /* Whole-board current anchors, not the LED current alone. */
    if (pwm <= 4) return 149;
    if (pwm <= 16) return 149 + ((pwm - 4) * 16 + 6) / 12;
    if (pwm <= 64) return 165 + ((pwm - 16) * 15 + 24) / 48;
    return 180 + ((pwm - 64) * 160 + 95) / 191;
}

static int stable_voltage(void)
{
    int sum = 0, low = 5000, high = 0;
    for (int i = 0; i < WINDOW; ++i) {
        int mv = samples.window[i];
        if (mv < low) low = mv;
        if (mv > high) high = mv;
        sum += mv;
    }
    return high - low <= 10 ? (sum + WINDOW / 2) / WINDOW : 0;
}

static int extra_ma(unsigned flags)
{
    if (learned.extra_ma[flags]) return learned.extra_ma[flags];
    /* Starting a transfer shouldn't discard the already learned radio load. */
    int extra = 0;
    for (unsigned sub = flags; sub; sub = (sub - 1) & flags)
        if (learned.extra_ma[sub] > extra) extra = learned.extra_ma[sub];
    return extra;
}

static void learn_step(level_t a, level_t b, int reference)
{
    int drop = a.mv - b.mv;
    if (a.flags == b.flags) {
        /* Below level 3 the voltage curve is clamped. Blanking may also
         * suspend the foreground workload, so exclude it from calibration. */
        int delta = (b.pwm < 16 ? 16 : b.pwm) - (a.pwm < 16 ? 16 : a.pwm);
        if (abs(delta) < 80 || !a.pwm || !b.pwm || drop * delta <= 0) return;
        int error = drop * (255 - 16) / delta - reference;
        if (abs(error) > 24) return;
        int difference = error - learned.pwm_error_mv;
        int adjustment = (difference + (difference < 0 ? -2 : 2)) / 4;
        int next = learned.pwm_error_mv + adjustment;
        if (!adjustment || abs(next) > 15) return;
        learned.pwm_error_mv = next;
    } else {
        if (a.pwm != b.pwm || abs(drop) < 4 || abs(drop) > 60) return;
        /* The observed light-to-heavy drop supplies a local mV/mA scale. */
        int scale = reference + learned.pwm_error_mv;
        if (scale < 12) return;
        unsigned active = drop > 0 ? b.flags : a.flags;
        unsigned idle = drop > 0 ? a.flags : b.flags;
        if ((active & idle) == active) return;
        int ma = extra_ma(idle) + abs(drop) * DELTA_MA / scale;
        if (ma > MAX_EXTRA_MA) return;
        int prev = learned.extra_ma[active];
        learned.extra_ma[active] = prev ? (3 * prev + ma + 2) / 4 : ma;
    }
#ifdef ESP_PLATFORM
    retained_crc = calibration_crc();
#endif
}

bat_load_estimate_t bat_load_sample(int mv, int pwm, unsigned flags, int reference_drop_mv)
{
    if (pwm < 0 || pwm > 255 || flags >= BAT_LOAD_APP_OFF) {
        bat_load_interrupt();
        return (bat_load_estimate_t){0};
    }
    level_t *current = &samples.current;
    if (reference_drop_mv < 16 || mv < 3450 || mv > 4000) {
        bat_load_interrupt();
    } else {
        if (current->pwm != pwm || current->flags != flags) {
            samples.before = *current;
            samples.pending = current->mv != 0;
            *current = (level_t){.pwm = pwm, .flags = flags};
            samples.count = 0;
        }
        samples.window[samples.count++ % WINDOW] = mv;
        if (samples.count >= WINDOW + SETTLE) {
            current->mv = stable_voltage();
            if (samples.pending && current->mv)
                learn_step(samples.before, *current, reference_drop_mv);
            samples.pending = false;
        }
    }

    int extra = extra_ma(flags);
    int drop = reference_drop_mv + learned.pwm_error_mv;
    int adjustment = drop > 0 ? (extra * drop + DELTA_MA / 2) / DELTA_MA : 0;
    if (pwm > 16) adjustment += learned.pwm_error_mv * (pwm - 16) / (255 - 16);
    return (bat_load_estimate_t){backlight_ma(pwm) + extra, adjustment};
}
