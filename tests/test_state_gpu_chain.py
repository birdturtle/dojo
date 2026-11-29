"""GPU-chain descriptors follow a declared OT, never arbitrary native words."""
import copy
import importlib.util
from pathlib import Path
import struct
import types
import unittest

spec = importlib.util.spec_from_file_location('dojo_gpu_chain_fixture', Path(__file__).resolve().parent.parent / 'tools/state_gpu_chain.py')
chain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chain)


def fixture(base=0x400000):
    def symbol(address, size, pointers=(), gpu_links=()):
        return types.SimpleNamespace(address=address, size=size, typed=True, pointers=pointers, gpu_links=gpu_links)
    ot = bytearray(chain.OT_COUNT * 4)
    struct.pack_into('<I', ot, len(ot) - 4, base + 0x10000)
    packet = bytearray(struct.pack('<III', 0x02FFFFFF, base + 0x10000, 0x12345678))
    data = {'gCurrentOt': (symbol(base - 4, 4, ((0, 4, 'data'),)), struct.pack('<I', base)),
            'ot': (symbol(base, len(ot), gpu_links=tuple((i * 4, 'ot[%d]' % i, chain.OT_RULE)
                                                      for i in range(chain.OT_COUNT))), ot),
            'packets': (symbol(base + 0x10000, len(packet),
                               gpu_links=((0, 'tag', 'sdk/libgpu.h::DR_MODE.tag'),)), packet)}
    def name(value, kind):
        hits = [(key, value - s.address) for key, (s, buf) in data.items()
                if s.address <= value < s.address + len(buf)]
        return hits[0] if len(hits) == 1 else None
    return data, types.SimpleNamespace(name=name)


class GpuChainTests(unittest.TestCase):
    def test_untyped_reachable_storage_does_not_supply_descriptors(self):
        named, refs = fixture()
        named['packets'][0].gpu_links = ()
        walked = chain.walk(named, b'', 0, refs)
        self.assertEqual(walked['status'], 'complete')
        report, descriptors = chain.compare(walked, walked)
        self.assertTrue(report['topology_verified'])
        self.assertNotIn('packets', descriptors)

    def test_current_buffer_requires_exact_layout_bank_cursor_and_full_payload_bounds(self):
        named, refs = fixture()
        symbol, data = named['ot']
        symbol.gpu_links = tuple((i * 4, '[0].ot[%d]' % i, chain.OT_RULE) for i in range(chain.OT_COUNT))
        arena = bytearray(0x6BD38)
        start = 0x40800
        struct.pack_into('<III', arena, start, 0x02FFFFFF, 0x12345678, 0x23456789)
        named[chain.ARENA] = (types.SimpleNamespace(address=0x600000, size=len(arena), typed=False,
                                                   pointers=(), gpu_links=()), arena)
        named['gPacketCursor'] = (types.SimpleNamespace(address=0x300000, size=4, typed=True,
                                                        pointers=((0, 4, 'data'),), gpu_links=()),
                                  struct.pack('<I', 0x600000 + start + 12))
        struct.pack_into('<I', data, len(data) - 4, 0x600000 + start)
        walked = chain.walk(named, b'', 0, refs)
        self.assertTrue(chain.compare(walked, walked)[1].get(chain.ARENA))
        for defect in ('cursor', 'bank', 'layout'):
            broken = copy.deepcopy(named)
            if defect == 'cursor': broken['gPacketCursor'] = (broken['gPacketCursor'][0], struct.pack('<I', 0x600000 + start + 8))
            if defect == 'bank': broken['gPacketCursor'] = (broken['gPacketCursor'][0], struct.pack('<I', 0x600000 + 0x56000 + 12))
            if defect == 'layout': broken[chain.ARENA][0].size -= 4
            # refs resolves the same identity/offset; changed storage metadata is checked by walk.
            result = chain.walk(broken, b'', 0, refs)
            with self.subTest(defect=defect):
                self.assertNotIn(chain.ARENA, chain.compare(result, result)[1])

    def test_equivalent_relocated_chains_produce_only_declared_tag_slots(self):
        a, ar = fixture()
        b, br = fixture(0x500000)
        before = copy.deepcopy((a, b))
        report, descriptors = chain.compare(chain.walk(a, b'', 0, ar), chain.walk(b, b'', 0, br))
        self.assertTrue(report['topology_verified'])
        self.assertEqual(len(report['a']['nodes']), 2)
        self.assertEqual(descriptors['packets'], [(0, 'current-OT-chain[1]', chain.CHAIN_RULE)])
        # Address-like packet payload is never interpreted as another link.
        self.assertEqual(sum(len(v) for v in descriptors.values()), 2)
        for old, new in zip(before, (a, b)):
            for key in old:
                self.assertEqual(old[key][1], new[key][1])

    def test_cycles_bounds_alignment_unknowns_and_limits_commit_no_descriptors(self):
        for defect in ('cycle', 'payload', 'unaligned', 'unknown', 'limit'):
            a, ar = fixture()
            packet = a['packets'][1]
            if defect == 'cycle': struct.pack_into('<I', packet, 0, 0x00410000)
            if defect == 'payload': struct.pack_into('<I', packet, 0, 0x03FFFFFF)
            if defect == 'unaligned': struct.pack_into('<I', packet, 0, 0x00410001)
            if defect == 'unknown': struct.pack_into('<I', packet, 0, 0x00700000)
            result = chain.walk(a, b'', 0, ar, limit=1 if defect == 'limit' else 65536)
            with self.subTest(defect=defect):
                self.assertEqual(result['status'], 'invalid')
                report, descriptors = chain.compare(result, result)
                self.assertFalse(report['topology_verified'])
                self.assertEqual(descriptors, {})

    def test_changed_topology_or_length_is_not_normalized(self):
        a, ar = fixture()
        b, br = fixture(0x500000)
        good = chain.walk(a, b'', 0, ar)
        for defect in ('length', 'target'):
            wrong = copy.deepcopy(chain.walk(b, b'', 0, br))
            if defect == 'length': wrong['nodes'][1]['length'] = 1
            if defect == 'target': wrong['nodes'][1]['identity'] = 'different-object'
            self.assertEqual(chain.compare(good, wrong)[1], {})

    def test_missing_or_interior_root_and_changed_schema_cannot_seed_a_chain(self):
        for defect in ('interior', 'type', 'schema'):
            named, refs = fixture()
            if defect == 'interior': named['gCurrentOt'] = (named['gCurrentOt'][0], struct.pack('<I', 0x400004))
            if defect == 'type': named['gCurrentOt'][0].pointers = ()
            if defect == 'schema': named['ot'][0].gpu_links = ()
            with self.subTest(defect=defect):
                self.assertEqual(chain.walk(named, b'', 0, refs)['status'], 'unavailable')

    def test_low_link_zero_means_ram_zero_and_payload_remains_uninterpreted(self):
        named, refs = fixture()
        ram = bytearray(0x200000)
        struct.pack_into('<I', named['ot'][1], len(named['ot'][1]) - 4, 0)
        struct.pack_into('<II', ram, 0, 0x01FFFFFF, 0x00410000)
        result = chain.walk(named, ram, 0x80000000, refs)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['nodes'][1]['identity'], 'psx-ram')
        self.assertEqual(result['nodes'][1]['offset'], 0)
        self.assertEqual(len(result['nodes']), 2)
