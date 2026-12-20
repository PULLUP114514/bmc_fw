#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

static inline bool ble_upload_path(const uint8_t *path, size_t len, size_t *directory)
{
    const char prefix[] = ".epass-upload-";
    size_t start = len;
    while (start && path[start - 1] != '/') --start;
    if (!start || len - start < sizeof(prefix) || len - start > sizeof(prefix) - 1 + 16 ||
        memcmp(path + start, prefix, sizeof(prefix) - 1)) return false;
    for (size_t i = start + sizeof(prefix) - 1; i < len; ++i)
        if (!((path[i] >= '0' && path[i] <= '9') || (path[i] >= 'a' && path[i] <= 'f'))) return false;
    *directory = start;
    return true;
}

static inline bool ble_dispimg_file(const uint8_t *path, size_t len)
{
    const char prefix[] = "/dispimg/";
    if (len <= sizeof(prefix) - 1 || memcmp(path, prefix, sizeof(prefix) - 1)) return false;
    if (path[sizeof(prefix) - 1] == '.') return false;
    for (size_t i = sizeof(prefix) - 1; i < len; ++i)
        if (path[i] < 32 || path[i] == '/' || path[i] == '\\' || path[i] == 127) return false;
    return true;
}

/* MKDIR names one child of an existing directory. Reject ambiguous components. */
static inline bool ble_mkdir_path(const uint8_t *path, size_t len)
{
    if (len < 2 || path[0] != '/') return false;
    size_t start = 1;
    bool nonblank = false;
    for (size_t i = 1; i <= len; ++i) {
        if (i < len && path[i] != '/') {
            if (path[i] < 32 || path[i] == 127 || path[i] == '\\') return false;
            if (path[i] != ' ') nonblank = true;
            continue;
        }
        size_t n = i - start;
        if (!nonblank || (n == 1 && path[start] == '.') ||
            (n == 2 && !memcmp(path + start, "..", 2))) return false;
        start = i + 1;
        nonblank = false;
    }
    return true;
}

static inline bool ble_file_request(const uint8_t *frame, size_t size, uint32_t id)
{
    uint32_t fields[8];
    if (size < sizeof(fields) || size > 1948 || !id) return false;
    memcpy(fields, frame, sizeof(fields));
    unsigned op = fields[1] >> 16;
    if (fields[0] != 0x31534645u || (fields[1] & 0xffff) != 1 || fields[2] != id || fields[3] ||
        fields[7] == 0 || fields[7] > size - sizeof(fields)) return false;
    const uint8_t *path = frame + sizeof(fields);
    if (*path != '/' || memchr(path, 0, fields[7])) return false;
    size_t extra = size - sizeof(fields) - fields[7];
    bool zero_offset = fields[4] == 0 && fields[5] == 0;
    if (op == 5)
        return zero_offset && !fields[6] && !extra && ble_mkdir_path(path, fields[7]);
    if (op == 19)
        return zero_offset && fields[7] == 1 && fields[6] == extra && (extra == 0 || extra == 2);
    const char profile[] = "/root/.epass/wifi.conf";
    if (op == 6 && ((fields[7] == sizeof(profile) - 1 && !memcmp(path, profile, sizeof(profile) - 1)) ||
                    ble_dispimg_file(path, fields[7])))
        return zero_offset && !extra && !fields[6];
    /* 20 binds one target during exclusive create. 21/22 can only commit
     * or cancel that upload, never name a different target. */
    if (op == 3 || op == 6 || op == 7 || op == 11 || (op >= 20 && op <= 22)) {
        size_t dir;
        if (!ble_upload_path(path, fields[7], &dir) || fields[6] != extra) return false;
        if (op == 3) return extra && !fields[5] && fields[4] <= 65536u - extra;
        if (!zero_offset) return false;
        if (op >= 20 && !ble_mkdir_path(path, fields[7])) return false;
        if (op != 7 && op != 20) return !extra;
        const uint8_t *dest = path + fields[7];
        if (op == 20 && (!ble_mkdir_path(dest, extra) || ble_upload_path(dest, extra, &dir)))
            return false;
        return extra > dir && !memcmp(path, dest, dir) && !memchr(dest, 0, extra) &&
               !memchr(dest + dir, '/', extra - dir);
    }
    if (extra) return false;
    switch (op) {
    case 2: case 4:
        return fields[6] > 0 && fields[6] <= 1916;
    case 9: case 10: case 12: case 14:
        if (fields[7] != 1) return false;
        /* fall through */
    case 1: case 13:
        return fields[4] == 0 && fields[5] == 0 && fields[6] == 0;
    default:
        return false;
    }
}
