# Compiler-derived literal references

This is offline diagnostic metadata. It does not enable crossplay or change the
native rollback state or synchronization checksum.

## Reproduce without rerunning either game

Retain the diagnostic build directory, its original source and toolchain, and a
two-client capture with archived executable/debug files and comparison reports.
Use the Linux diagnostic build's recorded compiler commands:

```sh
python3 tools/make_literal_manifest.py \
    --capture /path/to/capture \
    --build build/crossplay/linux-diagnostic
```

The tool prints a new `Literal metadata:` directory. Pass that printed path to
an analysis of the existing capture:

```sh
python3 tools/simcheck_crossplay.py \
    --analyse-existing /path/to/capture \
    --literal-metadata "/path/to/capture/literals-PRINTED_SUFFIX"
```

These commands work in fish and POSIX shells. Quote paths containing spaces.
The generator invokes the recorded compiler in syntax-only mode; it neither
executes nor rebuilds the game and does not require reading the original disc.
Comparison subsequently uses the archived metadata and images, with no source
or compiler access needed. Keep these local captures and generated game images
out of CI uploads and public artifacts.

## What is verified

The compiler AST identifies direct narrow string-literal initializers of scalar
`char *` objects and arrays of such pointers. Metadata records source-unit and
source-file hashes, semantic owner/array paths, pointer offsets, object sizes
and the compiler-sized complete byte sequence. Embedded NUL bytes do not stop
the extraction: subtitle literals can contain more text after their first NUL.

Generation checks the source against its diagnostic build stamp and validates
each initializer against both archived executable images. Each manifest is
bound to one executable SHA-256; its object size and 32-bit data-pointer slots
must agree with the corresponding ELF/DWARF or PE/PDB metadata. Every literal
byte, including trailing and embedded NULs, must match read-only, non-executable
mapped file storage. Writable memory and stale images or source are rejected.

Initializer ownership supplies semantic identities. Equal text does not merge
independent objects. Overlapping literal storage forms a component whose identity
includes all known initializer owners, their relative offsets, complete byte
lengths and byte hashes. This preserves duplicate and suffix pooling. Different
pooling relationships compare differently rather than silently being declared
equivalent. Native load addresses and metadata enumeration order are excluded
from the identity. Bounded interior references preserve their byte offsets;
one-past or unknown references are not guessed.

Only already-proven pointer slots can use these identities. Numeric values that
look like addresses remain numeric. Existing stable named-object resolution has
priority; ambiguous native object aliases are not bypassed by literal fallback.

Each new analysis freezes the literal-comparison source, copies the two
image-bound manifests into its own directory, and records their checksums.
Historical capture files are not overwritten. Analysis rejects external or
mismatched manifests and detects changes to its archived metadata during use.

## Deliberate limits

This first schema does not extract struct/union initializers, pointer arithmetic,
explicit casts, wide strings or sparse initializers represented with AST array
fillers. Missing requested initializers cause generation to fail. Literal byte
extent is bounded to 64 KiB. This is not release metadata: production generation,
coverage checks and runtime integration remain outstanding.

A complete set of pointer targets outside the known anchors is not inferred.
Different alias graphs remain unresolved even when a source audit might later
justify treating a particular field by its text value. No such relaxation is
implemented here.

## Current evidence

For `simulation-1xki_v3_`, five pinned-source translation units provide 192 literal
initializers in 26 objects. Linux and Windows-under-Wine executable images both
validate all 192 full initializers and have the same 170 storage components and
relative ownership relationships. Analysis `analysis-u3zjxv1o`, using manifests
from `literals-fepu73se`, compares all 192 references successfully at every one
of the 12 retained field boundaries.

At field 6000, differing common objects decrease from 36 to 10. The remaining
objects are the model arena, two translated register banks, the effect pool,
fighter skeletons and clone records, the CD union, scratchpad, the arena statistic
and a host callback pointer. Coverage still has unmatched objects, uncovered
bytes and unresolved native references. Analysis correctly exits 2. No runtime
or multiplayer pass follows from these results.
