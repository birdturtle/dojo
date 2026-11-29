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

Validation: 36 local regression tests pass, including a compiled native settings persistence fixture and
two sequential synthetic executable update transactions. Desktop entry, shell/Python syntax and native
settings/probe syntax checks pass. The user also built the complete AppImage with the baseline container, compiled and played from their
original disc, reported persistence across restarts, and completed two real local AppImage updates with
successful startup acknowledgements. A leftover test window prompted a harness cleanup fix; the user
reran both updates successfully and confirmed cleanup looked correct. Windows runtime regressions, multiplayer, failure-path acceptance tests and
the hardware/platform matrix remain pending. See `docs/validation-results.md` for evidence and release gates.

This is a review draft, not a claim that the distribution is release-ready.
