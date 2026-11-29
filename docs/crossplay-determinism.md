# Windows/Linux determinism investigation

Status: **incomplete; crossplay remains disabled**. No canonicalization strategy has passed the gate.

## Compared runs

Private capture `build/crossplay/simulation-5zz64uc6`, source recorded as `bd60c65` (simulation revision 8).
Both diagnostic builds used the pinned decompilation `c3d0315b1a79cd06211ed2fe84f0d910ed12d334`, the same
original disc (content hashes verified), RelWithDebInfo, software rendering, 60 FPS simulation, 16:9,
disabled optional rules and fresh isolated profiles. Linux was native; the Windows PE executed under
Wine. This is not native Windows validation. Exact commands, compiler versions, SDK stamps and compile
commands are retained under ignored `build/crossplay/`.

Inputs are the existing simcheck menu sequence (Start at 500, Down at 620, X at 660 and repeated selection
presses through 1800), then the fixed-seed two-player fight generator from 1900 through 6000. The complete
input string, binary/disc hashes and controlled environment are retained in the capture manifest.

The Linux image SHA-256 is `f09ae2b216259c7b8912bb4fbbf88317986ab4b51b235fe7f95187f90dedb7b5`.
The Windows image SHA-256 is `5719e90a407a7a5ac3deff12b71b7d1aac992b3df80d1d0d924de7020efdf0f8`.
Exact matching ELF/PE/PDB files are archived locally beside these dumps. No disc is copied or uploaded.
Future captures archive matching image/debug files automatically and reject executable changes during a run.

## Field-boundary observations

Both logs have identical 35 game-state transitions at identical emulated fields. Combat begins at 1868;
bout-end/replay states begin at 2402, 3900 and 5086. Subsequent combat begins at 2792, 4106 and 5680.
This proves matching state-machine progression in this sequence, not complete simulation equivalence.

| Field | Differing common objects after known typed-reference comparison | PSX RAM differing bytes | MMIO differing bytes |
| --- | --- | --- | --- |
| 500 | 34 | 0 | 0 |
| 1000 | 37 | 747 | 0 |
| 1700 | 39 | 1257 | 0 |
| 2200 | 43 | 0 | 0 |
| 2800 | 43 | 0 | 0 |
| 3400 | 43 | 0 | 0 |
| 4200 | 43 | 0 | 0 |
| 5000 | 43 | 0 | 0 |
| 6000 | 44 | 0 | 0 |

Each comparison matches 1203 named objects. There are also 62 Linux-only and 4 Windows-only reported
identities, 140 diagnostic warnings, and uncovered region bytes. These are unresolved coverage/layout
issues, not permission to discard the unmatched data. Initialized/BSS region sizes differ across builds.

The first captured field is 500. Differences exist there; the first actual occurrence has not been
localized to an earlier field. No claim of a fully identified first gameplay divergence is made.

## Classification and unresolved work

| State or difference | Category/evidence | Status |
| --- | --- | --- |
| `gPadState.analog`, copied fighter input bytes | Confirmed undefined native state: digital/disconnected polling copies uninitialized automatic storage into persistent controller state | Narrow source fix and regression below; post-fix game captures required |
| PSX RAM at fields 1000/1700 | Packed GPU-link representation candidates: all 249/419 differing aligned words retain the same packet length and resolve to identical object+offset pairs | No raw RAM changes remain unexplained by this candidate test; semantic GPU metadata is still required before production normalization |
| `db`, packet arrays, fog/fade/trail primitives | Native/packed GPU reference representation; source uses ordering tables and packet headers | Requires explicit packet/ordering-table descriptors; raw differences remain counted |
| Model arena and cloned skeleton data | Relocated objects/references in simulation-owned buffers, including integer-encoded links | Dynamic object/field reference audit incomplete; no blanket address-range rewrite permitted |
| Disc drive, effect pool and remaining fighter fields | Mixed native references, union/record contents and numeric state | Per-field classification remains unresolved; no assumption that these differences are harmless |
| `gBuildTimestamp`, labels, subtitles, memory-card strings | Declared native data references; many targets are unnamed read-only literals | Stable literal/reference identities and value equivalence not yet fully verified |
| `GPU_printf` | Host runtime function reference stored in a simulation region | Requires explicit service-function identity; not silently excluded |
| Translated assembly `R` arrays and scratchpad | Mixed ordinary numeric values and native references carried by emulated registers | Semantic reference provenance remains unresolved; numerical address candidates are not normalized |
| `gArenaPeakBytes` | Address-dependent statistic: source subtracts a native arena address from an archive-end address; references are reset/self-update only | Existing simcheck also identifies it as noise. This investigation records it; no production checksum exclusion has been added |
| Compiler-scalarized locals and absent symbols | Layout/metadata differences, not proven dead state | Full semantic coverage remains unresolved |
| COFF save-state markers and region gaps | Linker bookkeeping/alignment candidates | Must distinguish exact constant markers/padding from missing simulation objects |
| VRAM and native execution stack | Existing hash exclusions; snapshots still preserve them | Gameplay relevance audit remains open; no new exclusion added |

The RAM candidate breakdown is retained in `ram-investigation.json`: at field 1000, 150 links target
`sArenaLayout` and 99 target `db`; at 1700, 240 target `sArenaLayout` and 179 target `db`. All resolve to
matching offsets with matching high-byte packet lengths. This read-only diagnosis does not alter a dump,
remove differences from its report or prove that arbitrary address-shaped integers are references.

## Confirmed controller initialization defect

Pinned `src/pad.c`, `PollControllers()`, declares `PadInputFrame input` without initialization. The
non-Japanese digital/disconnected paths do not write its analog arrays, but the function later copies
all eight analog bytes into `gPadState`. The captured differences are in these declared numeric input
bytes, so pointer normalization cannot legitimately conceal them. Identical combat timing so far does
not establish that these values can never affect gameplay or later state.

The port now builds a generated copy with exactly `PadInputFrame input = {0};`. The helper validates the
normalized original source SHA-256 `fea9b376540aa209ca22577158fc553d0d6ebdd634a293bc8e0feffba1ea5d2c`
and refuses unknown source. The original checkout/pin remains untouched, translation-unit order is
retained and no game compiler flag changes. This narrow build-copy fix can be removed if a later reviewed
pinned decompilation incorporates it.

A native x86_64 regression compiles the actual pinned polling function with test-only poisoned automatic
storage: the original copies undefined analog bytes, the patched function defines them. Digital and
disconnected type/connection/button results and the early-subtick return are also checked. These test
compiler options are not applied to the game. No disc or full game execution is needed for that test.

`SIM_REVISION` is raised to 9 because this intentionally changes simulation input state. The existing
starting-hash revision mixing remains effective; it is not bypassed. Matchmaking OS separation, native
snapshots, input packets and checksum algorithms remain unchanged. The updated i686 Linux game compiles;
Windows compilation and both runtime captures after the fix remain unverified.

## Next gate

Rebuild both diagnostic games and rerun the offline comparison. Confirm the undefined controller bytes
are now equal, then continue classifying all remaining differences and filling metadata coverage. Do not
implement a permissive canonical checksum or remove platform separation to force a pass. Longer gameplay,
more settings/characters/stages, native Windows execution, live/snapshot canonical agreement and direct
rollback crossplay remain subsequent gates.
