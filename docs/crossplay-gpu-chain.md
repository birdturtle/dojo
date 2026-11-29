# Current ordering-table chain audit

This is offline diagnostic work. It does not change runtime checksums, rollback
snapshots or matchmaking, and it does not establish crossplay determinism.

## Reviewed source path

In pinned decompilation revision
`c3d0315b1a79cd06211ed2fe84f0d910ed12d334`, `src/main.c` sets `gCurrentOt` to
the selected display buffer's ordering table before running the game-state
handler. The drawing root is its last entry. `src/scene.c` and the UI builders
select a packet buffer using that frame's bank. `src/model_arena.c` defines
`GetGpuPacketBuffer()` and `GetAuxGpuPacketBuffer()`.

The port's `src/libgpu.c`, `DrawOTag()`, interprets each tag as a high-byte word
count and a low-24-bit next link. `0xffffff` ends the chain. Links below 2 MiB
refer to RAM at `0x80000000 | link`; zero is therefore RAM offset zero, not null.
Other links use the native address directly. This is explicit reference
semantics, rather than an address-range guess applied to arbitrary integers.

## Conservative offline descriptors

`tools/state_gpu_chain.py` requires exact typed `gCurrentOt` metadata and the
entire reviewed 4101-entry ordering-table array from the existing GPU type
descriptors. An interior suffix or an unreviewed array cannot seed traversal.
Each packet's tag and full indicated payload must fit exact saved object bounds
or the fixed RAM region. Unknown/ambiguous/unsaved addresses, cycles, unaligned
links and excessive traversal invalidate the chain.

Both complete chains must have the same semantic root and node sequence,
including object identities, offsets and packet lengths, before any chain
descriptors are accepted. A valid prefix is insufficient. Traversal does not
parse payload words as pointers.

Reachability alone still does not establish storage ownership. A newly followed
tag supplies a comparison descriptor only when it is already a reviewed typed
GPU tag or belongs to the used portion of the current packet buffer. For the
latter, require:

- Exact reviewed `sArenaLayout` size and typed `gPacketCursor` metadata.
- A display-buffer bank identified by the complete ordering-table metadata.
- A cursor within that bank's reviewed main or auxiliary packet buffer.
- The tag and complete payload between that buffer's start and cursor.
- Eligibility on both sides of the paired chain.

Only the low three tag bytes are compared by target identity. The length byte
and all packet payload remain compared. No snapshot file, symbol inventory or
live state is mutated. Missing or incompatible current-chain metadata makes
the diagnostic incomplete when that state is present.

Unowned RAM, model mesh storage, inactive buffers and unused packet tails do not
gain descriptors merely because a chain reaches them. Their links can be
observed conditionally but their raw differences remain. This matters because
arena and RAM storage are reused for resource loading and other numeric data.
Broader coverage requires additional source ownership rules or verified typed
metadata, not a wider numerical address filter.

## Retained Windows/Linux results

Capture: `build/crossplay/simulation-1xki_v3_` (Linux and Windows under Wine).
Final analysis: `analysis-qqqvfxyq`. All 12 paired chains completed, terminated
and matched topology, with 4102–5621 nodes per chain. Frozen comparison sources
and all recorded snapshot hashes were checked afterward.

Relative to the archive-supported model-table analysis:

| Field | Additional relocated arena tags compared by identity | Arena differing bytes before | After |
| --- | ---: | ---: | ---: |
| 500 | 5 | 60 | 45 |
| 1000 | 330 | 10587 | 9597 |
| 1700 | 0 | 13526 | 13526 |
| 2200 | 399 | 13725 | 12528 |
| 2500 | 455 | 14538 | 13173 |
| 2800 | 491 | 14517 | 13044 |
| 3400 | 603 | 14700 | 12891 |
| 3950 | 412 | 14634 | 13398 |
| 4200 | 446 | 14724 | 13386 |
| 5000 | 613 | 14655 | 12816 |
| 5400 | 487 | 14745 | 13284 |
| 6000 | 598 | 14802 | 13008 |

RAM differences remain 747 bytes at field 1000 and 1257 at field 1700; they are
not normalized without additional ownership evidence. All reports still return
**incomplete** (exit 2), and field 6000 still has ten differing common objects.
This is progress in classifying representation differences, not proof that all
remaining differences are harmless.

Reproduce without launching either game:

```sh
python3 tools/simcheck_crossplay.py \
  --analyse-existing build/crossplay/simulation-1xki_v3_ \
  --literal-metadata build/crossplay/simulation-1xki_v3_/literals-fepu73se
```

166 tests passed (`/tmp/dojo-gpu-chain-tests.log`). New asset-free fixtures cover
relocated chains, numeric payload lookalikes, topology/length mismatches, cycles,
payload bounds, alignment, unknown targets, traversal limits, missing metadata,
interior roots, fixed RAM offset zero, unowned reachable storage, current-bank
selection, exact layout and cursor bounds. RAM integration tests retain both
unowned link differences and numeric payload differences. No disc, game execution
or matchmaking service was needed for this reanalysis.
