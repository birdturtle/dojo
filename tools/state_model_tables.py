"""Source-directed model-table diagnostics, never runtime checksum rules.

RegisterModelTable stores 20 roots/counts and a relocated 16-bit header before
each pointer array. Counts and roots can outlive storage reuse. Even a matching
header is structural evidence, not proof of the allocation's current lifetime.
Read only these explicit roots, with exact metadata and snapshot bounds. Never
scan opaque storage for address-shaped integers or follow mesh contents here.
"""
import struct

SCHEMA = 1
SLOTS = 20
ARENA = 'decomp/src/model_arena.c::sArenaLayout'
PREFIX = 'decomp/src/model_arena.c::'
# LoadCharacterArchive, LoadWeaponArchive and the common LoadStageArchive table.
# Stage-extra slot 11 has stage-specific construction and is deliberately absent.
ARCHIVES = {4: (0, 1), 5: (2, 1), 6: (0, 3), 7: (2, 3),
            8: (1, 1), 9: (3, 1), 10: (4, 1)}


def archive_relation(named, slot, root, count):
    """Check a root against its current group's allocation AND archive header.

    This establishes a snapshot relation for the reviewed loaders, not the
    interpretation/lifetime of any payload or other arena storage.
    """
    if slot not in ARCHIVES:
        return {'verified': False, 'reason': 'no reviewed archive loader for this slot'}
    specs = {'gArenaSlotCount': (4, ()), 'gArenaGroupAllocSlots': (20, ()),
             'gArenaGroupResourceIds': (20, ()), 'gArenaSlotSizes': (20, ()),
             'gArenaSlotBases': (20, tuple((i * 4, 4, 'data') for i in range(5)))}
    values = {}
    for name, (size, pointers) in specs.items():
        item = named.get(PREFIX + name)
        if (item is None or not item[0].typed or item[0].size != size or len(item[1]) != size
                or tuple(item[0].pointers) != pointers):
            return {'verified': False, 'reason': 'missing exact archive allocation metadata'}
        values[name] = item[1]
    group, word = ARCHIVES[slot]
    active = struct.unpack('<i', values['gArenaSlotCount'])[0]
    allocation = struct.unpack_from('<i', values['gArenaGroupAllocSlots'], group * 4)[0]
    resource = struct.unpack_from('<i', values['gArenaGroupResourceIds'], group * 4)[0]
    if not 0 <= allocation < active <= 5 or resource < 0 or resource == 999:
        return {'verified': False, 'reason': 'group is unloaded, invalidated or has invalid allocation'}
    base = struct.unpack_from('<I', values['gArenaSlotBases'], allocation * 4)[0]
    size = struct.unpack_from('<I', values['gArenaSlotSizes'], allocation * 4)[0]
    arena = named.get(ARENA)
    if arena is None:
        return {'verified': False, 'reason': 'arena storage absent'}
    symbol, data = arena
    offset = base - symbol.address
    if (base & 3 or size & 3 or size < 4 * (word + 1)
            or offset < 0 or offset + size > len(data)
            or not base <= root - 4 < root + count * 4 <= base + size):
        return {'verified': False, 'reason': 'table is outside current group allocation'}
    relative = struct.unpack_from('<I', data, offset + word * 4)[0]
    if relative & 3 or root != base + relative + 4:
        return {'verified': False, 'reason': 'root does not match current archive header'}
    return {'verified': True, 'group': group, 'allocation': allocation,
            'resource': resource, 'archive_header_word': word, 'table_offset': relative}


def observe(named, ram, ram_base, refs):
    roots = named.get('gModelTables')
    counts = named.get('gModelTableCounts')
    if roots is None or counts is None:
        return {'available': False, 'reason': 'model-table roots/counts absent', 'slots': []}
    rs, rb = roots
    cs, cb = counts
    expected = tuple((i * 4, 4, 'data') for i in range(SLOTS))
    if (not rs.typed or rs.size != 80 or len(rb) != 80 or tuple(rs.pointers) != expected
            or not cs.typed or cs.size != 40 or len(cb) != 40 or cs.pointers):
        return {'available': False, 'reason': 'incompatible model-table root/count metadata', 'slots': []}
    storage = []
    if ARENA in named:
        symbol, data = named[ARENA]
        if symbol.size == len(data):
            storage.append((ARENA, symbol.address, data))
    if ram_base == 0x80000000 and len(ram) == 0x200000:
        storage.append(('psx-ram', ram_base, ram))

    def target(value):
        if 0x80000000 <= value < 0x80200000:
            return ('psx-ram', value - 0x80000000)
        return refs.name(value, 'data')

    slots = []
    for slot in range(SLOTS):
        root = struct.unpack_from('<I', rb, slot * 4)[0]
        count = struct.unpack_from('<H', cb, slot * 2)[0]
        entry = {'slot': slot, 'root': root, 'count': count,
                 'allocation_lifetime_verified': False, 'entries': []}
        slots.append(entry)
        if not count:
            entry['status'] = 'inactive-count-zero'
            continue
        if root & 3 or not 0 < count <= 0x7FFF:
            entry['status'] = 'invalid-root-alignment-or-count'
            continue
        owners = [(identity, base, data) for identity, base, data in storage
                  if base <= root - 4 and root + count * 4 <= base + len(data)]
        if len(owners) != 1:
            entry['status'] = 'unbounded-or-ambiguous-storage'
            continue
        identity, base, data = owners[0]
        offset = root - base
        header = struct.unpack_from('<I', data, offset - 4)[0]
        entry.update(storage_identity=identity, storage_offset=offset, header=header)
        if header != (0x8000 | count):
            entry['status'] = 'stale-or-incompatible-header'
            continue
        entry['status'] = 'structurally-valid-unverified-lifetime'
        entry['current_archive_relation'] = archive_relation(named, slot, root, count)
        entry['entries'] = [{'index': i, 'raw': value, 'candidate_target': target(value)}
                            for i in range(count)
                            for value in [struct.unpack_from('<I', data, offset + 4 * i)[0]]]
    return {'available': True, 'slots': slots}


def compare(a, b):
    """Conditional evidence only. Preserve all original differences and coverage."""
    pairs = []
    for left, right in zip(a['slots'], b['slots']):
        same_shape = (left['status'] == right['status'] == 'structurally-valid-unverified-lifetime'
                      and left['count'] == right['count']
                      and (left['storage_identity'], left['storage_offset'])
                      == (right['storage_identity'], right['storage_offset']))
        references = []
        if same_shape:
            for x, y in zip(left['entries'], right['entries']):
                references.append({'index': x['index'], 'a': x['raw'], 'b': y['raw'],
                    'same_target': x['candidate_target'] is not None
                    and x['candidate_target'] == y['candidate_target'],
                    'target_a': x['candidate_target'], 'target_b': y['candidate_target']})
        pairs.append({'slot': left['slot'], 'a': left, 'b': right,
                      'same_structure': same_shape, 'references': references})
    return {'schema': SCHEMA, 'source_rule': 'RegisterModelTable/RelocateModelTable',
            'a_available': a['available'], 'b_available': b['available'],
            'a_reason': a.get('reason'), 'b_reason': b.get('reason'),
            'allocation_lifetime_verified': False, 'snapshot_bytes_modified': 0, 'slots': pairs}


def descriptors(report):
    """Only paired roots proven against the reviewed current archive loaders.

    Opaque meshes, stale roots, unreviewed slots and header-only observations
    supply no descriptors. A descriptor identifies an explicit pointer-array
    element; its target must still be checked by the object comparison.
    """
    output = {}
    for pair in report['slots']:
        left, right = pair['a'], pair['b']
        relation = left.get('current_archive_relation', {})
        if (not pair['same_structure'] or not relation.get('verified')
                or relation != right.get('current_archive_relation')):
            continue
        identity = left['storage_identity']
        for item in pair['references']:
            offset = left['storage_offset'] + item['index'] * 4
            output.setdefault(identity, []).append({'offset': offset, 'table_slot': pair['slot'],
                'entry_index': item['index'], 'raw_a': item['a'], 'raw_b': item['b'],
                'target_a': item['target_a'], 'target_b': item['target_b'],
                'archive_relation': relation})
    return output
