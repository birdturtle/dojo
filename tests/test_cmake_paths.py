"""Run the real asset custom command with synthetic inputs and shell-sensitive paths."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(shutil.which('cmake') and shutil.which('ninja'), 'requires CMake and Ninja')
class CMakePathsTest(unittest.TestCase):
    def test_asset_command_preserves_disc_and_workspace_arguments(self):
        project = Path(__file__).resolve().parent.parent
        cmake = (project / 'CMakeLists.txt').read_text()
        start = cmake.index('set(GENERATED_DIR ')
        end = cmake.index('\nif(DOJO_PLATFORM', start)
        command = cmake[start:end]
        with tempfile.TemporaryDirectory(prefix="dojo ü (build) '") as tmp:
            root = Path(tmp)
            source, build, decomp = root / 'source files', root / 'build files', root / 'decomp files'
            (source / 'tools').mkdir(parents=True)
            (decomp / 'config/bushidoblade').mkdir(parents=True)
            (decomp / 'config/bushidoblade/assets.tsv').write_text('fixture')
            disc = root / 'Bushido Blade (USA).bin'
            disc.write_bytes(b'synthetic fixture, not disc data')
            (source / 'tools/extract_assets.py').write_text('''import json, pathlib, sys
output = pathlib.Path(sys.argv[2]) / 'content/now_loading.inc'
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(sys.argv[1:]))
''')
            def literal(path):
                return '[[' + str(path) + ']]'
            (source / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(quoting NONE)\n'
                + 'set(Python3_EXECUTABLE ' + literal(Path(sys.executable)) + ')\n'
                + 'find_package(Python3 REQUIRED COMPONENTS Interpreter)\n'
                + 'set(DOJO_DISC ' + literal(disc) + ')\n'
                + 'set(REPO_ROOT ' + literal(decomp) + ')\n' + command)
            subprocess.run(['cmake', '-S', str(source), '-B', str(build), '-G', 'Ninja'], check=True, capture_output=True)
            subprocess.run(['cmake', '--build', str(build), '--target', 'game_assets'], check=True, capture_output=True)
            actual = json.loads((build / 'generated/content/now_loading.inc').read_text())
            self.assertEqual(actual, [str(disc), str(build / 'generated'), str(decomp)])


if __name__ == '__main__':
    unittest.main()
