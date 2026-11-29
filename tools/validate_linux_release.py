#!/usr/bin/env python3
"""Fail closed on mixed architectures, missing runtime files, or a raised glibc baseline."""
from pathlib import Path
import json
import re
import subprocess
import sys
from fetch_toolchain import LINUX_RELEASE_NOTICES, sha256


def validate(appdir):
    root = appdir / 'usr/share/dojo'
    for name in ('AppRun', 'dojo.desktop', 'dojo.png'):
        if not (appdir / name).is_file():
            raise ValueError('Missing ' + name)
    for name in ('launcher.pyw', 'dojo_paths.py', 'tools/appimage_bootstrap.py', 'CMakeLists.txt',
                 'decomp/.dojo-decomp', 'toolchain/TOOLCHAIN_VERSION', 'THIRD_PARTY.md'):
        if not (root / name).is_file():
            raise ValueError('Missing ' + name)
    for name, _, expected in LINUX_RELEASE_NOTICES:
        notice = root / 'third_party' / name
        if not notice.is_file() or sha256(str(notice)) != expected:
            raise ValueError('Missing or altered third-party notice: ' + name)
    if not (root / 'third_party/cmake/Copyright.txt').is_file():
        raise ValueError('Missing CMake copyright notice')
    audit = []
    for p in appdir.rglob('*'):
        if not p.is_file():
            continue
        if (p.suffix in ('.bin', '.iso', '.cue') and 'toolchain' not in p.relative_to(appdir).parts) or 'game_files' in p.relative_to(appdir).parts or 'generated' in p.relative_to(appdir).parts:
            raise ValueError('Forbidden game asset/build output: ' + str(p))
        with p.open('rb') as f:
            header = f.read(20)
        if header[:4] != b'\x7fELF':
            continue
        # Zig itself contains target libraries, which are compiler inputs rather than runtime programs.
        if 'zig/lib' in str(p):
            continue
        expected = 1 if 'i686-linux-gnu' in str(p) or p.name == 'probe-i686' else 2
        machine = int.from_bytes(header[18:20], 'little')
        if header[4] != expected or machine != (3 if expected == 1 else 62):
            raise ValueError('Wrong ELF architecture: ' + str(p))
        symbols = subprocess.run(['readelf', '--version-info', str(p)], check=True, capture_output=True, text=True).stdout
        versions = [tuple(map(int, v.split('.'))) for v in re.findall(r'GLIBC_([\d.]+)', symbols)]
        needed = subprocess.run(['readelf', '--dynamic', str(p)], check=True, capture_output=True, text=True).stdout
        audit.append({'file': str(p.relative_to(appdir)), 'architecture': 'i686' if expected == 1 else 'x86_64',
                      'glibc': '.'.join(map(str, max(versions))) if versions else None,
                      'needed': re.findall(r'\(NEEDED\).*?\[(.*?)\]', needed)})
        if any(v > (2, 31) for v in versions):
            raise ValueError('Requires glibc newer than 2.31: ' + str(p))
    (root / 'RUNTIME_DEPENDENCIES.json').write_text(json.dumps(audit, indent=2) + '\n')
    subprocess.run([str(appdir / 'AppRun'), '--self-test'], check=True)


if __name__ == '__main__':
    validate(Path(sys.argv[1]).resolve())
