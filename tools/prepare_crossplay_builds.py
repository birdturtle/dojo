#!/usr/bin/env python3
"""Prepare equivalent symbolized game builds locally; never upload player assets.

Uses the existing authoritative Windows SDK pins and existing Linux AppImage SDK.
On Linux, Windows compilation/execution uses an isolated Wine prefix as a preliminary
test environment. Native Windows validation is still required before claiming crossplay.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from fetch_toolchain import PACKAGES, TOOLCHAIN_VERSION, download, extract, trim_llvm_mingw, remove_unused
from make_release import launcher_constant

ROOT = Path(__file__).resolve().parent.parent


def windows_sdk(root):
    downloads = root / '_downloads'
    downloads.mkdir(parents=True, exist_ok=True)
    stamp = root / 'TOOLCHAIN_VERSION'
    if stamp.is_file() and stamp.read_text().strip() == TOOLCHAIN_VERSION and (root / 'llvm-mingw/bin/i686-w64-mingw32-clang.exe').is_file():
        return
    unpacked = set()
    for name, url, expected, folder, top in PACKAGES:
        archive = downloads / url.rsplit('/', 1)[-1]
        download(url, str(archive), expected)
        target = root / folder
        if archive.suffix != '.zip':
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(archive, target / archive.name)
            continue
        if folder not in unpacked and target.exists():
            shutil.rmtree(target)
        unpacked.add(folder)
        print('Unpacking pinned Windows SDK:', name, flush=True)
        extract(str(archive), str(target), top)
        if name == 'llvm-mingw':
            trim_llvm_mingw(str(target))
        remove_unused(name, str(target))
    stamp.write_text(TOOLCHAIN_VERSION + '\n')


def cache_value(cache, key):
    for line in cache.read_text().splitlines():
        if line.startswith(key + ':'):
            return line.split('=', 1)[1]
    raise ValueError('Missing ' + key + ' in ' + str(cache))


def inputs(args):
    if args.disc and args.decomp:
        return args.disc.expanduser().resolve(), args.decomp.expanduser().resolve()
    if args.disc or args.decomp:
        raise ValueError('Provide both --disc and --decomp, or neither to reuse the Linux client configuration')
    first = json.loads(args.from_clients.read_text())[0]
    cache = Path(first['game']).parent / 'CMakeCache.txt'
    return Path(first['disc']).expanduser().resolve(), Path(cache_value(cache, 'DOJO_DECOMP_DIR')).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform', choices=('linux', 'windows', 'both'), default='windows' if os.name == 'nt' else 'both')
    parser.add_argument('--from-clients', type=Path, default=ROOT / 'build/crossplay/clients.local.json')
    parser.add_argument('--disc', type=Path)
    parser.add_argument('--decomp', type=Path)
    parser.add_argument('--linux-sdk', type=Path, default=ROOT / 'toolchain-appimage')
    parser.add_argument('--jobs', type=int, default=2)
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    disc, decomp = inputs(args)
    if not disc.is_file() or disc.suffix.lower() != '.bin':
        raise ValueError('Original .bin disc not found')
    expected = launcher_constant('DECOMP_COMMIT')
    stamp = decomp / '.dojo-decomp'
    if stamp.is_file():
        actual = stamp.read_text().strip()
    else:
        actual = subprocess.check_output(['git', '-C', str(decomp), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != expected:
        raise ValueError('Use the launcher-pinned decompilation revision ' + expected)
    work = ROOT / 'build/crossplay'
    work.mkdir(parents=True, exist_ok=True)
    metadata = {'decomp_commit': expected, 'source_commit': subprocess.check_output(
        ['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip(), 'builds': []}
    platforms = ('linux', 'windows') if args.platform == 'both' else (args.platform,)
    for platform in platforms:
        build = work / (platform + '-diagnostic')
        build.mkdir(exist_ok=True)
        env = {key: value for key, value in os.environ.items() if not key.startswith('DOJO_')}
        for key in ('APPDIR', 'APPIMAGE', 'LD_LIBRARY_PATH', 'LD_PRELOAD', 'PYTHONHOME', 'PYTHONPATH'):
            env.pop(key, None)
        env['DOJO_SERVER'] = '127.0.0.1:9'
        prefix = None
        if platform == 'windows':
            sdk = work / 'windows-toolchain'
            if os.name != 'nt':
                if not shutil.which('wine') or not shutil.which('winepath'):
                    raise ValueError('Wine and winepath are required for preliminary Windows builds on Linux')
                prefix = work / 'wine-prefix'
                env['WINEPREFIX'] = str(prefix)
                env['WINEARCH'] = 'win64'
            windows_sdk(sdk)
            runner = ['wine'] if os.name != 'nt' else []
            def path(value):
                if os.name == 'nt':
                    return str(value).replace('\\', '/')
                return subprocess.check_output(['winepath', '-w', str(value)], env=env, text=True,
                                               timeout=120).strip().replace('\\', '/')
            cmake = [*runner, str(sdk / 'cmake/bin/cmake.exe')]
            python = sdk / 'python/python.exe'
        else:
            if os.name == 'nt':
                raise ValueError('Linux diagnostic builds require a Linux host')
            sdk = args.linux_sdk.resolve()
            path = str
            cmake = [str(sdk / 'cmake/bin/cmake')]
            python = sdk / 'python/bin/python3'
            runner = []
        configure = [*cmake, '-S', path(ROOT), '-B', path(build), '-G', 'Ninja',
            '-DCMAKE_BUILD_TYPE=RelWithDebInfo', '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON',
            '-DDOJO_ASM_DIAGNOSTICS=ON',
            '-DDOJO_STATE_ANCHORS=ON',
            '-DDOJO_TOOLCHAIN=' + path(sdk), '-DDOJO_DECOMP_DIR=' + path(decomp),
            '-DDOJO_DISC=' + path(disc), '-DPython3_EXECUTABLE=' + path(python)]
        log_path = work / ('build-' + platform + '.log')
        print('Building', platform, '(diagnostics:', log_path, ')', flush=True)
        with log_path.open('w') as log:
            subprocess.run(configure, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600)
            subprocess.run([*cmake, '--build', path(build), '--parallel', str(args.jobs)], env=env,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800)
        client = {'platform': platform, 'game': str(build / ('dojo.exe' if platform == 'windows' else 'dojo')),
                  'disc': str(disc), 'runner': runner}
        if prefix:
            client['wine_prefix'] = str(prefix)
        (work / ('clients.' + platform + '.json')).write_text(json.dumps([client, client], indent=2) + '\n')
        compiler = [*runner, str(sdk / 'llvm-mingw/bin/i686-w64-mingw32-clang.exe'), '--version'] if platform == 'windows' else [str(sdk / 'zig/zig'), 'cc', '--version']
        metadata['builds'].append({'client': client, 'configure': configure,
            'compiler_version': subprocess.check_output(compiler, env=env, text=True, timeout=60),
            'toolchain_version': (sdk / 'TOOLCHAIN_VERSION').read_text().strip(), 'cache': str(build / 'CMakeCache.txt'),
            'compile_commands': str(build / 'compile_commands.json')})
        (work / 'diagnostic-builds.json').write_text(json.dumps(metadata, indent=2) + '\n')
        print('Ready:', work / ('clients.' + platform + '.json'), flush=True)
    if len(metadata['builds']) == 2:
        (work / 'clients.mixed.json').write_text(json.dumps([v['client'] for v in metadata['builds']], indent=2) + '\n')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit('Diagnostic build preparation failed; retained build logs: ' + str(error))
