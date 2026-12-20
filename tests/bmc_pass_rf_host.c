/* Reuse the complete StreetPass implementation, storage stubs and command helpers. */
#define main bmc_pass_storage_tests
#include "bmc_pass_host.c"
#undef main
#include "../main/ble_sec.h"

typedef uint32_t TickType_t;
static TickType_t ticks;
static bool adv_synced = true, stop_started;
static enum { ADV_AUTO, ADV_OFF } adv_policy;
static uint8_t own_addr_type;
static uint16_t connection;
#define now_ms() ((uint64_t)ticks)
#define xTaskGetTickCount() ticks
#define pdMS_TO_TICKS(ms) (ms)
#define portENTER_CRITICAL(lock) ((void)0)
#define portEXIT_CRITICAL(lock) ((void)0)
#define ble_sec_need_fast_adv() false
#define BLE_HS_CONN_HANDLE_NONE UINT16_MAX
#define BLE_HS_EAGAIN 1
#define BLE_HS_EINVAL 3
#define BLE_HS_ENOMEM 6
#define BLE_HS_EBUSY 15
#define BLE_HS_ENOTSYNCED 22
#define BLE_INST_PASS 1
#define BLE_OWN_ADDR_RANDOM 1
#define BLE_HCI_LE_PHY_1M 1
#define BLE_HCI_LE_PHY_2M 2
#define BLE_GAP_ADV_ITVL_MS(ms) (ms)
#define BLE_GAP_SCAN_ITVL_MS(ms) (ms)
#define BLE_GAP_SCAN_WIN_MS(ms) (ms)

typedef struct { uint8_t type; } ble_addr_t;
struct ble_gap_ext_adv_params {
    unsigned connectable, scannable, legacy_pdu, own_addr_type, itvl_min, itvl_max;
    unsigned primary_phy, secondary_phy, sid;
};
struct ble_gap_ext_disc_params { unsigned itvl, window, passive; };
struct os_mbuf { size_t length; };
static struct os_mbuf buffer;
static bool advertising, scanning;
static unsigned failure, unchanged, calls;
static bmc_pass_rf_tier_t before;
enum { CONFIGURE = 1, START_ADV = 2, START_SCAN = 4, STOP_ADV = 8, STOP_SCAN = 16 };

static int gap_call(unsigned op, bool *active, bool enable)
{
    assert(!(calls & op));
    calls |= op;
    /* No publication of the new tier while a GAP operation is in flight. */
    assert(bmc_pass_get_rf_tier() == before);
    if (active) assert(*active != enable);
    if (failure & op) return BLE_HS_EBUSY;
    if (active && !(unchanged & op)) *active = enable;
    return 0;
}

#define ble_hs_id_gen_rnd(kind, addr) ((addr)->type = (kind), 0)
#define ble_gap_ext_adv_active(id) ((id) == BLE_INST_PASS && advertising)
#define ble_gap_disc_active() scanning
#define ble_gap_ext_adv_stop(id) gap_call(STOP_ADV, &advertising, false)
#define ble_gap_disc_cancel() gap_call(STOP_SCAN, &scanning, false)
#define ble_gap_ext_adv_configure(id, p, ...) \
    (assert(!advertising && (p)->sid == 1), gap_call(CONFIGURE, NULL, false))
#define ble_gap_ext_adv_set_addr(id, addr) ((addr)->type != BLE_OWN_ADDR_RANDOM)
#define ble_hs_mbuf_from_flat(data, len) (buffer.length = (len), &buffer)
#define ble_gap_ext_adv_set_data(id, om) ((om)->length == 0)
#define ble_gap_ext_adv_start(...) gap_call(START_ADV, &advertising, true)
#define ble_gap_ext_disc(type, d, p, f, l, dup, params, ...) \
    ((void)(type), assert((params)->passive), gap_call(START_SCAN, &scanning, true))

#include "pass_poll_under_test.h"

static void check_status(bmc_pass_rf_tier_t target, int adv_error, int scan_error)
{
    /* Match worker_task's encrypted control response capacity after the prefix. */
    char reply[BLE_SEC_CONTROL_PLAIN_MAX + 1 - 6];
    assert(bmc_pass_command("ble-pass-status", reply, sizeof(reply)) == ESP_OK);
    assert(bmc_pass_get_rf_tier() == (adv_error || scan_error ? BMC_PASS_RF_PARTIAL : target));
    assert(bmc_pass_scan_active() == scanning);
    printf("%u %d %d %d %d %s\n", (unsigned)target, advertising, scanning,
           adv_error, scan_error, reply);
}

static void poll_rf(bmc_pass_rf_tier_t target, unsigned fail, unsigned stuck, unsigned expected)
{
    unsigned tx = CONFIGURE | START_ADV | STOP_ADV;
    unsigned rx = START_SCAN | STOP_SCAN;
    int adv_error = fail & tx ? BLE_HS_EBUSY : stuck & tx ? BLE_HS_EAGAIN : 0;
    int scan_error = fail & rx ? BLE_HS_EBUSY : stuck & rx ? BLE_HS_EAGAIN : 0;
    connection = target == BMC_PASS_RF_L2 ? 1 : BLE_HS_CONN_HANDLE_NONE;
    failure = fail;
    unchanged = stuck;
    calls = 0;
    before = bmc_pass_get_rf_tier();
    ticks += 200;
    ble_debug_poll_pass(target != BMC_PASS_RF_OFF, target == BMC_PASS_RF_L3);
    assert(calls == expected);
    check_status(target, adv_error, scan_error);
    if (fail || stuck) {
        calls = 0;
        ticks += 199;
        ble_debug_poll_pass(target != BMC_PASS_RF_OFF, target == BMC_PASS_RF_L3);
        assert(!calls);
        check_status(target, adv_error, scan_error);
        ticks -= 199; /* next poll_rf runs exactly at the retry boundary */
    }
}

int main(void)
{
    memset(fake_flash, 0xff, sizeof(fake_flash));
    bmc_pass_init(false);
    char reply[320];
    assert(bmc_pass_command("ble-pass-enable on confirm", reply, sizeof(reply)) == ESP_OK);
    uint8_t card[BMC_PASS_MAX_FRAME];
    size_t len = make_card(1, 0, 468, 0x11, card);
    stage_and_commit_card(card, len);

    const unsigned start_tx = CONFIGURE | START_ADV;
    const unsigned start = start_tx | START_SCAN;
    const unsigned stop = STOP_ADV | STOP_SCAN;
    poll_rf(BMC_PASS_RF_L1, CONFIGURE, 0, CONFIGURE | START_SCAN);
    poll_rf(BMC_PASS_RF_L1, 0, 0, start_tx);
    poll_rf(BMC_PASS_RF_L2, STOP_SCAN, 0, stop | start_tx);
    poll_rf(BMC_PASS_RF_L2, 0, 0, STOP_SCAN | START_SCAN);
    poll_rf(BMC_PASS_RF_L1, START_ADV, 0, stop | start);
    poll_rf(BMC_PASS_RF_L1, 0, 0, start_tx);
    poll_rf(BMC_PASS_RF_L3, STOP_ADV, 0, stop);
    poll_rf(BMC_PASS_RF_L3, 0, 0, STOP_ADV);
    poll_rf(BMC_PASS_RF_L1, START_SCAN, 0, start);
    poll_rf(BMC_PASS_RF_L1, 0, 0, START_SCAN);
    poll_rf(BMC_PASS_RF_OFF, STOP_SCAN, 0, stop);
    poll_rf(BMC_PASS_RF_OFF, 0, 0, STOP_SCAN);

    /* Successful GAP calls with unchanged activity are not effective either. */
    poll_rf(BMC_PASS_RF_L1, 0, START_ADV | START_SCAN, start);
    poll_rf(BMC_PASS_RF_L1, 0, 0, start);
    poll_rf(BMC_PASS_RF_L3, 0, stop, stop);
    poll_rf(BMC_PASS_RF_L3, 0, 0, stop);
    poll_rf(BMC_PASS_RF_L1, 0, 0, start);

    /* Editing an active card must retry even when the tier itself never changes. */
    len = make_card(1, 0, 468, 0x22, card);
    stage_and_commit_card(card, len);
    poll_rf(BMC_PASS_RF_L1, STOP_ADV, 0, STOP_ADV);
    poll_rf(BMC_PASS_RF_L1, 0, 0, STOP_ADV | start_tx);
    poll_rf(BMC_PASS_RF_L1, 0, 0, 0);

    adv_synced = false;
    ble_debug_poll_pass(true, false);
    check_status(BMC_PASS_RF_OFF, BLE_HS_ENOTSYNCED, BLE_HS_ENOTSYNCED);
    adv_synced = true;
    poll_rf(BMC_PASS_RF_L1, 0, 0, stop | start);
    poll_rf(BMC_PASS_RF_OFF, 0, 0, stop);

    rtc_state.arena_records = UINT32_MAX / 2;
    rtc_state.flash_records = UINT32_MAX / 2;
    rtc_state.flash_tail_seq = UINT32_MAX;
    rtc_state.pocket_elapsed_ms = UINT32_MAX;
    bmc_pass_set_rf_status(BMC_PASS_RF_OFF, false, false, INT32_MIN, INT32_MIN);
    check_status(BMC_PASS_RF_OFF, INT32_MIN, INT32_MIN);
    assert(bmc_pass_command("ble-pass-status", reply, 256) == ESP_OK);
    printf("short %s\n", reply);
    return 0;
}
