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

## Post-fix capture: controller correction verified

Capture `build/crossplay/simulation-myw4qabi` was executed by the user from `b3ea59e`, simulation revision 9.
Linux image SHA-256: `ee2821244d40bdd6dba36f0fa0ed10f4e98d367da4fa7ce31247fd8bd47b850f`.
Windows image SHA-256: `503f6504ae9cab1f710d53d7f9c700572f615bf2a9519b851527d6ed026b24cb`.
The exact images/debug files are archived with the capture. Windows execution is still under Wine.

`gPadState` is byte-identical at all nine captured fields. `gFighters` has no residual differences after
known typed-reference comparison; this is not a claim that its native pointer bytes are identical.
All 35 state-machine transitions remain at the same fields, also matching the pre-fix transition log.
MMIO remains identical at every sample. The same PSX RAM difference counts remain at fields 1000/1700.
Thus the confirmed input-state defect is corrected in this run, while the wider determinism gate remains open.

### Corrected diagnostic coverage

The PDB reader now reads function-local static data in module symbol streams, qualifies it by source and
function scope, and accepts six-digit record offsets without leading whitespace. CodeView volatile-type
modifiers are resolved to their referents. These changes recovered 11 additional matching simulation
objects: comparisons now match 1214 objects, with 51 Linux-only and 4 Windows-only identities still
unresolved. Windows BSS uncovered bytes decreased from 21012 to 4510. No state bytes were excluded to
obtain this coverage improvement.

Analysis `analysis-2nmmla93` also found 55 typed data-reference slots per sample whose targets contain
equal NUL-terminated bytes in non-writable, non-executable image mappings. These are evidence for literal
representation differences. Their reference identities remain unverified, the original differences
remain counted, and the reports remain incomplete. Writable data and executable mappings are not used
as literal evidence. No string contents or game data are uploaded.

Use `python3 tools/simcheck_crossplay.py --analyse-existing build/crossplay/simulation-myw4qabi` to
reanalyse retained data without either game or the original disc. Each analysis writes a fresh directory,
verifies archived image/debug hashes, and records snapshot/tool hashes plus frozen diagnostic Python
sources. Old capture results are preserved. Tool errors and incomplete analysis exit nonzero, including
exceptions after successful collection. No absence-of-output pass is accepted.

### Remaining word-level evidence

The local `word-candidate-investigation.json` records a read-only classification of field 6000. Apart
from the literal evidence above, differing words in the model arena, packet buffers, geometry records,
disc drive and scratchpad mostly resolve to corresponding data objects/offsets or packed GPU-link
candidates. These are not production reference descriptors and are not automatically normalized.

The remaining effect-pool word at byte 64 is slot 1's `VECTOR.pos.pad` (44-byte slots, offset 20 within
the slot). Both slots are free in this snapshot, and the source documents this vector word as unused.
That supports a dead/padding-state classification for this observation. It does not authorize dropping
all free-slot contents or all padding without auditing later allocation and reads.

The translated GTE `R[7]` (a3) differs between a native function-code value and a synthetic return ID.
The translator's C wrappers take ten words even when a source prototype supplies fewer; its `Enter`
copies four argument words to a0-a3. A leftover/unspecified argument is a plausible explanation, but
register liveness and callback ABI effects have not been fully proved. `GPU_printf` is a host-runtime
function reference, and `gArenaPeakBytes` is the previously identified address-dependent statistic.
No new gameplay outcome divergence has been established from these observations.

### Next diagnostic: translated-call liveness

`DOJO_ASM_DIAGNOSTICS` is a CMake option defaulting OFF. Diagnostic build preparation enables it for
both games. Each generated translation unit then maintains a volatile `sContextDepth` around `Enter`,
including nested calls. Its value is in the existing native simulation region and is read from the
saved snapshot by the diagnostic tool, not sampled from current live state. Native snapshot APIs,
register values, transport and production checksum logic are unchanged. Normal builds omit the counter.

A real native generated-code fixture checks depths 1/2 during nested calls, restoration to zero,
unchanged return values, and absence of the counter when diagnostics are disabled. The actual game has
not yet supplied runtime depth observations. Counter value zero would establish that a register bank
has returned at that sampled boundary; it would not alone prove every register dead or justify omitting
it from canonical state.

The next capture also adds fields 2500, 3950 and 5400 to sample the observed post-bout phases explicitly.
JSON reports include saved game state/winner observations and translated context depths. Rebuild both
diagnostic games before collecting those samples. The generated assembly translation units will rebuild;
this may take several minutes. No public crossplay pool, canonical hash or permissive comparison has
been enabled.

## Active-call capture: boundaries and bout outcomes verified

The user executed `simulation-ltulmclp` from `2a7952b`, revision 9, with translated-call diagnostics enabled.
Linux image: `49061c9b24fe6ac6a4d8f14859931883ea4ebdf9f43a62500fb074e5fa11fdfb`.
Windows-under-Wine image: `e43c151184cb7193b7cdb5a807cdc242940dfab299e1d622385a0b88e77145fa`.
All three translation units have saved context depth zero at all 12 boundaries on both clients.
This establishes that no translated `Enter` call is suspended at those sampled boundaries. It does not
prove all registers dead, determine every future read-before-write, or authorize a register exclusion.

Game state and winner agree at each sample. In particular, field 2500 is state 20/winner 1, field 3950 is
state 18/winner 1, and field 5400 is state 18/winner 0. Thus actual post-bout outcomes, not just idle
selection screens, agree in this sequence. All reports remain incomplete: 1217 common objects are
compared, with remaining representation/type/coverage issues and 33–43 differing objects by field.
The two menu/loading RAM differences and otherwise equal MMIO/RAM observations persist.

## Preserving diagnostic object storage

The next investigation build enables `DOJO_STATE_ANCHORS` (default OFF for normal builds). The helper
uses the exact pinned compiler command from `compile_commands.json` to discover file-scope definitions
through Clang's AST. It keeps the target, defines, includes, language mode and optimization options;
only object/dependency output flags are replaced with AST-only arguments. No host compiler substitutes
for the game's compiler. On Windows, command-line parsing uses `CommandLineToArgvW`.

Generated wrappers include the original source and append a separate const table of source-qualified
identity, address and `sizeof` entries. Publishing those addresses keeps their declared storage observable
to the compiler and prevents scalar replacement. The original source/pin is untouched. Tables are outside
the simulation data/bss pragmas. They neither normalize state nor implement a production hash schema.
Only ordinary linked library units contribute; the diagnostic mechanism does not force unused archive
units into the game. Function-local statics and TLS are explicitly reported as unsupported by this pass.
Unchanged wrapper content is published without touching its mtime, avoiding unnecessary recompilation.

A Clang IR fixture demonstrates the reason for this approach: the original `static int` becomes an
`i1` boolean under O2, while its anchored version retains declared `i32` storage under the same options.
An i686 GNU-Windows PE/PDB fixture verifies exact size and source identity for an included-source wrapper.
These are fixture tests, not a native Windows game run.

The actual anchored Linux diagnostic game compiles and links, image SHA-256
`82fc083d5718cea366774cd9c3b4b86e15db3a812ffdd54abc9bcd7613f45b5e`.
Generation reports 187 translation units, 1354 file-scope definitions and 13 unsupported declarations.
184 anchor tables are retained in the final image; none is within the hashed native data/bss runs.
The three unused library units remain unlinked. The highest data end is `0x00da7e98`, within the existing
24-bit image-address constraint. ELF metadata now identifies `sUnrReady` as four bytes, `sSt` as 60 bytes,
`gDefaultSelection` as 16 bytes and `gSelectCharIndex` as 12 bytes, with supported type information.
This is compiler/storage verification; paired runtime equivalence after anchoring is not yet tested.

Pinned Zig 0.14.1 emits a valid AST and then reports `FileNotFound` looking for the intentionally absent
object from a syntax-only command. The generator handles only that exact driver diagnostic after JSON
validation. Real Clang source/include/type errors and other failures are rejected. The actual object
compilation/link still must succeed; no compiler change or general error suppression is used.

The local suite passes 97 tests without skips (`/tmp/dojo-crossplay-anchors-tests.txt`). Windows game
compilation and the next paired runtime capture with anchors remain unverified. Canonical serialization,
complete semantic coverage, register liveness proofs and cross-platform networking remain future gates;
public matchmaking is still separated.

### Anchored paired capture: simulation-1xki_v3_

The user executed both anchored diagnostic builds and collected all 12 requested
boundaries through field 6000. This is Windows under Wine, not native Windows OS
validation. Relative to simulation-ltulmclp, common objects increased from 1217
to 1317; unmatched objects decreased from 51 Linux / 4 Windows to 1 / 2.
Metadata warnings decreased from 133 to 84. Uncovered data+BSS totals decreased
from 3464 / 4563 bytes to 3406 / 3759 bytes. Coverage remains incomplete.
The remaining unmatched identities are `ssstart.c::_SsSeqCalledTbyT_1per2.odd`
and Windows `dojo/src/savestate.c::sBssBegin` / `sDataBegin`.

At fields 2500, 3950 and 5400 both builds observe the same post-bout states and
winner sides (1, 1, 0). These sampled observations support equivalent outcomes
for this script; they do not prove full determinism. At field 6000, 43 of 1317
common objects still differ after currently supported typed-reference comparison.
The largest are `db`, `sArenaLayout` and `gCdFileNames`. There are 792 unresolved
typed references at that boundary; the increase from 635 accompanies expanded
object visibility and must not be interpreted as 157 newly introduced bugs.
RAM and MMIO are byte-identical at field 6000. Pointer-bearing structures,
packed GPU links, unnamed literals and uncovered storage still require auditing.

The collector now prints comparison counts, uncovered bytes, unresolved typed
references, metadata warnings, raw-region differences, gameplay observations and
largest differing objects for each boundary. Existing captures can be analysed
with `--analyse-existing`; another game run is unnecessary for reporting changes.

### Next audit targets from the anchored capture

Inspection of all 12 retained JSON reports finds 192 typed reference slots in
26 differing objects whose targets are identical NUL-terminated read-only bytes
in both executable images. This includes all 137 `gCdFileNames` references,
character labels, memory-card strings, subtitles and the build timestamp.
This is positive evidence of representation differences, not 26 demonstrated
simulation bugs. It is not yet a stable reference identity: equal bytes alone do
not establish object identity, and these differences remain counted.

The next implementation work is therefore ordered as follows:

1. Bind immutable literal references to verified source/owner identities; test
   duplicate strings and interior references before any production normalization.
2. Complete type diagnostics for unions/bitfields in fighter, arena, effect and
   CD structures. An active union member must be selected from its semantics;
   interpreting every union alternative as pointers is unsafe.
3. Audit packed GPU links using the packet definition and ownership, retaining
   packet lengths and ordinary numeric words. Address-shaped words remain
   candidates until their field meaning is established.
4. Trace remaining translated registers, effect padding, host callbacks and
   address-dependent statistics to reads/writes. Classify actual gameplay
   divergence separately from dead or host-only storage.
5. Account for remaining unmatched objects and region gaps. Only then implement
   and test complete live/snapshot canonical hashing, followed by new paired
   runtime comparisons and private rollback tests.

None of this requires recollecting the current script merely to inspect existing
bytes. A new run is warranted after a substantive simulation or diagnostic build
change, or to extend gameplay coverage. Matchmaking separation and current
verification remain in force throughout this investigation.

### Offline numeric-type coverage repair

Reanalysis `simulation-1xki_v3_/analysis-dj7tuafk` uses the same archived
executables and snapshots, with no game execution. ELF/DWARF and PE/PDB readers
now understand numeric bitfields, numeric-only unions and enum carriers. PDB
nested type declarations no longer count as unidentified instance storage.
Pointer-bearing unions still require an explicit active-member rule. Numeric
bitfields, including GPU `addr:24`, remain numeric bytes; this change does not
normalize GPU links, discard padding or alter a game checksum.

All 12 boundaries were reanalysed. Scoped metadata warnings fell from 84 to 31;
27 common objects now have complete supported pointer layouts on both sides,
including `gEffectPool`, `sArenaLayout`, link packets and graphics meshes.
At field 6000, the 43 differing objects, 792 unresolved typed references and
3406/3759 uncovered-byte totals remain unchanged. This repairs diagnostic type
coverage rather than claiming additional simulation equivalence.

Tracing incomplete DWARF layouts identifies `CdDrive`, `AiStateScratch` and the
anonymous scene-node `param` union as remaining semantic union blockers.
The controller scratch union can hold either AI integers or a script pointer;
it must not be interpreted as pointers for every AI state. The CD union switches
between streaming and movie records. Their actual source uses need an explicit
audit before generating canonical descriptors.

Every uncovered range in both initialized data and BSS contains only zero bytes
at field 6000. That observation is limited to this boundary and does not justify
excluding those ranges from canonical coverage.

Regression fixtures compile real i686 ELF/DWARF and PE/PDB without disc assets.
They cover numeric unions, pointer/numeric union rejection, numeric bitfields
adjacent to native pointers, nested declarations, enums and malformed bitfield
bounds. The numeric bitfield test proves address-shaped packed words still
differ while its adjacent proven pointer can compare by stable object identity.

### Exact union-site diagnostics

See [the union audit](crossplay-union-audit.md) for source findings and the
constraints on future semantic rules. Reanalysis
`simulation-1xki_v3_/analysis-jq97yi83` aligns 593 ambiguous union sites on both
platforms at every sampled boundary. Five sites differ at field 500 and 18 at
each remaining boundary. Every differing site has at least one complete typed
alternative that explains all differing bytes as equivalent bounded references.
These alternatives remain conditional evidence: no active member is selected,
no raw differences are suppressed, and canonical verification remains blocked.
The AI scratch bytes agree in this run; broader AI paths remain untested.

Source review found that skeleton clones can carry a cloth render type while
`param` still holds their clone source, and movie preparation deliberately sets
stream state to idle after overwriting movie fields. A generic render-type or
stream-idle discriminator would therefore be insufficient. These are concrete
constraints on canonicalization rather than reasons to weaken verification.

### Reviewed GPU tag descriptors

The offline comparison now has an explicit GPU diagnostic schema (revision 1),
separate from native pointer slots. It recognizes the reviewed i686 packet
records in `sdk/include/libgpu.h` by record/typedef name, exact size and tag
member layout. It also recognizes `DisplayBuffer.ot` by its exact reviewed
container size, field offset, array extent and element width. Descriptors retain
source rule IDs and exact member/array paths; both platforms must agree on them.
Typedef synonyms declared together in the SDK share an explicit rule identity.
Arbitrary numeric arrays, opaque arena bytes and ambiguous union alternatives
are not traversed looking for address-shaped integers.

Only the low 24 bits of declared tag words are compared as references. Packet
lengths remain numeric. The `0xffffff` terminal has a distinct token; links below
2 MB identify fixed emulated RAM offsets (including zero, which is not a native
null pointer in `DrawOTag`). Other links must resolve to an unambiguous bounded
stable data object and byte offset. Unaligned or unknown targets and differing
platform descriptors keep analysis incomplete. These offline descriptors are
not release metadata and have not been integrated into native synchronization.

Reanalysis `simulation-1xki_v3_/analysis-qs6lvmzo` identifies the same 8909
reviewed tag slots on both platforms at all 12 boundaries, with no unknown GPU
references or descriptor mismatches. At field 6000, 8422 relocated links compare
by equivalent identities, reducing differing common objects from 43 to 36.
All display-buffer differences (24606 bytes at this boundary) are explained by
ordering-table links. Declared face, fog, backdrop, fade and weapon-trail packet
tags also compare successfully. Numeric packet payload remains compared.

Opaque arena storage, RAM packet links at fields 1000/1700, integer-encoded
references, literal identities, semantic union rules, unused state and uncovered
regions remain unresolved. Their bytes are not removed by this change.
The analysis still exits 2 and does not establish canonical or multiplayer
verification. The archived report predates the extra explicit schema-number
label; its frozen source and rule IDs record the same comparison algorithm.

Real i686 ELF and PE fixtures compile the actual SDK GPU header without disc
assets and check every reviewed packet size/tag, nested array paths and typedef
aliases. Counterexamples verify that different packet lengths, targets, offsets,
unknown targets, mismatched descriptors and numeric payload remain detectable.

### Compiler-derived complete literal objects

[Literal metadata documentation](crossplay-literal-metadata.md) records the
schema, validation, reproduction commands and limits. This replaces C-string
content evidence with explicit compiler-sized initializer anchors. Some subtitle
literals contain meaningful bytes after embedded NULs; all those bytes must be
verified, not truncated at the first zero.

Recorded diagnostic AST commands for five pinned-source translation units
identify 192 initializers in 26 common objects. Both archived executable images
validate their complete bytes, exact object sizes and proven pointer slots.
Their 170 overlapping-storage components have matching owner/relative-offset
identities. Equal contents at separate objects remain separate identities, and
changed duplicate/suffix pooling is detected rather than discarded.

Analysis `simulation-1xki_v3_/analysis-u3zjxv1o` uses image-bound manifests in
`literals-fepu73se`. All 192 references compare by stable identity at all 12
boundaries. At field 6000, differing objects decrease **36 -> 10**, and unresolved
typed-reference slots decrease **792 -> 600**. No game rerun or native checksum
change was made. Uncovered bytes, unmatched objects, remaining semantic union
rules, opaque arena/RAM reference coverage and register liveness remain blockers.

### Direct register-dependency experiment

[Register liveness documentation](crossplay-register-liveness.md) describes a
new, explicit falsification experiment. The existing entry bridge overwrites
R4-R7 before each Run, but that observation alone does not prove that every
other bank value is dead. A diagnostic-only hook now supports observing calls
or perturbing dormant R1-R28/R30 and HI/LO before outer entries, with SP/RA and
nested contexts preserved. Configuration is outside simulation storage.

Two unchanged same-build controls must match before a seeded third run. The
oracle compares all five saved regions, including VRAM, at equal emulated fields;
only candidate register bytes at mutually quiescent boundaries are masked.
Runtime counters and combat/bout progression are mandatory evidence. The probe
and oracle catch deliberately introduced dependencies in asset-free fixtures.
No production register exclusions or hash changes are implemented.

The Linux diagnostic game was rebuilt and its metadata verified. Actual i686
execution is still denied by this sandbox, confirmed with a harmless exit
fixture (SIGSYS). The three-run game experiment remains pending local execution;
it is not a substitute for canonical verification or Windows/Linux multiplayer.


### Linux host register experiment completed

Capture `register-probe-ncvzuvpj` passed both unchanged controls and the seeded
run through field 6000. All 12 checkpoints matched outside explicitly perturbed
quiescent register bytes after independently verifying each process's `printf`
binding. VRAM remained included. Rendering and geometry outer calls were
perturbed 691,722 and 743,339 times respectively; snapshot register bytes actually
changed. Combat and bout progression were confirmed. The decoder was not called.
See [the recorded result](crossplay-register-liveness.md#recorded-linux-host-result).

This supersedes the pending-host-execution status above. It strengthens the
sampled dormant-register explanation for two differing register-bank objects;
it does not remove those objects from production checksums, prove the bridge
ABI safe, resolve remaining arena/union data, or establish cross-platform play.

### Current-archive model-table references

[The model-table audit](crossplay-model-tables.md) traces declared mesh-pointer
arrays through their relocated headers and owning archive allocations. Nonzero
counts alone are unsafe: retained stale slots point into reused storage. Only
roots matching the reviewed loader's current archive header and allocation
produce offline comparison descriptors. Stage-extra and other unreviewed slots
remain unchanged, even when a plausible table header exists.

Analysis `simulation-1xki_v3_/analysis-ce6l8fpc` compares 50–326 such relocated
references by target identity at each checkpoint, with no unknown descriptor
targets. Arena differences decrease 987 -> 60 bytes at field 500 and
15780 -> 14802 at field 6000. All 12 reports remain incomplete; the final field
still has ten differing common objects. Runtime checksums, snapshots and
matchmaking remain unchanged.

### Current GPU-chain references

[The current-chain audit](crossplay-gpu-chain.md) follows the complete current
ordering table using `DrawOTag()` semantics and validates matching bounded,
acyclic packet topology on both sides. New tag descriptors are restricted to
reviewed typed tags or the verified used portion of the current packet buffer.
Reachability alone does not authorize normalization of RAM, mesh data or unused
buffer tails. Packet length and numeric payload remain compared.

Analysis `simulation-1xki_v3_/analysis-qqqvfxyq` has matching complete chains at
all 12 checkpoints. At field 6000, 598 additional relocated arena tags compare
by identity, decreasing unexplained arena bytes **14802 -> 13008**. At field 500,
the change is **60 -> 45**. RAM differences at fields 1000/1700 remain untouched.
All reports still exit 2 with incomplete coverage, and the final field still
has ten differing objects. No native Windows or mixed-platform network pass.

### Source-owned fighter unions

The [union ownership audit](crossplay-union-audit.md#reviewed-fighter-ownership-rules)
now supports 162 explicit pointer fields in the clone and fighter skeleton
arrays. The rule uses source ownership and complete executable-bound member
metadata, not render type or address-shaped values. Numeric fade/other scene
owners remain unselected, and unknown or changed references remain detectable.

Analysis `simulation-1xki_v3_/analysis-6k_1qyz5` finds zero remaining byte
differences in both skeleton objects across all 12 checkpoints. At field 6000,
33 clone-array bytes and 18 fighter-array bytes resolve as equivalent references;
differing common objects decrease **10 -> 8**. The remaining objects are
`GPU_printf`, both translated register banks, `gEffectPool`, `gArenaPeakBytes`,
`sArenaLayout`, `gCdDrive` and `g_psxScratch`.

Remaining metadata/coverage gaps and RAM differences are additional blockers;
eight objects is not a count of eight confirmed simulation bugs. All reports
remain incomplete, and production checksum semantics are unchanged.
