import os
from pathlib import Path
import tempfile
import unittest
from dojo_paths import AppPaths


class PathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='dojo paths ü ')
        self.root = Path(self.tmp.name)
        self.resources = self.root / 'resources'
        self.resources.mkdir()
        self.addCleanup(self.tmp.cleanup)

    def paths(self, **kwargs):
        return AppPaths(self.resources, home=self.root / 'home', env=kwargs)

    def package(self):
        for name in ('src', 'sdk', 'shaders', 'tools', 'decomp', 'toolchain'):
            (self.resources / name).mkdir()
        for name in ('CMakeLists.txt', 'linux.ld', 'src/host.c', 'decomp/source.c'):
            (self.resources / name).write_text(name)
        (self.resources / 'toolchain/TOOLCHAIN_VERSION').write_text('linux-test\n')

    def test_xdg_and_relative_values(self):
        p = self.paths(XDG_CONFIG_HOME=str(self.root / 'custom config'), XDG_DATA_HOME='relative')
        p.initialize()
        self.assertEqual(p.config, self.root / 'custom config/dojo')
        self.assertEqual(p.data, self.root / 'home/.local/share/dojo')
        self.assertFalse((self.resources / 'launcher.json').exists())

    def test_windows_layout_is_unchanged(self):
        p = AppPaths(self.resources, windows=True, env={'APPIMAGE': '/ignored'})
        p.initialize()
        self.assertIsNone(p.appimage)
        self.assertEqual(p.data, self.resources)
        self.assertEqual(p.ini, self.resources / 'build/dojo.ini')
        self.assertEqual(p.toolchain, self.resources / 'toolchain')

    def test_migration_is_non_destructive(self):
        (self.resources / 'saves/bu00').mkdir(parents=True)
        (self.resources / 'saves/bu00/save').write_bytes(b'precious')
        (self.resources / 'launcher.json').write_text('{"disc":"original"}')
        p = self.paths()
        p.initialize()
        p.launcher_json.write_text('new')
        p.initialize()
        self.assertEqual(p.launcher_json.read_text(), 'new')
        self.assertEqual((p.saves / 'bu00/save').read_bytes(), b'precious')
        self.assertTrue((self.resources / 'saves/bu00/save').exists())

    def test_stable_mount_independent_workspace_and_invalidation(self):
        self.package()
        p = self.paths(APPIMAGE=str(self.root / 'Dojo ü.AppImage'))
        p.initialize()
        disc = self.root / 'original disc.bin'
        disc.write_bytes(b'game')
        first = p.select_build(disc, 'Release', p.decomp)
        import shutil
        other_mount = self.root / 'other AppImage mount'
        shutil.copytree(self.resources, other_mount)
        q = AppPaths(other_mount, home=self.root / 'home', env={'APPIMAGE': str(self.root / 'Dojo ü.AppImage')})
        q.initialize()
        self.assertEqual(first, q.select_build(disc, 'Release', q.decomp))
        self.assertNotEqual(first, q.select_build(disc, 'Debug', q.decomp))
        disc.write_bytes(b'new game')
        self.assertNotEqual(first, q.select_build(disc, 'Release', q.decomp))
        self.assertFalse(any(p.source.rglob('*.bin')))
        (p.saves / 'bu00').mkdir(parents=True)
        (p.saves / 'bu00/save').write_text('keep')
        import shutil
        shutil.rmtree(p.cache / 'builds')
        self.assertEqual((p.saves / 'bu00/save').read_text(), 'keep')

    def test_source_and_toolchain_changes_select_different_builds(self):
        self.package()
        p = self.paths(APPIMAGE=str(self.root / 'Dojo.AppImage'))
        p.initialize()
        disc = self.root / 'disc.bin'
        disc.write_bytes(b'original')
        first = p.select_build(disc, 'Release', p.decomp)
        (self.resources / 'src/host.c').write_text('updated source')
        q = self.paths(APPIMAGE=str(self.root / 'Dojo.AppImage'))
        q.initialize()
        second = q.select_build(disc, 'Release', q.decomp)
        self.assertNotEqual(first, second)
        (self.resources / 'toolchain/TOOLCHAIN_VERSION').write_text('linux-test-2')
        r = self.paths(APPIMAGE=str(self.root / 'Dojo.AppImage'))
        r.initialize()
        self.assertNotEqual(second, r.select_build(disc, 'Release', r.decomp))
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_all_custom_xdg_roots(self):
        env = {name: str(self.root / name / 'space ü') for name in
               ('XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME')}
        p = self.paths(**env)
        p.initialize()
        self.assertEqual(p.config, Path(env['XDG_CONFIG_HOME']) / 'dojo')
        self.assertEqual(p.data, Path(env['XDG_DATA_HOME']) / 'dojo')
        self.assertEqual(p.cache, Path(env['XDG_CACHE_HOME']) / 'dojo')
        self.assertTrue(p.logs.is_dir())

    def test_game_environment_preserves_server_and_separates_architectures(self):
        p = self.paths()
        env = p.game_env({'DOJO_SERVER': '127.0.0.1:7777', 'LD_LIBRARY_PATH': '/64bit', 'PYTHONHOME': '/python'})
        self.assertNotIn('LD_LIBRARY_PATH', env)
        self.assertNotIn('PYTHONHOME', env)
        self.assertEqual(env['DOJO_SERVER'], '127.0.0.1:7777')
        self.assertEqual(env['DOJO_CONFIG_FILE'], str(p.ini))


if __name__ == '__main__':
    unittest.main()
