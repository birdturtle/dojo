"""Compare exact field-boundary native snapshots using offline ELF/DWARF or PE/PDB metadata.

Usage: statediff.py A.bin A.log A.elf B.bin B.log B.pdb [--b-image B.exe]
Return 0 for covered equivalent data, 1 for differences, 2 for incomplete diagnostics/errors.
This diagnostic does not establish production canonicalization or simulation equivalence.
"""
import argparse
import bisect
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

from state_symbols import load, Symbol
from state_image import Image
from state_literals import LiteralReferences
from state_log import diagnostic_lines
import state_model_tables
import state_gpu_chain
import state_scene_ownership

NAMED_REGIONS = (0, 1)
RAW_REGIONS = {2: 'psx ram', 3: 'i/o page'}


def regions(log):
    out = {}
    for line in diagnostic_lines(log):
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
    def __init__(self, symbols, image=None, literals=None):
        self.symbols = [symbol for symbol in symbols if symbol.size is not None and symbol.stable]
        self.image = Image(image) if image else None
        if literals is not None and self.image is None:
            raise ValueError('Literal metadata requires the corresponding executable')
        self.literals = LiteralReferences(literals, self.image, self.symbols) if literals is not None else None
        self.index = {}
        for kind in ('data', 'function'):
            ordered = sorted((s for s in self.symbols if s.kind == kind), key=lambda s: s.address)
            ends, maximum = [], 0
            for symbol in ordered:
                maximum = max(maximum, symbol.address + symbol.size)
                ends.append(maximum)
            self.index[kind] = (ordered, [s.address for s in ordered], ends)

    def name(self, value, kind='data'):
        if value == 0:
            return ('null',)
        if kind == 'data' and 0x80000000 <= value < 0x80200000:
            # Proven data references can point into the fixed emulated RAM map.
            # This function never rewrites numeric storage based on this range.
            return ('psx-ram', value - 0x80000000)
        matches = []
        ordered, addresses, ends = self.index.get(kind, ([], [], []))
        index = bisect.bisect_right(addresses, value) - 1
        while index >= 0 and ends[index] > value:
            symbol = ordered[index]
            if symbol.address <= value < symbol.address + symbol.size:
                matches.append((symbol.identity, value - symbol.address))
            index -= 1
        if len(matches) == 1:
            return matches[0]
        # Ambiguous references, aliases, one-past-end addresses and unknown targets
        # need semantic review. They are not guessed from the nearest symbol.
        if not matches and kind == 'data' and self.literals:
            return self.literals.name(value)
        return None

    def gpu_name(self, value):
        # DrawOTag maps low links into fixed emulated RAM. In particular zero
        # here is RAM offset zero, not the native null-pointer representation.
        if value == 0xFFFFFF:
            return ('gpu-end',)
        if value & 3:
            return None
        if value < 0x200000:
            return ('psx-ram', value)
        return self.name(value, 'data')


def compare_object(a, b, sa, sb, refs_a, refs_b, model_descriptors=()):
    differences = {i for i in range(min(len(a), len(b))) if a[i] != b[i]}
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
            entry = {'offset': offset, 'kind': kind, 'a': x, 'b': y}
            if kind == 'data' and refs_a.image and refs_b.image:
                left, right = refs_a.image.readonly_c_string(x), refs_b.image.readonly_c_string(y)
                if left is not None and right is not None and left == right:
                    entry['readonly_bytes_evidence'] = {'same_c_string': True, 'length': len(left),
                        'sha256': hashlib.sha256(left).hexdigest(), 'reference_identity_verified': False}
            unknown.append(entry)
        elif nx == ny:
            if x != y:
                normalized.append({'offset': offset, 'reference': nx})
            differences.difference_update(range(offset, offset + 4))
    gpu_a = {offset: (path, rule) for offset, path, rule in sa.gpu_links}
    gpu_b = {offset: (path, rule) for offset, path, rule in sb.gpu_links}
    gpu_normalized, gpu_unknown, gpu_mismatches = [], [], []
    for offset in sorted(set(gpu_a) | set(gpu_b)):
        if gpu_a.get(offset) != gpu_b.get(offset):
            gpu_mismatches.append(offset)
            continue
        if not 0 <= offset <= min(len(a), len(b)) - 4:
            raise ValueError('GPU descriptor outside exact object size: ' + sa.identity)
        x, y = struct.unpack_from('<I', a, offset)[0], struct.unpack_from('<I', b, offset)[0]
        nx, ny = refs_a.gpu_name(x & 0xFFFFFF), refs_b.gpu_name(y & 0xFFFFFF)
        path, rule = gpu_a[offset]
        if nx is None or ny is None:
            gpu_unknown.append({'offset': offset, 'path': path, 'rule': rule, 'a': x, 'b': y})
        elif nx == ny:
            if x & 0xFFFFFF != y & 0xFFFFFF:
                gpu_normalized.append({'offset': offset, 'path': path, 'rule': rule, 'reference': nx})
            # The packet-length byte is simulation data, not part of the link.
            differences.difference_update(range(offset, offset + 3))
    model_normalized, model_unknown = [], []
    for entry in model_descriptors:
        offset = entry['offset']
        if not 0 <= offset <= min(len(a), len(b)) - 4:
            raise ValueError('Model-table descriptor outside exact object size: ' + sa.identity)
        x, y = struct.unpack_from('<I', a, offset)[0], struct.unpack_from('<I', b, offset)[0]
        if x != entry['raw_a'] or y != entry['raw_b']:
            raise ValueError('Model-table descriptor does not match this snapshot')
        if entry['target_a'] is None or entry['target_b'] is None:
            model_unknown.append(entry)
        elif entry['target_a'] == entry['target_b']:
            differences.difference_update(range(offset, offset + 4))
            if x != y:
                model_normalized.append(entry)
    # Numeric or packed GPU values merely resembling addresses stay byte differences.
    suspected = []
    for offset in sorted({i & ~3 for i in differences}):
        if offset in slots_a or offset in slots_b or offset in gpu_a or offset in gpu_b or offset + 4 > min(len(a), len(b)):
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
            'first_offset': min(differences) if differences else min(len(a), len(b)),
            'normalized_typed_references': normalized, 'unknown_typed_references': unknown,
            'normalized_gpu_references': gpu_normalized, 'unknown_gpu_references': gpu_unknown,
            'normalized_model_table_references': model_normalized,
            'unknown_model_table_references': model_unknown,
            'gpu_descriptor_mismatches': gpu_mismatches, 'gpu_link_slots': len(set(gpu_a) & set(gpu_b)),
            'suspected_references': suspected, 'typed_a': sa.typed, 'typed_b': sb.typed}


def observe_unions(data, symbol, refs):
    """Describe snapshot bytes under each alternative; never choose or normalize one."""
    observed = {}
    for site in symbol.unions:
        start, size = site['offset'], site['size']
        if not 0 <= start <= len(data) - size:
            raise ValueError('Out-of-object union metadata: ' + symbol.identity)
        value = data[start:start + size]
        alternatives = []
        for branch in site['alternatives']:
            pointers = []
            for offset, width, kind in branch['pointers']:
                if width != 4 or not 0 <= offset <= len(value) - width:
                    raise ValueError('Unsupported union pointer layout: ' + symbol.identity)
                address = struct.unpack_from('<I', value, offset)[0]
                pointers.append({'offset': offset, 'kind': kind, 'raw_unsigned': address,
                                 'candidate_target': refs.name(address, kind)})
            alternatives.append({**branch, 'pointer_interpretations': pointers})
        controls = []
        for control in site['controls']:
            offset, width = control['offset'], control['size']
            if not 0 <= offset <= len(data) - width:
                raise ValueError('Out-of-object union control metadata: ' + symbol.identity)
            controls.append({**control, 'raw_unsigned': int.from_bytes(data[offset:offset + width], 'little')})
        if site['path'] in observed:
            raise ValueError('Ambiguous union field path: ' + symbol.identity)
        observed[site['path']] = {'offset': start, 'size': size, 'type': site['type'],
            'bytes_hex': value.hex(), 'alternatives': alternatives, 'controls': controls,
            'selected_member': None}
    return observed


def equivalent_union_alternatives(left, right):
    """Counterfactual evidence, not active-member selection or canonicalization.

    An alternative qualifies only if its proven pointer slots account for every
    differing byte and resolve to identical stable targets. Numeric bytes and
    storage outside a shorter alternative remain in the comparison.
    """
    if left is None or right is None or left['size'] != right['size']:
        return []
    a, b = bytes.fromhex(left['bytes_hex']), bytes.fromhex(right['bytes_hex'])
    matches = []
    by_name = {branch['name']: branch for branch in right['alternatives']}
    for branch in left['alternatives']:
        other = by_name.get(branch['name'])
        if (other is None or not branch['complete'] or not other['complete']
                or branch['size'] != other['size'] or branch['pointers'] != other['pointers']):
            continue
        differing = {i for i, (x, y) in enumerate(zip(a, b)) if x != y}
        proven = True
        for x, y in zip(branch['pointer_interpretations'], other['pointer_interpretations']):
            if x['candidate_target'] is None or x['candidate_target'] != y['candidate_target']:
                proven = False
                break
            differing.difference_update(range(x['offset'], x['offset'] + 4))
        if proven and not differing:
            matches.append(branch['name'])
    return matches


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


def compare(a_state, a_regs, a_inventory, b_state, b_regs, b_inventory, a_literals=None, b_literals=None):
    a, ca, wa = named(a_state, a_regs, a_inventory)
    b, cb, wb = named(b_state, b_regs, b_inventory)
    refs_a = References(a_inventory.symbols, a_inventory.image_path, a_literals)
    refs_b = References(b_inventory.symbols, b_inventory.image_path, b_literals)
    model_tables = state_model_tables.compare(
        state_model_tables.observe(a, raw(a_state, a_regs, 2), a_regs[2][0], refs_a),
        state_model_tables.observe(b, raw(b_state, b_regs, 2), b_regs[2][0], refs_b))
    model_descriptors = state_model_tables.descriptors(model_tables)
    chain, chain_descriptors = state_gpu_chain.compare(
        state_gpu_chain.walk(a, raw(a_state, a_regs, 2), a_regs[2][0], refs_a),
        state_gpu_chain.walk(b, raw(b_state, b_regs, 2), b_regs[2][0], refs_b))

    def with_chain(symbol):
        existing = {offset for offset, _, _ in symbol.gpu_links}
        additions = tuple(slot for slot in chain_descriptors.get(symbol.identity, ()) if slot[0] not in existing)
        return replace(symbol, gpu_links=(*symbol.gpu_links, *additions))

    schemas_a = {key: state_scene_ownership.describe(with_chain(value[0])) for key, value in a.items()}
    schemas_b = {key: state_scene_ownership.describe(with_chain(value[0])) for key, value in b.items()}
    objects = [compare_object(a[key][1], b[key][1], schemas_a[key][0], schemas_b[key][0], refs_a, refs_b,
                              model_descriptors.get(key, ()))
               for key in sorted(set(a) & set(b))]
    union_observations = []
    for key in sorted(set(a) & set(b)):
        left = observe_unions(a[key][1], a[key][0], refs_a)
        right = observe_unions(b[key][1], b[key][0], refs_b)
        for path in sorted(set(left) | set(right)):
            x, y = left.get(path), right.get(path)
            rules = [schema[key][1].get(path) for schema in (schemas_a, schemas_b)]
            selected = all(rules) and rules[0] == rules[1]
            if selected:
                x['selected_member'] = y['selected_member'] = rules[0]['member']
            union_observations.append({'identity': key, 'path': path, 'a': x, 'b': y,
                'raw_bytes_equal': x is not None and y is not None and x['bytes_hex'] == y['bytes_hex'],
                'equivalent_under_alternatives': equivalent_union_alternatives(x, y),
                'active_member_verified': bool(selected),
                'selection_rule': rules[0] if selected else None})
    raws = []
    for index, name in RAW_REGIONS.items():
        x, y = raw(a_state, a_regs, index), raw(b_state, b_regs, index)
        # RAM descriptors come only from the fully verified paired chain.
        if index == 2:
            sa = Symbol('psx-ram', 0, len(x), 'data', typed=True,
                        gpu_links=tuple(chain_descriptors.get('psx-ram', ())))
            sb = replace(sa, size=len(y))
            observed = compare_object(x, y, sa, sb, refs_a, refs_b)
            count = observed['different_bytes']
            normalized = observed['normalized_gpu_references']
        else:
            count = sum(v != w for v, w in zip(x, y)) + abs(len(x) - len(y))
            normalized = []
        raws.append({'region': index, 'name': name, 'size_a': len(x), 'size_b': len(y),
                     'different_bytes': count, 'normalized_gpu_references': normalized})
    hashed_ids = {symbol.identity for inventory, regs in ((a_inventory, a_regs), (b_inventory, b_regs))
                  for symbol in inventory.symbols if symbol.kind == 'data' and
                  any(regs[i][0] <= symbol.address < sum(regs[i]) for i in NAMED_REGIONS)}
    inventory_warnings = [*a_inventory.warnings, *b_inventory.warnings]
    warnings = [*wa, *wb, *(w for w in inventory_warnings if any(w.endswith(': ' + key) for key in hashed_ids))]
    missing = {'only_a': sorted(set(a) - set(b)), 'only_b': sorted(set(b) - set(a))}
    uncovered = any(region['uncovered_bytes'] for coverage in (ca, cb) for region in coverage.values())
    incomplete = bool(warnings or missing['only_a'] or missing['only_b'] or uncovered
                      or (any(chain[label]['metadata_present'] for label in ('a', 'b')) and not chain['topology_verified'])
                      or any(not o['typed_a'] or not o['typed_b'] or o['unknown_typed_references']
                             or o['unknown_gpu_references'] or o['gpu_descriptor_mismatches']
                             or o['unknown_model_table_references'] for o in objects))
    different = any(o['different_bytes'] for o in objects) or any(r['different_bytes'] for r in raws)
    return {'objects': objects, 'raw_regions': raws, 'coverage_a': ca, 'coverage_b': cb, 'warnings': warnings,
            'gpu_diagnostic_schema': 1,
            'literal_metadata': {label: {'anchors': refs.literals.anchor_count,
                'components': len(refs.literals.components)} if refs.literals else None
                for label, refs in (('a', refs_a), ('b', refs_b))},
            'union_observations': union_observations,
            'model_table_observations': model_tables,
            'current_gpu_chain': chain,
            'gameplay_observations': {label: {name: struct.unpack('<h', values[name][1])[0]
                if name in values and len(values[name][1]) == 2 else None
                for name in ('gGameState', 'gMatchWinnerSide')} for label, values in (('a', a), ('b', b))},
            'translated_contexts': {label: [{'identity': key, 'active_calls': struct.unpack('<I', value[1])[0]}
                for key, value in values.items() if key.endswith('::sContextDepth') and len(value[1]) == 4]
                for label, values in (('a', a), ('b', b))},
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
    p.add_argument('--a-literals', type=Path, help='Image-bound compiler literal initializer manifest')
    p.add_argument('--b-literals', type=Path)
    p.add_argument('--root', action='append', default=[], help='Stable source mapping LABEL=PATH; may be repeated')
    p.add_argument('--json', type=Path, help='Write complete machine-readable diagnostic report')
    args = p.parse_args(argv)
    try:
        roots = [tuple(value.split('=', 1)) for value in args.root]
        if any(len(value) != 2 or not all(value) for value in roots):
            raise ValueError('--root requires LABEL=PATH')
        result = compare(args.a_state.read_bytes(), regions(args.a_log), load(args.a_symbols, args.a_image, roots),
                         args.b_state.read_bytes(), regions(args.b_log), load(args.b_symbols, args.b_image, roots),
                         json.loads(args.a_literals.read_text()) if args.a_literals else None,
                         json.loads(args.b_literals.read_text()) if args.b_literals else None)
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
