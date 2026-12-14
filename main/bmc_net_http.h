#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

void bmc_net_http_command(const char *cmd, char *reply, size_t capacity,
                          bool connected, uint32_t epoch);
