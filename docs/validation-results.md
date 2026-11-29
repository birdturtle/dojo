# Linux distribution validation record

Date: 2026-11-29. Baseline: `birdturtle/dojo` main commit
`0fb937bc0a6c7a74e56cffdf70a4b4fccae76f2f`. Working branch: `linux-appimage-support`.

**Status: the user has validated the core installation/gameplay/update happy path on their machine;
remaining acceptance and platform regression gates are open.**
No complete AppImage has been produced or executed inside the agent sandbox. No production release or PR
has been published. The working branch has been pushed to the fork; no official matchmaking service has been contacted.

## Completed checks

| Check | Result and limits |
| --- | --- |
| `python3 -m unittest discover -s tests -v` | 38 tests pass, no skips on this host |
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

## Environment limitations

- Shell GitHub/download access fails DNS resolution. The connected GitHub reader retrieved the fork;
  every blob and the resulting tree were hash-verified, and the original commit was reproduced as a
  shallow local checkout. Dependency archives could not be fetched through the shell.
- Docker is installed, but access to its socket is denied. The baseline container build has not run.
- Host Python 3.14's Tk import fails because `libtk8.6.so` is absent. Packaged Python/Tk is independent,
  but it could not be downloaded and tested here.
- Socket creation is denied, including loopback. The real HTTP update harness and local matchmaker could not run.
- The sandbox rejects i686 process execution. Native i686 gameplay cannot be validated here.
- No original Bushido Blade disc image was supplied or used.

## Required release gates

1. Run the packaging workflow on the fork and resolve all failures. Verify the baseline SDL and shader
   builds, Python/Tk contents and licenses, ELF dependency audit, AppDir checks, and complete AppImage.
2. Execute both mounted and extract-and-run AppImages with no system Python/Tk, including the real GUI
   smoke test and directories containing spaces/non-ASCII characters.
3. Build three disposable application versions and run `tools/test_linux_updates.py` for two full
   replacements. Exercise server interruptions, corrupt data, actual disk exhaustion, read-only and
   non-writable installation directories, delayed games/builds, rollback, and manual save-as recovery.
4. With an original disc, verify first compilation, game startup, second-launch reuse, settings and
   memory-card persistence, failed-build retries, cache deletion, source-update rebuilds and save retention.
5. Test actual Windows launcher/updater, Linux tarball and development checkout behavior; structural and
   unit checks are not substitutes for those runtime regressions.
6. Verify Linux-to-Linux play using only offline mode or a local matchmaker, including the environment
   override reaching the game. No official server testing is authorized.
7. Review the generated `RUNTIME_DEPENDENCIES.json`, redistribution notices and complete shared manifest.
   Establish bit-for-bit packaging reproducibility if it will be claimed.

## Untested platform matrix

All of the following remain **untested**, not passing:

- Arch Linux and CachyOS installations.
- Ubuntu 24.04 installations.
- Debian bullseye/glibc 2.31 runtime compatibility.
- KDE Plasma Wayland/XWayland and X11 sessions.
- Steam Deck/SteamOS.
- Intel, AMD and NVIDIA Vulkan configurations and software rendering in the complete game.
- Controller hotplug, rumble, DualSense audio/haptics and optional audio backends in a packaged release.
- Windows game builds/gameplay with an original disc, full RecompLauncher operation, and source tarball/checkout game builds.
- Multiplayer gameplay and simulation equivalence.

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
| `tools/assemble_release_manifest.py` | Validate all release artifacts and extend the shared manifest |
| `tools/make_test_manifest.py`, `tools/test_linux_updates.py` | Loopback-only manifests and disposable sequential real-AppImage update harness |
| `.github/workflows/package.yml` | Build/test/upload artifacts without publishing production releases |
| `tests/test_*.py` | Path, launcher, update, lock, native settings and manifest regression coverage |
| `.gitignore` | Exclude the separate AppImage toolchain |
| `README.md`, `docs/linux-distribution.md`, this record, `docs/linux-pr-description.md` | Installation/build/testing guidance, limitations and review draft |

`tools/make_release.py`, `recomplauncher.json`, `linux.ld`, `src/netplay.c`,
`src/online.c` and `src/savestate.c` are unchanged.

## Interactive test progress reported by the user

The baseline container and complete AppImage packaging completed after adding the security/updates
snapshot sources and the `file` utility. The package reported successful bundled Python/Tcl/Tk,
x86_64 SDL and i686 execution checks. The AppImage's actual launcher opened and CMake configured
against the stable workspace and bundled Python. Compilation reached asset extraction, where an
unquoted disc path caused a shell syntax error. CMake custom commands now use `VERBATIM`; a new
regression runs the actual asset custom-command block with synthetic inputs under paths containing
spaces, parentheses, an apostrophe and non-ASCII text. That test passes. Retesting real disc extraction,
complete compilation and gameplay remains pending. Earlier environment limitations describe the
agent sandbox; the user's machine can perform additional validation.

The next user build completed compilation and failed at linking because CMake passed
`--dependency-file`, which Zig 0.14.1 rejects. The Linux branch now disables CMake's
linker-generated dependency files with `CMAKE_LINK_DEPENDS_USE_LINKER=FALSE`. A regression
using the actual pinned CMake/Zig toolchain successfully builds and links a synthetic i686
executable, verifies the ELF32 header, and checks that the link command omits that option.
The fixture is not executed and contains no game assets. Retesting the full game link is pending.

The first real local update test downloaded version 0.1.13 and closed the original launcher,
then remained staged while the helper waited. The harness did not reap the old launcher until
update success, so the helper's PID-presence test could keep waiting on an exited zombie.
The harness now polls/reaps that process during the wait and reports state changes and helper
logs. The helper also recognizes zombie/exited procfs states. A regression confirms this with
an actual unreaped child process. The real two-update test must be rerun.

The user subsequently reported successful original-disc compilation, game launch/play, and persistence
across restarts. The real local harness then reported two successful AppImage replacements, relaunches,
and startup acknowledgements: 0.1.12 -> 0.1.13 -> 0.1.14, with its persistent save sentinel intact.
A 0.1.13 window remained open after the harness, indicating incomplete process cleanup. The harness
now tags its children with a unique test identity and finds processes using that identity, isolated
XDG cache path and local manifest URL, rather than assuming the AppImage runtime and GUI share a
process group. Three cleanup regressions pass, including separate sessions and preserving an unrelated
process. The user reran the real harness successfully at 01:26 on November 29: both updates reported
accepted/PASS and the user confirmed cleanup looked correct. Graphics backend, actual memory-card
save contents, Windows, multiplayer and the broader platform matrix are not inferred from these reports.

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
incorrect Windows archive prefixes. These changes have 38 passing local regressions; their subsequent
full CI revalidation is tracked on the branch's Actions page.

The local multiplayer smoke-test tool is prepared but has not run here: the agent sandbox denies
sockets and i686 execution, and CI is intentionally not given an original game disc. Actual multiplayer,
old/new-build simulation equivalence, game memory-card contents, real controller hardware, suspend/resume
and the broader graphics/Steam Deck matrix remain unverified. No production service was used.
