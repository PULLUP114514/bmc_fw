#include <assert.h>
#include <string.h>
#include "ble_sec.h"

typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
static int held;
#define portENTER_CRITICAL(m) do { assert(!held); held = 1; } while (0)
#define portEXIT_CRITICAL(m) do { assert(held); held = 0; } while (0)
static uint16_t mtu = 247;
static uint16_t ble_debug_mtu(void) { return mtu; }

#include "history_under_test.h"

static uint8_t ring[4096], input[128 * 1024], output[2 * sizeof(input)];
static struct history history = {.data = ring, .capacity = sizeof(ring)};
static size_t written, attempts, fail_on;

/* Emulate the notification size limit and a full controller queue. */
static esp_err_t publish(const uint8_t *data, size_t len)
{
    assert(!held && len && mtu > 3 + BLE_SEC_AEAD_OVERHEAD);
    size_t maximum = mtu - 3 - BLE_SEC_AEAD_OVERHEAD;
    if (maximum > BLE_SEC_MAX_PLAINTEXT) maximum = BLE_SEC_MAX_PLAINTEXT;
    while (len) {
        if (++attempts == fail_on) return ESP_FAIL;
        size_t n = len > maximum ? maximum : len;
        assert(written + n <= sizeof(output));
        memcpy(output + written, data, n);
        written += n;
        data += n;
        len -= n;
    }
    return ESP_OK;
}

static void drain(void)
{
    for (int i = 0; i < 64 && history.cursor != history.head; ++i)
        send_history(&history, publish);
    assert(!held && history.cursor == history.head);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    for (size_t i = 0; i < sizeof(input); ++i) input[i] = (uint8_t)(i ^ (i >> 8));
    if (!strcmp(argv[1], "retry")) {
        fail_on = 2;
        append(&history, input, 256);
        drain();
        assert(written == 256 && !memcmp(input, output, written));
    } else if (!strcmp(argv[1], "stalled")) {
        append(&history, input, 256);
        mtu = 23;
        send_history(&history, publish);
        assert(!attempts && !history.cursor);
        mtu = 517;
        fail_on = 1;
        send_history(&history, publish);
        assert(attempts == 1 && !history.cursor);
        drain();
        assert(written == 256 && !memcmp(input, output, written));
    } else if (!strcmp(argv[1], "budget")) {
        append(&history, input, sizeof(ring));
        send_history(&history, publish);
        assert(attempts <= 4 && written >= 256 && written == history.cursor);
        drain();
        assert(written == sizeof(ring) && !memcmp(input, output, written));
    } else if (!strcmp(argv[1], "replay")) {
        append(&history, input, sizeof(ring));
        append(&history, input + sizeof(ring), 301);
        drain();
        assert(history.lost == 301 && written == sizeof(ring));
        assert(!memcmp(output, input + 301, written));
        replay(&history);
        drain();
        assert(history.lost == 301 && written == 2 * sizeof(ring));
        assert(!memcmp(output, output + sizeof(ring), sizeof(ring)));
    } else {
        if (!strcmp(argv[1], "small_mtu")) mtu = 128;
        /* One call to send_history per full UART read, as in debug_task. */
        for (size_t i = 0; i < sizeof(input); i += 256) {
            append(&history, input + i, 256);
            send_history(&history, publish);
        }
        drain();
        assert(!history.lost && written == sizeof(input));
        assert(!memcmp(input, output, written));
    }
    return 0;
}
