#include "bmc_pairing.h"
#include <stddef.h>
#include <string.h>

static const char base64url[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

static void make_secret(bmc_pair_secret_t *secret, const uint8_t *bytes, uint64_t expires)
{
    uint32_t bits = 0;
    unsigned remaining = 0;
    char *p = secret->secret;
    for (unsigned i = 0; i < BMC_PAIR_RANDOM_BYTES; ++i) {
        bits = (bits << 8) | bytes[i];
        remaining += 8;
        while (remaining >= 6) {
            remaining -= 6;
            *p++ = base64url[(bits >> remaining) & 63];
        }
    }
    *p++ = base64url[(bits << (6 - remaining)) & 63];
    *p = 0;
    secret->expires = expires;
}

static bool secret_equal(const char *a, const char *b)
{
    unsigned difference = 0;
    for (unsigned i = 0; i < BMC_PAIR_SECRET_SIZE - 1; ++i)
        difference |= (unsigned char)a[i] ^ (unsigned char)b[i];
    return difference == 0;
}

static const char *whitespace(const char *p)
{
    while (*p && strchr(" \t\r\n", *p)) ++p;
    return p;
}

static bool take(const char **input, char expected)
{
    const char *p = whitespace(*input);
    if (*p != expected) return false;
    *input = p + 1;
    return true;
}

static bool identifier(const char **input, char *out, size_t capacity)
{
    if (!take(input, '"')) return false;
    const char *p = *input;
    size_t length = 0;
    while (*p && strchr(base64url, *p)) {
        if (length + 1 >= capacity) return false;
        out[length++] = *p++;
    }
    if (!length || *p != '"') return false;
    out[length] = 0;
    *input = p + 1;
    return true;
}

bool bmc_pair_parse(const char *json, bmc_pair_request_t *request)
{
    *request = (bmc_pair_request_t){0};
    if (!take(&json, '{')) return false;
    for (int i = 0; i < 2; ++i) {
        char field[sizeof("ticket")];
        if ((i && !take(&json, ',')) || !identifier(&json, field, sizeof(field)) || !take(&json, ':'))
            return false;
        if (!strcmp(field, "id") && !*request->id) {
            if (!identifier(&json, request->id, sizeof(request->id))) return false;
        } else if (!strcmp(field, "ticket") && !*request->ticket) {
            if (!identifier(&json, request->ticket, sizeof(request->ticket)) ||
                strlen(request->ticket) != BMC_PAIR_SECRET_SIZE - 1 ||
                !strchr("AQgw", request->ticket[BMC_PAIR_SECRET_SIZE - 2])) return false;
        } else return false;
    }
    return take(&json, '}') && !*whitespace(json);
}

void bmc_pair_issue(bmc_pairing_t *pair, uint64_t now, const uint8_t random[BMC_PAIR_RANDOM_BYTES])
{
    make_secret(&pair->ticket, random, now + 1000u * BMC_PAIR_TICKET_SECONDS);
    pair->used = false;
}

bmc_pair_result_t bmc_pair_redeem(bmc_pairing_t *pair, uint64_t now, const char *id,
                                  const bmc_pair_request_t *request,
                                  const uint8_t random[BMC_PAIR_RANDOM_BYTES], char *access)
{
    if (strcmp(request->id, id)) return BMC_PAIR_WRONG_DEVICE;
    if (!pair->ticket.expires || !secret_equal(pair->ticket.secret, request->ticket)) return BMC_PAIR_INVALID;
    if (pair->ticket.expires <= now) return BMC_PAIR_EXPIRED;
    if (pair->used) return BMC_PAIR_USED;
    bmc_pair_secret_t *slot = &pair->access[0];
    for (unsigned i = 1; i < sizeof(pair->access) / sizeof(pair->access[0]); ++i)
        if (pair->access[i].expires < slot->expires) slot = &pair->access[i];
    pair->used = true;
    make_secret(slot, random, now + 1000u * BMC_PAIR_ACCESS_SECONDS);
    memcpy(access, slot->secret, BMC_PAIR_SECRET_SIZE);
    return BMC_PAIR_OK;
}

bool bmc_pair_authorized(const bmc_pairing_t *pair, uint64_t now, const char *token)
{
    bool authorized = false;
    for (unsigned i = 0; i < sizeof(pair->access) / sizeof(pair->access[0]); ++i) {
        bool equal = secret_equal(pair->access[i].secret, token);
        authorized |= pair->access[i].expires > now && equal;
    }
    return authorized;
}
