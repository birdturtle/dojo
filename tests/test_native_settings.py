"""Compile the real settings module with input stubs; no game/decompilation assets are involved."""
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


def has_sdl():
    if not shutil.which('gcc') or not shutil.which('pkg-config'):
        return False
    return subprocess.run(['pkg-config', '--exists', 'sdl3']).returncode == 0


@unittest.skipUnless(has_sdl(), 'requires the host SDL3 development headers and gcc')
class NativeSettingsTest(unittest.TestCase):
    def test_external_configuration_and_bindings_survive_a_real_native_restart(self):
        root = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory(prefix='dojo settings ü ') as tmp:
            tmp = Path(tmp)
            source = tmp / 'settings_test.c'
            names = ','.join('{"b%d","b%d",0}' % (i, i) for i in range(14))
            source.write_text('''#include <stdlib.h>
#include <string.h>
#include "settings.h"
#include "input.h"
const InputButton INPUT_BUTTONS[] = {''' + names + '''};
void InputDefaultBindings(int button) {(void)button;}
void InputDefaultMenuCombo(void) {}
int main(int argc, char **argv) {
    setenv("DOJO_CONFIG_FILE", argv[1], 1);
    SettingsLoad(0);
    if (argc > 2 && strcmp(argv[2], "write") == 0) {
        g_settings.volume = 37;
        g_settings.binds[0][0] = 0x30004;
        SettingsSave();
        return 0;
    }
    return g_settings.volume != 37 || g_settings.binds[0][0] != 0x30004;
}
''')
            flags = shlex.split(subprocess.check_output(['pkg-config', '--cflags', '--libs', 'sdl3'], text=True))
            binary = tmp / 'settings-test'
            subprocess.run(['gcc', str(source), str(root / 'src/settings.c'), '-I' + str(root / 'src'),
                            '-o', str(binary)] + flags, check=True)
            config = tmp / 'separate config/dojo.ini'
            config.parent.mkdir()
            subprocess.run([str(binary), str(config), 'write'], cwd=tmp, check=True)
            subprocess.run([str(binary), str(config), 'read'], cwd=tmp, check=True)
            self.assertIn('volume = 37', config.read_text())
            self.assertFalse((tmp / 'dojo.ini').exists())


if __name__ == '__main__':
    unittest.main()
