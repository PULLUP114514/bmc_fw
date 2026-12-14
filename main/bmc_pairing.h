#pragma once

#include <stdbool.h>
#include <stdint.h>

enum { BMC_PAIR_ID_MAX = 64, BMC_PAIR_RANDOM_BYTES = 16, BMC_PAIR_SECRET_SIZE = 23,
       BMC_PAIR_TICKET_SECONDS = 120, BMC_PAIR_ACCESS_SECONDS = 900 };

typedef struct {
    char secret[BMC_PAIR_SECRET_SIZE];
    uint64_t expires;
} bmc_pair_secret_t;

typedef struct {
    bmc_pair_secret_t ticket, access[4];
    bool used;
} bmc_pairing_t;

typedef enum {
    BMC_PAIR_OK, BMC_PAIR_WRONG_DEVICE, BMC_PAIR_INVALID, BMC_PAIR_EXPIRED, BMC_PAIR_USED
} bmc_pair_result_t;

typedef struct {
    char id[BMC_PAIR_ID_MAX + 1];
    char ticket[BMC_PAIR_SECRET_SIZE];
} bmc_pair_request_t;

bool bmc_pair_parse(const char *json, bmc_pair_request_t *request);
void bmc_pair_issue(bmc_pairing_t *pair, uint64_t now, const uint8_t random[BMC_PAIR_RANDOM_BYTES]);
bmc_pair_result_t bmc_pair_redeem(bmc_pairing_t *pair, uint64_t now, const char *id,
                                  const bmc_pair_request_t *request,
                                  const uint8_t random[BMC_PAIR_RANDOM_BYTES], char *access);
bool bmc_pair_authorized(const bmc_pairing_t *pair, uint64_t now, const char *token);
