# Model-table reference audit

This is offline Windows/Linux comparison work for the pinned decompilation
revision `c3d0315b1a79cd06211ed2fe84f0d910ed12d334`. It does not implement a
runtime canonical checksum or enable matchmaking crossplay.

## Source rules and stale storage

`include/model_table.h` declares 20 mesh-table roots and 20 unsigned-short counts.
`src/model_table.c`, `RegisterModelTable()`, stores a relocated header word before
each pointer array: exactly `0x8000 | count`. `RelocateModelTable()` relocates the
root and every mesh pointer. `ClearModelSlotCounts()` clears counts but retains
roots. More importantly, `src/model_arena.c`, `ResetModelArena()`, invalidates
allocation groups without clearing every model-table count. A nonzero count
therefore does not establish that the old table still occupies that address.

`tools/state_model_tables.py` reads only these declared roots. It requires exact
typed metadata for the 80-byte pointer array and 40-byte count array. It bounds
the complete header and pointer array inside the exact `sArenaLayout` object or
the fixed 2 MiB emulated RAM region. Misaligned roots, invalid counts, header
mismatches and unbounded storage are reported without following entries.
Even a matching header alone provides only conditional observations.

## Archive-supported descriptors

The reviewed loaders give a stronger check for these slots:

| Model slots | Owning allocation group | Archive header word locating the table |
| --- | --- | --- |
| 4, 6 | Player 1 character | 1, 3 |
| 5, 7 | Player 2 character | 1, 3 |
| 8 | Player 1 weapon | 1 |
| 9 | Player 2 weapon | 1 |
| 10 | Stage | 1 |

These rules come from `LoadCharacterArchive()`, `LoadWeaponArchive()`, and
`LoadStageArchive()`, with corresponding moves in `RelocateArenaGroup()`.
Descriptors additionally require exact allocation metadata, an active group,
a valid allocation index, bounded allocation storage, and a root matching the
current archive's explicit relative offset plus the four-byte table header.
Unloaded/invalidated groups are rejected.

Paired descriptors must agree on the table's storage identity/offset, count,
group, allocation index, resource identity and archive offset. Each descriptor
names one pointer-array element. The comparison confirms its raw word matches
the saved snapshot before comparing its target identity. Unknown targets remain
incomplete, changed targets/offsets remain differences, and ordinary numeric
values elsewhere remain untouched. Aliases or one-past-end targets are not
guessed. Snapshot files and live simulation state are never modified.

Slot 11 has stage-specific construction (including cuttable-prop cases) and is
not covered by these descriptors. Other slots, stale tables and header-only
observations remain raw differences. Mesh stream contents and GPU packet tags
inside them are not interpreted by this module. These are explicit rules for
the reviewed source revision, not a generic memory-format detector; changes to
the loaders require renewed review and a diagnostic schema update.

## Retained Windows/Linux evidence

Capture: `build/crossplay/simulation-1xki_v3_` (Linux and Windows under Wine).
Final analysis: `analysis-ce6l8fpc`, with frozen tools, archived executable/debug
identities, compiler-literal manifests and snapshot hashes. This reuses existing
field-boundary snapshots; no game, disc or matchmaking service is accessed.

| Field | Archive-supported relocated references | Arena differing bytes before | After |
| --- | ---: | ---: | ---: |
| 500 | 309 | 987 | 60 |
| 1000 | 50 | 10737 | 10587 |
| 1700 | 50 | 13676 | 13526 |
| 2200 | 326 | 14703 | 13725 |
| 2500 | 326 | 15516 | 14538 |
| 2800 | 326 | 15495 | 14517 |
| 3400 | 326 | 15678 | 14700 |
| 3950 | 326 | 15612 | 14634 |
| 4200 | 326 | 15702 | 14724 |
| 5000 | 326 | 15633 | 14655 |
| 5400 | 326 | 15723 | 14745 |
| 6000 | 326 | 15780 | 14802 |

All emitted descriptor targets agree, with zero unknown descriptor targets.
At field 6000, structural inspection finds 336 matching references, but only
326 have the reviewed current-archive relation on both sides. The other ten
are not normalized. Stale slots 16–19 have nonzero counts but incompatible
headers; blindly following their arrays would be incorrect.

All 12 reports still return **incomplete**. Field 6000 still has ten differing
common objects. The substantial remaining arena differences, RAM packet links,
unresolved unions, coverage gaps and other state are still blockers. Do not
interpret these results as a completed determinism gate.

Reproduce without running either game:

```sh
python3 tools/simcheck_crossplay.py \
  --analyse-existing build/crossplay/simulation-1xki_v3_ \
  --literal-metadata build/crossplay/simulation-1xki_v3_/literals-fepu73se
```

The command creates a fresh `analysis-*` directory and currently exits 2 because
coverage remains incomplete. Do not overwrite earlier reports.

## Regression evidence

158 tests passed (`/tmp/dojo-model-table-tests.log`). New asset-free fixtures
cover relocation independence, changed/unknown targets, numeric lookalikes,
stale headers, zero counts, alignment/bounds, missing or incompatible metadata,
fixed-address RAM, changed allocation/resource identity and archive offsets.
Header-only evidence cannot create descriptors. Comparison tests retain numeric
payload differences and reject descriptors for the wrong snapshot or bounds.

Separately, all four source references to static `gArenaPeakBytes` were reviewed:
its declaration, reset to zero, read into the local `peak` in
`UpdateArenaPeakUsage()`, and self-update there. No gameplay consumer was found
in the pinned source. Its host-address-dependent high-water value remains in
the raw comparison; no production exclusion is implemented.
