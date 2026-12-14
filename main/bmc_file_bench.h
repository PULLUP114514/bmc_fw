#pragma once

#include <stddef.h>
#include <stdbool.h>
#include "esp_err.h"

esp_err_t bmc_file_bench_start(void);
void bmc_file_bench_cancel(void);
void bmc_file_bench_status(char *output, size_t capacity);
void bmc_file_bench_samples(bool write, char *output, size_t capacity);
