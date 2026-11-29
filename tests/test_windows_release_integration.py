"""Exercise upstream launcher metadata/signing paths with Linux release helpers."""
import ast
import hashlib
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
import make_release as release


class WindowsReleaseIntegrationTest(unittest.TestCase):
    def test_launcher_metadata_matches_release_version_and_retains_icon_and_sdl(self):
        with tempfile.TemporaryDirectory(prefix='dojo release ü ') as temp:
            dist = Path(temp) / 'dist'
            with patch.object(release, 'DIST', str(dist)), \
                    patch.object(release, 'launcher_sdl', return_value=str(Path(temp) / 'SDL 64/SDL3.dll')), \
                    patch.object(release.subprocess, 'run') as run:
                release.build_launcher(str(dist / 'unsigned launcher'))
            args = run.call_args.args[0]
            self.assertIn('--noupx', args)
            self.assertEqual(Path(args[args.index('--icon') + 1]).read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
            self.assertEqual(args[args.index('--add-binary') + 1], str(Path(temp) / 'SDL 64/SDL3.dll') + release.os.pathsep + '.')
            resource = Path(args[args.index('--version-file') + 1])
            tree = ast.parse(resource.read_text())
            fixed = next(n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                         and n.func.id == 'FixedFileInfo')
            expected = tuple(map(int, release.version().split('.'))) + (0,)
            versions = {k.arg: ast.literal_eval(k.value) for k in fixed.keywords if k.arg in ('filevers', 'prodvers')}
            self.assertEqual(versions, {'filevers': expected, 'prodvers': expected})
            strings = {ast.literal_eval(n.args[0]): ast.literal_eval(n.args[1])
                       for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                       and n.func.id == 'StringStruct'}
            self.assertEqual(strings['FileVersion'], release.version())
            self.assertEqual(strings['ProductVersion'], release.version())

    def test_supplied_signed_launcher_is_preserved_and_linux_helpers_remain_packaged(self):
        ver = release.version()
        with tempfile.TemporaryDirectory(prefix='dojo signed ü ') as temp:
            root = Path(temp)
            (root / 'toolchain').mkdir()
            (root / 'toolchain/TOOLCHAIN_VERSION').write_text('2\n')
            files = ['launcher.pyw', 'dojo_paths.py', 'dojo_update.py', 'dojo_runtime.py', 'recomplauncher.json']
            for name in files:
                (root / name).write_text('DOJO_VERSION = "%s"\n' % ver if name == 'launcher.pyw' else 'fixture\n')
            supplied = root / 'signed launcher.exe'
            signed_bytes = b'MZ opaque signed-launcher fixture; preserve exact bytes'
            supplied.write_bytes(signed_bytes)

            def fake_decomp(destination):
                Path(destination).mkdir()
                (Path(destination) / 'source.c').write_text('/* asset-free source fixture */\n')

            with patch.object(release, 'HERE', str(root)), patch.object(release, 'DIST', str(root / 'dist')), \
                    patch.object(release, 'repository_files', return_value=files), \
                    patch.object(release, 'add_decomp', side_effect=fake_decomp), \
                    patch.object(release, 'collect_cmake_notices') as notices, \
                    patch.object(release, 'build_launcher') as build:
                release.main(str(supplied))
            build.assert_not_called()
            notices.assert_called_once()
            for suffix, prefix in (('windows.zip', 'Dojo-%s/' % ver), ('update.zip', '')):
                with zipfile.ZipFile(root / ('dist/Dojo-%s-%s' % (ver, suffix))) as archive:
                    self.assertEqual(archive.read(prefix + 'Dojo.exe'), signed_bytes)
                    for name in files:
                        self.assertIn(prefix + name, archive.namelist())
            with tarfile.open(root / ('dist/Dojo-%s-linux.tar.gz' % ver)) as archive:
                names = archive.getnames()
                self.assertFalse(any(n.endswith('/Dojo.exe') or '/toolchain/' in n for n in names))
                self.assertTrue(any(n.endswith('/dojo_update.py') for n in names))
            manifest = json.loads((root / 'dist/dojo-update.json').read_text())
            update = root / ('dist/Dojo-%s-update.zip' % ver)
            self.assertEqual(manifest['version'], ver)
            self.assertEqual(manifest['full']['prefix'], 'Dojo-%s/' % ver)
            self.assertEqual(manifest['update']['sha256'], hashlib.sha256(update.read_bytes()).hexdigest())
