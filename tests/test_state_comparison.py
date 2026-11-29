"""Offline state diagnostics: real debug formats, synthetic values, no game assets."""
import importlib.util
import copy
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent


def module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tools' / file)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


symbols = module('state_symbols', 'state_symbols.py')
image_module = module('state_image', 'state_image.py')
literals = module('state_literals', 'state_literals.py')
module('state_log', 'state_log.py')
module('state_model_tables', 'state_model_tables.py')
module('state_gpu_chain', 'state_gpu_chain.py')
module('state_scene_ownership', 'state_scene_ownership.py')
diff = module('dojo_statediff_fixture', 'statediff.py')
module('diagnostic_state_anchors', 'diagnostic_state_anchors.py')
literal_generator = module('dojo_literal_manifest_generator', 'make_literal_manifest.py')


class ReferenceTests(unittest.TestCase):
    def test_proven_ram_references_use_fixed_identity_without_changing_numeric_storage(self):
        refs = diff.References([])
        self.assertEqual(refs.name(0x80001234), ('psx-ram', 0x1234))
        self.assertIsNone(refs.name(0x80001234, 'function'))
        self.assertIsNone(refs.name(0x80200000))
        a, b = struct.pack('<I', 0x80001234), struct.pack('<I', 0x80001238)
        numeric = symbols.Symbol('numeric', 100, 4, 'data', typed=True)
        pointer = symbols.Symbol('pointer', 100, 4, 'data', typed=True, pointers=((0, 4, 'data'),))
        self.assertTrue(diff.compare_object(a, b, numeric, numeric, refs, refs)['different_bytes'])
        self.assertTrue(diff.compare_object(a, b, pointer, pointer, refs, refs)['different_bytes'])
        self.assertEqual(diff.compare_object(a, a, pointer, pointer, refs, refs)['unknown_typed_references'], [])

    @staticmethod
    def clone_symbol(identity=None):
        owner = diff.state_scene_ownership.CLONES
        sites = []
        for side in range(3):
            for node in range(20):
                for name, offset, member in (('param', 116, 'cloneSource'), ('clothWorkOrFade', 124, 'clothWork')):
                    sites.append({'path': '[%d][%d].%s' % (side, node, name),
                        'offset': (side * 20 + node) * 132 + offset, 'size': 4,
                        'alternatives': [{'name': member, 'size': 4, 'complete': True,
                                          'pointers': ((0, 4, 'data'),)},
                                         {'name': 'numeric', 'size': 4, 'complete': True, 'pointers': ()}]})
        return symbols.Symbol(identity or owner, 0x1000, 7920, 'data', typed=False, unions=tuple(sites))

    def test_source_owned_clone_unions_normalize_only_exact_declared_pointer_fields(self):
        original = self.clone_symbol()
        adapted, selected = diff.state_scene_ownership.describe(original)
        self.assertEqual(len(selected), 120)
        self.assertEqual(selected['[0][0].param']['member'], 'cloneSource')
        self.assertFalse(adapted.typed)  # Remaining coverage is not declared complete.
        self.assertEqual(original.pointers, ())
        a, b = bytearray(7920), bytearray(7920)
        for data, joint, cloth in ((a, 0x4000, 0x6000), (b, 0x5000, 0x7000)):
            struct.pack_into('<h', data, 0, 13)  # Cloth render type does not change clone ownership.
            struct.pack_into('<I', data, 116, joint)
            struct.pack_into('<I', data, 124, cloth)
            struct.pack_into('<I', data, 8, joint)  # Numeric lookalike must remain a difference.
        ar = diff.References([symbols.Symbol('joint', 0x4000, 16, 'data'), symbols.Symbol('cloth', 0x6000, 64, 'data')])
        br = diff.References([symbols.Symbol('joint', 0x5000, 16, 'data'), symbols.Symbol('cloth', 0x7000, 64, 'data')])
        report = diff.compare_object(a, b, adapted, adapted, ar, br)
        self.assertEqual(report['different_bytes'], 1)
        self.assertEqual(report['first_offset'], 9)
        self.assertEqual(len(report['normalized_typed_references']), 2)
        struct.pack_into('<I', b, 116, 0x5004)
        self.assertGreater(diff.compare_object(a, b, adapted, adapted, ar, br)['different_bytes'], 1)
        struct.pack_into('<I', b, 116, 0xDEADBEEF)
        self.assertTrue(diff.compare_object(a, b, adapted, adapted, ar, br)['unknown_typed_references'])

    def test_scene_owner_and_full_union_layout_must_match_before_selection(self):
        for defect in ('other-owner', 'size', 'missing-site', 'offset', 'pointer-kind', 'width'):
            symbol = self.clone_symbol()
            if defect == 'other-owner': symbol.identity = 'gCuttableProps'
            if defect == 'size': symbol.size -= 4
            if defect == 'missing-site': symbol.unions = symbol.unions[1:]
            if defect == 'offset': symbol.unions[0]['offset'] += 4
            if defect == 'pointer-kind': symbol.unions[0]['alternatives'][0]['pointers'] = ((0, 4, 'function'),)
            if defect == 'width': symbol.unions[0]['alternatives'][0]['size'] = 2
            with self.subTest(defect=defect):
                adapted, selected = diff.state_scene_ownership.describe(symbol)
                self.assertEqual(selected, {})
                self.assertEqual(adapted.pointers, ())

    def test_fighter_skin_matrix_rule_selects_first_joint_not_root_or_other_joints(self):
        template = self.clone_symbol()
        # Fighter array has two rows and skinMatrices only at node index 1.
        sites = copy.deepcopy([s for s in template.unions if not s['path'].startswith('[2]')])
        for site in sites:
            if site['path'].endswith('.param'):
                site['alternatives'][0]['name'] = 'skinMatrices'
        fighter = symbols.Symbol(diff.state_scene_ownership.FIGHTERS, 0x1000, 5280, 'data', unions=tuple(sites))
        _, selected = diff.state_scene_ownership.describe(fighter)
        self.assertEqual(len(selected), 42)
        self.assertIn('[0][1].param', selected)
        self.assertIn('[1][1].param', selected)
        self.assertNotIn('[0][0].param', selected)
        self.assertNotIn('[0][2].param', selected)

    def test_current_chain_ram_links_without_ownership_and_numeric_payload_remain(self):
        def side(base, length=1):
            ot_count = 4101
            pointer = symbols.Symbol('gCurrentOt', base, 4, 'data', typed=True, pointers=((0, 4, 'data'),))
            ot = symbols.Symbol('db', base + 4, ot_count * 4, 'data', typed=True,
                gpu_links=tuple((i * 4, 'ot[%d]' % i, diff.state_gpu_chain.OT_RULE) for i in range(ot_count)))
            packet = symbols.Symbol('packet', base + 4 + ot.size, 4, 'data', typed=True)
            native = struct.pack('<I', ot.address) + bytes(ot.size) + struct.pack('<I', 0xFFFFFF)
            ram = bytearray(0x200000)
            struct.pack_into('<II', ram, 0, (length << 24) | packet.address, packet.address)
            regs = {0: (base, len(native)), 1: (base + len(native), 0),
                    2: (0x80000000, len(ram)), 3: (0x1F801000, 4096), 4: (0, 0)}
            return native + ram + bytes(4096), regs, symbols.Inventory('fixture', [pointer, ot, packet])
        a, ar, ai = side(0x400000)
        b, br, bi = side(0x500000)
        report = diff.compare(a, ar, ai, b, br, bi)
        self.assertTrue(report['current_gpu_chain']['topology_verified'])
        ram = report['raw_regions'][0]
        self.assertEqual(ram['different_bytes'], 2)  # Neither unowned RAM link nor numeric payload is removed.
        self.assertEqual(len(ram['normalized_gpu_references']), 0)
        changed, cr, ci = side(0x500000, length=0)
        report = diff.compare(a, ar, ai, changed, cr, ci)
        self.assertFalse(report['current_gpu_chain']['topology_verified'])
        self.assertTrue(report['incomplete'])
        self.assertEqual(report['raw_regions'][0]['normalized_gpu_references'], [])
        self.assertGreater(report['raw_regions'][0]['different_bytes'], 1)
        missing, mr, mi = side(0x500000)
        mi.symbols[0].pointers = ()
        report = diff.compare(a, ar, ai, missing, mr, mi)
        self.assertEqual(report['current_gpu_chain']['b']['status'], 'unavailable')
        self.assertTrue(report['incomplete'])

    def test_archive_verified_model_descriptors_preserve_other_values_and_wrong_targets(self):
        sa = symbols.Symbol('arena', 0x1000, 8, 'data', typed=True)
        sb = symbols.Symbol('arena', 0x2000, 8, 'data', typed=True)
        a = struct.pack('<II', 0x1040, 0x1040)
        b = struct.pack('<II', 0x2040, 0x2040)
        entry = {'offset': 0, 'table_slot': 4, 'entry_index': 0,
                 'raw_a': 0x1040, 'raw_b': 0x2040,
                 'target_a': ('arena', 64), 'target_b': ('arena', 64)}
        refs = diff.References([])
        result = diff.compare_object(a, b, sa, sb, refs, refs, [entry])
        self.assertEqual(result['different_bytes'], 1)  # Numeric second word remains different.
        self.assertEqual(result['first_offset'], 5)
        self.assertEqual(len(result['normalized_model_table_references']), 1)
        wrong = {**entry, 'target_b': ('arena', 68)}
        self.assertGreater(diff.compare_object(a, b, sa, sb, refs, refs, [wrong])['different_bytes'], 1)
        unknown = {**entry, 'target_b': None}
        self.assertTrue(diff.compare_object(a, b, sa, sb, refs, refs, [unknown])['unknown_model_table_references'])
        for broken in ({**entry, 'raw_b': 123}, {**entry, 'offset': 8}):
            with self.assertRaises(ValueError):
                diff.compare_object(a, b, sa, sb, refs, refs, [broken])

    def test_malformed_bitfield_metadata_is_not_treated_as_complete(self):
        types = {0x1000: ('LF_BITFIELD', 'type = 0x0075 (unsigned), bit offset = 24, # bits = 16')}
        self.assertFalse(symbols.pdb_layout(types, 0x1000)[2])
        types[0x1000] = ('LF_BITFIELD', 'type = 0x0475 (unsigned*), bit offset = 0, # bits = 32')
        self.assertFalse(symbols.pdb_layout(types, 0x1000)[2])
        nodes = {1: {'tag': 'structure_type', 'attrs': {'byte_size': '4'}, 'children': [2]},
                 2: {'tag': 'member', 'attrs': {'type': '0x3', 'bit_size': '16',
                                               'data_bit_offset': '24'}, 'children': []},
                 3: {'tag': 'base_type', 'attrs': {'byte_size': '4'}, 'children': []}}
        self.assertFalse(symbols.dwarf_layout(nodes, 1)[2])
        # Legacy little-endian high-end bit offsets describe a valid numeric slot.
        nodes[2]['attrs'] = {'type': '0x3', 'bit_size': '24',
                             'data_member_location': '0', 'bit_offset': '8'}
        self.assertEqual(symbols.dwarf_layout(nodes, 1), (4, (), True))

    def gpu_object(self, left, right, payload_a=7, payload_b=7, target='target'):
        a = symbols.Symbol('packet', 100, 8, 'data', typed=True,
                           gpu_links=((0, 'tag', 'reviewed-fixture'),))
        b = symbols.Symbol('packet', 200, 8, 'data', typed=True, gpu_links=a.gpu_links)
        refs_a = diff.References([symbols.Symbol('target', 0x401000, 20, 'data')])
        refs_b = diff.References([symbols.Symbol(target, 0x501000, 20, 'data')])
        return diff.compare_object(struct.pack('<II', left, payload_a), struct.pack('<II', right, payload_b),
                                   a, b, refs_a, refs_b)

    def test_gpu_links_compare_by_target_with_packet_length_preserved(self):
        report = self.gpu_object(0x03401004, 0x03501004)
        self.assertEqual(report['different_bytes'], 0)
        self.assertEqual(report['normalized_gpu_references'][0]['reference'], ('target', 4))
        self.assertGreater(self.gpu_object(0x03401004, 0x04501004)['different_bytes'], 0)
        self.assertGreater(self.gpu_object(0x03401004, 0x03501008)['different_bytes'], 0)
        self.assertGreater(self.gpu_object(0x03401004, 0x03501004, target='different')['different_bytes'], 0)
        # A second numeric word resembling an address remains ordinary payload.
        report = self.gpu_object(0x03401004, 0x03501004, 0x401004, 0x501004)
        self.assertGreater(report['different_bytes'], 0)
        self.assertEqual(report['first_offset'], 6)

    def test_gpu_fixed_ram_terminal_and_unknown_reference_rules(self):
        refs = diff.References([])
        self.assertEqual(refs.gpu_name(0), ('psx-ram', 0))
        self.assertEqual(refs.gpu_name(0x1234), ('psx-ram', 0x1234))
        self.assertEqual(refs.gpu_name(0xFFFFFF), ('gpu-end',))
        self.assertIsNone(refs.gpu_name(0x400001))
        self.assertIsNone(refs.gpu_name(0x400000))
        self.assertEqual(self.gpu_object(0x03FFFFFF, 0x03FFFFFF)['different_bytes'], 0)
        self.assertGreater(self.gpu_object(0x03FFFFFF, 0x04FFFFFF)['different_bytes'], 0)
        report = self.gpu_object(0x03401014, 0x03501014)  # exact one-past targets
        self.assertTrue(report['unknown_gpu_references'])
        self.assertTrue(report['different_bytes'])

    def test_gpu_layout_change_or_descriptor_mismatch_fails_closed(self):
        items = {1: {'name': 'POLY_F4', 'kind': 'struct', 'size': 24, 'members': [
                     {'name': 'tag', 'offset': 4, 'type': 2}]},
                 2: {'name': 'unsigned', 'kind': 'base_type', 'size': 4, 'pointers': (), 'complete': True}}
        with self.assertRaisesRegex(ValueError, 'layout changed'):
            symbols.gpu_link_describer(items.__getitem__)(1)
        a = symbols.Symbol('packet', 100, 4, 'data', typed=True, gpu_links=((0, 'tag', 'schema-a'),))
        b = symbols.Symbol('packet', 200, 4, 'data', typed=True, gpu_links=((0, 'tag', 'schema-b'),))
        report = diff.compare_object(b'\x00'*4, b'\x00'*4, a, b, diff.References([]), diff.References([]))
        self.assertEqual(report['gpu_descriptor_mismatches'], [0])

    def test_large_pdb_record_offsets_without_leading_space_are_not_dropped(self):
        text = '199104 | S_END [size = 4]\n199108 | S_LDATA32 [size = 16] `R`\n type = 0x1000, addr = 0004:100\n'
        records = list(symbols.pdb_module_records(text))
        self.assertEqual([r[1] for r in records], ['S_END', 'S_LDATA32'])
        self.assertIn('`R`', records[1][2])

    def objects(self, kind='data', offset=0):
        a = symbols.Symbol('value', 100, 8, 'data', pointers=((0, 4, kind),), typed=True)
        b = symbols.Symbol('value', 200, 8, 'data', pointers=((0, 4, kind),), typed=True)
        ra = diff.References([symbols.Symbol('target', 1000, 20, kind)])
        rb = diff.References([symbols.Symbol('target', 2000, 20, kind)])
        return a, b, ra, rb

    def test_equivalent_typed_references_at_different_addresses(self):
        a, b, ra, rb = self.objects()
        report = diff.compare_object(struct.pack('<II', 1004, 7), struct.pack('<II', 2004, 7), a, b, ra, rb)
        self.assertEqual(report['different_bytes'], 0)
        self.assertEqual(report['normalized_typed_references'][0]['reference'], ('target', 4))

    def test_address_shaped_numeric_values_are_not_normalized(self):
        a, b, ra, rb = self.objects()
        a.pointers = b.pointers = ()
        report = diff.compare_object(struct.pack('<II', 1004, 7), struct.pack('<II', 2004, 7), a, b, ra, rb)
        self.assertGreater(report['different_bytes'], 0)
        self.assertFalse(report['suspected_references'][0]['confirmed'])

    def test_different_targets_and_offsets_do_not_compare_equal(self):
        a, b, ra, rb = self.objects()
        for value, identity in ((2005, 'target'), (2004, 'different_target')):
            rb = diff.References([symbols.Symbol(identity, 2000, 20, 'data')])
            report = diff.compare_object(struct.pack('<II', 1004, 7), struct.pack('<II', value, 7), a, b, ra, rb)
            self.assertGreater(report['different_bytes'], 0)

    def test_unknown_and_out_of_range_references_are_reported(self):
        a, b, ra, rb = self.objects()
        self.assertIsNone(ra.name(999))
        self.assertIsNone(ra.name(1020))  # one-past requires semantic review
        report = diff.compare_object(struct.pack('<II', 99, 7), struct.pack('<II', 88, 7), a, b, ra, rb)
        self.assertTrue(report['unknown_typed_references'])

    def test_function_data_distinction_and_alias_ambiguity(self):
        reference = diff.References([symbols.Symbol('fn', 1000, 10, 'function')])
        self.assertIsNone(reference.name(1000, 'data'))
        self.assertEqual(reference.name(1000, 'function'), ('fn', 0))
        aliases = diff.References([symbols.Symbol('a', 1000, 10, 'data'), symbols.Symbol('b', 1000, 10, 'data')])
        self.assertIsNone(aliases.name(1000))

    def test_unverified_translation_unit_identity_cannot_normalize_a_reference(self):
        refs = diff.References([symbols.Symbol('unknown.c::value', 1000, 10, 'data', stable=False)])
        self.assertIsNone(refs.name(1000))

    def test_reference_order_and_nested_overlaps_preserve_ambiguity(self):
        a = symbols.Symbol('large', 1000, 100, 'data')
        b = symbols.Symbol('small', 1010, 4, 'data')
        for inventory in ([a, b], [b, a]):
            refs = diff.References(inventory)
            self.assertIsNone(refs.name(1012))
            self.assertEqual(refs.name(1050), ('large', 50))
            self.assertIsNone(refs.name(1100))

    def test_exact_sizes_do_not_include_next_symbol_gap(self):
        inventory = symbols.Inventory('fixture', [symbols.Symbol('a', 100, 4, 'data', typed=True),
                                                symbols.Symbol('b', 108, 4, 'data', typed=True)])
        regs = {0: (100, 12), 1: (200, 0)}
        named, coverage, warnings = diff.named(bytes(range(12)), regs, inventory)
        self.assertEqual(named['a'][1], bytes(range(4)))
        self.assertEqual(coverage[0]['uncovered_bytes'], 4)

    def test_ambiguous_local_identity_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            symbols.Inventory('fixture', [symbols.Symbol('unit::same', 100, 4, 'data'),
                                          symbols.Symbol('unit::same', 200, 4, 'data')]).checked()

    def test_packed_gpu_link_candidates_remain_counted_without_metadata(self):
        a, b, ra, rb = self.objects()
        a.pointers = b.pointers = ()
        report = diff.compare_object(struct.pack('<II', 0x03000000 | 1004, 7),
                                     struct.pack('<II', 0x03000000 | 2004, 7), a, b, ra, rb)
        self.assertGreater(report['different_bytes'], 0)
        self.assertIn('suspected-gpu24-data', report['suspected_references'][0]['kinds'])

    def test_padding_like_bytes_are_not_silently_excluded(self):
        a, b, ra, rb = self.objects()
        x, y = bytearray(struct.pack('<II', 1004, 7)), bytearray(struct.pack('<II', 2004, 7))
        y[7] ^= 1
        report = diff.compare_object(x, y, a, b, ra, rb)
        self.assertEqual(report['different_bytes'], 1)


TOOLS = ('clang', 'lld-link', 'llvm-dwarfdump', 'llvm-readobj', 'llvm-pdbutil', 'ld.lld')


@unittest.skipUnless(all(shutil.which(tool) for tool in TOOLS), 'LLVM fixture compilers/debug tools unavailable')
class RealDebugFormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='dojo debug formats ü ')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        (cls.root / 'headers/sys').mkdir(parents=True)
        (cls.root / 'headers/sys/types.h').write_text(
            'typedef unsigned char u_char; typedef unsigned short u_short; typedef unsigned int u_int;\n'
            'typedef unsigned long u_long; typedef unsigned short ushort; typedef unsigned int uint;\n'
            '#define NULL ((void *)0)\n')
        (cls.root / 'a.c').write_text('#include "' + str(ROOT / 'sdk/include/libgpu.h') + '"\n' +
            ''.join(name + ' packet_' + name + ';\n' for name in symbols.GPU_PACKET_SIZES) +
            'typedef struct DisplayBuffer { DRAWENV draw; DISPENV disp; u_long ot[4101]; } DisplayBuffer;\n'
            'DisplayBuffer display_buffers[2]; POLY_F4 packet_grid[2][3];\n'
            'struct FakePacket { unsigned tag; unsigned payload[5]; } fake_packet;\n' + 'struct Thing { char tag; int count; struct Thing *next; int (*action)(int); };\n'
            'static int same=19; int number=0x00401234; int function(int x){static int scoped=31;return x+same+scoped;}\n'
            'volatile int volatile_value=7; int (*volatile callback)(int)=function;\n'
            'char *literal="dojo diagnostic"; char *embedded="before\\0after"; char writable[]="dojo diagnostic";\n'
            'union Numeric { unsigned word; unsigned short halves[2]; }; union Numeric numeric_union={17};\n'
            'union Ambiguous { unsigned value; int *pointer; }; union Ambiguous ambiguous_union={17};\n'
            'enum Choice { FIRST, SECOND }; enum Choice choice=SECOND;\n'
            'struct Bits { unsigned addr:24; unsigned len:8; int *target; };\n'
            'struct Bits bitfields={0x401234,3,&number};\n'
            'struct Nested { union { unsigned word; unsigned short halves[2]; }; int *next; };\n'
            'struct Nested nested={{17},&number};\n'
            'struct Tagged { short renderType; union { unsigned number; int *pointer; } param; };\n'
            'struct Tagged tagged[2]={{1,{17}},{2,{19}}};\n'
            'struct Tagged grid[2][3]={{{1,{17}}},{{2,{19}}}};\n'
            'struct Thing thing={3,17,&thing,function}; struct Thing *refs[2]={&thing,0}; extern int other(void);\n'
            'void entry(void){number=function(thing.count)+other();}\n')
        (cls.root / 'b.c').write_text('static int same=27; int other(void){return same;}\n')
        def run(*args):
            subprocess.run(list(map(str, args)), check=True, capture_output=True, timeout=60)
        for name in ('a', 'b'):
            run('clang', '-I' + str(cls.root / 'headers'), '--target=i686-pc-windows-msvc', '-gcodeview', '-g', '-O0', '-c', cls.root / (name + '.c'),
                '-o', cls.root / (name + '.obj'))
        run('lld-link', '/entry:entry', '/subsystem:console', '/machine:x86', '/base:0x400000', '/debug', '/nodefaultlib',
            '/out:' + str(cls.root / 'sample.exe'), '/pdb:' + str(cls.root / 'sample.pdb'), cls.root / 'a.obj', cls.root / 'b.obj')
        run('clang', '-I' + str(cls.root / 'headers'), '-m32', '-g', '-gdwarf-4', '-O0', '-fno-pie', '-ffreestanding', '-nostdlib', '-no-pie', '-fuse-ld=lld',
            '-Wl,-e,entry', '-Wl,--image-base=0x400000', cls.root / 'a.c', cls.root / 'b.c', '-o', cls.root / 'sample.elf')
        cls.elf = symbols.load(cls.root / 'sample.elf', roots=[('fixture', str(cls.root))])
        cls.pdb = symbols.load(cls.root / 'sample.pdb', roots=[('fixture', str(cls.root))])

    def test_local_statics_have_matching_distinct_source_identities(self):
        for inventory in (self.elf, self.pdb):
            locals = {s.identity for s in inventory.symbols if s.identity.endswith('::same')}
            self.assertEqual(locals, {'fixture/a.c::same', 'fixture/b.c::same'})
            self.assertEqual(len(inventory.warnings), 3)
            self.assertEqual({w.split(': ', 1)[1] for w in inventory.warnings}, {'ambiguous_union', 'tagged', 'grid'})

    def test_real_type_sizes_and_function_pointer_slots(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'thing')
            self.assertEqual(item.size, 16)
            self.assertTrue(item.typed)
            self.assertEqual(item.pointers, ((8, 4, 'data'), (12, 4, 'function')))
            number = next(s for s in inventory.symbols if s.identity == 'number')
            self.assertEqual(number.pointers, ())

    def test_array_pointer_slots_come_from_real_type_metadata(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'refs')
            self.assertEqual(item.size, 8)
            self.assertTrue(item.typed)
            self.assertEqual(item.pointers, ((0, 4, 'data'), (4, 4, 'data')))

    def test_function_local_static_has_source_and_function_identity(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'fixture/a.c::function::scoped')
            self.assertEqual(item.size, 4)
            self.assertTrue(item.typed)

    def test_volatile_scalar_and_callback_preserve_exact_types(self):
        for inventory in (self.elf, self.pdb):
            scalar = next(s for s in inventory.symbols if s.identity == 'volatile_value')
            callback = next(s for s in inventory.symbols if s.identity == 'callback')
            self.assertEqual(scalar.size, 4)
            self.assertTrue(scalar.typed)
            self.assertEqual(callback.size, 4)
            self.assertTrue(callback.typed)
            self.assertEqual(callback.pointers, ((0, 4, 'function'),))

    def test_only_readonly_literals_qualify_as_literal_evidence(self):
        for inventory in (self.elf, self.pdb):
            image = image_module.Image(inventory.image_path)
            literal = next(s for s in inventory.symbols if s.identity == 'literal')
            value = struct.unpack('<I', image.bytes_at(literal.address, 4))[0]
            self.assertEqual(image.readonly_c_string(value), b'dojo diagnostic')
            writable = next(s for s in inventory.symbols if s.identity == 'writable')
            self.assertIsNone(image.readonly_c_string(writable.address))

    def test_manifest_generation_uses_recorded_compiler_and_archived_images(self):
        with tempfile.TemporaryDirectory(prefix='dojo literal capture ü ') as temp:
            capture = Path(temp)
            build = capture / 'diagnostic-build'
            metadata = build / 'diagnostic/fixture/a.anchors.json'
            metadata.parent.mkdir(parents=True)
            wrapper = metadata.with_name('a.c')
            source = self.root / 'a.c'
            command = ['clang', '-m32', '-I' + str(self.root / 'headers'),
                       '-Xclang', '-ast-dump=json', '-fsyntax-only', str(source)]
            (build / 'compile_commands.json').write_text(json.dumps([
                {'file': str(wrapper), 'directory': str(self.root)}]))
            metadata.write_text(json.dumps({'unit': 'fixture/a.c', 'objects': ['literal'],
                'source_sha256': symbols.digest(source), 'command': command}))
            clients = []
            for inventory, platform in ((self.elf, 'linux'), (self.pdb, 'windows')):
                original = Path(inventory.image_path)
                image = capture / original.name
                shutil.copy2(original, image)
                debug = capture / 'sample.pdb' if platform == 'windows' else image
                if platform == 'windows':
                    shutil.copy2(self.root / 'sample.pdb', debug)
                clients.append({'platform': platform, 'image': str(image), 'symbol_file': str(debug),
                                'sha256': symbols.digest(image), 'symbol_sha256': symbols.digest(debug)})
            (capture / 'run.json').write_text(json.dumps({'clients': clients}))
            (capture / 'field-000030.json').write_text(json.dumps({'objects': [{
                'identity': 'literal', 'unknown_typed_references': [
                    {'readonly_bytes_evidence': {'same_c_string': True}}]}]}))
            output = literal_generator.generate(capture, build)
            generated = json.loads((output / 'generation.json').read_text())
            self.assertEqual(len(generated['manifests']), 2)
            for index, client in enumerate(clients):
                manifest = json.loads((output / ('client-%d.json' % index)).read_text())
                self.assertEqual(manifest['image_sha256'], client['sha256'])
                self.assertEqual(manifest['requested_owners'], ['literal'])
                self.assertFalse(manifest['production_metadata'])
            # A changed source stamp stops AST extraction; no stale-source fallback.
            recorded = json.loads(metadata.read_text())
            recorded['source_sha256'] = '0' * 64
            metadata.write_text(json.dumps(recorded))
            from unittest.mock import patch
            with patch.object(literal_generator.subprocess, 'run') as compiler:
                with self.assertRaisesRegex(ValueError, 'Source changed'):
                    literal_generator.generate(capture, build)
                compiler.assert_not_called()

    def test_compiler_literal_metadata_binds_real_images_and_compares_snapshot_pointers(self):
        result = subprocess.run(['clang', '-m32', '-I' + str(self.root / 'headers'),
            '-Xclang', '-ast-dump=json', '-fsyntax-only', str(self.root / 'a.c')],
            check=True, capture_output=True, text=True, timeout=30)
        records = literals.literal_declarations(json.loads(result.stdout), 'fixture/a.c',
                                               symbols.digest(self.root / 'a.c'))
        self.assertEqual({r['identity'] for r in records}, {'literal', 'embedded'})
        sides = []
        for inventory in (self.elf, self.pdb):
            manifest = {'schema': 1, 'image_sha256': inventory.image_sha256, 'anchors': records}
            refs = diff.References(inventory.symbols, inventory.image_path, manifest)
            pointer = next(s for s in inventory.symbols if s.identity == 'embedded')
            data = refs.image.bytes_at(pointer.address, 4)
            sides.append((pointer, data, refs))
        a, b = sides
        report = diff.compare_object(a[1], b[1], a[0], b[0], a[2], b[2])
        self.assertEqual(report['different_bytes'], 0)
        self.assertEqual(report['normalized_typed_references'][0]['reference'][0], 'literal')
        changed = struct.pack('<I', struct.unpack('<I', b[1])[0] + 1)
        self.assertGreater(diff.compare_object(a[1], changed, a[0], b[0], a[2], b[2])['different_bytes'], 0)

    def test_equal_literal_contents_do_not_verify_reference_identity(self):
        records = []
        for inventory in (self.elf, self.pdb):
            literal = next(s for s in inventory.symbols if s.identity == 'literal')
            image = image_module.Image(inventory.image_path)
            records.append((literal, image.bytes_at(literal.address, 4), diff.References([], inventory.image_path)))
        a, b = records
        report = diff.compare_object(a[1], b[1], a[0], b[0], a[2], b[2])
        self.assertGreater(report['different_bytes'], 0)
        unknown = report['unknown_typed_references'][0]
        self.assertTrue(unknown['readonly_bytes_evidence']['same_c_string'])
        self.assertFalse(unknown['readonly_bytes_evidence']['reference_identity_verified'])

    def test_real_sdk_packet_headers_supply_only_explicit_gpu_tag_slots(self):
        for inventory in (self.elf, self.pdb):
            for name, size in symbols.GPU_PACKET_SIZES.items():
                item = next(s for s in inventory.symbols if s.identity == 'packet_' + name)
                self.assertEqual(item.size, size, name)
                self.assertEqual(len(item.gpu_links), 1, name)
                self.assertEqual(item.gpu_links[0][:2], (0, 'tag'), name)
            fake = next(s for s in inventory.symbols if s.identity == 'fake_packet')
            self.assertFalse(fake.gpu_links)  # Same shape/tag spelling is insufficient.
            displays = next(s for s in inventory.symbols if s.identity == 'display_buffers')
            self.assertEqual(len(displays.gpu_links), 8204)
        left = {s.identity: s.gpu_links for s in self.elf.symbols if s.kind == 'data'}
        right = {s.identity: s.gpu_links for s in self.pdb.symbols if s.kind == 'data'}
        for name in [*('packet_' + n for n in symbols.GPU_PACKET_SIZES), 'display_buffers', 'packet_grid']:
            self.assertEqual(left[name], right[name], name)

    def test_union_sites_have_exact_array_paths_and_snapshot_controls(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'tagged')
            self.assertFalse(item.typed)
            self.assertEqual([u['path'] for u in item.unions], ['[0].param', '[1].param'])
            self.assertEqual([u['offset'] for u in item.unions], [4, 12])
            data = struct.pack('<H2xIH2xI', 1, 1004, 2, 0)
            before = bytes(data)
            observed = diff.observe_unions(data, item, diff.References([
                symbols.Symbol('target', 1000, 8, 'data')]))
            self.assertEqual(data, before)
            first = observed['[0].param']
            self.assertEqual(first['controls'][0]['path'], '[0].renderType')
            self.assertEqual(first['controls'][0]['raw_unsigned'], 1)
            self.assertIsNone(first['selected_member'])
            variants = {a['name']: a for a in first['alternatives']}
            self.assertEqual(variants['number']['pointer_interpretations'], [])
            self.assertEqual(variants['pointer']['pointer_interpretations'][0]['candidate_target'], ('target', 4))
            self.assertEqual(observed['[1].param']['controls'][0]['raw_unsigned'], 2)
            # Seeing an address-shaped value under one union alternative cannot
            # add a proven pointer slot or suppress the numeric difference.
            other = bytearray(data)
            struct.pack_into('<I', other, 4, 2004)
            report = diff.compare_object(data, other, item, item,
                diff.References([symbols.Symbol('target', 1000, 8, 'data')]),
                diff.References([symbols.Symbol('target', 2000, 8, 'data')]))
            self.assertGreater(report['different_bytes'], 0)
            self.assertFalse(report['normalized_typed_references'])

    def test_conditional_union_equivalence_requires_all_bytes_and_known_targets(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'ambiguous_union')
            def observed(value, target='target'):
                return diff.observe_unions(struct.pack('<I', value), item, diff.References([
                    symbols.Symbol(target, value - 4, 8, 'data')]))['<root>']
            a, b = observed(1004), observed(2004)
            self.assertEqual(diff.equivalent_union_alternatives(a, b), ['pointer'])
            self.assertIsNone(a['selected_member'])
            self.assertEqual(diff.equivalent_union_alternatives(a, observed(2004, 'different')), [])
            unknown = diff.observe_unions(struct.pack('<I', 2004), item, diff.References([]))['<root>']
            self.assertEqual(diff.equivalent_union_alternatives(a, unknown), [])
            self.assertEqual(diff.equivalent_union_alternatives(a, None), [])
            # A shorter alternative cannot conceal other union storage.
            a['size'] = b['size'] = 8
            a['bytes_hex'] += '01000000'
            b['bytes_hex'] += '02000000'
            self.assertEqual(diff.equivalent_union_alternatives(a, b), [])

    def test_multidimensional_array_union_paths_agree_between_formats(self):
        sites = []
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'grid')
            sites.append([(u['path'], u['offset'], u['size']) for u in item.unions])
        self.assertEqual(sites[0], sites[1])
        self.assertEqual(sites[0], [('[%d][%d].param' % (a, b), (a * 3 + b) * 8 + 4, 4)
                                    for a in range(2) for b in range(3)])

    def test_root_union_and_numeric_union_are_distinguished(self):
        for inventory in (self.elf, self.pdb):
            root = next(s for s in inventory.symbols if s.identity == 'ambiguous_union')
            self.assertEqual(len(root.unions), 1)
            self.assertEqual(root.unions[0]['path'], '<root>')
            numeric = next(s for s in inventory.symbols if s.identity == 'numeric_union')
            self.assertEqual(numeric.unions, ())
            with self.assertRaisesRegex(ValueError, 'Out-of-object union'):
                diff.observe_unions(b'\x00', root, diff.References([]))

    def test_numeric_union_and_enum_have_complete_pointer_free_layout(self):
        for inventory in (self.elf, self.pdb):
            for name in ('numeric_union', 'choice'):
                item = next(s for s in inventory.symbols if s.identity == name)
                self.assertEqual(item.size, 4)
                self.assertTrue(item.typed, (inventory.image_path, name))
                self.assertEqual(item.pointers, ())

    def test_nested_type_declarations_do_not_count_as_extra_storage(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'nested')
            self.assertTrue(item.typed)
            self.assertEqual(item.size, 8)
            self.assertEqual(item.pointers, ((4, 4, 'data'),))

    def test_pointer_numeric_union_requires_an_active_member_rule(self):
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'ambiguous_union')
            self.assertEqual(item.size, 4)
            self.assertFalse(item.typed)
            self.assertEqual(item.pointers, ())

    def test_bitfields_stay_numeric_and_adjacent_pointer_is_identified(self):
        records = []
        for inventory in (self.elf, self.pdb):
            item = next(s for s in inventory.symbols if s.identity == 'bitfields')
            self.assertEqual(item.size, 8)
            self.assertTrue(item.typed)
            self.assertEqual(item.pointers, ((4, 4, 'data'),))
            number = next(s for s in inventory.symbols if s.identity == 'number')
            records.append((item, number))
        a, b = records
        report = diff.compare_object(struct.pack('<II', 0x03001004, a[1].address),
                                     struct.pack('<II', 0x03002004, b[1].address),
                                     a[0], b[0], diff.References([a[1]]), diff.References([b[1]]))
        self.assertGreater(report['different_bytes'], 0)  # addr:24 is not a native pointer.
        self.assertEqual([r['offset'] for r in report['normalized_typed_references']], [4])

    def test_pdb_must_match_actual_executable(self):
        image = bytearray((self.root / 'sample.exe').read_bytes())
        start = image.index(b'RSDS') + 4
        image[start] ^= 1
        wrong = self.root / 'wrong.exe'
        wrong.write_bytes(image)
        with self.assertRaisesRegex(ValueError, 'GUID/age'):
            symbols.load(self.root / 'sample.pdb', image=wrong)


if __name__ == '__main__':
    unittest.main()
