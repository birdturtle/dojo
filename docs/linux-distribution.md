# Linux distribution and update support

The AppImage packaging and Linux updater are implemented on `linux-appimage-support`.
The user has built and played the AppImage and completed two sequential local updates on their machine.
See [validation-results.md](validation-results.md) for the evidence, verified test-harness cleanup,
and remaining release gates. Other platforms and failure paths still need validation before release.

## Installation

The intended release asset is `Dojo-<version>-linux-x86_64.AppImage`. Use your file manager's
permissions dialog to allow executing it, then open it. Select your original Bushido Blade (USA)
disc image and press Play. The first build happens locally; no copyrighted disc or extracted game
assets are distributed. Later launches reuse a completed compatible build. The existing Build tab
remains available for explicit rebuilds and retries.

The launcher, bundled Python/Tcl/Tk, and build tools run as x86_64. The game remains i686, compiled
by the original Zig 0.14.1 target and flags. The decompilation commit is unchanged. This work adds
no crossplay and makes no multiplayer protocol or simulation revision changes.

Dojo does not install files in system directories, require an administrator password, or register a
daemon. AppImage integration tools can use the desktop entry and icon in the AppDir. Tk uses
X11/XWayland; SDL's game window supports Wayland and X11 when the host client libraries are present.
A KDE Wayland session therefore still needs XWayland for the Tk launcher.

## Remaining host requirements

This is a glibc Linux distribution, not a universal Linux binary. The intended build baseline is
Debian bullseye, glibc 2.31. The packaging validator rejects ELF runtime objects requiring a newer glibc.
Actual baseline compatibility is a release validation gate, not a result established by source inspection.

| Component | Bundled or host supplied |
| --- | --- |
| Python, Tcl/Tk, Zig, CMake, Ninja, Vulkan headers, glslang | Bundled |
| x86_64 GNU C++/GCC support libraries for build tools | Bundled, with runtime exception licenses |
| SDL 3.2.10 | Separate bundled x86_64 launcher and i686 game builds |
| x86_64 and i686 glibc and dynamic loaders, kernel IA32 support | Host; never bundled |
| X11/XWayland for Tk | Host display server |
| i686 X11 clients (`libX11`, `libXext`; optional Xrandr/Xcursor/XInput extensions) | Host, dynamically loaded by SDL |
| i686 Wayland clients (`libwayland-client`, `libwayland-egl`, `libwayland-cursor`, `libxkbcommon`) | Host, dynamically loaded by SDL |
| i686 Vulkan loader, matching Intel/AMD/NVIDIA Vulkan driver and ICD | Host for Vulkan rendering |
| i686 ALSA/PulseAudio, udev, libusb and D-Bus | Host when those optional audio/controller backends are used |
| FUSE for mounted execution | Host; the runtime's extract-and-run mode is an alternative |

Install multilib packages using your distribution's normal process if needed. On Arch/CachyOS,
examples include `lib32-glibc`, `lib32-libx11`, `lib32-libxext`, `lib32-wayland`,
`lib32-libxkbcommon`, `lib32-vulkan-icd-loader`, and the matching `lib32-*` graphics driver.
On Ubuntu 24.04, the corresponding packages use the `:i386` architecture, such as `libc6:i386`,
`libx11-6:i386`, `libxext6:i386`, `libwayland-client0:i386`, `libxkbcommon0:i386`, and
`libvulkan1:i386`. NVIDIA installations must use the matching driver family; Dojo does not ship drivers.
These examples have not been installation-tested here.

The existing Software (CPU) renderer remains available in the Settings tab. The game already falls
back when Vulkan initialization fails. Software rendering still needs a working SDL display backend.
Optional audio/controller libraries are loaded dynamically, rather than becoming mandatory ELF dependencies.
No glibc, Mesa driver, NVIDIA implementation, or kernel-dependent graphics stack is added to the AppImage.
The preflight identifies missing i686 execution/loader support and basic display clients; other runtime
errors appear in the existing game log and launcher error output.

The source tarball retains its existing Debian SDL package and its glibc 2.38 requirement. The new
baseline-built SDL is specific to the complete AppImage toolchain; changing the tarball's toolchain is
outside this change's compatibility-preserving dependency path.

## Resource and data paths

`dojo_paths.py` is the central resolver. Linux honors absolute `XDG_CONFIG_HOME`, `XDG_DATA_HOME`,
and `XDG_CACHE_HOME` values; relative values are ignored as required by XDG.

```text
~/.config/dojo/launcher.json
~/.config/dojo/dojo.ini
~/.local/share/dojo/saves/
~/.local/share/dojo/replays/
~/.local/share/dojo/toolchains/<toolchain-version>/
~/.cache/dojo/builds/<build-identity>/
~/.cache/dojo/workspaces/<resource-identity>/
~/.cache/dojo/downloads/
~/.cache/dojo/logs/dojo.log
~/.cache/dojo/logs/update.log
~/.cache/dojo/updates/
```

AppImage resources remain read-only. A complete resource tree and toolchain are copied into stable
versioned locations using temporary directories followed by atomic rename. CMake uses those paths,
including the cached Python interpreter, and never records a random AppImage mount as its source path.
The build identity includes resource contents, toolchain version, build type, decompilation contents,
and the original disc's canonical path/stat identity (size, inode, modification and change timestamps).
The disc stays in its original location. A completion marker is published only after a successful build.
Updates build in a different directory, preserving prior builds when their inputs differ.

The game receives `DOJO_CONFIG_FILE` and runs in the persistent data directory. Memory cards and replays
therefore survive cache removal and AppImage replacement. Relative screenshot/state dumps and other
user-created outputs also land in the data directory; crash diagnostics go to the redirected game log.
The launcher strips its Python and library variables from the child environment, but preserves
`DOJO_SERVER` and other normal game overrides. The i686 game loads SDL from its own `$ORIGIN` rpath;
x86_64 SDL is loaded explicitly by the launcher and never added to the game's library path.

Legacy `launcher.json`, `build/dojo.ini` (or `dojo.ini`), `saves/`, and `replays/` beside the launcher
are copied to XDG locations without overwriting existing files or deleting originals. For AppImages,
the original AppImage's directory is also checked. Conflicting existing destination files win; users
can manually compare the preserved originals. A development checkout and source tarball retain their
local source, toolchain and build directories, while using Linux XDG settings and game data.
Windows retains its existing portable layout.

## Building artifacts

Run from a checkout. Docker is a packaging/development requirement, not an end-user requirement.
The dated Debian image and snapshot archive in `packaging/linux/Dockerfile` pin the baseline's packages.
`tools/fetch_toolchain.py` remains the authoritative list of tool versions and download checksums.
The shader compiler uses the existing 16.5.0 version, verified by its pinned Git commit, and is rebuilt
on the baseline so a newer prebuilt host binary cannot raise runtime requirements. Its optional SPIR-V
optimizer is disabled; Dojo's existing shader commands do not request optimization.

```bash
docker build -t dojo-linux-builder -f packaging/linux/Dockerfile .
docker run --rm -v "$PWD:/src" dojo-linux-builder sh -ec '
  git config --global --add safe.directory /src
  python3 tools/fetch_toolchain.py --appimage toolchain-appimage
  python3 tools/make_linux_release.py
'
```

`--appdir-only` stops before the final image. `--toolchain PATH` selects a complete AppImage toolchain.
Both SDL architectures are built from the same checked 3.2.10 source. Required SDL backends are checked
rather than silently omitted when headers are unavailable. Toolchain licenses are preserved. Checked
publisher notices for Python/Tcl/Tk dependencies, CMake copyright files and AppImage runtime dependency
notices are stored under `third_party/python`, `third_party/cmake` and `third_party/appimage` in the
resources. `THIRD_PARTY.md` describes these notices; the AppImage runtime license is included too.
The AppImage runtime is checksum-pinned separately and passed explicitly to appimagetool; no unpinned
runtime is selected by the packaging tool. If a moving upstream runtime URL changes, verification fails
instead of accepting new bytes; updating that pin is a deliberate maintenance step.

The AppDir validator checks architecture, glibc symbol requirements, missing resources, forbidden game
assets, and runtime self-tests. `RUNTIME_DEPENDENCIES.json` records each bundled ELF file's architecture,
glibc symbol requirement, and direct shared-library dependencies. Timestamps are normalized with `SOURCE_DATE_EPOCH`. Bit-for-bit artifact
reproducibility across build hosts has not yet been demonstrated.

The Windows packager remains `python tools/make_release.py`. After copying all platform outputs into
`dist/`, run:

```bash
python3 tools/assemble_release_manifest.py
```

Upstream's Windows signing path is preserved: `--launcher-only FOLDER` builds the launcher with its
version resource, icon and UPX disabled; after signing, `--launcher SIGNED_DOJO_EXE` packages that
executable without rebuilding it. Use the same source revision and release version for the signed
launcher and all platform artifacts. The Windows review-packaging job installs pinned Pillow for
PNG icon conversion. It builds an unsigned launcher; the separate upstream **Sign launcher** workflow
retains its maintainer-configured SignPath credentials and signing policy.

This verifies platform versions, sizes and checksums, preserves Windows manifest fields including
`full.prefix`, adds `linux.x86_64`, and writes `SHA256SUMS`. All four artifacts must exist before the
final manifest is accepted. The packaging workflow runs for PRs or manual dispatch, uploads review
artifacts, and has read-only repository permissions. It contains no release publication step.

## Updates and recovery

AppImages select `linux.x86_64` from the existing release manifest. Source checkouts and tarballs do
not download Windows updates. The existing auto-update preference and `RECOMPLAUNCHER` suppression
are preserved. `DOJO_UPDATE_URL` overrides the manifest location.

The downloader requires the expected size, SHA-256, and an x86_64 type-2 AppImage header, then makes the
verified image executable. Final staging occurs beside the original `APPIMAGE` path. The helper waits
for the old launcher and shared activity leases held by all build/game processes, then makes a hard-link
backup and atomically replaces the original. It relaunches with a clean runtime environment, preserving
XDG, `DOJO_UPDATE_URL` and `DOJO_SERVER`. A usable Tk launcher must acknowledge startup within 45 seconds;
otherwise the old file is restored and relaunched with automatic installation blocked.

A journal lives under `cache/dojo/updates/transaction-*.json`. The `backup` field names the retained
`previous.AppImage` inside a `.dojo-update-*` directory beside the installation. Interrupted journals
are checked after startup; manual recovery can use that previous image if the new runtime cannot start.
On close without relaunch, the helper runs `--self-test` and retains the backup until the next interactive
startup acknowledges it. It cannot prove that a future display session will initialize successfully.
If the file or installation directory is not writable, the banner offers **Save update as...**; it does
not request elevated privileges. Failed downloads and builds never delete user data.

## Local update testing

Never test replacement against your only installation. First build **three real application versions**
(A, B, C) by changing only `DOJO_VERSION` in separate disposable checkouts or copies, reusing the complete
AppImage toolchain. Keep the resulting `Dojo-<version>-linux-x86_64.AppImage` filenames. The production
version is still derived solely from that existing constant; test versions are not committed.

The automated harness drives two sequential replacements, using disposable copies, isolated XDG
paths, a loopback-only manifest/artifact server, and a save sentinel:

```bash
xvfb-run -a python3 tools/test_linux_updates.py \
  /path/to/Dojo-0.1.12-linux-x86_64.AppImage \
  /path/to/Dojo-0.1.13-linux-x86_64.AppImage \
  /path/to/Dojo-0.1.14-linux-x86_64.AppImage
```

This checks launcher startup and update replacement, without building the game or using a disc. It has
not run in the implementation sandbox, which denies loopback sockets and i686 execution. A test failure
must be investigated before claiming the real lifecycle works. No official matchmaking service is used.

For an interactive test, put B in a disposable `dist/`, then:

```bash
python3 tools/make_test_manifest.py dist/Dojo-0.1.13-linux-x86_64.AppImage --version 0.1.13
python3 -m http.server 8080 --bind 127.0.0.1 --directory dist
```

In another terminal, use a disposable copy of A and isolated paths:

```bash
test_root=$(mktemp -d)
cp /path/to/Dojo-0.1.12-linux-x86_64.AppImage "$test_root/Dojo test.AppImage"
chmod +x "$test_root/Dojo test.AppImage"
XDG_CONFIG_HOME="$test_root/config" XDG_DATA_HOME="$test_root/data" \
XDG_CACHE_HOME="$test_root/cache" DOJO_SERVER=127.0.0.1:7777 \
DOJO_UPDATE_URL=http://127.0.0.1:8080/dojo-update.json "$test_root/Dojo test.AppImage"
```

Repeat with C's manifest, then restart B. A loopback manifest cannot select or redirect to an upstream
artifact. For gameplay tests, enable Offline in the existing settings or run a local matchmaker with
`python3 server/matchmaker.py` and keep `DOJO_SERVER=127.0.0.1:7777`. The production server address is
unchanged. Tests must not connect to it.

Run source regression tests with `python3 -m unittest discover -s tests -v`. Mocked Tk tests do not
establish real Tk functionality; synthetic ELF update fixtures do not establish AppImage runtime support.

## Additional acceptance checks

The packaging workflow now also runs the following against freshly built artifacts:

```bash
xvfb-run -a python3 tools/test_linux_update_failures.py dist/Dojo-0.1.12-linux-x86_64.AppImage
```

This uses only disposable copies and a loopback server. It checks corrupted/interrupted downloads,
HTTP service failure, a real kernel ENOSPC write through `/dev/full` (without filling a filesystem),
read-only installation rejection, failed-execution rollback and restored-runtime startup, startup-timeout
rollback, real launcher acknowledgement, and helper deferral while a child holds the same activity lease
used by builds/games. These child-lease tests do not replace an interactive test during actual gameplay.

On Windows, `python tools/test_windows_update.py` packages a temporary next-version launcher and tests
the real existing Windows update UI and batch installer against a loopback-only manifest. It verifies
installed bytes, the new GUI version title, retained settings/bindings/disc selection and a save sentinel.
It also tests the packaged RecompLauncher entry points with a synthetic invalid disc. It never builds or
publishes the game. The manifest job opens the checkout and Linux tarball GUIs using bundled Python/Tk,
checks the expected source/build layout, and validates all four release checksums.

For a disc-enabled Linux multiplayer smoke test, supply the already-built game executable and the
original `.bin` image (not a `.cue`):

```bash
python3 tools/test_linux_multiplayer.py --game /absolute/path/to/build/dojo --disc '/absolute/path/to/Bushido Blade (USA).bin'
```

The test starts the unchanged matchmaker class bound strictly to `127.0.0.1`, launches two games with
explicit local `DOJO_SERVER` overrides and isolated settings/saves, and looks for both clients starting a
match without a reported desync during a short interval. It references the original disc in place and
never uploads it. This test still needs a real disc-enabled run outside the agent sandbox. It is a smoke
test, not proof of long-session synchronization or simulation equivalence with older builds.
