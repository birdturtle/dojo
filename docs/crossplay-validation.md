# Crossplay development and determinism gates

Starting commit: `314c121f5cd48bf8754e84ab3182d6e5b18fdc92`.
Development branch: `feature/crossplay`. The Linux distribution contribution remains on `main`.

## Current status

The Linux/Linux and preliminary Windows/Windows-under-Wine Phase A runtime gates passed on the
user's machine. Native Windows validation and Windows/Linux determinism gates remain open.
Crossplay is not enabled. No canonical hash implementation or normalization strategy has been selected.
The original OS matchmaking salt, simulation revision 9 (controller initialization fix), matchmaking protocol 1, rollback protocol 5,
packet structure and native snapshot/hash implementation remain in place.

The opt-in `DOJO_CROSSPLAY_TRACE` diagnostic remains beside existing settled-hash logging. It reports game state and winner from `N.info[h-1]`, at the same boundary as snapshot `h`,
plus cumulative rollback counters. The diagnostic reads no speculative live gameplay values and changes
no snapshot, input, packet or simulation value. The separate confirmed controller initialization fix is
described in [the determinism report](crossplay-determinism.md). The distribution regression still checks the baseline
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

The Linux/Linux and Windows/Windows-under-Wine runs below are verified from retained evidence. Native
Windows and mixed-platform sessions, induced network fault runs and native save-state round trips remain unverified. No production server was contacted.

## Determinism investigation report: pending measurements

| Required evidence | Current result |
| --- | --- |
| Linux/Linux progressing local match with shared hashes | Passed locally: 200 common hashes through field 6000; see evidence below |
| Windows/Windows progressing local match | Passed under Wine locally; native Windows execution remains untested |
| Equivalent symbolized Windows/Linux scripted runs | Captured through field 6000; all reports remain incomplete |
| Identical 6000-field input sequence/settings across offline runs | Collected in simulation-5zz64uc6 |
| First meaningful divergent field | Undefined controller state differs by first captured field 500; first occurrence/gameplay influence unresolved |
| Layout/native-reference/padding/dead/host/GPU representation differences | Suspected from architecture, not measured or classified yet |
| Genuine simulation divergence | Undefined controller-state difference confirmed; no differing combat outcome established |
| Corrections to simulation behavior | Defined controller analog bytes; SIM_REVISION 9; post-fix captures pending |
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

## User-executed Linux/Linux gate (2026-11-29)

Retained run: `build/crossplay/run-o5qjvqtx`, private endpoint `127.0.0.1:48587`, match `561127`.
Both clients used executable SHA-256
`b6a4b04d93e45afc2e811dba8cd3199b99473f68fca190cf2412a48c7734549d`.
The result records 200 common, equal native hashes through field 6000, 128 common combat observations,
agreeing post-combat winners for both sides during the run, and rollback counts 2906/2894 at acceptance.
The server audit records exactly the two configured local clients. Logs continue to field 6810 during
cleanup, with matching hashes there too. These results demonstrate same-build Linux progression and
rollback; they do not prove cross-platform determinism or deliberate latency/loss coverage.

## Preparing the Windows and diagnostic gates

`tools/prepare_crossplay_builds.py` builds both games as RelWithDebInfo without changing the existing
compiler configuration. It reuses the original disc/decomp paths from a local Linux client configuration,
uses the existing AppImage SDK for Linux, and downloads the Windows SDK using the authoritative
`PACKAGES` versions/checksums from `fetch_toolchain.py`. Build caches, logs, configuration commands and
compiler version records stay under ignored `build/crossplay/`. A Linux Windows build uses a dedicated
Wine prefix. This is preliminary Wine validation, not a native Windows result.

```sh
python3 tools/prepare_crossplay_builds.py
python3 tools/test_crossplay.py --clients build/crossplay/clients.windows.json
```

`--platform windows` or `--platform linux` prepares just that platform. Native Windows can use
`python tools/prepare_crossplay_builds.py --platform windows --disc "C:/games/disc.bin" --decomp "C:/dojo/decomp"`.
Explicit paths are required there if the Linux local configuration is unavailable.

The client JSON now accepts an optional `wine_prefix` for per-client isolation. Wine is not required on
Windows, and no Windows build or Wine session is claimed as passing until its actual logs are collected.

For subsequent offline investigation, `tools/simcheck_crossplay.py` reuses the existing simcheck menu
and seeded fight sequence, executes clients sequentially with identical inputs and isolated empty
profiles, and captures dumps at exact requested emulated fields through 6000. No online action is set;
the configuration is offline and the defensive server override points at loopback port 9.

```sh
python3 tools/simcheck_crossplay.py --clients build/crossplay/clients.mixed.json --compare
```

If platforms were prepared separately, combine one entry from each platform JSON into a two-entry
`clients.mixed.json` first. A successful collection only means requested dump files were produced.
Combat/state-transition logs and classifications must still be reviewed. The collector retains all
failures, exact inputs, executable/disc identities and per-field diagnostic results locally.

## Offline symbol diagnostics: implemented scope and limits

`tools/state_symbols.py` reads i686 ELF symbol tables plus DWARF and i686 PE/PDB metadata via offline
LLVM utilities. PDB GUID/age is checked against the actual PE. Object sizes come from symbols/types,
not neighboring addresses. TU-local statics use source-qualified identities. Ambiguous identities fail
rather than being numbered by platform-specific address order. Source roots can be mapped explicitly
with repeated `--root LABEL=PATH` options; unrecognized absolute paths are not collapsed to basenames.

`statediff.py` compares known typed pointer slots using bounded data/function symbol identities and
reports numeric/address/GPU24 candidates separately without removing their raw differences. It reports
unknown targets, missing objects, missing type information and uncovered region bytes. It compares PSX
RAM/MMIO byte-for-byte pending a semantic embedded-reference audit. VRAM and stack remain excluded from
this diagnostic as in the original tool, explicitly listed as unaudited existing exclusions.

Unsupported unions, bitfields, optimized location expressions, ambiguous scoped statics and one-past-end
references require further work. Packed GPU candidates are not verified reference metadata. Complete
padding coverage, semantic type serialization and production canonical hashes are not implemented.
A report exits 2 for incomplete diagnostics, 1 for differences, 0 only for its covered equivalent values;
it always records that production crossplay is unverified. The original simcheck now fails on tool errors
or incomplete reports instead of silently treating missing output as an unchanged simulation.

Real synthetic i686 ELF and PE/PDB fixture tests verify sizes, pointer fields, TU identities and PDB
binding. Fixtures use host LLVM for parser tests only; they do not replace the game's pinned compilers.
No equivalent Windows/Linux game dumps or first divergent field have been collected yet.

## Phase B tooling verification (2026-11-29)

The current RelWithDebInfo Linux build completed with the pinned AppImage SDK. Executable SHA-256:
`f09ae2b216259c7b8912bb4fbbf88317986ab4b51b235fe7f95187f90dedb7b5`.
The offline reader processed that actual ELF: 3098 symbols, 1546 data objects, 1440 with complete
supported type metadata, and 106 metadata warnings. The initialized simulation region is 87152 bytes
with 574 objects (555 typed); simulation BSS is 2325440 bytes with 691 objects (619 typed).
These counts describe diagnostic metadata coverage, not canonical simulation coverage or a passing
cross-platform comparison. Unsupported objects include optimized/scalarized globals and mesh types.

Optimized DWARF can also elide enclosing scope names. The reader follows specification/origin records
and uses explicit declaration-line identity for anonymous lexical scopes, never address order. These
identities may remain unmatched in PDB diagnostics until equivalent scope metadata is available.

The expanded local suite passed 79 tests without skips, including real synthetic ELF/PDB parser tests,
actual harmless x86_64 collector children, missing-dump retention, authoritative SDK checksum use, and
regression coverage for comparison-tool crashes being treated as failures. Logs are retained locally
in `/tmp/dojo-crossplay-phase-b-tests.txt`. The later Windows-under-Wine result is recorded below. Native Windows validation, Windows/Linux dump
comparison, canonical hash, public pool change and protocol changes remain unverified or unimplemented.

References to fallback local symbol names without verified translation-unit identity are not normalized.

## User-executed Windows/Windows gate under Wine (2026-11-29)

Retained run: `build/crossplay/run-h7j9sx0w`, private endpoint `127.0.0.1:60705`, match `145780`.
Both clients executed the same Windows PE under Wine in the dedicated test prefix. The executable
SHA-256 is `5719e90a407a7a5ac3deff12b71b7d1aac992b3df80d1d0d924de7020efdf0f8`.
The result records 200 equal common native checksums through field 6000, 130 common combat observations,
34 agreeing post-combat winner observations and cumulative rollback counts 3144/3089 at acceptance.
Both clients reported a direct session. The private server registered the configured clients.
This passes the preliminary Windows-under-Wine baseline; it does not establish native Windows or
Windows/Linux determinism. No production service was used.

The offline metadata reader also processed the actual Windows PDB bound to this executable: 2978
symbols and 75 incomplete-metadata warnings. Both platform diagnostic builds and their mixed client
configuration now exist locally. Next, collect the identical offline sequence with
`python3 tools/simcheck_crossplay.py --clients build/crossplay/clients.mixed.json --compare`.
Differences and incomplete reports are investigation inputs, not a reason to weaken verification.

## First paired capture and controller correction

See [the determinism investigation](crossplay-determinism.md) for the actual field-by-field results,
source-level controller defect, narrow checked build-copy correction, revision migration and remaining
coverage. The revision-8 Linux/Linux and Wine baselines above remain valid historical evidence; the
revision-9 corrected builds must be revalidated. Crossplay is still disabled.

The local regression suite after the correction passes 82 tests without skips. The test of the actual
pinned polling function is skipped when that public decomp source is unavailable; it needs no disc.

## Revision-9 verification and liveness diagnostics

The user ran `simulation-myw4qabi`; all captured controller bytes now match and the fighter comparison
has no residual differences after known typed-reference normalization. The complete report and remaining
register/literal/metadata issues are in [crossplay-determinism.md](crossplay-determinism.md). Incomplete
reports remain a real unpassed gate, not a multiplayer failure or a successful canonical checksum test.

Saved captures can now be reanalysed with `--analyse-existing` without rerunning games. Diagnostic builds
also have a default-off translated-call-depth option enabled by the preparation helper. Its next runtime
capture is needed before making register-liveness claims. Native Windows validation remains open.

The expanded local suite passes 92 tests without skips, including scoped/volatile PDB types, read-only
literal evidence that does not normalize pointers, archived-capture integrity failures, tool-error
propagation and native generated-code context-depth checks. The diagnostic i686 Linux build compiles;
its three four-byte context counters are present and typed in ELF metadata. Their actual runtime values
and the Windows diagnostic rebuild remain unverified until the next user-executed capture. Logs:
`/tmp/dojo-crossplay-postfix-tests.txt`. No original game data or executable was uploaded.

## Context-depth and diagnostic-storage gate

The user-executed `simulation-ltulmclp` confirms zero saved depth in all three translated units at all
12 samples and agreeing post-bout winners (1, 1, 0). See the determinism report for limits: this does not
by itself prove register liveness or complete canonical coverage.

Diagnostic-only address anchors are now available to retain declared file-scope state storage while
preserving optimization flags. The anchored Linux game compiles and its ELF metadata verifies the
formerly scalarized objects. All 97 local tests pass. The next Windows build and paired capture must
verify this diagnostic variant before drawing equivalence conclusions. Neither crossplay nor a canonical
hash has been enabled, and no production server or existing distribution PR was modified.

### Numeric type diagnostics and retained-capture reanalysis

- Full unit/regression suite: **103 tests passed**, no skips in this environment;
  local log `/tmp/dojo-crossplay-type-final-tests.log`.
- Real ELF/DWARF and PE/PDB fixtures validate numeric-only unions, enum carriers,
  bitfields, nested declarations and rejection of ambiguous pointer/numeric unions.
- Reanalysed all 12 boundaries in `simulation-1xki_v3_` without executing games:
  `analysis-dj7tuafk`. Exit 2 is expected: coverage remains incomplete.
- Metadata warnings reduced from 84 to 31. This is a tooling improvement;
  43 differing objects remain at field 6000 and crossplay is not verified.
- No new runtime, native Windows, multiplayer, or production-server validation
  is claimed. Game sources, native hashes and matchmaking separation unchanged.

### Union source audit and snapshot observations

- **107 tests passed**, no skips; log `/tmp/dojo-crossplay-union-final-tests.log`.
- Real ELF/PDB fixtures verify identical multidimensional array/member paths,
  snapshot-derived controls, bounds checks and preservation of numeric union
  differences even when an alternative resembles a valid native pointer.
- Conditional equivalence tests reject unknown/different reference targets and
  differing bytes outside a shorter union alternative.
- All 12 retained boundaries reanalysed in `analysis-jq97yi83`; 593 union sites
  align per boundary. Five then 18 sites differ, each conditionally explained
  under at least one typed alternative. Exit 2 remains expected and correct.
- No new game execution or multiplayer validation. Snapshot/hash behavior and
  platform matchmaking separation remain unchanged.

### Reviewed GPU link comparison

- **111 tests passed**, no skips; `/tmp/dojo-crossplay-gpu-final-tests.log`.
- Both fixture formats compile the real `sdk/include/libgpu.h`; all reviewed
  packet tag layouts and display ordering tables agree between ELF and PDB.
- Counterexamples preserve length, target, offset and ordinary numeric payload
  differences; unknown GPU references and changed schema layouts fail closed.
- All 12 retained snapshots reanalysed in `analysis-qs6lvmzo`, with 8909 matching
  GPU slots and zero unknown GPU targets or descriptor mismatches per boundary.
- Field 6000 differing common objects: **43 -> 36**. The complete display-buffer
  difference is explained by reviewed ordering-table references.
- This is offline comparison, not a production synchronization checksum. Arena
  and RAM coverage remain incomplete. No new runtime or multiplayer pass claimed.

### Compiler-derived literal object comparison

- **125 tests passed**, no skips; log `/tmp/dojo-crossplay-literal-final-tests.log`.
- Compiler AST fixtures and real i686 ELF/PDB images validate complete literals,
  embedded NULs, exact array offsets, manifest/image binding and source stamps.
- Counterexamples reject altered trailing bytes, writable storage, changed source,
  unknown typed slots, duplicate owners, malformed bounds and wrong images.
- Distinct equal-text objects, duplicate/suffix pooling, interior offsets and
  independence from link/manifest ordering are covered.
- All 192 full initializers in 26 objects validate on both archived images;
  all 170 storage-component identities match across platforms.
- All 12 retained boundaries reanalysed in `analysis-u3zjxv1o`: all 192 literal
  references compare by identity per boundary. Field 6000 differing common
  objects: **36 -> 10**. Incomplete coverage still exits 2.
- No game rebuild, game rerun, native Windows execution or new multiplayer test.
  Existing native hashes and OS matchmaking separation remain unchanged.

### Register-dependency falsification harness

- **141 tests passed**, no skips; `/tmp/dojo-register-probe-final-tests.log`.
- Generated native-code tests detect a deliberately persistent register, keep
  real arguments and nested contexts intact, preserve errno, and confirm normal
  builds omit probe state. The configuration/counters are outside simulation.
- Synthetic oracle tests retain zero/SP/RA and active banks, detect gameplay,
  RAM and VRAM changes, require actual mode/call/progression evidence, preserve
  timeout artifacts and keep historical analyses immutable.
- Linux diagnostic game rebuilt and statically validated: SHA-256
  `3814c8a713ab14a0e75f009334cf643736611d43df74bdcf1dd59467bdcd889a`;
  maximum ELF load extent `0xda4e98`. Local record:
  `build/crossplay/register-probe-build-validation.json`.
- Asset-free probe fixture compiles as Windows COFF-i386 with cached pinned
  llvm-mingw headers; `/tmp/dojo-register-probe-windows-compile.txt`.
- Harmless static i686 execution remains blocked with SIGSYS (-31);
  `/tmp/dojo-register-probe-execution-limit.json`. The actual three-run game
  experiment is **pending** on the user's host. No new runtime or crossplay pass.


### Linux host register perturbation result

- **149 regression tests passed**; `/tmp/dojo-host-binding-tests.log`.
- Updated diagnostic executable SHA-256:
  `02c2ce6cb057dacefb43f13b4492762ff64f358a405aeeb835bb04b48c7c6ef9`.
  All three `printf/v1` report markers and typed callback metadata were verified;
  ELF load extent remains `0xda4e98`. Static record:
  `build/crossplay/register-binding-build-validation.json`.
- User-host capture `register-probe-ncvzuvpj`: **sampled pass**, three offline
  Linux runs, seed `0xa5a55a5a`, 12 boundaries through field 6000. Analysis-source
  and archived-snapshot hashes were checked afterward and match their report.
- Controls and perturbed state match across all five saved regions after explicit
  host callback verification and candidate-register masking. Candidate register
  bytes demonstrably changed; combat and bout progression were observed.
- Rendering: 691,722 perturbed outer calls; geometry: 743,339. Matching entry
  counts across all runs. Decoder `vlc`: zero calls, **untested**.
- This supersedes the earlier pending Linux host experiment. No native Windows
  execution, mixed-platform multiplayer, universal register-liveness proof, or
  canonical synchronization checksum validation is claimed.

### Model-table reference descriptors

- **158 tests passed**; `/tmp/dojo-model-table-tests.log`.
- Reanalysis of all 12 paired snapshots in `analysis-ce6l8fpc` uses frozen tools
  and existing image-bound literal manifests. No new game execution or network
  test was needed.
- Explicit current-archive descriptors resolve 309 references at field 500,
  50 at fields 1000/1700, and 326 at each later checkpoint; zero unknown targets.
- Arena differences decrease **987 -> 60** bytes at field 500 and
  **15780 -> 14802** at field 6000. Header-only observations, stale tables and
  unsupported loader slots do not supply normalization descriptors.
- Synthetic counterexamples preserve changed targets, numeric payload and
  incompatible resources/allocations; absent metadata fails closed.
- All reports still correctly return incomplete (exit 2). Ten common objects
  still differ at field 6000; no production canonical hash or crossplay pass.

### Current ordering-table traversal

- **166 tests passed**; `/tmp/dojo-gpu-chain-tests.log`.
- All 12 retained paired snapshots reanalysed in `analysis-qqqvfxyq`, with frozen
  tools and snapshot hashes checked. Complete matching acyclic chains contain
  4102–5621 nodes each; no new game execution or network testing.
- Newly derived GPU tag descriptors require reviewed typed storage or verified
  current-buffer ownership, not reachability alone. Counterexamples reject
  cycles, topology/length changes, bad bounds, incorrect banks/cursors and
  unavailable metadata; numeric payload and unowned RAM remain compared.
- At field 6000, 598 additional relocated arena links compare by identity:
  **14802 -> 13008** differing arena bytes. Field 500: **60 -> 45**.
- RAM differences remain 747/1257 bytes at fields 1000/1700. Inactive/shared
  storage, unreferenced tails and other semantic coverage remain unresolved.
- Every report still returns incomplete (exit 2); ten objects still differ at
  field 6000. Production hashes, protocols and OS separation remain unchanged.

### Fighter SceneNode ownership rules

- **170 tests passed**; `/tmp/dojo-scene-ownership-tests.log`.
- `analysis-6k_1qyz5` reanalyses all 12 retained Windows/Wine and Linux boundaries,
  selecting 162 exact source-owned union fields. Frozen tools and snapshot
  identities were checked afterward.
- Both skeleton arrays now have zero remaining byte differences at every
  checkpoint. Field 6000: clone bytes **33 -> 0**, fighter bytes **18 -> 0**;
  differing common objects **10 -> 8**.
- Fixtures reject incorrect owner/layout/branch metadata and preserve numeric
  values, changed/unknown targets and one-past-end RAM references. Cloth-rendered
  clones retain clone-source ownership; skin-matrix selection uses joint 1.
- Whole-object type coverage remains incomplete; other union owners and raw RAM
  remain under investigation. No new game execution, native Windows validation,
  multiplayer pass, production hash change or OS-pool change.
