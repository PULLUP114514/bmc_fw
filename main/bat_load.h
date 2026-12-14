#pragma once

enum {
    BAT_LOAD_AP = 1,
    BAT_LOAD_STA = 2,
    BAT_LOAD_BLE = 4,
    BAT_LOAD_SCAN = 8,
    BAT_LOAD_STREAM = 16,
    BAT_LOAD_FILE = 32,
    BAT_LOAD_APP_OFF = 64,
};

typedef struct {
    int current_ma;
    int correction_mv;
} bat_load_estimate_t;

void bat_load_init(void);
void bat_load_interrupt(void);
bat_load_estimate_t bat_load_sample(int mv, int pwm, unsigned flags, int reference_drop_mv);
