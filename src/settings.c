/* The player's settings (settings.h): a small key = value file beside the executable. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "settings.h"
#include "input.h"

const char *const SETTINGS_ASPECTS[SETTINGS_ASPECT_COUNT] = {"auto", "4:3", "16:10", "16:9", "21:9", "24:10", "32:9"};
const char *const SETTINGS_DOWNSAMPLES[SETTINGS_DOWNSAMPLE_COUNT] = {"off", "smooth", "native"};
const char *const SETTINGS_CRTS[SETTINGS_CRT_COUNT] = {"off", "scanlines", "aperture", "mask"};

Settings g_settings = {0, 4, SETTINGS_ASPECT_AUTO, 0, 0, 0, 100, 0, 0, 50, 100, 1, 0, {"auto", "auto"}, {"", ""}, {{0}}, {0},
                       "", "dojo-matchmaker.fly.dev:7777", 7778, 1, 0, -1, 160, 0};

static int sScripted;

static const struct {
    const char *key;
    int *value;
} sKeys[] = {
    {"fps", &g_settings.fps},           {"scale", &g_settings.scale},   {"software", &g_settings.software},
    {"fullscreen", &g_settings.fullscreen}, {"vsync", &g_settings.vsync}, {"volume", &g_settings.volume},
    {"show_fps", &g_settings.showFps},  {"analog_stick", &g_settings.analog}, {"p2p_port", &g_settings.p2pPort},
    {"watch_hill", &g_settings.watch},  {"offline", &g_settings.offline}, {"stick_deadzone", &g_settings.deadzone},
    {"rumble", &g_settings.rumble},     {"dualsense_haptics", &g_settings.haptics},
    {"online_delay", &g_settings.onlineDelay},  {"quick_max_ping", &g_settings.quickMaxPing},
    {"online_first_to", &g_settings.firstTo},
    {"fix_original_bugs", &g_settings.fixBugs}, {"extras", &g_settings.extras},
    {"japanese_blood", &g_settings.jpBlood},
    {"crt_curvature", &g_settings.crtCurvature},
};

/* The settings that are one of a list of names. */
static const struct {
    const char *key;
    int *value;
    const char *const *names;
    int count;
} sChoices[] = {
    {"aspect", &g_settings.aspect, SETTINGS_ASPECTS, SETTINGS_ASPECT_COUNT},
    {"downsample", &g_settings.downsample, SETTINGS_DOWNSAMPLES, SETTINGS_DOWNSAMPLE_COUNT},
    {"crt", &g_settings.crt, SETTINGS_CRTS, SETTINGS_CRT_COUNT},
};

/* The settings that are text. */
static const struct {
    const char *key;
    char *value;
    size_t size;
} sTexts[] = {
    {"name", g_settings.name, sizeof(g_settings.name)},
    {"server", g_settings.server, sizeof(g_settings.server)},
    {"pad1", g_settings.pad[0], sizeof(g_settings.pad[0])},
    {"pad2", g_settings.pad[1], sizeof(g_settings.pad[1])},
    {"pad1_name", g_settings.padName[0], sizeof(g_settings.padName[0])},
    {"pad2_name", g_settings.padName[1], sizeof(g_settings.padName[1])},
};

static void DefaultName(void)
{
    const char *user = SDL_getenv("USERNAME") ? SDL_getenv("USERNAME") : SDL_getenv("USER");
    size_t i, n = 0;
    for (i = 0; user && user[i] && n < sizeof(g_settings.name) - 1; i++) {
        char c = user[i];
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-') {
            g_settings.name[n++] = c;
        }
    }
    g_settings.name[n] = 0;
    if (n == 0) {
        snprintf(g_settings.name, sizeof(g_settings.name), "Samurai");
    }
}

static char *Path(void)
{
    static char path[1024];
    const char *configured = SDL_getenv("DOJO_CONFIG_FILE");
    const char *base = SDL_GetBasePath();
    if (configured && *configured) {
        snprintf(path, sizeof(path), "%s", configured);
    } else {
        snprintf(path, sizeof(path), "%sdojo.ini", base ? base : "");
    }
    return path;
}

static int Clamp(int v, int lo, int hi)
{
    return v < lo ? lo : (v > hi ? hi : v);
}

void SettingsLoad(int scripted)
{
    FILE *f;
    char line[256];
    sScripted = scripted;
    DefaultName();
    InputDefaultBindings(-1);
    if (scripted) {
        g_settings.aspect = SETTINGS_ASPECT_16_9; /* a test's picture doesn't depend on the monitor */
    }
    if (scripted || !(f = fopen(Path(), "r"))) {
        return;
    }
    while (fgets(line, sizeof(line), f)) {
        char key[64], value[128];
        size_t i, n;
        int found = 0;
        if (sscanf(line, " %63[^= ] = %127[^\r\n]", key, value) != 2) {
            continue;
        }
        for (n = strlen(value); n > 0 && value[n - 1] == ' '; n--) {
            value[n - 1] = 0;
        }
        for (i = 0; i < sizeof(sTexts) / sizeof(sTexts[0]); i++) {
            if (strcmp(key, sTexts[i].key) == 0) {
                snprintf(sTexts[i].value, sTexts[i].size, "%s", value);
                found = 1;
            }
        }
        if (found) {
            continue;
        }
        if (strcmp(key, "keyboard_player") == 0) {
            g_settings.keyboardPlayer = atoi(value) == 2;
            continue;
        }
        if (strncmp(key, "bind_", 5) == 0) {
            /* four bindings in hex (input.h), 0 for none */
            for (i = 0; i < SETTINGS_BUTTONS; i++) {
                int *b = g_settings.binds[i];
                if (strcmp(key + 5, INPUT_BUTTONS[i].key) == 0 &&
                    sscanf(value, "%x %x %x %x", (unsigned *)&b[0], (unsigned *)&b[1], (unsigned *)&b[2],
                           (unsigned *)&b[3]) != 4) {
                    InputDefaultBindings((int)i);
                }
            }
            continue;
        }
        if (strcmp(key, "menu_combo") == 0) {
            /* up to three gamepad bindings in hex, 0 for none */
            int *c = g_settings.menuCombo;
            if (sscanf(value, "%x %x %x", (unsigned *)&c[0], (unsigned *)&c[1], (unsigned *)&c[2]) != 3) {
                InputDefaultMenuCombo();
            }
            continue;
        }
        for (i = 0; i < sizeof(sChoices) / sizeof(sChoices[0]); i++) {
            if (strcmp(key, sChoices[i].key) == 0) {
                int c;
                for (c = 0; c < sChoices[i].count; c++) {
                    if (strcmp(value, sChoices[i].names[c]) == 0) {
                        *sChoices[i].value = c;
                    }
                }
                found = 1;
            }
        }
        if (found) {
            continue;
        }
        for (i = 0; i < sizeof(sKeys) / sizeof(sKeys[0]); i++) {
            if (strcmp(key, sKeys[i].key) == 0) {
                *sKeys[i].value = atoi(value);
            }
        }
    }
    fclose(f);
    g_settings.fps = g_settings.fps <= 0 ? 0 : Clamp((g_settings.fps + 15) / 30 * 30, 30, 480);
    g_settings.scale = Clamp(g_settings.scale, 1, 8);
    g_settings.volume = Clamp(g_settings.volume, 0, 100);
    g_settings.deadzone = Clamp(g_settings.deadzone, 10, 90);
    g_settings.rumble = Clamp(g_settings.rumble, 0, 100);
    g_settings.onlineDelay = Clamp(g_settings.onlineDelay, -1, 8);
    g_settings.quickMaxPing = Clamp(g_settings.quickMaxPing, 0, 1000);
    g_settings.firstTo = Clamp(g_settings.firstTo, 0, 9);
    g_settings.fixBugs = Clamp(g_settings.fixBugs, 0, 1);
    g_settings.extras = Clamp(g_settings.extras, 0, 1);
    g_settings.jpBlood = Clamp(g_settings.jpBlood, 0, 1);
    g_settings.crtCurvature = Clamp(g_settings.crtCurvature, 0, 1);
}

void SettingsSave(void)
{
    FILE *f;
    size_t i;
    if (sScripted || !(f = fopen(Path(), "w"))) {
        return;
    }
    fprintf(f, "; Dojo: the options menu (F1) writes this file.\n");
    for (i = 0; i < sizeof(sChoices) / sizeof(sChoices[0]); i++) {
        fprintf(f, "%s = %s\n", sChoices[i].key, sChoices[i].names[*sChoices[i].value]);
    }
    for (i = 0; i < sizeof(sTexts) / sizeof(sTexts[0]); i++) {
        fprintf(f, "%s = %s\n", sTexts[i].key, sTexts[i].value);
    }
    for (i = 0; i < sizeof(sKeys) / sizeof(sKeys[0]); i++) {
        fprintf(f, "%s = %d\n", sKeys[i].key, *sKeys[i].value);
    }
    fprintf(f, "keyboard_player = %d\n", g_settings.keyboardPlayer + 1);
    fprintf(f, "; Controls: two gamepad bindings, then two keyboard-and-mouse ones (port/src/input.h), 0 for none.\n");
    for (i = 0; i < SETTINGS_BUTTONS; i++) {
        const int *b = g_settings.binds[i];
        fprintf(f, "bind_%s = %x %x %x %x\n", INPUT_BUTTONS[i].key, b[0], b[1], b[2], b[3]);
    }
    fprintf(f, "; The gamepad inputs held together to open or close the menu, 0 for none.\n");
    fprintf(f, "menu_combo = %x %x %x\n", g_settings.menuCombo[0], g_settings.menuCombo[1], g_settings.menuCombo[2]);
    fclose(f);
}
