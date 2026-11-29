import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from assemble_release_manifest import assemble
from fetch_toolchain import LINUX_APPIMAGE_VERSION


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dist = Path(self.tmp.name)
        self.ver = '0.1.12'
        self.entries = {}
        for suffix in ('windows.zip', 'update.zip', 'linux.tar.gz', 'linux-x86_64.AppImage'):
            name = 'Dojo-%s-%s' % (self.ver, suffix)
            data = suffix.encode()
            (self.dist / name).write_bytes(data)
            self.entries[suffix] = {'url': 'https://example.test/' + name, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
        self.windows = {'version': self.ver, 'notes': 'notes', 'toolchain': '2',
                        'full': dict(self.entries['windows.zip'], prefix='Dojo-0.1.12/'), 'update': self.entries['update.zip']}
        (self.dist / 'dojo-update.json').write_text(json.dumps(self.windows))
        self.linux = {'version': self.ver, 'linux': {'x86_64': dict(self.entries['linux-x86_64.AppImage'],
                       format='appimage', toolchain=LINUX_APPIMAGE_VERSION)}}
        (self.dist / 'dojo-linux.json').write_text(json.dumps(self.linux))

    def test_assembly_preserves_all_windows_metadata(self):
        result = assemble(self.dist, self.ver)
        for key, value in self.windows.items():
            self.assertEqual(result[key], value)
        self.assertEqual(result['linux'], self.linux['linux'])
        self.assertEqual(len((self.dist / 'SHA256SUMS').read_text().splitlines()), 4)

    def test_rejects_version_mismatch_and_modified_or_missing_artifacts(self):
        with self.assertRaises(ValueError):
            assemble(self.dist, '0.1.13')
        path = self.dist / ('Dojo-%s-linux-x86_64.AppImage' % self.ver)
        path.write_bytes(b'damaged')
        with self.assertRaises(ValueError):
            assemble(self.dist, self.ver)
        path.unlink()
        with self.assertRaises(ValueError):
            assemble(self.dist, self.ver)

    def test_rejects_cross_platform_artifact_and_invalid_windows_prefix(self):
        for field, value in [('full', self.entries['linux-x86_64.AppImage']),
                             ('full', dict(self.entries['windows.zip'], prefix='wrong/')),
                             ('update', self.entries['windows.zip'])]:
            manifest = dict(self.windows, **{field: value})
            (self.dist / 'dojo-update.json').write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                assemble(self.dist, self.ver)


if __name__ == '__main__':
    unittest.main()
