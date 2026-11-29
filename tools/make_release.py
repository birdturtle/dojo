#!/usr/bin/env python3
"""Make the release zip: dist/Dojo-<version>-windows.zip.

It holds Dojo.exe (the launcher, packaged with PyInstaller), this repository's files, the bundled toolchain
(tools/fetch_toolchain.py) and the game's decompiled source (decomp/, the commit the launcher pins, fetched
from the fork), so a player unpacks it, opens Dojo.exe, points it at their own disc and plays: nothing to
install or download. No game data is in it: the game is built on the player's machine from that source and
their disc.

Beside it go Dojo-<version>-update.zip (the same without the toolchain, which rarely changes) and
dojo-update.json, the manifest the launcher reads from the latest release to update itself. Upload all three to
the GitHub release (tag v<version>): a release without dojo-update.json isn't seen by the launchers out there.

recomplauncher.json (RecompLauncher's setup file) is among the repository's files, so it sits beside Dojo.exe in
both zips. Dojo.exe --prepare / --play are what it runs; the Linux tarball has neither, so it leaves the file out.

Dojo-<version>-linux.tar.gz is for Linux: the same source and decomp/, without Dojo.exe or the toolchain. A
player runs `python3 launcher.pyw` in it, whose Build tab fetches the Linux toolchain (tools/fetch_toolchain.py)
the first time. Upload it too.

    python tools/make_release.py            (needs PyInstaller: pip install pyinstaller pillow)

Dojo.exe is code-signed (SignPath, see README, "Code signing"): the Sign launcher workflow builds it with
--launcher-only, SignPath signs it, and a release is then made with --launcher <the signed Dojo.exe>.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from release_licenses import collect_cmake_notices

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(HERE, "dist")
DOWNLOADS = "https://github.com/tisquantum/dojo/releases/download/v%s/%s"

THIRD_PARTY = """# Third-party software in this release

Dojo's own code is in the folders beside this file. The `toolchain` folder holds the open-source tools Dojo is
built with, unmodified except that parts the build doesn't use were left out. Each keeps its licence:

| Folder | Software | Licence |
|---|---|---|
| `toolchain/llvm-mingw` | llvm-mingw (LLVM, Clang, LLD, mingw-w64) | Apache 2.0 with LLVM exceptions; mingw-w64's licences (see `LICENSE.TXT`) |
| `toolchain/cmake` | CMake | BSD 3-clause (`third_party/cmake/Copyright.txt`) |
| `toolchain/ninja` | Ninja | Apache 2.0 (`COPYING`) |
| `toolchain/python` | Python (embeddable) | PSF licence (`LICENSE.txt`) |
| `toolchain/deps/SDL3` | SDL 3 | zlib (`LICENSE.txt`) |
| `toolchain/deps/Vulkan-Headers` | Vulkan headers | Apache 2.0 / MIT (`LICENSE.md`) |
| `toolchain/deps/glslang` | glslang | BSD and others (`LICENSE.txt`) |

`Dojo.exe` is the launcher packaged with PyInstaller, which includes Python and Tcl/Tk (PSF and BSD-style
licences) and a 64-bit SDL 3 (zlib), which it reads gamepads with.

`decomp` is the decompiled source of Bushido Blade with Dojo's changes (github.com/tisquantum/bushido, branch
`dojo`, a fork of github.com/virtualonno/bushido). It isn't covered by Dojo's MIT licence.

Bushido Blade is a trademark of its owners. No game data is included; you need your own copy of the game.
"""


def launcher_constant(name):
    text = open(os.path.join(HERE, "launcher.pyw"), encoding="utf-8").read()
    return re.search(r'%s = "([^"]+)"' % name, text).group(1)


def version():
    return launcher_constant("DOJO_VERSION")


def build_launcher(dest):
    """Dojo.exe, the launcher packaged with PyInstaller, into the folder dest."""
    print("packaging the launcher", flush=True)
    work = os.path.join(DIST, "_pyinstaller")
    os.makedirs(work, exist_ok=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed", "--name", "Dojo",
                    "--noupx", "--version-file", version_file(version(), work),
                    "--icon", os.path.join(HERE, "tools", "dojo-icon.png"),
                    "--distpath", dest, "--workpath", work, "--specpath", work,
                    "--add-binary", launcher_sdl() + os.pathsep + ".",
                    os.path.join(HERE, "launcher.pyw")], check=True)


def version_file(ver, folder):
    """A Windows version resource for Dojo.exe (company, product, description, version, project page). An
    executable with none is one more thing the antivirus engines' heuristics count against it."""
    parts = ([int(p) for p in ver.split(".") if p.isdigit()] + [0, 0, 0, 0])[:4]
    tup = "(%d, %d, %d, %d)" % tuple(parts)
    strings = [("CompanyName", "tisquantum and the Dojo contributors"),
               ("FileDescription", "Dojo launcher (native PC port of Bushido Blade)"),
               ("FileVersion", ver), ("InternalName", "Dojo"), ("LegalCopyright", "MIT License"),
               ("OriginalFilename", "Dojo.exe"), ("ProductName", "Dojo"), ("ProductVersion", ver),
               ("Comments", "https://github.com/tisquantum/dojo")]
    text = ("VSVersionInfo(\n  ffi=FixedFileInfo(filevers=%s, prodvers=%s, mask=0x3f, flags=0x0, OS=0x40004,"
            " fileType=0x1, subtype=0x0, date=(0, 0)),\n  kids=[\n    StringFileInfo([StringTable('040904B0', [\n%s\n"
            "    ])]),\n    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n  ]\n)\n"
            % (tup, tup, ",\n".join("      StringStruct(%r, %r)" % s for s in strings)))
    path = os.path.join(folder, "version_info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def launcher_sdl():
    """A 64-bit SDL3.dll for Dojo.exe (the launcher sees gamepads through it): from the SDL release the toolchain
    pins, whose 32-bit half the game is built with. Unpacked to dist/_pyinstaller/sdl64, where a checkout's
    launcher finds it too."""
    sys.path.insert(0, os.path.join(HERE, "tools"))
    from fetch_toolchain import PACKAGES
    name, url, sha256 = next(p[:3] for p in PACKAGES if p[0] == "SDL3")
    folder = os.path.join(DIST, "_pyinstaller", "sdl64")
    dll = os.path.join(folder, "SDL3.dll")
    if os.path.isfile(dll):
        return dll
    os.makedirs(folder, exist_ok=True)
    archive = os.path.join(folder, os.path.basename(url))
    print("downloading", url, flush=True)
    with urllib.request.urlopen(url) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise SystemExit("%s: wrong SHA-256" % url)
    with open(archive, "wb") as f:
        f.write(data)
    with zipfile.ZipFile(archive) as z:
        entry = next(n for n in z.namelist() if n.endswith("x86_64-w64-mingw32/bin/SDL3.dll"))
        with z.open(entry) as src, open(dll, "wb") as out:
            shutil.copyfileobj(src, out)
    return dll


def add_decomp(dest):
    """The decompiled source at the commit the launcher pins, from the fork, as decomp/ (stamped like a download)."""
    commit = launcher_constant("DECOMP_COMMIT")
    archive = os.path.join(DIST, "decomp-%s.zip" % commit)
    if not os.path.isfile(archive):
        url = "https://github.com/tisquantum/bushido/archive/%s.zip" % commit
        print("downloading", url, flush=True)
        with urllib.request.urlopen(url) as response, open(archive + ".part", "wb") as out:
            shutil.copyfileobj(response, out)
        os.replace(archive + ".part", archive)
    top = "bushido-%s/" % commit
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.filename.startswith(top) and not info.filename.endswith("/"):
                target = os.path.join(dest, info.filename[len(top):])
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    with open(os.path.join(dest, ".dojo-decomp"), "w") as f:
        f.write(commit + "\n")


def repository_files():
    """The repository's files (tracked or new, not ignored)."""
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line and os.path.isfile(os.path.join(HERE, line))]


def main(launcher=None):
    ver = version()
    toolchain = os.path.join(HERE, "toolchain")
    if not os.path.isfile(os.path.join(toolchain, "TOOLCHAIN_VERSION")):
        raise SystemExit("no toolchain: run tools/fetch_toolchain.py first")
    name = "Dojo-%s" % ver
    stage = os.path.join(DIST, name)
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)

    if launcher:
        print("using the launcher", launcher, flush=True)
        shutil.copy2(launcher, os.path.join(stage, "Dojo.exe"))
    else:
        build_launcher(stage)

    print("copying the source", flush=True)
    for rel in repository_files():
        dest = os.path.join(stage, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(HERE, rel), dest)

    print("copying the toolchain", flush=True)
    shutil.copytree(toolchain, os.path.join(stage, "toolchain"),
                    ignore=shutil.ignore_patterns("_downloads", "__pycache__"))
    collect_cmake_notices(toolchain, os.path.join(stage, "third_party", "cmake"),
                          os.path.join(DIST, "_downloads", "licenses"))
    print("adding the game's decompiled source", flush=True)
    add_decomp(os.path.join(stage, "decomp"))
    with open(os.path.join(stage, "THIRD_PARTY.md"), "w", encoding="utf-8") as f:
        f.write(THIRD_PARTY)

    archive = os.path.join(DIST, "%s-windows.zip" % name)
    print("zipping", archive, flush=True)
    zip_folder(stage, archive, name + "/")
    update = os.path.join(DIST, "%s-update.zip" % name)
    print("zipping", update, flush=True)
    zip_folder(stage, update, "", skip="toolchain")

    with open(os.path.join(toolchain, "TOOLCHAIN_VERSION")) as f:
        toolchain_version = f.read().strip()
    manifest = {
        "version": ver,
        "notes": "https://github.com/tisquantum/dojo/releases/tag/v%s" % ver,
        "toolchain": toolchain_version,
        "update": package(update, ver),
        "full": dict(package(archive, ver), prefix=name + "/"),
    }
    with open(os.path.join(DIST, "dojo-update.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    linux = os.path.join(DIST, "%s-linux.tar.gz" % name)
    print("packing", linux, flush=True)
    tar_folder(stage, linux, name + "/", skip=("toolchain", "Dojo.exe", "THIRD_PARTY.md", "recomplauncher.json"))
    for path in (archive, update, linux):
        print("done: %s (%.0f MB)" % (path, os.path.getsize(path) / 1e6))
    print("upload both zips, the Linux tarball and dist/dojo-update.json to the release v%s" % ver)


def tar_folder(folder, archive, prefix, skip=()):
    """A tarball for Linux: the scripts executable, everything else plain files, owned by nobody in particular."""
    def clean(info):
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        if info.isfile():
            info.mode = 0o755 if info.name.endswith((".pyw", ".py", ".sh")) else 0o644
        return info

    with tarfile.open(archive, "w:gz", compresslevel=9) as t:
        for entry in sorted(os.listdir(folder)):
            if entry in skip:
                continue
            t.add(os.path.join(folder, entry), prefix + entry, filter=clean)


def zip_folder(folder, archive, prefix, skip=None):
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for dirpath, dirs, files in os.walk(folder):
            if dirpath == folder and skip in dirs:
                dirs.remove(skip)
            for file in files:
                full = os.path.join(dirpath, file)
                z.write(full, prefix + os.path.relpath(full, folder).replace(os.sep, "/"))


def package(path, ver):
    """An asset's entry in the manifest: where the release has it, and what it must hash to."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 22), b""):
            digest.update(chunk)
    return {"url": DOWNLOADS % (ver, os.path.basename(path)), "sha256": digest.hexdigest(),
            "size": os.path.getsize(path)}


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--launcher-only"] and len(args) == 2:
        build_launcher(os.path.abspath(args[1]))
    elif args[:1] == ["--launcher"] and len(args) == 2:
        main(os.path.abspath(args[1]))
    elif not args:
        main()
    else:
        raise SystemExit("usage: make_release.py [--launcher-only FOLDER | --launcher SIGNED_DOJO_EXE]")
