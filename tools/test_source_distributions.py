#!/usr/bin/env python3
"""Smoke-test the actual checkout and Linux tarball GUI using the packaged Python/Tk."""
import argparse
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile


def smoke(source, runtime, root):
    env = dict(os.environ, RECOMPLAUNCHER='1', DOJO_SERVER='127.0.0.1:7777',
               XDG_CONFIG_HOME=str(root / 'config'), XDG_DATA_HOME=str(root / 'data'),
               XDG_CACHE_HOME=str(root / 'cache'))
    for key in ('APPIMAGE', 'APPDIR', 'LD_LIBRARY_PATH', 'LD_PRELOAD', 'PYTHONHOME', 'PYTHONPATH'):
        env.pop(key, None)
    code = '''import runpy,sys,tkinter as tk
from pathlib import Path
source=Path(sys.argv[1]);sys.path.insert(0,str(source))
module=runpy.run_path(str(source/'launcher.pyw'),run_name='distribution_smoke')
assert Path(module['PORT_DIR']) == source
assert Path(module['BUILD_DIR']) == source/'build'
assert Path(module['INI']) != source/'build/dojo.ini'
root=tk.Tk(className='dojo');module['Launcher'](root)
root.after(300,root.destroy);root.mainloop()
'''
    subprocess.run([str(runtime), '-I', '-c', code, str(source)], env=env, cwd=root, check=True, timeout=60)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--tarball', type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix='dojo source smoke ü ') as tmp:
        root = Path(tmp)
        unpacked = root / 'tarball'
        unpacked.mkdir()
        with tarfile.open(args.tarball) as archive:
            archive.extractall(unpacked, filter='data')
        source = next(unpacked.iterdir())
        assert not (source / 'Dojo.exe').exists()
        assert not (source / 'toolchain').exists()
        assert not (source / 'recomplauncher.json').exists()
        assert (source / 'launcher.pyw').stat().st_mode & 0o111
        for name, tree in [('checkout', Path(__file__).resolve().parent.parent), ('tarball', source)]:
            profile = root / name
            profile.mkdir(exist_ok=True)
            smoke(tree, args.runtime.resolve(), profile)
            print('PASS: %s GUI opens with XDG data and its existing local build layout' % name)


if __name__ == '__main__':
    main()
