# Offline union audit

Status: offline comparison now selects 162 source-owned fields in the two
reviewed fighter arrays described below. Other union sites remain conditional
observations. Native snapshots, runtime hashes, online compatibility and
matchmaking pools are unchanged.

## Reproduce

Use the two-client capture retained by `simcheck_crossplay.py`:

```sh
python3 tools/simcheck_crossplay.py --analyse-existing /path/to/capture
```

Each `field-*.json` now includes `union_observations`. These contain the exact
object identity, array/member path, native byte offset and width, saved bytes,
nearby scalar controls, and candidate pointer targets for each alternative.
All offsets and array dimensions come from the debug metadata bound to each
archived executable. No nearest-symbol size or address-range guessing is used.

`equivalent_under_alternatives` is conditional evidence: interpreting the union
as that alternative accounts for every differing byte with proven typed pointer
slots resolving to identical object/offset pairs. Shorter members cannot hide
the rest of the union. Unknown targets, different targets and remaining numeric
bytes prevent this result. `active_member_verified` remains false and existing
raw difference counts do not change.

That paragraph describes the original conditional-only observation. The later
ownership rules below explicitly identify their selected members and do affect
the offline byte comparison for those fields alone.

## Source investigation

Reviewed decompilation: `c3d0315b1a79cd06211ed2fe84f0d910ed12d334`.

| Storage | Source evidence | Constraint on a future rule |
| --- | --- | --- |
| `gSkeletonCloneParts[*][*].param` | `fighter_skeleton.c`, `ApplyPosePartOverrides` and `AttachSingleWeaponClone`, copy an entire joint, then assign `cloneSource`; the list ends with a null `cloneSource`. `fighter_pose.c` and `stage_light.c` read that list. | Ownership matters. A clone can retain a cloth render type while `param` still holds its clone source. Render type alone cannot select the union. |
| Fighter skeleton `param` | `fighter_pose.c`, `UpdateAndEnqueueFighterPose`, writes the skin matrix table through a cast to `joints->param`, then sets `SCENE_NODE_SKINNED`. | Include writes through casts, not just textual `.skinMatrices` accesses. Distinguish skeleton nodes from clone nodes. |
| Scene node `clothWorkOrFade` | `fighter_cloth.c` initializes and advances `clothWork`; `cuttable_prop.c` instead reads/writes `propFade`. | A pointer rule requires the node's ownership and use. Numeric fade values remain numeric. Copied nodes and dormant values also require accounting. |
| Shadow nodes `param` | `fighter_skeleton.c` initializes and updates `shadowFloorY`. | A value that resembles a native address must still be treated as a numeric floor height. |
| Cuttable, attached and stage nodes `param` | `cuttable_prop.c` uses frame indices; `attached_part.c` uses active/kind bytes; `stage_cull.c` uses `queued`. | Preserve numeric values and unused bytes until each byte's role is established. |
| `gFighters[*].aiScratch` | `fighter_ai.c` uses sprint coordinates/counters, blade-lock counters, flank counters and evade choices. `SelectAiCrouchedAttackScript` writes a script pointer and passes the local variable onward. | The pointer member has no named C read. This is not permission to interpret every AI scratch word as a pointer or discard the union. Audit transitions and all consumers before choosing a representation. |
| `gCdDrive` | `cd.c` uses `CdStream`; `movie.c`, `PrepareMoviePlayback`, writes `movieId` and `file`, then sets `stream.state = CD_STREAM_IDLE`. | Stream-idle is not a sufficient movie/stream discriminator. Old stream bytes can remain after movie preparation. Selecting only the currently active shorter member could discard stored state. |

The reviewed `SceneNode` has **two** pointer/numeric unions (`param` and
`clothWorkOrFade`), in addition to its numeric-only `clothSlotOrHeading` union.

## Captured evidence

The anchored `simulation-1xki_v3_` capture contains 12 matching emulated field
boundaries through field 6000, comparing Linux with Windows under Wine.
The union diagnostics align 593 ambiguous union sites on each side, including
multidimensional arrays. Native Windows OS execution remains untested.

At field 500, five sites differ: four clone-source fields and the CD record.
At later sampled fields, 18 sites differ: six clone-source fields, two skeleton
skin-matrix fields, nine cloth-work fields and the CD record. Their candidate
reference targets have matching stable object identities and byte offsets.
This supports the source interpretation but does not establish general active
member rules, canonical coverage or multiplayer determinism.

The AI scratch union's stored bytes agree in this capture. This scripted run
therefore does not validate its alternative meanings across CPU AI states.
Broader AI, movie transitions, scene ownership and dormant-state coverage remain
required before production canonicalization.

## Reviewed fighter ownership rules

`tools/state_scene_ownership.py` adds explicit rules for these exact objects:

| Owner | Fields selected | Member |
| --- | --- | --- |
| `fighter_skeleton.c::gSkeletonCloneParts[3][20]` | Every `param` | `cloneSource` |
| Same clone array | Every `clothWorkOrFade` | `clothWork` |
| `fighter_pose.c::gFighterSkeletons[2][20]` | Every `clothWorkOrFade` | `clothWork` |
| Same fighter array | `param` at node 1 of each row | `skinMatrices` |

Ownership, not `renderType`, supplies the interpretation. Clone construction
copies a joint and immediately replaces `param` with `cloneSource`; terminators
write null. Retained entries beyond the terminator retain earlier references.
The clone consumers in `fighter_pose.c` and `stage_light.c` use that same member.
The mesh-to-node lookup also exposes clones to cloth initialization, which
writes `clothWork` and changes the render type without changing clone ownership.

The cloth writers in `fighter_cloth.c` initialize and relocate pointers. The
numeric `propFade` writers instead operate on the distinct `gCuttableProps`
array. Reviewed assembly accesses in `render.s` and `cuttable_fade.s` read these
fields; they do not supply another writer. The fighter skin-matrix write occurs
through a cast to `joints->param`, where `joints` is node 1, **not** the separate
root at node 0. Other fighter `param` fields remain unselected.

Each rule requires the exact reviewed object size (132-byte nodes), complete
array/member paths, exact union offsets and width, and a complete four-byte
data-pointer alternative from executable-bound debug metadata. A changed owner,
missing site, altered layout, short member, wrong pointer kind or conflicting
existing descriptor supplies no rule. These are rules for the pinned source
revision; changed writers require renewed review. The entire object is not
marked fully typed, and other coverage warnings remain.

After member selection, the ordinary reference comparator still checks object
identity and byte offset. Changed/unknown targets remain differences or
incomplete diagnostics. Proven data references into the fixed 2 MiB emulated
RAM map use `psx-ram + offset`; function pointers and numeric values do not gain
that interpretation. RAM contents remain compared separately. The one-past-end
address is not guessed as an in-region reference.

### Recorded result

Capture `simulation-1xki_v3_`, analysis `analysis-6k_1qyz5`, has 162 selected
fields at all 12 checkpoints. Both skeleton objects have **zero remaining byte
differences** at every checkpoint under these source rules. At field 6000, the
clone array's 33 differing bytes and fighter array's 18 differing bytes resolve
to equivalent references. Differing common objects decrease **10 -> 8**.
Frozen tools and recorded snapshot hashes were checked after reanalysis.

All reports still return incomplete (exit 2). The CD union, other scene owners,
AI scratch alternatives, missing metadata and the rest of the state audit remain
unresolved. No production checksum or cross-platform multiplayer pass follows.

170 regression tests passed (`/tmp/dojo-scene-ownership-tests.log`). New fixtures
test cloth-rendered clones, incorrect owners/layouts/branch widths, missing
metadata, unknown and changed targets, pointer offsets, first-joint versus root
selection, retained numeric lookalikes and fixed-RAM reference bounds. Neither
live state nor native snapshots are modified. No new game execution was needed.
