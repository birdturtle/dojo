"""Offline state diagnostics: real debug formats, synthetic values, no game assets."""
import importlib.util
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
diff = module('dojo_statediff_fixture', 'statediff.py')


class ReferenceTests(unittest.TestCase):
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
        (cls.root / 'a.c').write_text('struct Thing { char tag; int count; struct Thing *next; int (*action)(int); };\n'
            'static int same=19; int number=0x00401234; int function(int x){return x+same;}\n'
            'struct Thing thing={3,17,&thing,function}; struct Thing *refs[2]={&thing,0}; extern int other(void);\n'
            'void entry(void){number=function(thing.count)+other();}\n')
        (cls.root / 'b.c').write_text('static int same=27; int other(void){return same;}\n')
        def run(*args):
            subprocess.run(list(map(str, args)), check=True, capture_output=True, timeout=60)
        for name in ('a', 'b'):
            run('clang', '--target=i686-pc-windows-msvc', '-gcodeview', '-g', '-O0', '-c', cls.root / (name + '.c'),
                '-o', cls.root / (name + '.obj'))
        run('lld-link', '/entry:entry', '/subsystem:console', '/machine:x86', '/base:0x400000', '/debug', '/nodefaultlib',
            '/out:' + str(cls.root / 'sample.exe'), '/pdb:' + str(cls.root / 'sample.pdb'), cls.root / 'a.obj', cls.root / 'b.obj')
        run('clang', '-m32', '-g', '-gdwarf-4', '-O0', '-fno-pie', '-ffreestanding', '-nostdlib', '-no-pie', '-fuse-ld=lld',
            '-Wl,-e,entry', '-Wl,--image-base=0x400000', cls.root / 'a.c', cls.root / 'b.c', '-o', cls.root / 'sample.elf')
        cls.elf = symbols.load(cls.root / 'sample.elf', roots=[('fixture', str(cls.root))])
        cls.pdb = symbols.load(cls.root / 'sample.pdb', roots=[('fixture', str(cls.root))])

    def test_local_statics_have_matching_distinct_source_identities(self):
        for inventory in (self.elf, self.pdb):
            locals = {s.identity for s in inventory.symbols if s.identity.endswith('::same')}
            self.assertEqual(locals, {'fixture/a.c::same', 'fixture/b.c::same'})
            self.assertFalse(inventory.warnings)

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
