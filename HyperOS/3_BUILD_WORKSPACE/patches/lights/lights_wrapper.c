#define HARDWARE_MODULE_TAG 0x48574d54 // 'HWMT'
#define HARDWARE_DEVICE_TAG 0x48574454 // 'HWDT'
#define RTLD_NOW 2

struct hw_module_t;
struct hw_device_t;

struct hw_module_methods_t {
    int (*open)(const struct hw_module_t* module, const char* id,
            struct hw_device_t** device);
};

struct hw_module_t {
    unsigned int tag;
    unsigned short module_api_version;
    unsigned short hal_api_version;
    const char *id;
    const char *name;
    const char *author;
    struct hw_module_methods_t* methods;
    void* dso;
    unsigned long reserved[25];
};

struct hw_device_t {
    unsigned int tag;
    unsigned int version;
    struct hw_module_t* module;
    unsigned long reserved[12];
    int (*close)(struct hw_device_t* device);
};

struct light_state_t {
    unsigned int color;
    int flashMode;
    int flashOnMS;
    int flashOffMS;
    int brightnessMode;
};

struct light_device_t {
    struct hw_device_t common;
    int (*set_light)(struct light_device_t* dev,
            struct light_state_t const* state);
};

// Extern libc & libdl
extern void *dlopen(const char *filename, int flag);
extern void *dlsym(void *handle, const char *symbol);
extern int open(const char *pathname, int flags, ...);
extern long write(int fd, const void *buf, unsigned long count);
extern int close(int fd);
extern int strcmp(const char *s1, const char *s2);
extern int __android_log_print(int prio, const char *tag, const char *fmt, ...);

// Exported variables matching Qualcomm lights ABI
const char* const LCD_FILE = "/sys/class/backlight/panel0-backlight/brightness";
const char* const LCD_FILE2 = "/sys/class/leds/lcd-backlight/brightness";
const char* const LCD_FILE2_CLONE = "/sys/class/backlight/panel0-backlight/brightness_clone";
const char* const LCD_FILE2_MAX = "/sys/class/backlight/panel0-backlight/max_brightness";
const char* const BUTTON_FILE = "/sys/class/leds/button-backlight/brightness";
const char* const PERSISTENCE_FILE = "/sys/class/graphics/fb0/msm_fb_persist_mode";
const char* const led_names[] = { "red", "green", "blue", "white" };

void init_globals(void) {}

static void *g_orig_handle = 0;
static struct hw_module_t *g_orig_module = 0;

static int write_int(const char *path, int val) {
    int fd = open(path, 01); // O_WRONLY
    if (fd < 0) return -1;
    char buf[16];
    int len = 0;
    if (val == 0) {
        buf[len++] = '0';
    } else {
        char tmp[16];
        int tlen = 0;
        int n = val;
        while (n > 0) {
            tmp[tlen++] = '0' + (n % 10);
            n /= 10;
        }
        while (tlen > 0) {
            buf[len++] = tmp[--tlen];
        }
    }
    buf[len++] = '\n';
    write(fd, buf, len);
    close(fd);
    return 0;
}

static int my_set_light_backlight(struct light_device_t* dev,
        struct light_state_t const* state) {
    if (!state) return -1;
    unsigned int color = state->color;
    int brightness = 0;

    // HyperOS sends raw 14-bit integer (0..16383) when DeviceFeature.BACKLIGHT_BIT == 14
    // In that case, alpha bits (color & 0xFF000000) are 0 and color <= 16383.
    // Standard ARGB always has alpha != 0 (normally 0xFF000000).
    if ((color & 0xFF000000) == 0 && color <= 16383) {
        brightness = (int)(((unsigned long long)color * 2047 + 8191) / 16383);
    } else {
        unsigned int r = (color >> 16) & 0xFF;
        unsigned int g = (color >> 8) & 0xFF;
        unsigned int b = color & 0xFF;
        int rgb = (int)((77 * r + 150 * g + 29 * b) >> 8);
        brightness = (int)(((unsigned long long)rgb * 2047 + 127) / 255);
    }

    if (brightness < 0) brightness = 0;
    if (brightness > 2047) brightness = 2047;

    __android_log_print(3, "RXSH_LIGHTS", "set_light: color=0x%08X -> brightness=%d", color, brightness);
    write_int("/sys/class/backlight/panel0-backlight/brightness", brightness);
    return 0;
}

static int my_backlight_close(struct hw_device_t* dev) {
    return 0;
}

static struct light_device_t g_backlight_device;

static int my_open_lights(const struct hw_module_t* module, const char* id,
        struct hw_device_t** device) {
    __android_log_print(4, "RXSH_LIGHTS", "open_lights called for id: %s", id ? id : "null");

    if (id && !strcmp(id, "backlight")) {
        g_backlight_device.common.tag = HARDWARE_DEVICE_TAG;
        g_backlight_device.common.version = 0;
        g_backlight_device.common.module = (struct hw_module_t*)module;
        g_backlight_device.common.close = my_backlight_close;
        g_backlight_device.set_light = my_set_light_backlight;
        *device = (struct hw_device_t*)&g_backlight_device;
        return 0;
    }

    // Forward other lights ("notifications", "battery", etc.) to original HAL
    if (!g_orig_handle) {
        g_orig_handle = dlopen("/vendor/lib64/hw/lights.sm6150.orig.so", RTLD_NOW);
        if (g_orig_handle) {
            g_orig_module = (struct hw_module_t*)dlsym(g_orig_handle, "HMI");
        }
    }

    if (g_orig_module && g_orig_module->methods && g_orig_module->methods->open) {
        return g_orig_module->methods->open(g_orig_module, id, device);
    }

    return -1;
}

static struct hw_module_methods_t g_module_methods = {
    .open = my_open_lights
};

struct hw_module_t HMI = {
    .tag = HARDWARE_MODULE_TAG,
    .module_api_version = 1,
    .hal_api_version = 0,
    .id = "lights",
    .name = "RXSH Lights Wrapper for SM6150",
    .author = "Rishi (RXSH)",
    .methods = &g_module_methods,
    .dso = 0,
    .reserved = {0}
};
