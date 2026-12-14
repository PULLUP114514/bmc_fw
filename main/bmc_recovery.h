#pragma once

void bmc_recovery_mark_app_ready(void);
void bmc_recovery_mark_bmc_alive(void);
void bmc_recovery_note_d1s_failure(void);
void bmc_recovery_request_rescue(void);
unsigned bmc_recovery_boot_attempts(void);
unsigned bmc_recovery_d1s_attempts(void);
