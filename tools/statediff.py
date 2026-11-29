"""Compare exact field-boundary native snapshots using offline ELF/DWARF or PE/PDB metadata.

Usage: statediff.py A.bin A.log A.elf B.bin B.log B.pdb [--b-image B.exe]
Return 0 for covered equivalent data, 1 for differences, 2 for incomplete diagnostics/errors.
This diagnostic does not establish production canonicalization or simulation equivalence.
"""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

from state_symbols import load

NAMED_REGIONS = (0, 1)
RAW_REGIONS = {2: 'psx ram', 3: 'i/o page'}


def regions(log):
    out = {}
    for line in Path(log).read_text(errors='replace').splitlines():
        match = re.fullmatch(r'region (\d+) ([0-9a-fA-F]+) (\d+)', line)
        if match:
            index = int(match[1])
            value = (int(match[2], 16), int(match[3]))
            if index in out and out[index] != value:
                raise ValueError('Region addresses changed within one run log')
            out[index] = value
    if any(index not in out for index in range(5)):
        raise ValueError('The log does not describe all five snapshot regions')
    return out


def raw(state, regs, index):
    offset = sum(regs[i][1] for i in sorted(regs) if i < index)
    data = state[offset:offset + regs[index][1]]
    if len(data) != regs[index][1]:
        raise ValueError('Truncated snapshot region %d' % index)
    return data


class References:
    def __init__(self, symbols):
        self.symbols = [symbol for symbol in symbols if symbol.size is not None and symbol.stable]

    def name(self, value, kind='data'):
        if value == 0:
            return ('null',)
        matches = []
        for symbol in self.symbols:
            if symbol.kind != kind:
                continue
            if symbol.address <= value < symbol.address + symbol.size:
                matches.append((symbol.identity, value - symbol.address))
        if len(matches) == 1:
            return matches[0]
        # Ambiguous references, aliases, one-past-end addresses and unknown targets
        # need semantic review. They are not guessed from the nearest symbol.
        return None


def compare_object(a, b, sa, sb, refs_a, refs_b):
    differences = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    original = len(differences)
    normalized, unknown = [], []
    slots_a = {slot: (width, kind) for slot, width, kind in sa.pointers}
    slots_b = {slot: (width, kind) for slot, width, kind in sb.pointers}
    for offset in sorted(set(slots_a) & set(slots_b)):
        if slots_a[offset] != slots_b[offset] or slots_a[offset][0] != 4:
            continue
        if offset + 4 > min(len(a), len(b)):
            continue
        kind = slots_a[offset][1]
        x, y = struct.unpack_from('<I', a, offset)[0], struct.unpack_from('<I', b, offset)[0]
        nx, ny = refs_a.name(x, kind), refs_b.name(y, kind)
        if nx is None or ny is None:
            unknown.append({'offset': offset, 'kind': kind, 'a': x, 'b': y})
        elif nx == ny:
            if x != y:
                normalized.append({'offset': offset, 'reference': nx})
            differences = [i for i in differences if not offset <= i < offset + 4]
    # Numeric or packed GPU values merely resembling addresses stay byte differences.
    suspected = []
    for offset in sorted({i & ~3 for i in differences}):
        if offset in slots_a or offset in slots_b or offset + 4 > min(len(a), len(b)):
            continue
        x, y = struct.unpack_from('<I', a, offset)[0], struct.unpack_from('<I', b, offset)[0]
        candidates = []
        for kind in ('data', 'function'):
            if refs_a.name(x, kind) and refs_b.name(y, kind):
                candidates.append(kind)
            if x >> 24 == y >> 24 and refs_a.name(x & 0xFFFFFF, kind) and refs_b.name(y & 0xFFFFFF, kind):
                candidates.append('suspected-gpu24-' + kind)
        if candidates:
            suspected.append({'offset': offset, 'kinds': candidates, 'confirmed': False})
    return {'identity': sa.identity, 'size_a': len(a), 'size_b': len(b), 'raw_different_bytes': original,
            'different_bytes': len(differences) + abs(len(a) - len(b)),
            'first_offset': differences[0] if differences else min(len(a), len(b)),
            'normalized_typed_references': normalized, 'unknown_typed_references': unknown,
            'suspected_references': suspected, 'typed_a': sa.typed, 'typed_b': sb.typed}


def named(state, regs, inventory):
    out, coverage, warnings = {}, {}, []
    for index in NAMED_REGIONS:
        base, size = regs[index]
        data = raw(state, regs, index)
        covered = bytearray(size)
        for symbol in inventory.symbols:
            if symbol.kind != 'data' or not base <= symbol.address < base + size:
                continue
            if symbol.size is None or symbol.address + symbol.size > base + size:
                warnings.append('Missing/out-of-region exact size: ' + symbol.identity)
                continue
            offset = symbol.address - base
            out[symbol.identity] = (symbol, data[offset:offset + symbol.size])
            covered[offset:offset + symbol.size] = bytes([1]) * symbol.size
        # Report every gap. It might be padding or omitted state; that classification
        # requires evidence, not an automatic exclusion to make hashes agree.
        coverage[index] = {'size': size, 'uncovered_bytes': covered.count(0),
                           'uncovered_ranges': [[m.start(), m.end()] for m in re.finditer(b'\0+', covered)]}
    return out, coverage, warnings


def compare(a_state, a_regs, a_inventory, b_state, b_regs, b_inventory):
    a, ca, wa = named(a_state, a_regs, a_inventory)
    b, cb, wb = named(b_state, b_regs, b_inventory)
    refs_a, refs_b = References(a_inventory.symbols), References(b_inventory.symbols)
    objects = [compare_object(a[key][1], b[key][1], a[key][0], b[key][0], refs_a, refs_b)
               for key in sorted(set(a) & set(b))]
    raws = []
    for index, name in RAW_REGIONS.items():
        x, y = raw(a_state, a_regs, index), raw(b_state, b_regs, index)
        count = sum(v != w for v, w in zip(x, y)) + abs(len(x) - len(y))
        raws.append({'region': index, 'name': name, 'size_a': len(x), 'size_b': len(y), 'different_bytes': count})
    hashed_ids = {symbol.identity for inventory, regs in ((a_inventory, a_regs), (b_inventory, b_regs))
                  for symbol in inventory.symbols if symbol.kind == 'data' and
                  any(regs[i][0] <= symbol.address < sum(regs[i]) for i in NAMED_REGIONS)}
    inventory_warnings = [*a_inventory.warnings, *b_inventory.warnings]
    warnings = [*wa, *wb, *(w for w in inventory_warnings if any(w.endswith(': ' + key) for key in hashed_ids))]
    missing = {'only_a': sorted(set(a) - set(b)), 'only_b': sorted(set(b) - set(a))}
    uncovered = any(region['uncovered_bytes'] for coverage in (ca, cb) for region in coverage.values())
    incomplete = bool(warnings or missing['only_a'] or missing['only_b'] or uncovered
                      or any(not o['typed_a'] or not o['typed_b'] or o['unknown_typed_references'] for o in objects))
    different = any(o['different_bytes'] for o in objects) or any(r['different_bytes'] for r in raws)
    return {'objects': objects, 'raw_regions': raws, 'coverage_a': ca, 'coverage_b': cb, 'warnings': warnings,
            'image_sha256_a': a_inventory.image_sha256, 'image_sha256_b': b_inventory.image_sha256,
            'image_metadata_warnings': inventory_warnings,
            **missing, 'incomplete': incomplete, 'different': different,
            'excluded_regions': ['VRAM', 'native stack (existing hash exclusions; gameplay relevance not yet audited)'],
            'production_crossplay_verified': False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('a_state', 'a_log', 'a_symbols', 'b_state', 'b_log', 'b_symbols'):
        p.add_argument(name, type=Path)
    p.add_argument('--a-image', type=Path, help='PE executable corresponding to A PDB (default same basename .exe)')
    p.add_argument('--b-image', type=Path)
    p.add_argument('--root', action='append', default=[], help='Stable source mapping LABEL=PATH; may be repeated')
    p.add_argument('--json', type=Path, help='Write complete machine-readable diagnostic report')
    args = p.parse_args(argv)
    try:
        roots = [tuple(value.split('=', 1)) for value in args.root]
        if any(len(value) != 2 or not all(value) for value in roots):
            raise ValueError('--root requires LABEL=PATH')
        result = compare(args.a_state.read_bytes(), regions(args.a_log), load(args.a_symbols, args.a_image, roots),
                         args.b_state.read_bytes(), regions(args.b_log), load(args.b_symbols, args.b_image, roots))
        if args.json:
            args.json.write_text(json.dumps(result, indent=2) + '\n')
        different = 0
        for obj in result['objects']:
            if obj['different_bytes'] or obj['size_a'] != obj['size_b']:
                different += 1
                print('%-40s size %d/%d, %d bytes differ, first at +%d' %
                      (obj['identity'], obj['size_a'], obj['size_b'], obj['different_bytes'], obj['first_offset']))
            if obj['unknown_typed_references']:
                print('  unresolved typed references:', obj['identity'], obj['unknown_typed_references'])
            if obj['suspected_references']:
                print('  unconfirmed address/GPU candidates (still counted):', obj['identity'], obj['suspected_references'])
        for key in ('only_a', 'only_b'):
            if result[key]:
                print(key + ':', ' '.join(result[key]))
        for region in result['raw_regions']:
            print('%s: %d bytes differ (sizes %d/%d)' %
                  (region['name'], region['different_bytes'], region['size_a'], region['size_b']))
        print('%d variables differ' % different)
        if result['incomplete']:
            print('INCOMPLETE: uncovered region bytes, metadata or references; inspect JSON coverage/warnings', file=sys.stderr)
            return 2
        return 1 if result['different'] else 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print('statediff:', error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
