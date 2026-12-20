/* Reuse the project's host HAL, actual app_ota.c and wire validation. */
#define main original_tests_main
#include "app_ota_host.c"
#undef main

int main(void)
{
    assert(app_ota_init() == ESP_OK);
    char line[2 * APP_OTA_SIZE + 16], response[256];
    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\n")] = 0;
        int rc = ESP_OK;
        if (!strcmp(line, "seed")) {
            stage_bmc_image(false);
        } else if (!strncmp(line, "wire ", 5)) {
            app_ota_frame_t *f;
            assert(strlen(line + 5) == APP_OTA_SIZE * 2);
            assert(app_ota_http_acquire(&f) == ESP_OK);
            for (size_t i = 0; i < APP_OTA_SIZE; ++i)
                assert(sscanf(line + 5 + i * 2, "%2hhx", (uint8_t *)f + i) == 1);
            rc = app_ota_submit_frame((const uint8_t *)f, sizeof(*f));
            assert(rc == ESP_OK);
            if (local_mode) {
                receive_one();
            } else {
                /* The simulated D1s acknowledges each complete frame. */
                uint32_t end = f->offset + (f->op == 11 ? f->length : 0);
                app_ota_frame_t ok = {.op=3, .session=f->session, .seq=f->seq,
                                      .offset=end, .arg=end};
                app_ota_seal(&ok);
                receive(&ok, epoch);
            }
            app_ota_http_release();
        } else if (strcmp(line, "status")) {
            rc = app_ota_command(line, response, sizeof(response));
            if ((!strcmp(line, "ota") || !strncmp(line, "ota-combine ", 12)) && rc == ESP_OK) enter_updater();
            if (!strcmp(line, "ota-bmc") && rc == ESP_OK) assert(strstr(response, "combine=1"));
        }
        if (!strcmp(line, "ota-status")) {
            puts(response);
            fflush(stdout);
            continue;
        }
        app_ota_status_t s;
        app_ota_get_status(&s);
        printf("{\"staged\":%d,", staged_bmc);
        printf("\"rc\":%d,\"pending\":%d,\"finished\":%d,\"committed\":%d,\"status\":\"",
               rc, mock_pending, transaction_finished, committed_bmc);
        for (size_t i = 0; i < sizeof(s); ++i) printf("%02x", ((uint8_t *)&s)[i]);
        puts("\"}");
        fflush(stdout);
    }
    return 0;
}
