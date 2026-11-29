"""Source-directed dynamic table observations, with no copyrighted assets."""
import copy
import importlib.util
from pathlib import Path
import struct
import types
import unittest

spec = importlib.util.spec_from_file_location('dojo_model_table_fixture', Path(__file__).resolve().parent.parent / 'tools/state_model_tables.py')
tables = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tables)


def fixture(base=0x100000, offset=16, count=2):
    pointer_slots = tuple((i * 4, 4, 'data') for i in range(20))
    roots = bytearray(80)
    counts = bytearray(40)
    storage = bytearray(128)
    struct.pack_into('<I', roots, 0, base + offset)
    struct.pack_into('<H', counts, 0, count)
    struct.pack_into('<I', storage, offset - 4, 0x8000 | count)
    for i in range(count):
        struct.pack_into('<I', storage, offset + 4 * i, base + 64 + 4 * i)
    def symbol(address, size, pointers=()):
        return types.SimpleNamespace(address=address, size=size, typed=True, pointers=pointers)
    named = {'gModelTables': (symbol(0x4000, 80, pointer_slots), roots),
             'gModelTableCounts': (symbol(0x5000, 40), counts),
             tables.ARENA: (symbol(base, len(storage)), storage)}
    def name(value, kind):
        return (tables.ARENA, value - base) if base <= value < base + 128 else None
    return named, types.SimpleNamespace(name=name)


def observe(named, refs):
    return tables.observe(named, b'', 0x80000000, refs)


class ModelTableTests(unittest.TestCase):
    def test_current_archive_relation_requires_allocation_and_exact_header_offset(self):
        named, refs = fixture()
        # Move the declared table to the reviewed P1-character mesh slot.
        roots, counts = named['gModelTables'][1], named['gModelTableCounts'][1]
        roots[16:20], roots[0:4] = roots[0:4], b'\0' * 4
        counts[8:10], counts[0:2] = counts[0:2], b'\0' * 2
        struct.pack_into('<I', named[tables.ARENA][1], 4, 12)
        fields = {'gArenaSlotCount': (1,), 'gArenaGroupAllocSlots': (0, -1, -1, -1, -1),
                  'gArenaGroupResourceIds': (3, -1, -1, -1, -1),
                  'gArenaSlotSizes': (128, 0, 0, 0, 0),
                  'gArenaSlotBases': (0x100000, 0, 0, 0, 0)}
        for key, values in fields.items():
            data = bytearray(struct.pack('<' + ('I' if key == 'gArenaSlotBases' else 'i') * len(values), *values))
            pointers = tuple((i * 4, 4, 'data') for i in range(5)) if key == 'gArenaSlotBases' else ()
            symbol = types.SimpleNamespace(address=0x9000, size=len(data), typed=True, pointers=pointers)
            named[tables.PREFIX + key] = (symbol, data)
        self.assertTrue(observe(named, refs)['slots'][4]['current_archive_relation']['verified'])
        observed = observe(named, refs)
        paired = tables.compare(observed, observed)
        self.assertEqual(len(tables.descriptors(paired)[tables.ARENA]), 2)
        # An otherwise identical table with a different resource identity is incompatible.
        other = copy.deepcopy(observed)
        other['slots'][4]['current_archive_relation']['resource'] += 1
        self.assertEqual(tables.descriptors(tables.compare(observed, other)), {})
        for defect in ('header', 'allocation', 'resource', 'bounds'):
            broken = copy.deepcopy(named)
            if defect == 'header': struct.pack_into('<I', broken[tables.ARENA][1], 4, 16)
            if defect == 'allocation': struct.pack_into('<i', broken[tables.PREFIX + 'gArenaGroupAllocSlots'][1], 0, 2)
            if defect == 'resource': struct.pack_into('<i', broken[tables.PREFIX + 'gArenaGroupResourceIds'][1], 0, 999)
            if defect == 'bounds': struct.pack_into('<i', broken[tables.PREFIX + 'gArenaSlotSizes'][1], 0, 16)
            with self.subTest(defect=defect):
                self.assertFalse(observe(broken, refs)['slots'][4]['current_archive_relation']['verified'])
                self.assertEqual(tables.descriptors(tables.compare(observed, observe(broken, refs))), {})

    def test_relocation_changes_only_candidate_addresses_and_never_normalizes_bytes(self):
        a, ar = fixture()
        b, br = fixture(base=0x200000)
        before = copy.deepcopy((a, b))
        result = tables.compare(observe(a, ar), observe(b, br))
        self.assertTrue(result['slots'][0]['same_structure'])
        self.assertTrue(all(r['same_target'] for r in result['slots'][0]['references']))
        self.assertFalse(result['allocation_lifetime_verified'])
        self.assertEqual(result['snapshot_bytes_modified'], 0)
        self.assertEqual(tables.descriptors(result), {})  # A valid header alone is insufficient.
        for current, original in zip((a, b), before):
            for key in current:
                self.assertEqual(current[key][1], original[key][1])

    def test_changed_object_or_offset_and_unknown_reference_remain_visible(self):
        for value in (0x200000 + 68, 0xDEADBEEF):
            with self.subTest(value=value):
                a, ar = fixture()
                b, br = fixture(base=0x200000)
                struct.pack_into('<I', b[tables.ARENA][1], 16, value)
                result = tables.compare(observe(a, ar), observe(b, br))
                self.assertFalse(result['slots'][0]['references'][0]['same_target'])

    def test_numeric_lookalikes_outside_declared_entries_are_never_inspected(self):
        named, refs = fixture()
        struct.pack_into('<I', named[tables.ARENA][1], 100, 0x100040)
        result = observe(named, refs)
        self.assertEqual(len(result['slots'][0]['entries']), 2)
        self.assertEqual(sum(len(slot['entries']) for slot in result['slots']), 2)

    def test_stale_headers_zero_counts_bad_alignment_and_out_of_bounds_roots(self):
        for defect in ('header-high-bits', 'header-count', 'header-unrelocated', 'zero-count', 'alignment', 'bounds'):
            named, refs = fixture()
            if defect == 'header-high-bits': struct.pack_into('<I', named[tables.ARENA][1], 12, 0x10008002)
            if defect == 'header-count': struct.pack_into('<I', named[tables.ARENA][1], 12, 0x8003)
            if defect == 'header-unrelocated': struct.pack_into('<I', named[tables.ARENA][1], 12, 2)
            if defect == 'zero-count': struct.pack_into('<H', named['gModelTableCounts'][1], 0, 0)
            if defect == 'alignment': struct.pack_into('<I', named['gModelTables'][1], 0, 0x100011)
            if defect == 'bounds': struct.pack_into('<I', named['gModelTables'][1], 0, 0x10007C)
            with self.subTest(defect=defect):
                result = observe(named, refs)
                self.assertFalse(result['slots'][0]['entries'])
                self.assertNotEqual(result['slots'][0]['status'], 'structurally-valid-unverified-lifetime')

    def test_exact_metadata_required_and_missing_metadata_is_reported(self):
        named, refs = fixture()
        self.assertFalse(observe({}, refs)['available'])
        named['gModelTables'][0].pointers = ()
        self.assertFalse(observe(named, refs)['available'])

    def test_different_storage_shape_is_not_compared_as_the_same_table(self):
        a, ar = fixture()
        b, br = fixture(base=0x200000, offset=32)
        result = tables.compare(observe(a, ar), observe(b, br))
        self.assertFalse(result['slots'][0]['same_structure'])
        self.assertEqual(result['slots'][0]['references'], [])

    def test_emulated_ram_tables_have_fixed_emulated_identity(self):
        named, refs = fixture()
        ram = bytearray(0x200000)
        struct.pack_into('<I', named['gModelTables'][1], 0, 0x80000010)
        struct.pack_into('<III', ram, 12, 0x8002, 0x80000100, 0x80000104)
        result = tables.observe(named, ram, 0x80000000, refs)
        slot = result['slots'][0]
        self.assertEqual(slot['storage_identity'], 'psx-ram')
        self.assertEqual(slot['entries'][0]['candidate_target'], ('psx-ram', 0x100))
