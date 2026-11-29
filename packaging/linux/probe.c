/* A minimal i686 process: test kernel support, then the display libraries SDL loads dynamically. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int load(const char *name) {
    void *p = dlopen(name, RTLD_NOW | RTLD_LOCAL);
    if (!p) { fprintf(stderr, "%s: %s\n", name, dlerror()); return 0; }
    dlclose(p);
    return 1;
}
int main(int argc, char **argv) {
    if (argc > 1 && strcmp(argv[1], "--execution-only") == 0) return 0;
    if (getenv("WAYLAND_DISPLAY") && load("libwayland-client.so.0") && load("libwayland-egl.so.1") &&
        load("libwayland-cursor.so.0") && load("libxkbcommon.so.0")) return 0;
    if (getenv("DISPLAY") && load("libX11.so.6") && load("libXext.so.6")) return 0;
    fprintf(stderr, "No usable 32-bit Wayland or X11 client libraries. Install your distribution's multilib display libraries.\n");
    return 1;
}
