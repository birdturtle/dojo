"""Exercise platform integration without needing a Tk display or proprietary game files."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {'XDG_CONFIG_HOME': self.tmp.name + '/config', 'XDG_DATA_HOME': self.tmp.name + '/data',
               'XDG_CACHE_HOME': self.tmp.name + '/cache'}
        self.environment = patch.dict(os.environ, env)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        tk = MagicMock()
        with patch.dict('sys.modules', {'tkinter': tk}):
            loader = importlib.machinery.SourceFileLoader('test_dojo_launcher', str(Path(__file__).resolve().parent.parent / 'launcher.pyw'))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            self.module = importlib.util.module_from_spec(spec)
            loader.exec_module(self.module)

    def test_explicit_python_and_toolchain_for_linux_cmake(self):
        m = self.module
        m.BUILD_DIR = self.tmp.name + '/build'
        command = m.cmake_configure('Release', self.tmp.name + '/decomp', self.tmp.name + '/disc ü.bin')
        self.assertIn('-DDOJO_TOOLCHAIN=' + m.TOOLCHAIN, command)
        self.assertTrue(any(s.startswith('-DPython3_EXECUTABLE=') for s in command))
        self.assertIn('-DDOJO_DISC=' + self.tmp.name + '/disc ü.bin', command)
        self.assertIn('x86-linux-gnu.2.31', (Path(m.__file__).parent / 'CMakeLists.txt').read_text())

    def test_version_comparison(self):
        key = self.module.version_key
        self.assertGreater(key('0.1.13'), key('0.1.12'))
        self.assertLess(key('0.1.9'), key('0.1.12'))
        self.assertEqual(key('v0.1.12'), key('0.1.12'))

    def launcher(self):
        obj = self.module.Launcher.__new__(self.module.Launcher)
        obj.update_state = 'ready'
        obj.update_wanted = True
        obj.update = {'version': '0.1.13'}
        obj.busy = None
        obj.game_running = MagicMock(return_value=False)
        obj.root = MagicMock()
        obj.show_banner = MagicMock()
        return obj

    def test_install_is_deferred_during_build_and_game(self):
        for busy, running in [('build', False), (None, True)]:
            with self.subTest(busy=busy, running=running):
                obj = self.launcher()
                obj.busy = busy
                obj.game_running.return_value = running
                obj.maybe_install_update()
                obj.root.after.assert_not_called()
                with patch('subprocess.Popen') as spawn:
                    obj.install_update()
                    spawn.assert_not_called()

    def test_no_install_when_not_requested_or_not_ready(self):
        for state, wanted in [('downloading', True), ('ready', False), ('failed', True)]:
            obj = self.launcher()
            obj.update_state, obj.update_wanted = state, wanted
            obj.maybe_install_update()
            obj.root.after.assert_not_called()

    def test_windows_updater_script_and_recomp_configuration_unchanged(self):
        import hashlib
        root = Path(self.module.__file__).parent
        self.assertEqual(hashlib.sha256(self.module.UPDATE_SCRIPT.encode()).hexdigest(),
                         '2b51068bf100d4a431614c6fcc136b28e91844b55d1ebb57c7a15a86fab3c908')
        # Baseline: fork commit 0fb937bc0a6c7a74e56cffdf70a4b4fccae76f2f.
        protected = {
            'linux.ld': 'c7774e8a9251e30e118029a150f9f631aa54a9de3d07c1a282a503ec9e06063f',
            'recomplauncher.json': '63c42fbbb424b2baf9063f4d7523bdc0f83123e1ae3812f086c41332fc5bbced',
            'src/netplay.c': 'a4b90694c302df7f7e11c9c160137f09615db09a6469331b64b6bd2e601f8a0a',
            'src/online.c': 'd65487db831ff014ff608d8cb6d97867904f262c91a9f516bcc41b047dd06980',
            'src/savestate.c': '8c385cafc11d4839a20e5d6de54d601f1c452d9e9dd62aa1e14544296783c8ee',
        }
        for name, expected in protected.items():
            contents = (root / name).read_bytes()
            if name == 'src/online.c':
                self.assertIn(b'#define SIM_REVISION    9\n', contents)
                contents = contents.replace(b'/* CROSSPLAY_INPUT_FIX_REVISION: 9 defines analog bytes for digital/disconnected pads. */\n', b'')
                contents = contents.replace(b'#define SIM_REVISION    9\n', b'#define SIM_REVISION    8\n')
            if name == 'src/netplay.c':
                # Crossplay phase A adds opt-in settled-state diagnostics only.
                # The original transport/hash/snapshot implementation must still match.
                import re
                contents = re.sub(rb'            /\* CROSSPLAY_TRACE_BEGIN.*?            /\* CROSSPLAY_TRACE_END \*/\n',
                                  b'', contents, flags=re.S)
            self.assertEqual(hashlib.sha256(contents).hexdigest(), expected, name)



if __name__ == '__main__':
    unittest.main()
