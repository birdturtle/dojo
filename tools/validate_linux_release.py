#!/usr/bin/env python3
"""Fail closed on mixed architectures, missing runtime files, or a raised glibc baseline."""
from pathlib import Path
import re
import subprocess
import sys


def validate(appdir):
    root = appdir / 'usr/share/dojo'
    for name in ('AppRun', 'dojo.desktop', 'dojo.png'):
        if not (appdir / name).is_file():
            raise ValueError('Missing ' + name)
    for name in ('launcher.pyw', 'dojo_paths.py', 'tools/appimage_bootstrap.py', 'CMakeLists.txt',
                 'decomp/.dojo-decomp', 'toolchain/TOOLCHAIN_VERSION', 'THIRD_PARTY.md'):
        if not (root / name).is_file():
            raise ValueError('Missing ' + name)
    for p in appdir.rglob('*'):
        if not p.is_file():
            continue
        if p.suffix in ('.bin', '.iso', '.cue') or 'generated' in p.relative_to(appdir).parts:
            raise ValueError('Forbidden game asset/build output: ' + str(p))
        with p.open('rb') as f:
            header = f.read(20)
        if header[:4] != b'\x7fELF':
            continue
        # Zig itself contains target libraries, which are compiler inputs rather than runtime programs.
        if 'zig/lib' in str(p):
            continue
        expected = 1 if 'i686-linux-gnu' in str(p) or p.name == 'probe-i686' else 2
        if header[4] != expected:
            raise ValueError('Wrong ELF architecture: ' + str(p))
        symbols = subprocess.run(['readelf', '--version-info', str(p)], check=True, capture_output=True, text=True).stdout
        versions = [tuple(map(int, v.split('.'))) for v in re.findall(r'GLIBC_([\d.]+)', symbols)]
        if any(v > (2, 31) for v in versions):
            raise ValueError('Requires glibc newer than 2.31: ' + str(p))
    subprocess.run([str(appdir / 'AppRun'), '--self-test'], check=True)


if __name__ == '__main__':
    validate(Path(sys.argv[1]).resolve())
