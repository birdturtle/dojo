"""Build SDL's two architectures on the release baseline, without changing the game compiler."""
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess


def build_sdl(root):
    root = Path(root)
    libc, version = platform.libc_ver()
    if libc != 'glibc' or tuple(map(int, version.split('.'))) > (2, 31):
        raise SystemExit('Build the Linux runtime in the documented Debian bullseye (glibc 2.31) container')
    cmake = str(root / 'cmake/bin/cmake')
    ninja = str(root / 'ninja/ninja')
    source = root / '_sdl-source'
    for arch, bits in (('i686', '32'), ('x86_64', '64')):
        build = root / ('_sdl-build-' + arch)
        dest = root / 'deps/SDL3' / (arch + '-linux-gnu')
        env = dict(os.environ, PKG_CONFIG_LIBDIR='/usr/lib/' + ('i386' if bits == '32' else 'x86_64') + '-linux-gnu/pkgconfig:/usr/share/pkgconfig')
        subprocess.run([cmake, '-S', str(source), '-B', str(build), '-G', 'Ninja',
                        '-DCMAKE_MAKE_PROGRAM=' + ninja, '-DCMAKE_BUILD_TYPE=Release',
                        '-DCMAKE_C_COMPILER=/usr/bin/gcc', '-DCMAKE_C_FLAGS=-m' + bits,
                        '-DCMAKE_SHARED_LINKER_FLAGS=-m' + bits,
                        '-DCMAKE_INSTALL_PREFIX=' + str(dest), '-DCMAKE_INSTALL_LIBDIR=lib',
                        '-DSDL_SHARED=ON', '-DSDL_STATIC=OFF', '-DSDL_TESTS=OFF', '-DSDL_EXAMPLES=OFF',
                        '-DSDL_DEPS_SHARED=ON', '-DSDL_X11=ON', '-DSDL_WAYLAND=ON',
                        '-DSDL_ALSA=ON', '-DSDL_PULSEAUDIO=ON', '-DSDL_HIDAPI=ON',
                        '-DSDL_WAYLAND_LIBDECOR=OFF', '-DSDL_KMSDRM=OFF'], env=env, check=True)
        subprocess.run([cmake, '--build', str(build), '--parallel', '2'], env=env, check=True)
        # A successful configure can silently disable missing backends. Refuse such a release.
        config = next(build.rglob('SDL_build_config.h')).read_text()
        for macro in ('SDL_VIDEO_DRIVER_X11', 'SDL_VIDEO_DRIVER_WAYLAND', 'SDL_AUDIO_DRIVER_ALSA',
                      'SDL_AUDIO_DRIVER_PULSEAUDIO', 'SDL_JOYSTICK_HIDAPI'):
            if not re.search(r'^#define ' + macro + r' 1$', config, re.M):
                raise SystemExit('SDL backend missing: ' + macro)
        subprocess.run([cmake, '--install', str(build)], env=env, check=True)
        shutil.copy2(source / 'LICENSE.txt', dest / 'LICENSE.txt')
        shutil.rmtree(build)
    shutil.rmtree(source)
    python = root / 'python/bin/python3'
    subprocess.run([str(python), '-I', '-c', 'import tkinter, ssl, ctypes; print(tkinter.Tcl().eval("info patchlevel"))'], check=True)


def build_glslang(root, pinned):
    """Compile the existing shader compiler version on the same baseline as SDL."""
    root = Path(root)
    source, build = root / '_glslang-source', root / '_glslang-build'
    if source.exists():
        shutil.rmtree(source)
    source.mkdir()
    subprocess.run(['git', 'init', str(source)], check=True)
    subprocess.run(['git', '-C', str(source), 'fetch', '--depth=1', pinned[0], pinned[1]], check=True)
    subprocess.run(['git', '-C', str(source), 'checkout', '--detach', 'FETCH_HEAD'], check=True)
    actual = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if actual != pinned[1]:
        raise SystemExit('Shader compiler source does not match its pinned Git object checksum')
    cmake = str(root / 'cmake/bin/cmake')
    subprocess.run([cmake, '-S', str(source), '-B', str(build), '-G', 'Ninja',
                    '-DCMAKE_MAKE_PROGRAM=' + str(root / 'ninja/ninja'), '-DCMAKE_BUILD_TYPE=Release',
                    '-DENABLE_OPT=OFF', '-DBUILD_EXTERNAL=OFF', '-DGLSLANG_TESTS=OFF',
                    '-DCMAKE_EXE_LINKER_FLAGS=-static-libstdc++ -static-libgcc'], check=True)
    subprocess.run([cmake, '--build', str(build), '--parallel', '2'], check=True)
    dest = root / 'deps/glslang/bin'
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(build / 'StandAlone/glslang', dest / 'glslang')
    shutil.rmtree(build)
    shutil.rmtree(source)


def bundle_cpp_runtime(root):
    """Bundle redistributable GNU C++ support for the x86_64 build tools, never glibc or drivers."""
    root = Path(root)
    dest = root / 'runtime64/lib'
    dest.mkdir(parents=True, exist_ok=True)
    for compiler, library in (('g++', 'libstdc++.so.6'), ('gcc', 'libgcc_s.so.1')):
        source = subprocess.check_output([compiler, '-print-file-name=' + library], text=True).strip()
        if not Path(source).is_file():
            raise SystemExit('Missing baseline compiler runtime: ' + library)
        shutil.copy2(source, dest / library)
    for path, extra in ((root / 'cmake/bin/cmake', '$ORIGIN/../../runtime64/lib'),
                        (root / 'ninja/ninja', '$ORIGIN/../runtime64/lib'),
                        (dest / 'libstdc++.so.6', '$ORIGIN')):
        dynamic = subprocess.check_output(['readelf', '--dynamic', str(path)], text=True)
        if '(NEEDED)' not in dynamic:
            continue
        old = subprocess.check_output(['patchelf', '--print-rpath', str(path)], text=True).strip()
        subprocess.run(['patchelf', '--set-rpath', extra + (':' + old if old else ''), str(path)], check=True)
    license_dir = root / 'runtime64/licenses'
    license_dir.mkdir(parents=True, exist_ok=True)
    for package in ('libstdc++6', 'libgcc-s1', 'gcc-10-base'):
        source = Path('/usr/share/doc') / package / 'copyright'
        if source.is_file():
            shutil.copy2(source, license_dir / (package + '.copyright'))
    for name in ('GPL-2', 'GPL-3', 'LGPL-2.1', 'LGPL-3'):
        source = Path('/usr/share/common-licenses') / name
        if source.is_file():
            shutil.copy2(source, license_dir / name)
