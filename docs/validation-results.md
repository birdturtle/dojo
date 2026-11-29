# Linux distribution validation record

Date: 2026-11-29. Baseline: `birdturtle/dojo` main commit
`0fb937bc0a6c7a74e56cffdf70a4b4fccae76f2f`. Working branch: `linux-appimage-support`.

**Status: core installation/gameplay/persistence and two sequential AppImage updates were validated
on the user's CachyOS machine. All jobs in the final fork packaging workflow passed. Hardware and
original-disc multiplayer gates remain open.**

Final code validation: [Actions run 46235898420](https://github.com/birdturtle/dojo/actions/runs/46235898420),
commit `224821b1fe1c9d00ae653ab68d4e9df79b69ebde`.
Its `reviewable-release` artifact contains the Windows full/update ZIPs, Linux tarball, x86_64 AppImage,
shared manifest and SHA256SUMS. Artifacts are review downloads, not published production releases.
The working branch is pushed to the fork. No upstream PR or release has been published, and the official
matchmaking service has not been contacted.

## Completed checks

| Check | Result and limits |
| --- | --- |
| `python3 -m unittest discover -s tests -v` | 41 tests pass, no skips on this host |
| Python syntax/bytecode compilation | Pass for launcher, path/runtime/update modules and tools |
| `desktop-file-validate packaging/linux/dojo.desktop` | Pass |
| `sh -n packaging/linux/AppRun` | Pass |
| Icon generation and format inspection | Pass: 256×256 PNG and 24-bit BMP generated from existing branding |
| `gcc -fsyntax-only src/settings.c -Isrc` | Pass against host SDL development headers |
| `gcc -m32 -fsyntax-only packaging/linux/probe.c` | Pass |
| Compile dependency probe as i686 | Pass; execution is blocked by the sandbox (exit 159), not a runtime compatibility pass |
| `git diff --check` | Pass |
| Protected multiplayer files, linker layout and RecompLauncher config | Exact baseline SHA-256 matches |
| Windows update batch script | Exact baseline text/hash match |
| Authoritative version/decompilation/compiler configuration | `DOJO_VERSION=0.1.12`, decomp commit unchanged, compiler flags and `linux.ld` unchanged; CMake custom commands now use `VERBATIM` quoting |

The tests cover:

- Absolute XDG overrides, rejection of relative XDG roots, spaces/non-ASCII paths, and Windows layout.
- Non-destructive migration, save preservation after build-cache deletion, source/toolchain/disc/build-type
  invalidation, and reuse across two different AppImage resource mount directories.
- An actual native settings-module executable that writes settings and controller bindings, then verifies
  them in a second process using the external configuration path. This uses x86_64 host GCC and host
  SDL 3.4.20, with input stubs; it does not establish i686 game or bundled SDL 3.2.10 behavior.
- Shared activity leases, exclusive update locking, and child lease survival after the launcher releases its handle.
- Linux/Windows manifest selection, version ordering, checksum/size/header rejection, simulated network and
  ENOSPC errors, read-only installations, same-filesystem staging, failed rename, failed runtime rollback,
  interrupted journals, and startup acknowledgement.
- Two sequential replacement/relaunch/acknowledgement transactions using real x86_64 executable fixtures.
  These fixtures have AppImage magic but no SquashFS runtime; they validate transaction mechanics only.
- Update deferral while compiling/playing, plus preservation of the Windows updater and RecompLauncher metadata.
- Shared manifest assembly, unchanged Windows metadata, and rejection of mismatched versions, altered or missing artifacts.
- `DOJO_SERVER`, XDG and update URL preservation in the child/relaunch environment. An actual compiled game
  connecting to a local matchmaker has not been tested.

## Environment limits and remaining release gates

The agent sandbox denies Docker socket access, network sockets and i686 execution. CI and the user's
machine supplied the runtime checks below. Bundled Python/Tk works independently of the host's broken
Tk import. The user's existing original disc was used in place for local compilation only; neither it
nor generated game assets or game executables were uploaded or included in release artifacts.

Remaining checks before claiming the full acceptance matrix:

- Actual Linux-to-Linux gameplay and old/new simulation equivalence using the local matchmaker.
- Windows original-disc game compilation/gameplay and complete RecompLauncher application operation.
- Actual running game/build UI update deferral. Unit tests and CI child-process lease tests pass, but
  the latter use harmless stand-ins rather than an original-disc game/build.
- Detailed memory-card/replay/screenshot persistence, source-update rebuild/save retention, failed-build
  retries and manual save-as recovery in the full GUI. Path/unit coverage and user persistence reports
  do not establish every end-to-end case.
- Physical controller hotplug/rumble, optional audio features and suspend/resume.
- Steam Deck/SteamOS and physical Intel/AMD/NVIDIA Vulkan configurations; game software rendering.
- Full game behavior on Ubuntu 24.04, Debian bullseye/glibc 2.31 and other Arch installations. CI validates
  the Debian baseline build/runtime probes and Ubuntu Xvfb launcher checks, not these hardware matrices.
- Native Wayland game operation versus XWayland, and separate full X11 gameplay sessions. The user's
  CachyOS KDE Wayland session passed the core happy path; the actual game backend was not recorded.
- Bit-for-bit release packaging reproducibility; pinned inputs and repeatable scripts alone do not prove it.

Remaining host dependencies and the exact local testing procedure are in
[linux-distribution.md](linux-distribution.md).

## Modified files

| Files | Purpose |
| --- | --- |
| `dojo_paths.py` | XDG paths, migration, stable resource/toolchain workspaces and build identities |
| `dojo_runtime.py` | Child-process environment/dependency checks and activity leases |
| `dojo_update.py` | Linux artifact validation, downloading, staging, atomic replacement, acknowledgement and rollback |
| `launcher.pyw` | Integrate paths, cached builds and existing update UI with the Linux implementation |
| `src/settings.c` | Honor the explicit native settings path, retaining the existing fallback |
| `src/host.c` | Set the game window icon from packaged branding |
| `tools/fetch_toolchain.py`, `tools/linux_runtime.py` | Pin/fetch bundled Python and SDL sources, build dual-architecture SDL and the shader compiler, bundle C++ support |
| `tools/make_linux_release.py`, `tools/validate_linux_release.py` | Assemble/validate AppDir and AppImage; emit checksum and runtime dependency audit |
| `tools/make_linux_icon.py`, `packaging/linux/AppRun`, `dojo.desktop`, `probe.c`, `Dockerfile` | Branding, entry point, dependency diagnostics and baseline build environment |
| `tools/make_release.py`, `tools/release_licenses.py` | Preserve CMake copyright notices in existing releases and bundle checked publisher/runtime notices |
| `tools/test_linux_update_failures.py`, `tools/test_windows_update.py`, `tools/test_source_distributions.py`, `tools/test_linux_multiplayer.py` | Native acceptance checks and a local-only multiplayer smoke test |
| `tools/assemble_release_manifest.py` | Validate all release artifacts and extend the shared manifest |
| `tools/make_test_manifest.py`, `tools/test_linux_updates.py` | Loopback-only manifests and disposable sequential real-AppImage update harness |
| `.github/workflows/package.yml` | Build/test/upload artifacts without publishing production releases |
| `tests/test_*.py` | Path, launcher, update, lock, native settings and manifest regression coverage |
| `.gitignore` | Exclude the separate AppImage toolchain |
| `README.md`, `docs/linux-distribution.md`, this record, `docs/linux-pr-description.md` | Installation/build/testing guidance, limitations and review draft |

`recomplauncher.json`, `linux.ld`, `src/netplay.c`,
`src/online.c` and `src/savestate.c` are unchanged.

## Interactive test progress reported by the user

The baseline container and complete AppImage packaging completed after adding the security/updates
snapshot sources and the `file` utility. The package reported successful bundled Python/Tcl/Tk,
x86_64 SDL and i686 execution checks. The AppImage's actual launcher opened and CMake configured
against the stable workspace and bundled Python. Compilation reached asset extraction, where an
unquoted disc path caused a shell syntax error. CMake custom commands now use `VERBATIM`; a new
regression runs the actual asset custom-command block with synthetic inputs under paths containing
spaces, parentheses, an apostrophe and non-ASCII text. That test passes. The subsequent user test completed real disc extraction, compilation and gameplay. Earlier environment limitations describe the
agent sandbox; the user's machine can perform additional validation.

The next user build completed compilation and failed at linking because CMake passed
`--dependency-file`, which Zig 0.14.1 rejects. The Linux branch now disables CMake's
linker-generated dependency files with `CMAKE_LINK_DEPENDS_USE_LINKER=FALSE`. A regression
using the actual pinned CMake/Zig toolchain successfully builds and links a synthetic i686
executable, verifies the ELF32 header, and checks that the link command omits that option.
The fixture is not executed and contains no game assets. The subsequent original-disc user build linked and played successfully.

The first real local update test downloaded version 0.1.13 and closed the original launcher,
then remained staged while the helper waited. The harness did not reap the old launcher until
update success, so the helper's PID-presence test could keep waiting on an exited zombie.
The harness now polls/reaps that process during the wait and reports state changes and helper
logs. The helper also recognizes zombie/exited procfs states. A regression confirms this with
an actual unreaped child process. The subsequent two-update test passed, as recorded below.

The user subsequently reported successful original-disc compilation, game launch/play, and persistence
across restarts. The real local harness then reported two successful AppImage replacements, relaunches,
and startup acknowledgements: 0.1.12 -> 0.1.13 -> 0.1.14, with its persistent save sentinel intact.
A 0.1.13 window remained open after the harness, indicating incomplete process cleanup. The harness
now tags its children with a unique test identity and finds processes using that identity, isolated
XDG cache path and local manifest URL, rather than assuming the AppImage runtime and GUI share a
process group. Three cleanup regressions pass, including separate sessions and preserving an unrelated
process. The user reran the real harness successfully at 01:26 on November 29: both updates reported
accepted/PASS and the user confirmed cleanup looked correct. Graphics backend, actual memory-card
save contents, multiplayer and the broader platform matrix are not inferred from these reports. Windows CI checks are recorded separately below.

## Fork CI validation (2026-11-29)

The first full packaging run passed all jobs:
https://github.com/birdturtle/dojo/actions/runs/46234118195
It produced the Windows full/update ZIPs, Linux tarball and x86_64 AppImage, assembled and validated the
shared manifest, and uploaded the review bundle and SHA256SUMS. It did not publish a release.

The expanded acceptance run also passed every job:
https://github.com/birdturtle/dojo/actions/runs/46234518702
Evidence from the job logs includes:

- The real packaged Windows launcher updated 0.1.12 -> 0.1.13 through its existing UI and batch installer;
  settings, bindings, disc selection and a save sentinel survived, and the new native GUI remained open.
- Nine real-AppImage acceptance tests passed, covering corruption, truncated HTTP downloads, unavailable
  HTTP service, kernel ENOSPC injection, read-only installation, failed-execution rollback with successful
  old-runtime startup, startup timeout, GUI acknowledgement, and deferral on build/game activity leases.
- Both the checkout and Linux tarball GUIs opened successfully from arbitrary working directories using
  the packaged Python/Tk and isolated XDG roots. Their existing local build layout was checked.
- AppDir and extract-and-run GUI checks passed. The launcher self-test also passed with PATH containing
  no system tools/Python, and no system Python/Tk package is installed in the baseline builder.
- ELF architecture and glibc symbol checks, desktop metadata, and the final shared manifest passed.

The rollback review identified a detached-child cleanup risk analogous to the test harness issue.
The updater now assigns a unique transaction identity to its replacement and stops only matching
processes before restoring the previous AppImage. A regression checks separate sessions and preserves
an unrelated process. Manifest validation additionally rejects cross-platform artifact substitution and
incorrect Windows archive prefixes. These changes have 41 passing local regressions; the final full CI revalidation passed, as linked above.

The local multiplayer smoke-test tool is prepared but has not run here: the agent sandbox denies
sockets and i686 execution, and CI is intentionally not given an original game disc. Actual multiplayer,
old/new-build simulation equivalence, game memory-card contents, real controller hardware, suspend/resume
and the broader graphics/Steam Deck matrix remain unverified. No production service was used.

## Final CI and license audit

The final run linked above passed all four jobs: tests, Windows packaging/update checks, Linux
packaging/update checks, and shared manifest assembly/source-distribution GUI checks. The Windows
frozen launcher's RecompLauncher `--prepare` and `--play` entry points also rejected an invalid disc
with console diagnostics. That is an entry-point regression check, not full RecompLauncher gameplay.

The complete local regression suite passed 41 tests without skips. Release notices now include 27
checksum-verified publisher/runtime notice files, including Tcl/Tk and Python dependencies, plus CMake
copyright files recovered from its original pinned archive even when the cached toolchain was trimmed.
Both existing release packaging and AppImage packaging retain those CMake notices. The Linux validator
checks required notice contents, ELF architecture and the glibc symbol baseline. No compiler, toolchain
version, decompilation revision or simulation layout was changed for this notice correction.

## Original-disc source build regression

The current development checkout compiled and linked successfully as i686 using the existing pinned
AppImage SDK through `DOJO_TOOLCHAIN`, explicit bundled Python and the user's original disc in place.
The build root contains spaces and non-ASCII characters. A second build reported `ninja: no work to do`.
Its executable SHA-256 is `2774b447164852e2a6d9429facf577a00386f46bc953438e8b08ab52f1d65552`, identical
to the user's previously played AppImage build. This establishes equality for these inputs, not a
cross-platform simulation proof. The sandbox did not execute the i686 executable.

An extracted source tarball assembled with the existing `make_release.tar_folder` function also
compiled and linked successfully, using the same AppImage SDK and pinned decompilation source. Its
executable has the identical SHA-256 above; a second build likewise reported no work. SDL was copied
beside both executables. This tests source-distribution compilation with the AppImage SDK override,
not the tarball's separate downloaded `linux-1` SDL dependency set. The local archive and generated
build outputs remain outside the repository and were not uploaded.
# Upstream 0.1.13 reconciliation

The Linux distribution branch was reconciled locally with upstream main
`e8c8607ed06f843aacd820302e6ed424cc8e554d`, including launcher-signing commit
`fab061edb1e35f0da72478640adcd8bb589cc99e`. The actual textual conflicts were
`.gitignore` and `launcher.pyw`: retain both ignore rules, Linux path/update
imports and upstream's authoritative launcher version 0.1.13.

Upstream's icon, version resource, no-UPX option, SignPath workflow/configuration,
and `--launcher-only` / `--launcher` interfaces are preserved. The Windows review
packaging job now explicitly installs pinned Pillow for the new PNG icon.
The existing CMake third-party notices, Linux resources and shared-manifest
assembly remain intact.

Validation: **43 tests passed, no skips**, including the real pinned i686 linker
fixture (SDK reused locally without a download). Log:
`/tmp/dojo-pr3-resolution-tests.log`. Python compilation of the launcher, path,
runtime, updater and tools passed. New asset-free integration fixtures verify
version-resource consistency, icon/SDL packaging arguments, byte-for-byte
retention of a supplied launcher in both Windows archives, Linux helper inclusion,
tarball exclusions and manifest hashes. The fixture launcher is not a real signed
executable; it tests copying, not signature validity.

Compared with current upstream, `src/netplay.c`, `src/online.c`, `src/savestate.c`,
`linux.ld`, `tools/mips2c.py` and `recomplauncher.json` are unchanged. No crossplay
commits are included in this resolution. Full 0.1.13 Windows/AppImage artifact
builds, new game execution and actual SignPath signing have not been performed
for this reconciliation. Earlier runtime results below remain historical
evidence for the previously tested distribution revision.
