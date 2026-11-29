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
