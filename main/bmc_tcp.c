#include "bmc_tcp.h"
#ifdef ESP_PLATFORM
#include "bmc_link.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/netdb.h"
#include "lwip/sockets.h"
#else
#include "../tests/tcp_host.h"
#endif
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct stream {
    uint32_t epoch;
    unsigned id, port;
    int fd, error;
    int64_t touched;
    char host[145];
};

static SemaphoreHandle_t mutex;
static struct stream *current;

/* Both calls run in the control task. Don't let an idle UART delay every SPI read. */
static int64_t fast_until;

bool bmc_tcp_poll_fast(void)
{
    return esp_timer_get_time() < fast_until;
}

static int dial(struct stream *s)
{
    struct addrinfo hint = {.ai_family = AF_INET, .ai_socktype = SOCK_STREAM}, *addr;
    if (getaddrinfo(s->host, NULL, &hint, &addr)) return -1;
    int fd = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (fd < 0) { freeaddrinfo(addr); return -1; }
    ((struct sockaddr_in *)addr->ai_addr)->sin_port = htons(s->port);
    int rc = -1;
    if (bmc_link_session_valid(s->epoch) && fcntl(fd, F_SETFL, O_NONBLOCK) == 0) {
        rc = connect(fd, addr->ai_addr, addr->ai_addrlen);
        if (rc < 0 && errno == EINPROGRESS) {
            fd_set set;
            FD_ZERO(&set);
            FD_SET(fd, &set);
            struct timeval timeout = {.tv_sec = 8};
            int error = 0;
            socklen_t size = sizeof(error);
            if (select(fd + 1, NULL, &set, NULL, &timeout) > 0 &&
                !getsockopt(fd, SOL_SOCKET, SO_ERROR, &error, &size) && !error) rc = 0;
        }
    }
    freeaddrinfo(addr);
    if (rc < 0) { close(fd); return -1; }
    return fd;
}

/* DNS、连接和最后的 close 都可能阻塞，不能占住电源管理的 SPI 命令处理线程。 */
static void worker(void *arg)
{
    struct stream *s = arg;
    int fd = dial(s);
    xSemaphoreTake(mutex, portMAX_DELAY);
    s->fd = fd;
    s->error = fd < 0 ? ECONNREFUSED : 0;
    while (current == s && bmc_link_session_valid(s->epoch) &&
           esp_timer_get_time() - s->touched < 30000000) {
        xSemaphoreGive(mutex);
        vTaskDelay(pdMS_TO_TICKS(200));
        xSemaphoreTake(mutex, portMAX_DELAY);
    }
    if (current == s) current = NULL;
    xSemaphoreGive(mutex);
    if (fd >= 0) close(fd);
    free(s);
    vTaskDelete(NULL);
}

static int start(const char *args, char *reply, size_t cap, uint32_t epoch, const char *lease)
{
    if (strncmp(args, lease, 32) || args[32] != ' ') return EACCES;
    if (current && current->epoch == epoch) return EBUSY;
    struct stream *s = calloc(1, sizeof(*s));
    if (!s) return ENOMEM;
    char tail;
    if (sscanf(args + 33, "%u %144s%c", &s->port, s->host, &tail) != 2 ||
        !s->port || s->port > 65535 ||
        strspn(s->host, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-") != strlen(s->host)) {
        free(s);
        return EINVAL;
    }
    s->epoch = epoch;
    s->id = esp_random() | 1;
    s->touched = esp_timer_get_time();
    s->fd = -1;
    current = s;
    if (xTaskCreate(worker, "tcp_dial", 4096, s, 4, NULL) != pdPASS) {
        current = NULL;
        free(s);
        return ENOMEM;
    }
    snprintf(reply, cap, "tcp %08x", s->id);
    return 0;
}

static int transfer(const char *cmd, char *reply, size_t cap, uint32_t epoch)
{
    struct stream *s = current;
    unsigned id;
    int skip = 0;
    if (sscanf(cmd, "%8x %n", &id, &skip) != 1 || skip != 9) return EINVAL;
    if (!s || s->epoch != epoch || s->id != id) return ENOENT;
    cmd += skip;
    s->touched = esp_timer_get_time();
    if (!strcmp(cmd, "close")) {
        current = NULL;
        snprintf(reply, cap, "ok");
        return 0;
    }
    if (s->error) return s->error;
    if (s->fd < 0) { snprintf(reply, cap, "wait"); return 0; }
    if (!strcmp(cmd, "status")) { snprintf(reply, cap, "ok"); return 0; }
    static const char digits[] = "0123456789abcdef";
    int n;
    if (!strncmp(cmd, "send ", 5)) {
        uint8_t buf[84];
        const char *hex = cmd + 5;
        size_t len = strlen(hex);
        if (!len || len > 2 * sizeof(buf) || len % 2) return EINVAL;
        for (size_t i = 0; i < len; i += 2) {
            const char *a = strchr(digits, hex[i]), *b = strchr(digits, hex[i+1]);
            if (!a || !b) return EINVAL;
            buf[i/2] = ((a - digits) << 4) | (b - digits);
        }
        n = send(s->fd, buf, len / 2, 0);
        if (n >= 0) snprintf(reply, cap, "sent %d", n);
    } else if (!strncmp(cmd, "pull ", 5)) {
        unsigned count;
        if (sscanf(cmd + 5, "%u", &count) != 1 || !count || count > 1920 || cap < count + 3)
            return EINVAL;
        n = recv(s->fd, reply + 3, count, 0);
        if (n > 0) {
            reply[0] = '@';
            reply[1] = n & 255;
            reply[2] = n >> 8;
        } else if (!n) snprintf(reply, cap, "eof");
    } else if (!strncmp(cmd, "recv ", 5)) {
        unsigned count;
        if (sscanf(cmd + 5, "%u", &count) != 1 || !count || count > 500 || cap < 2 * count + 6)
            return EINVAL;
        /* 从后向前编码，复用 SPI 回复缓冲，避免在 BMC 栈上再分配一帧。 */
        n = recv(s->fd, reply + 5, count, 0);
        if (n > 0) {
            memcpy(reply, "data ", 5);
            for (int i = n - 1; i >= 0; --i) {
                unsigned char v = reply[5 + i];
                reply[5 + 2*i] = digits[v >> 4];
                reply[6 + 2*i] = digits[v & 15];
            }
            reply[5 + 2*n] = 0;
        } else if (!n) snprintf(reply, cap, "eof");
    } else return EINVAL;
    if (n < 0) {
        if (errno != EAGAIN && errno != EWOULDBLOCK) return EIO;
        snprintf(reply, cap, "wait");
    }
    return 0;
}

void bmc_tcp_command(const char *cmd, char *reply, size_t cap, uint32_t epoch, const char *lease)
{
    fast_until = esp_timer_get_time() + 250000;
    if (!mutex) mutex = xSemaphoreCreateMutex();
    int error = ENOMEM;
    if (mutex) {
        xSemaphoreTake(mutex, portMAX_DELAY);
        if (strlen(lease) != 32) error = EACCES;
        else if (!strncmp(cmd, "open ", 5)) error = start(cmd + 5, reply, cap, epoch, lease);
        else error = transfer(cmd, reply, cap, epoch);
        xSemaphoreGive(mutex);
    }
    if (error) snprintf(reply, cap, "error %d", error);
}
