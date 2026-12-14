#pragma once

#include <stddef.h>
#include "esp_err.h"

void bmc_time_init(void);
esp_err_t bmc_time_command(const char *request, char *response, size_t capacity);
