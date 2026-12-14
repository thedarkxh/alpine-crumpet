#include <fcntl.h>
#include <linux/watchdog.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <unistd.h>

int main(void) {
    int fd = open("/dev/watchdog", O_WRONLY);
    if (fd < 0) {
        perror("open /dev/watchdog");
        return 1;
    }
    int timeout = 60;
    if (ioctl(fd, WDIOC_SETTIMEOUT, &timeout) < 0) {
        perror("WDIOC_SETTIMEOUT");
    }
    while (1) {
        ioctl(fd, WDIOC_KEEPALIVE, 0);
        if (write(fd, "\0", 1) < 0) {
            perror("write /dev/watchdog");
        }
        sleep(5);
    }
    return 0;
}
