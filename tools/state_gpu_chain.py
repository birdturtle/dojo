"""Offline traversal of the current DrawOTag chain; no address-pattern scan.

Only a complete, bounded, acyclic pair with identical semantic topology supplies
tag descriptors. Packet payload and the tag's length byte remain ordinary data.
This is diagnostic metadata for the reviewed port, not a runtime checksum.
"""
import struct

OT_RULE = 'decomp/display_buffer.h::DisplayBuffer.ot'
CHAIN_RULE = 'port/libgpu.c::DrawOTag.tag/v1'
OT_COUNT = 4101
ARENA = 'decomp/src/model_arena.c::sArenaLayout'


def packet_scope(named, root_identity):
    """Reviewed model_arena.c buffer ranges, selected by the current OT bank.

    Cursor alone is insufficient: resource loading reuses these bytes. Require
    the known bank selected by the complete DisplayBuffer metadata as well.
    """
    owner, offset = root_identity
    symbol = named[owner][0]
    paths = [path for start, path, rule in symbol.gpu_links if start == offset and rule == OT_RULE]
    bank = next((i for i in (0, 1) if paths == ['[%d].ot[0]' % i]), None)
    arena, cursor = named.get(ARENA), named.get('gPacketCursor')
    if bank is None or arena is None or cursor is None:
        return None
    symbol, data = arena
    cs, cb = cursor
    if (symbol.size != 0x6BD38 or len(data) != symbol.size
            or cs.size != 4 or len(cb) != 4 or not cs.typed or tuple(cs.pointers) != ((0, 4, 'data'),)):
        return None
    end = struct.unpack('<I', cb)[0] - symbol.address
    # GetAuxGpuPacketBuffer and GetGpuPacketBuffer, respectively.
    candidates = [(0x29000 + bank * 0x8000, 0x8000),
                  (0x40800 + bank * 0x15800, 0x15800)]
    matches = [(start, end) for start, size in candidates if start <= end <= start + size]
    return matches[0] if len(matches) == 1 and not end & 3 else None


def walk(named, ram, ram_base, refs, limit=65536):
    result = {'status': 'unavailable', 'nodes': [], 'reason': 'missing exact current ordering table metadata'}
    current = named.get('gCurrentOt')
    result['metadata_present'] = current is not None
    if current is None:
        return result
    symbol, data = current
    if symbol.size != 4 or len(data) != 4 or not symbol.typed or tuple(symbol.pointers) != ((0, 4, 'data'),):
        return result
    root = struct.unpack('<I', data)[0]
    # Verify the complete reviewed array, not merely a nearby address in db.
    roots = []
    for owner, (symbol, data) in named.items():
        offsets = {offset for offset, _, rule in symbol.gpu_links if rule == OT_RULE}
        if root < symbol.address:
            continue
        offset = root - symbol.address
        if offset in offsets and all(offset + i * 4 in offsets for i in range(OT_COUNT)):
            # It must be the array's start, not an interior suffix.
            if offset - 4 not in offsets and offset + OT_COUNT * 4 <= len(data):
                roots.append((owner, offset))
    if len(roots) != 1:
        result['reason'] = 'current OT is not a unique complete reviewed array'
        return result
    result.update(status='invalid', root_identity=roots[0], reason=None)
    scope = packet_scope(named, roots[0])
    result['current_packet_scope'] = scope
    known_tags = {owner: {offset for offset, _, _ in symbol.gpu_links}
                  for owner, (symbol, _) in named.items()}
    address = root + (OT_COUNT - 1) * 4
    seen = set()
    for _ in range(limit):
        if address & 3:
            result['reason'] = 'unaligned packet link'
            return result
        if address in seen:
            result['reason'] = 'cyclic packet chain'
            return result
        seen.add(address)
        if ram_base == 0x80000000 and len(ram) == 0x200000 and ram_base <= address < ram_base + len(ram):
            identity, offset, data = 'psx-ram', address - ram_base, ram
        else:
            target = refs.name(address, 'data')
            if target is None or len(target) != 2 or target[0] not in named:
                result['reason'] = 'unknown, ambiguous or unsaved packet storage'
                return result
            identity, offset = target
            symbol, data = named[identity]
            if symbol.size != len(data):
                result['reason'] = 'packet storage size disagrees with exact symbol metadata'
                return result
        if not 0 <= offset <= len(data) - 4:
            result['reason'] = 'packet tag exceeds saved storage'
            return result
        tag = struct.unpack_from('<I', data, offset)[0]
        length, link = tag >> 24, tag & 0xFFFFFF
        if offset + 4 + length * 4 > len(data):
            result['reason'] = 'packet payload exceeds saved storage'
            return result
        known_tag = offset in known_tags.get(identity, ())
        owned = (identity == ARENA and scope is not None
                 and scope[0] <= offset and offset + 4 + length * 4 <= scope[1])
        result['nodes'].append({'identity': identity, 'offset': offset, 'tag': tag, 'length': length,
                                'descriptor_eligible': bool(known_tag or owned)})
        if link == 0xFFFFFF:
            result['status'] = 'complete'
            return result
        # Match src/libgpu.c DrawOTag exactly: low links are fixed PSX RAM.
        address = (0x80000000 | link) if link < 0x200000 else link
    result['reason'] = 'packet chain exceeds bounded traversal limit'
    return result


def compare(left, right):
    """Commit no descriptors if either complete topology cannot be established."""
    def shape(side):
        return [(n['identity'], n['offset'], n['length']) for n in side['nodes']]
    verified = (left['status'] == right['status'] == 'complete'
                and left['root_identity'] == right['root_identity'] and shape(left) == shape(right))
    descriptors = {}
    if verified:
        for index, (node, other) in enumerate(zip(left['nodes'], right['nodes'])):
            if not node['descriptor_eligible'] or not other['descriptor_eligible']:
                continue
            descriptors.setdefault(node['identity'], []).append(
                (node['offset'], 'current-OT-chain[%d]' % index, CHAIN_RULE))
    return {'schema': 1, 'a': left, 'b': right, 'topology_verified': verified,
            'snapshot_bytes_modified': 0}, descriptors
