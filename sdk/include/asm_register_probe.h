/* Diagnostic-only perturbation of dormant translated registers. Included after
 * R, HI, LO and sContextDepth in generated assembly units. No native snapshot or
 * production checksum rule follows from this experiment. */
#ifndef DOJO_ASM_REGISTER_PROBE_H
#define DOJO_ASM_REGISTER_PROBE_H

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef DOJO_REGISTER_PROBE_UNIT
#error "Register probes require a stable generated unit label"
#endif

/* Test configuration and counters are host diagnostics, not simulation state.
 * Both supported compilers are Clang; restore the simulation section afterward. */
#pragma clang section bss = "" data = ""
__attribute__((used)) static const char sRegisterProbeUnit[] = DOJO_REGISTER_PROBE_UNIT;
__attribute__((used)) static const char sRegisterProbeBindingSchema[] = "printf/v1";
static struct {
    uint32_t initialized, enabled, seed, entries, outer, poisoned;
} sRegisterProbe;
#pragma clang section bss = ".bss$sim" data = ".data$sim"

static void RegisterProbeInit(void)
{
    const char *text;
    char *end;
    unsigned long seed;
    int savedError, parseError;
    if (sRegisterProbe.initialized) return;
    sRegisterProbe.initialized = 1;
    text = getenv("DOJO_ASM_REGISTER_PROBE");
    if (!text) return;
    sRegisterProbe.enabled = 1;
    if (strcmp(text, "observe") == 0) return;
    savedError = errno;
    errno = 0;
    seed = strtoul(text, &end, 0);
    parseError = errno;
    errno = savedError;
    if (!*text || *text == '-' || *end || parseError || !seed || seed > UINT32_MAX) {
        fprintf(stderr, "asm-register-probe: invalid seed (use observe or a nonzero uint32)\n");
        exit(2);
    }
    sRegisterProbe.seed = (uint32_t)seed;
}

static void RegisterProbeEnter(void)
{
    unsigned i;
    RegisterProbeInit();
    if (!sRegisterProbe.enabled) return;
    sRegisterProbe.entries++;
    if (sContextDepth != 0) return; /* Never disturb a suspended outer Run. */
    sRegisterProbe.outer++;
    if (!sRegisterProbe.seed) return;
    for (i = 1; i < 32; i++) {
        /* Enter preserves SP/RA; its ordinary setup overwrites argument registers. */
        if (i != 29 && i != 31)
            R[i] = sRegisterProbe.seed ^ (0x9E3779B9u * (i + 1));
    }
    HI = sRegisterProbe.seed ^ 0x48494849u;
    LO = sRegisterProbe.seed ^ 0x4C4F4C4Fu;
    sRegisterProbe.poisoned++;
}

__attribute__((destructor)) static void RegisterProbeReport(void)
{
    if (sRegisterProbe.enabled)
        fprintf(stderr, "asm-register-probe: unit=%s seed=%08x entries=%u outer=%u poisoned=%u printf=%llx\n",
                sRegisterProbeUnit, (unsigned)sRegisterProbe.seed, (unsigned)sRegisterProbe.entries,
                (unsigned)sRegisterProbe.outer, (unsigned)sRegisterProbe.poisoned,
                (unsigned long long)(uintptr_t)printf);
}

#endif
