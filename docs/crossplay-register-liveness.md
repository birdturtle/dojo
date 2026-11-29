# Dormant translated-register experiment

Status: the Linux host experiment passed for the sampled sequence and seed.
The agent sandbox still rejects i686 execution with SIGSYS; the user ran the
actual game on the host. This experiment does not enable crossplay or alter
production checksums.

Host run `register-probe-yc67t5dv` completed both observe-only controls through
field 6000. Reanalysis recovered all three unit reports despite sparse,
NUL-padded logs. The MMIO page's writable alias has a different native base in
each process (`src/mmio.c` maps it with `mmap(NULL, ...)`); the oracle now permits
that base difference while requiring the same 4096-byte page and comparing
every saved byte. All other region layouts must still match exactly.

The recovered controls differ only in two bytes of `GPU_printf` at every sampled
field. This global is initialized to the host `printf` function in `src/libgpu.c`.
Gameplay observations and entry counts agree, but the raw control comparison
still fails. No seeded run occurred, and register liveness is **not validated**.
The updated diagnostic report records the actual process-local `printf` address
in every translated unit's exit report. For new experiments, the oracle requires
all unit reports to agree, requires exact four-byte function-pointer metadata for
`GPU_printf`, and checks every snapshot's callback against that process's reported
address before comparing the binding by the identity `host-libc:printf`. Different
callbacks and absent evidence fail. No other host pointers or address-shaped
numbers are normalized. The runtime checksum implementation remains unchanged.

The original two controls lack this runtime evidence and cannot be retroactively
validated. Keep them as diagnostics and collect three fresh runs after rebuilding
the diagnostic executable. Preflight rejects old binaries before launching games.

Incomplete two-control captures can now be inspected without rerunning games:

```sh
python3 tools/test_register_liveness.py --analyse-existing build/crossplay/register-probe-yc67t5dv
```

This writes a separate `analysis-*` directory, reports the exact first differing
owner, and exits unsuccessfully with `INCOMPLETE` until the experiment is complete.
Incomplete control inspection compares raw callback bytes and explicitly labels
the host binding unverified; it cannot produce a sampled pass.

## The question

The remaining register banks contain both native references and leftover values.
A zero translated-call depth proves that a call returned, but does not alone
prove that its register values cannot influence a later call. The entry bridge
explicitly overwrites `a0` through `a3`; other registers require further evidence.
Its historical ten-word C bridge also permits unspecified extra argument words,
which remain a separate ABI investigation rather than proof of harmless state.

The experiment changes dormant register values before top-level translated calls
and checks for effects on subsequent saved game state. A seeded run that changes
other saved bytes falsifies the claim that these values are irrelevant for that
execution. A sampled pass is evidence for the exercised paths, not a general
proof or permission to omit every register bank from a checksum.

## Run locally

Build once, using the existing pinned SDK and original disc configuration:

```sh
python3 tools/prepare_crossplay_builds.py --platform linux --jobs 2
python3 tools/test_register_liveness.py --clients build/crossplay/clients.linux.json
```

The Linux diagnostic executable was already rebuilt in the current workspace.
If using that workspace, only the second command is needed. Commands are valid
in fish and POSIX shells. This test uses two same-platform, byte-identical client
configurations. `clients.mixed.json` is inappropriate for this experiment.

The harness runs three fresh offline profiles sequentially:

1. Baseline, with observation enabled and no register changes.
2. A second unchanged control. These controls must match before proceeding.
3. A run with register seed `0xa5a55a5a`.

Each run uses the same original disc and precomputed controller sequence through
field 6000. Snapshot progress is printed as it becomes available. Timeouts are
bounded per client. Production server access is disabled by the shared collector:
`offline = 1`, no online/direct transport action, and `DOJO_SERVER=127.0.0.1:9`.
The test neither starts nor contacts the official matchmaking service.

A different seed can be selected explicitly:

```sh
python3 tools/test_register_liveness.py --clients build/crossplay/clients.linux.json --seed 0x11111111
```

A Windows/Wine configuration can be investigated separately after rebuilding
that diagnostic executable. Native Windows execution remains a separate required
validation; compiling a COFF fixture does not supply it.

## What the probe changes

`DOJO_ASM_DIAGNOSTICS` remains OFF by default. Diagnostic build preparation
enables it; the actual perturbation additionally requires the explicit
`DOJO_ASM_REGISTER_PROBE` environment variable. `observe` records counters without
changing registers. A nonzero uint32 selects a deterministic poison pattern.
Normal builds ignore the variable and contain no probe configuration storage.

The diagnostic entry hook runs before the existing argument setup. At depth
zero it changes R1-R28, R30, HI and LO. It preserves the zero register, SP and RA.
The ordinary entry bridge then writes the real argument registers and stack
arguments as before. Nested entries leave the suspended outer bank intact.
Configuration/counters live outside simulation sections, and seed parsing
preserves host errno. Per-unit exit reports prove whether the mode executed,
how many calls were made and how many outer calls were perturbed.

## What is compared

The control and seeded execution must have matching unit identities and entry/
outer-call counts. Every exercised outer call must be accounted for by the
requested mode. Missing reports, wrong seeds, missing diagnostic metadata and
inconsistent counters fail the test. Units with no outer calls are listed as
unexercised; they are not silently counted as validated.

Compare all five saved regions at matching emulated field boundaries, including
VRAM. After verifying the explicit host callback binding described above, the
test oracle masks only the explicitly perturbed register bytes and
only when that bank's saved call depth is zero in both runs. Active banks, the
zero register, SP, RA, private emulated stacks and other saved state remain
compared. The native execution stack retains its existing local snapshot role
and is not treated as a portable representation.

At least three combat samples and a later replay/victory state with a valid
winner are required. Equal idle captures cannot pass. Changes print their first
field, region, native address and possible exact symbol owners. A failure can
reflect a real dependency, unspecified ABI inputs or unstable controls; it must
be investigated rather than automatically labeled a gameplay bug.

The mask exists only in this experimental oracle. `SaveStateHash`, native
snapshot APIs, rollback synchronization, simulation revision and OS matchmaking
separation are unchanged by this work.

## Retained evidence

Every run gets an ignored `build/crossplay/register-probe-*` directory containing
role-specific configurations, logs, archived game/debug files and snapshots.
`probe.json` records inputs, seed, executable identities and producer-source
hashes. `control.json` records the control gate. Completed analysis writes
`result.json`, snapshot hashes and frozen analysis sources. Failed artifacts
are retained. Do not upload disc contents, generated game executables or private
state dumps to CI or public artifacts.

Reanalyse without executing either game:

```sh
python3 tools/test_register_liveness.py --analyse-existing /path/to/register-probe-capture
```

This creates a fresh analysis directory and preserves earlier results. It needs
a complete three-role capture. Incomplete or crashed runs retain their logs and
client metadata for diagnosis instead of being reported as a pass.

## Validation completed here

- Full suite: 141 tests passed, no skips.
- Native generated-code fixtures detect an intentionally persistent-register
  dependency, preserve arguments and nested calls, reject invalid seeds and
  verify that configuration stays outside simulation sections.
- Synthetic snapshot tests detect gameplay/RAM/VRAM perturbations, preserve
  active banks and zero/SP/RA, reject missing execution evidence and preserve
  timeout artifacts and historical results.
- Linux diagnostic game compiled and linked with the pinned SDK. Its ELF
  metadata validates all three register units and excludes probe configuration
  from the simulation regions. Maximum ELF load extent is `0xda4e98`, below the
  existing 24-bit address limit. Build SHA-256:
  `3814c8a713ab14a0e75f009334cf643736611d43df74bdcf1dd59467bdcd889a`.
- An asset-free diagnostic fixture compiles as COFF-i386 using the cached pinned
  llvm-mingw headers. This is compile validation only.
- A harmless static i686 exit fixture returns signal 31 (SIGSYS) in this sandbox.
  No actual game or register-liveness run is claimed as passing here.

## Recorded Linux host result

Capture `build/crossplay/register-probe-ncvzuvpj` returned `sampled_pass` for
seed `0xa5a55a5a`, using executable SHA-256
`02c2ce6cb057dacefb43f13b4492762ff64f358a405aeeb835bb04b48c7c6ef9`.
All archived snapshot and analysis-source hashes were checked against the
recorded report after the user supplied the result.

Both controls and the seeded run reached all 12 matching field boundaries
through field 6000. Combat and a subsequent bout conclusion were observed.
All five saved regions, including VRAM, matched after the narrowly verified
host callback comparison and diagnostic candidate-register masking. Candidate
register bytes actually changed in every seeded snapshot (119–212 bytes);
all sampled bank depths were zero. Control candidate bytes were identical.

The rendering unit had 1,450,688 entries and 691,722 outer calls per run; the
geometry unit had 743,339 entries, all outer. Every outer call in these two
units was perturbed in the seeded run. Decoder unit `vlc` had no calls and
remains untested. Entry counts agreed across all three runs.

This is evidence that the perturbed dormant registers did not affect other
saved bytes at these boundaries in this sequence. It does not prove liveness
for other paths or seeds, portability of the native execution stack, general
Windows/Linux determinism, or completeness of canonical state coverage. The
unresolved ten-word argument bridge and arena/union representations still need
investigation. No runtime hash exclusions follow automatically from this test.
