# Add native Linux AppImage distribution and recoverable launcher updates

Dojo currently uses its installation directory for source, builds, settings and saves, and its updater
installs Windows ZIPs. That prevents a read-only AppImage from providing a complete native Linux install.

This change adds XDG data separation, stable source/toolchain/build caches, bundled x86_64 Python/Tk,
separate SDL 3.2.10 runtimes for the x86_64 launcher and i686 game, desktop branding and AppImage packaging.
The existing update UI selects Linux manifest metadata and performs verified downloads, deferred atomic
replacement, startup acknowledgement and rollback. New CI jobs build review artifacts and assemble the
shared manifest after both platform builds. Local manifest and sequential-update tools use disposable
copies and isolated XDG directories.

The game still builds locally from the player's original disc with the pinned decompilation and compiler.
Windows layout and update metadata remain compatible. Multiplayer files, protocols, simulation revision,
linker layout and RecompLauncher configuration are unchanged. No releases are published by the workflow.

Validation: 41 local regression tests pass. The fork's full packaging workflow produced all four release
artifacts and validated the shared manifest. An expanded run passed nine real-AppImage update/failure
checks, a real packaged Windows update (with settings/bindings/disc/save retention), source tarball and
checkout GUI checks, and bundled-runtime/desktop/ELF-baseline validation. The user also compiled and
played from their original disc, reported persistence, and completed two sequential real Linux updates.
Checkout and extracted source-tarball builds using the AppImage SDK produced identical i686 executables
to the played build and reused their completed outputs without recompiling.
Checksummed Python/Tcl/Tk/runtime notices and CMake copyright files are included. Packaged Windows
RecompLauncher headless entry-point diagnostics also passed. Rollback cleanup was hardened for detached AppImage children; current CI results and remaining gates
are recorded in `docs/validation-results.md`.

Actual disc-based multiplayer/simulation equivalence, Windows gameplay, full RecompLauncher operation,
controller hardware and the broader graphics/Steam Deck matrix remain untested. No production releases
or upstream PR have been published.
