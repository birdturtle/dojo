"""Literal ownership/alias evidence: synthetic bytes and asset-free compiler ASTs."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
try:
    from state_literals import LiteralReferences, literal_declarations
    from state_symbols import Symbol
finally:
    sys.path.pop(0)


class FixtureImage:
    def __init__(self, regions):
        self.regions = regions
        self.data = b''.join(struct.pack('<I?', base, readonly) + value for base, value, readonly in regions)

    def bytes_at(self, address, size, readonly=False):
        values = [value[address-base:address-base+size] for base, value, ro in self.regions
                  if (not readonly or ro) and base <= address and address + size <= base + len(value)]
        return values[0] if len(values) == 1 else None

    def readonly_bytes(self, address, size):
        return self.bytes_at(address, size, readonly=True)


def fixture(owners, storage):
    records, symbols, slots = [], [], []
    for i, (name, target, expected) in enumerate(owners):
        address = 0x10000 + i * 4
        symbols.append(Symbol(name, address, 4, 'data', pointers=((0, 4, 'data'),), typed=True))
        slots.append((address, struct.pack('<I', target), False))
        records.append({'identity': name, 'path': '<root>', 'offset': 0, 'object_size': 4,
                        'literal_hex': expected.hex(), 'source_unit': 'fixture.c', 'source_sha256': 'a' * 64})
    image = FixtureImage([*slots, *storage])
    manifest = {'schema': 1, 'image_sha256': hashlib.sha256(image.data).hexdigest(), 'anchors': records}
    return image, symbols, manifest


def refs(owners, storage):
    image, symbols, manifest = fixture(owners, storage)
    return LiteralReferences(manifest, image, symbols)


class LiteralIdentityTests(unittest.TestCase):
    def test_link_order_and_manifest_order_do_not_change_identity(self):
        a = refs([('a', 0x400000, b'one\0'), ('b', 0x400100, b'two\0')],
                 [(0x400000, b'one\0', True), (0x400100, b'two\0', True)])
        b = refs([('b', 0x500000, b'two\0'), ('a', 0x500100, b'one\0')],
                 [(0x500000, b'two\0', True), (0x500100, b'one\0', True)])
        self.assertEqual(a.name(0x400000), b.name(0x500100))
        self.assertEqual(a.name(0x400100), b.name(0x500000))

    def test_changed_full_literal_contents_change_identity(self):
        a = refs([('text', 0x400000, b'before\0after\0')], [(0x400000, b'before\0after\0', True)])
        b = refs([('text', 0x500000, b'before\0other\0')], [(0x500000, b'before\0other\0', True)])
        self.assertNotEqual(a.name(0x400000), b.name(0x500000))

    def test_relocation_preserves_owner_identity_and_interior_offset(self):
        a = refs([('text', 0x400000, b'hello\0')], [(0x400000, b'hello\0', True)])
        b = refs([('text', 0x500000, b'hello\0')], [(0x500000, b'hello\0', True)])
        self.assertEqual(a.name(0x400000), b.name(0x500000))
        self.assertEqual(a.name(0x400002), b.name(0x500002))
        self.assertNotEqual(a.name(0x400000), b.name(0x500002))
        self.assertIsNone(a.name(0x400006))  # One-past is not part of this object.

    def test_equal_text_at_distinct_objects_is_not_collapsed(self):
        r = refs([('a', 0x400000, b'same\0'), ('b', 0x400100, b'same\0')],
                 [(0x400000, b'same\0', True), (0x400100, b'same\0', True)])
        self.assertEqual(len(r.components), 2)
        self.assertNotEqual(r.name(0x400000), r.name(0x400100))

    def test_duplicate_pooling_graph_must_match_between_builds(self):
        a = refs([('a', 0x400000, b'same\0'), ('b', 0x400000, b'same\0')],
                 [(0x400000, b'same\0', True)])
        b = refs([('a', 0x500000, b'same\0'), ('b', 0x500000, b'same\0')],
                 [(0x500000, b'same\0', True)])
        split = refs([('a', 0x500000, b'same\0'), ('b', 0x500100, b'same\0')],
                     [(0x500000, b'same\0', True), (0x500100, b'same\0', True)])
        self.assertEqual(a.name(0x400000), b.name(0x500000))
        self.assertNotEqual(a.name(0x400000), split.name(0x500000))

    def test_suffix_pooling_preserves_relative_storage_relationships(self):
        a = refs([('full', 0x400000, b'prefixsuffix\0'), ('suffix', 0x400006, b'suffix\0')],
                 [(0x400000, b'prefixsuffix\0', True)])
        b = refs([('full', 0x500000, b'prefixsuffix\0'), ('suffix', 0x500006, b'suffix\0')],
                 [(0x500000, b'prefixsuffix\0', True)])
        self.assertEqual(a.name(0x400006), b.name(0x500006))
        self.assertEqual(len(a.components), 1)
        self.assertNotEqual(a.name(0x400000), a.name(0x400006))

    def test_bytes_after_embedded_nul_are_verified(self):
        image, symbols, manifest = fixture([('text', 0x400000, b'before\0after\0')],
                                           [(0x400000, b'before\0other\0', True)])
        with self.assertRaisesRegex(ValueError, 'Full source literal differs'):
            LiteralReferences(manifest, image, symbols)

    def test_writable_storage_wrong_image_and_missing_typed_slots_are_rejected(self):
        image, symbols, manifest = fixture([('text', 0x400000, b'hello\0')], [(0x400000, b'hello\0', False)])
        with self.assertRaisesRegex(ValueError, 'read-only'):
            LiteralReferences(manifest, image, symbols)
        manifest['image_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'executable/schema'):
            LiteralReferences(manifest, image, symbols)
        image, symbols, manifest = fixture([('text', 0x400000, b'hello\0')], [(0x400000, b'hello\0', True)])
        symbols[0].pointers = ()
        with self.assertRaisesRegex(ValueError, 'typed slot'):
            LiteralReferences(manifest, image, symbols)

    def test_duplicate_owner_and_out_of_bounds_metadata_are_rejected_without_mutation(self):
        image, symbols, manifest = fixture([('text', 0x400000, b'hello\0')], [(0x400000, b'hello\0', True)])
        saved, binary = copy.deepcopy(manifest), image.data
        LiteralReferences(manifest, image, symbols)
        self.assertEqual(manifest, saved)
        self.assertEqual(image.data, binary)
        manifest['anchors'].append(copy.deepcopy(manifest['anchors'][0]))
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            LiteralReferences(manifest, image, symbols)
        saved['anchors'][0]['offset'] = 4
        with self.assertRaisesRegex(ValueError, 'typed slot'):
            LiteralReferences(saved, image, symbols)


@unittest.skipUnless(shutil.which('clang'), 'Clang AST fixture unavailable')
class CompilerLiteralTests(unittest.TestCase):
    def test_compiler_extracts_full_narrow_literals_and_exact_array_positions(self):
        source = ('char *embedded="before\\0after";\n'
                  'char *grid[2][2]={{"a","b"},{"c","d"}};\n'
                  'const char *const qualified[2]={"x","y"};\n'
                  'static char *local="owned";\n'
                  'char *arithmetic="abcdef"+1; char array[]="not a pointer";\n'
                  'char *cast=(char *)"cast"; char *sparse[3]={[2]="late"};\n')
        with tempfile.TemporaryDirectory(prefix='dojo literal AST ü ') as temp:
            path = Path(temp) / 'fixture.c'
            path.write_text(source)
            result = subprocess.run(['clang', '--target=i686-linux-gnu', '-Xclang', '-ast-dump=json',
                                     '-fsyntax-only', str(path)], check=True, capture_output=True, text=True, timeout=30)
            records = literal_declarations(json.loads(result.stdout), 'fixture/fixture.c', 'a' * 64)
        embedded = next(r for r in records if r['identity'] == 'embedded')
        self.assertEqual(bytes.fromhex(embedded['literal_hex']), b'before\0after\0')
        grid = [r for r in records if r['identity'] == 'grid']
        self.assertEqual([(r['path'], r['offset']) for r in grid],
                         [('[0][0]', 0), ('[0][1]', 4), ('[1][0]', 8), ('[1][1]', 12)])
        self.assertTrue(all(r['object_size'] == 16 for r in grid))
        names = {r['identity'] for r in records}
        self.assertEqual(names, {'embedded', 'grid', 'qualified', 'fixture/fixture.c::local'})


if __name__ == '__main__':
    unittest.main()
