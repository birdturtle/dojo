"""Diagnostic anchoring must preserve the declared object, not weaken comparisons."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('dojo_anchor_fixture', ROOT / 'tools/diagnostic_state_anchors.py')
anchors = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(anchors)


class AnchorTests(unittest.TestCase):
    def test_preserves_pinned_flags_and_removes_only_compilation_outputs(self):
        entry = {'arguments': ['clang', '-O2', '-fwrapv', '-DTARGET_PC', '-Ipath with spaces', '-MD',
                               '-MT', 'object', '-MF', 'object.d', '-o', 'object', '-c', 'wrapper.c']}
        command = anchors.ast_command(entry, Path('original.c'))
        self.assertEqual(command[:5], entry['arguments'][:5])
        self.assertNotIn('-o', command)
        self.assertNotIn('-MD', command)
        self.assertEqual(command[-4:], ['-Xclang', '-ast-dump=json', '-fsyntax-only', 'original.c'])

    def test_reports_function_statics_and_tls_as_incomplete(self):
        tree = {'inner': [{'kind': 'VarDecl', 'name': 'state'},
            {'kind': 'VarDecl', 'name': 'external', 'storageClass': 'extern'},
            {'kind': 'VarDecl', 'name': 'defined_external', 'storageClass': 'extern', 'init': 'c'},
            {'kind': 'VarDecl', 'name': 'thread_state', 'tls': 'static'},
            {'kind': 'VarDecl', 'name': 'imported', 'inner': [{'kind': 'DLLImportAttr'}]},
            {'kind': 'FunctionDecl', 'name': 'function', 'inner': [{'kind': 'CompoundStmt', 'inner': [
                {'kind': 'VarDecl', 'name': 'local', 'storageClass': 'static'}]}]}]}
        names, unsupported = anchors.declarations(tree)
        self.assertEqual(names, ['defined_external', 'state'])
        self.assertEqual({v['name'] for v in unsupported}, {'local', 'thread_state', 'imported'})

    def test_exact_zig_ast_output_quirk_does_not_accept_real_compiler_errors(self):
        source = Path('/fixture/source.c')
        stdout = '{"kind":"TranslationUnitDecl"}'
        known = subprocess.CompletedProcess([], 1, stdout, str(source) + ':1:1: error: FileNotFound\n')
        self.assertEqual(anchors.parse_ast(known, source, '/pinned/zig-cc')['kind'], 'TranslationUnitDecl')
        for error in ('missing include', 'invalid C type', known.stderr + 'another error'):
            result = subprocess.CompletedProcess([], 1, stdout, error)
            with self.assertRaisesRegex(ValueError, 'AST failed'):
                anchors.parse_ast(result, source, '/pinned/zig-cc')
        with self.assertRaisesRegex(ValueError, 'AST failed'):
            anchors.parse_ast(known, source, 'clang')

    @unittest.skipUnless(shutil.which('clang'), 'Clang AST/IR fixture tool unavailable')
    def test_real_ast_anchors_prevent_boolean_storage_scalarization(self):
        with tempfile.TemporaryDirectory(prefix='dojo anchors ü ') as temp:
            root = Path(temp)
            source, output = root / 'original.c', root / 'wrapped.c'
            source.write_text('static int flag; int get(void){return flag;} void set(void){flag=1;}\n')
            commands = root / 'compile_commands.json'
            flags = ['clang', '--target=i686-pc-linux-gnu', '-O2', '-g', '-fwrapv']
            commands.write_text(json.dumps([{'directory': str(root), 'file': str(output),
                'arguments': [*flags, '-o', str(root / 'object.o'), '-c', str(output)]}]))
            subprocess.run([sys.executable, str(ROOT / 'tools/diagnostic_state_anchors.py'),
                '--source', str(source), '--output', str(output), '--commands', str(commands),
                '--unit', 'fixture/original.c', '--identifier', 'dojo_diag_abcd'], check=True, capture_output=True, timeout=30)
            before = subprocess.check_output([*flags, '-S', '-emit-llvm', str(source), '-o', '-'], text=True, timeout=30)
            after = subprocess.check_output([*flags, '-S', '-emit-llvm', str(output), '-o', '-'], text=True, timeout=30)
            self.assertRegex(before, r'@flag = .*global i1 false')
            self.assertRegex(after, r'@flag = .*global i32 0')
            self.assertEqual(source.read_text(), 'static int flag; int get(void){return flag;} void set(void){flag=1;}\n')
            metadata = json.loads(output.with_suffix('.anchors.json').read_text())
            self.assertEqual(metadata['objects'], ['flag'])
            self.assertFalse(metadata['production_metadata'])
            self.assertIn('-O2', metadata['command'])
            os.utime(output, ns=(1000000000, 1000000000))
            subprocess.run([sys.executable, str(ROOT / 'tools/diagnostic_state_anchors.py'),
                '--source', str(source), '--output', str(output), '--commands', str(commands),
                '--unit', 'fixture/original.c', '--identifier', 'dojo_diag_abcd'], check=True, capture_output=True, timeout=30)
            self.assertEqual(output.stat().st_mtime_ns, 1000000000)

    @unittest.skipUnless(all(shutil.which(tool) for tool in ('clang', 'lld-link', 'llvm-pdbutil', 'llvm-readobj')),
                         'LLVM PE/PDB fixture tools unavailable')
    def test_wrapped_source_keeps_exact_pdb_object_and_source_identity(self):
        spec = importlib.util.spec_from_file_location('anchor_state_symbols_fixture', ROOT / 'tools/state_symbols.py')
        symbols = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = symbols
        spec.loader.exec_module(symbols)
        with tempfile.TemporaryDirectory(prefix='dojo anchored pdb ü ') as temp:
            root = Path(temp)
            source = root / 'decomp/src/probe.c'
            source.parent.mkdir(parents=True)
            source.write_text('static int flag; int get(void){return flag;} void set(void){flag=1;} void entry(void){set();}\n')
            output = root / 'diagnostic/decomp/src/probe.c'
            output.parent.mkdir(parents=True)
            output.write_text(anchors.wrapper(source, 'decomp/src/probe.c', 'dojo_diag_abcd', ['flag']))
            obj, image, pdb = root / 'probe.c.obj', root / 'probe.exe', root / 'probe.pdb'
            subprocess.run(['clang', '--target=i686-w64-windows-gnu', '-g', '-gcodeview', '-O2', '-c',
                            str(output), '-o', str(obj)], check=True, capture_output=True, timeout=30)
            subprocess.run(['lld-link', '/entry:entry', '/subsystem:console', '/machine:x86', '/base:0x400000',
                '/debug', '/nodefaultlib', '/out:' + str(image), '/pdb:' + str(pdb), str(obj)],
                check=True, capture_output=True, timeout=30)
            inventory = symbols.load(pdb)
            flag = next(s for s in inventory.symbols if s.identity == 'decomp/src/probe.c::flag')
            self.assertEqual(flag.size, 4)
            self.assertTrue(flag.typed)


if __name__ == '__main__':
    unittest.main()
