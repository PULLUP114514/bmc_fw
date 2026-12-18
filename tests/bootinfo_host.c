#include "bootinfo_stub.h"
#include "../main/bootinfo.c"

static void CheckCharge(const char *extra, const char *expected)
{
    strcpy(saved_extra, extra);
    assert(bootinfo_init() == ESP_OK);
    char base[BOOTINFO_SIZE], text[BOOTINFO_SIZE], line[256];
    memcpy(base, bootinfo_text, sizeof(base));
    uint32_t original = bootinfo_sum, sum = 0, actual = 0;
    unsigned opens = nvs_opens;
    memset(text, 0xcc, sizeof(text));
    assert(BootinfoBuildCharge(text, &sum) == ESP_OK);
    snprintf(line, sizeof(line), "\nextracmd=%s\n", expected);
    assert(strstr(text, line));
    assert(!strcmp(strstr(text, "\nbmc_chip="), strstr(base, "\nbmc_chip=")));
    assert(!memcmp(bootinfo_text, base, sizeof(base)) && original == bootinfo_sum);
    assert(opens == nvs_opens && !strcmp(saved_extra, extra));
    for (size_t i = 0; i < BOOTINFO_SIZE; ++i)
        actual += (uint32_t)(uint8_t)text[i] << (8 * (i % 4));
    assert(actual == sum);
    for (size_t i = strlen(text); i < sizeof(text); ++i) assert(!text[i]);
}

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
    CheckCharge("", "init=/sbin/charge-init");
    CheckCharge("quiet", "quiet init=/sbin/charge-init");
    CheckCharge("-- foo", "init=/sbin/charge-init -- foo");
    CheckCharge("foo=\"a -- b\" init=/custom -- arg", "foo=\"a -- b\" init=/custom init=/sbin/charge-init -- arg");
    CheckCharge("quiet   ", "quiet   init=/sbin/charge-init");
    char extra[161], expected[200], text[BOOTINFO_SIZE];
    memset(extra, 'x', sizeof(extra) - 1);
    extra[160] = 0;
    snprintf(expected, sizeof(expected), "%s init=/sbin/charge-init", extra);
    CheckCharge(extra, expected);
    uint32_t sum;
    strcpy(saved_extra, "foo=\"unclosed");
    assert(bootinfo_init() == ESP_OK && BootinfoBuildCharge(text, &sum) == ESP_ERR_INVALID_ARG);
    strcpy(saved_extra, "");
    assert(bootinfo_init() == ESP_OK);
    memset(bootinfo_text + strlen(bootinfo_text), 'a', BOOTINFO_SIZE - strlen(bootinfo_text) - 1);
    assert(BootinfoBuildCharge(text, &sum) == ESP_ERR_INVALID_SIZE);
    return 0;
}
