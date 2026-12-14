#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef int esp_err_t;
typedef int nvs_handle_t;
typedef struct { const char *version, *idf_ver; } esp_app_desc_t;
enum { ESP_OK, ESP_FAIL, ESP_ERR_NVS_NOT_FOUND, ESP_ERR_INVALID_SIZE, ESP_ERR_INVALID_ARG,
       NVS_READONLY, NVS_READWRITE, ESP_MAC_BT, ESP_MAC_WIFI_STA };

static char saved[2];
static char saved_model[64];
static esp_err_t nvs_open(const char *name, int mode, nvs_handle_t *handle)
{
    assert(!strcmp(name, "bootinfo") && (mode == NVS_READONLY || mode == NVS_READWRITE));
    *handle = 1;
    return ESP_OK;
}
static esp_err_t nvs_get_str(nvs_handle_t h, const char *key, char *out, size_t *size)
{
    assert(h == 1);
    if (!strcmp(key, "model")) {
        if (!*saved_model) return ESP_ERR_NVS_NOT_FOUND;
        if (*size <= strlen(saved_model)) return ESP_ERR_INVALID_SIZE;
        strcpy(out, saved_model);
        return ESP_OK;
    }
    if (strcmp(key, "verbose") || !saved[0]) return ESP_ERR_NVS_NOT_FOUND;
    assert(*size >= sizeof(saved));
    memcpy(out, saved, sizeof(saved));
    return ESP_OK;
}
static esp_err_t nvs_set_str(nvs_handle_t h, const char *key, const char *value)
{
    if (!strcmp(key, "model")) {
        assert(h == 1 && strlen(value) <= 48);
        strcpy(saved_model,value);
        return ESP_OK;
    }
    assert(h == 1 && !strcmp(key, "verbose") && strlen(value) == 1);
    strcpy(saved, value);
    return ESP_OK;
}
static esp_err_t nvs_erase_key(nvs_handle_t h, const char *key)
{
    assert(h == 1 && !strcmp(key, "verbose"));
    saved[0] = 0;
    return ESP_OK;
}
static esp_err_t nvs_commit(nvs_handle_t h) { assert(h == 1); return ESP_OK; }
static void nvs_close(nvs_handle_t h) { assert(h == 1); }
static esp_err_t esp_read_mac(uint8_t *out, int kind)
{
    memset(out, kind, 6);
    return ESP_OK;
}
static const esp_app_desc_t *esp_app_get_description(void)
{
    static const esp_app_desc_t app = {"host-test", "test"};
    return &app;
}
#include "../main/bootinfo.c"

int main(void)
{
    char response[80];
    assert(bootinfo_init() == ESP_OK && strstr(bootinfo_text, "\nverbose=1\n"));
    assert(strstr(bootinfo_text,"platform=srgncity\nmodel=ArkEPassNext\n"));
    assert(!strstr(bootinfo_text,"screen=") && !strstr(bootinfo_text,"device_rev="));
    assert(bootinfo_set("model=ArkEPassNext R0.6", response, sizeof(response)) == ESP_OK);
    assert(!strcmp(boot_model, EPASS_DEFAULT_MODEL));
    assert(bootinfo_init() == ESP_OK && !strcmp(boot_model,"ArkEPassNext R0.6"));
    assert(strstr(bootinfo_text,"\nmodel=ArkEPassNext R0.6\n"));
    assert(bootinfo_set("model=",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("model= bad",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("model=bad ",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("model=bad\nplatform=wrong",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("model=012345678901234567890123456789012345678901234567",response,sizeof(response)) == ESP_OK);
    assert(bootinfo_set("model=0123456789012345678901234567890123456789012345678",response,sizeof(response)) == ESP_ERR_INVALID_SIZE);
    assert(bootinfo_set("screen=boe_035",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("platform=other",response,sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_init() == ESP_OK && strlen(boot_model) == 48);
    memset(saved_model, 'x', sizeof(saved_model)-1);
    assert(bootinfo_init() == ESP_OK && !strcmp(boot_model,EPASS_DEFAULT_MODEL));
    strcpy(saved_model,"ArkEPassNext R0.5");
    for (char v = '0'; v <= '2'; ++v) {
        char field[] = "verbose=0";
        field[8] = v;
        assert(bootinfo_set(field, response, sizeof(response)) == ESP_OK);
        assert(bootinfo_init() == ESP_OK && strstr(bootinfo_text, field));
        uint32_t sum = 0;
        for (size_t i = 0; i < BOOTINFO_SIZE; i += 4) {
            uint32_t word;
            memcpy(&word, bootinfo_text + i, sizeof(word));
            sum += word;
        }
        assert(sum == bootinfo_sum);
        for (size_t i = strlen(bootinfo_text); i < sizeof(bootinfo_text); i++) assert(!bootinfo_text[i]);
    }
    assert(bootinfo_set("verbose=3", response, sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("verbose=10", response, sizeof(response)) == ESP_ERR_INVALID_ARG);
    assert(bootinfo_set("verbose=", response, sizeof(response)) == ESP_OK);
    assert(bootinfo_init() == ESP_OK && strstr(bootinfo_text, "\nverbose=1\n"));
    return 0;
}
