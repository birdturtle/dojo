# Offline union audit

Status: investigation only. No union alternative is selected by the runtime or
by the existing state comparison. Native snapshots, native hashes, online
compatibility and matchmaking pools are unchanged.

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
