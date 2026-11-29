# Crossplay development and determinism gates

Starting commit: `314c121f5cd48bf8754e84ab3182d6e5b18fdc92`.
Development branch: `feature/crossplay`. The Linux distribution contribution remains on `main`.

## Current status

Phase A tooling is implemented; its real multiplayer exit criteria have **not passed yet**.
Crossplay is not enabled. No canonical hash implementation or normalization strategy has been selected.
The original OS matchmaking salt, simulation revision 8, matchmaking protocol 1, rollback protocol 5,
packet structure and native snapshot/hash implementation remain in place.

The only native change is an opt-in `DOJO_CROSSPLAY_TRACE` diagnostic beside existing settled-hash
logging. It reports game state and winner from `N.info[h-1]`, at the same boundary as snapshot `h`,
plus cumulative rollback counters. It reads no speculative live gameplay values and changes no
snapshot, input, packet or simulation value. The distribution regression still checks the baseline
netplay source after removing just this marked diagnostic block.

Do not remove platform separation or integrate canonical checksums until the investigation below
has actual Windows/Linux evidence. A successful same-platform harness run is not crossplay proof.

## Private evidence collector

`tools/test_crossplay.py` starts the existing matchmaker class on `127.0.0.1` with an OS-assigned UDP
port. Every client receives that endpoint through both its isolated settings and `DOJO_SERVER`.
Inherited `DOJO_*` session settings are discarded. Each client has its own name, working directory,
configuration, saves, replays, logs and XDG roots. The original disc is opened in place, not copied.
Software rendering, 60 FPS simulation, disabled optional rules and empty memory-card conditions are
the initial controlled configuration. Periodic X presses advance selection; the existing seeded tick
input generator supplies movement/attacks. The script has not yet demonstrated coverage of all
characters, injuries, environments or rematches.

Default success requires all of:

- Both configured clients register with the private server and name each other as peers in one match.
- At least 20 equal native checksums at identical settled field boundaries, reaching field 6000.
- At least 10 matching settled combat observations, not just character selection.
- An agreeing winner in a post-combat state, following observed combat.
- Both child processes remain alive when evidence is collected.

`--require-rollback` additionally requires a positive rollback counter with re-simulated fields.
`--relay` requires both clients to report relayed connections. Hash mismatches, desync messages,
inconsistent match/settings/outcomes and premature child exits fail immediately. Missing evidence
times out rather than passing. No absence-of-desync-only pass exists.

`--allow-incomplete-bout` is for investigation: it still needs combat and matching hashes, labels the
result `investigation`, and exits nonzero. It does not satisfy the match-completion gate.

Each run retains `result.json`, `run.json` when clients launch, `server.jsonl`, and per-client logs/configs
under ignored `build/crossplay/run-*`, including failures. Binary/disc hashes and exact controlled
environment settings are recorded. State dumps use existing `--dump-settled all` (the game's current
selector dumps intervals through field 600) or a specific field. Retain these files locally; do not
upload discs, generated games, dumps, saves or other private player data to CI.

The original `tools/test_linux_multiplayer.py --game ... --disc ...` entry point delegates to this
collector. It now requires a freshly rebuilt game with the trace diagnostics and the stronger evidence.

## Local execution

Rebuild each executable from the same source/decompilation/disc, using the existing pinned SDK. Keep
RelWithDebInfo/PDB or ELF/DWARF symbols for the subsequent determinism investigation. A Linux configure
example (substitute your actual paths; keep quoted paths):

```sh
toolchain-appimage/cmake/bin/cmake -S . -B build/crossplay/linux -G Ninja \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DDOJO_TOOLCHAIN="$PWD/toolchain-appimage" \
  -DPython3_EXECUTABLE="$PWD/toolchain-appimage/python/bin/python3" \
  -DDOJO_DECOMP_DIR="/path/to/pinned/decomp" \
  -DDOJO_DISC="/path/to/original/Bushido Blade.bin"
toolchain-appimage/cmake/bin/cmake --build build/crossplay/linux --parallel 2
python3 tools/test_crossplay.py --linux-game build/crossplay/linux/dojo \
  --disc "/path/to/original/Bushido Blade.bin"
```

Supplying just one platform runs two independent clients of that build. With a native Windows SDK and
game build, run from Windows Python (no Wine required):

```sh
python tools/test_crossplay.py --windows-game "C:/dojo/build/dojo.exe" \
  --disc "C:/games/Bushido Blade.bin"
```

For preliminary two-Windows-client validation on Linux, explicitly add `--windows-runner wine`.
That adapter uses `winepath` for config/disc paths; a genuine Windows run is a separate required gate.
An optional `--clients clients.json` accepts exactly two independently configured clients:

```json
[
  {"platform": "linux", "game": "/build/a/dojo", "disc": "/games/disc.bin", "runner": []},
  {"platform": "linux", "game": "/build/b/dojo", "disc": "/games/disc.bin", "runner": []}
]
```

Use shared-filesystem local runners only. Remote execution is not implemented: a remote client's
loopback is not this collector's loopback. Do not point a bare SSH command at this interface or replace
the private endpoint with production. A future remote adapter needs explicit tunneling, isolated remote
profiles, artifact retrieval and owned-process cleanup.

Repeat Linux/Windows same-platform runs with forced relay and fault injection, for example:

```sh
python3 tools/test_crossplay.py --clients clients.json --relay \
  --lag 60 --loss 5 --require-rollback --timeout 360
```

Do not expect the mixed `--linux-game ... --windows-game ... --windows-runner wine` form to pass yet:
existing matchmaking intentionally separates these builds. Low-level direct investigation and hardened
compatibility negotiation remain subsequent work; this collector does not bypass either handshake.

## Evidence collected in the agent environment (2026-11-29)

- `python3 -m unittest discover -s tests -v`: 59 tests passed, no skips on this host, including 18 new
  harness checks. Full output is retained locally in `/tmp/dojo-crossplay-unit-tests.txt`.
- The diagnostic i686 game compiled and linked using the pinned existing AppImage SDK and the user's
  original disc in place. This was an incremental Release build, not a Windows build or a symbolized
  Windows/Linux comparison. No executable or extracted assets were committed/uploaded.
- An actual collector invocation failed at private UDP endpoint creation: `Operation not permitted`.
  Its retained failure record is under `build/crossplay/run-668xz6yv`. Neither client was launched.
- The i686 execution probe was separately terminated with signal 31 (`SIGSYS`).
- Harness unit tests use synthetic logs, synthetic file headers, harmless x86_64 child processes and
  an in-memory matchmaker transport. Those are tooling tests, not multiplayer passes.

All actual Linux/Linux, Windows/Windows and mixed-platform sessions, rollback fault runs and native
save-state round trips remain unverified in this phase. No production server was contacted.

## Determinism investigation report: pending measurements

| Required evidence | Current result |
| --- | --- |
| Linux/Linux progressing local match with shared hashes | Not run: sandbox restrictions |
| Windows/Windows progressing local match | Not run; no Windows game build prepared here |
| Equivalent symbolized Windows/Linux scripted runs | Not run |
| Identical 6000-field input sequence/settings across offline runs | Not collected |
| First meaningful divergent field | Unknown |
| Layout/native-reference/padding/dead/host/GPU representation differences | Suspected from architecture, not measured or classified yet |
| Genuine simulation divergence | Neither demonstrated nor ruled out |
| Corrections to simulation behavior | None |
| Canonical state coverage and pointer metadata | Not implemented |
| Supported canonicalization strategy | Undecided until captured differences are analyzed |

Next: obtain the same-platform runtime evidence, extend `statediff.py` for exact ELF/DWARF and PDB
object/type identities, and capture equivalent scripted field-boundary dumps. Numeric values that look
like addresses must remain ordinary numeric values unless reference metadata proves otherwise.
Do not treat the existing heuristic pointer-normalized diagnostic output as production verification.

Subsequent implementation must preserve native snapshots, independently verify live/snapshot canonical
hashes, then validate direct rollback before changing compatibility pools, replay formats, KOTH or
spectator behavior. Keep this branch separate from the distribution PR and reconcile it with upstream
after that PR merges; do not submit the complete distribution diff again.
