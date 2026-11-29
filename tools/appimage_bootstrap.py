"""Entry point run by the bundled Python; keep errors visible before loading the launcher."""
from pathlib import Path
import os
import runpy
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    try:
        import tkinter as tk
        import ctypes
        tk.Tcl()  # Tests Tcl's script data as well as the Python extension.
        ctypes.CDLL(str(ROOT / 'toolchain/deps/SDL3/x86_64-linux-gnu/lib/libSDL3.so.0'))
        if sys.argv[1:] in (['--self-test'], ['--self-test-gui']):
            subprocess.run([str(ROOT / 'toolchain/probe-i686'), '--execution-only'], check=True)
            if sys.argv[1:] == ['--self-test-gui']:
                # Exercise the real existing GUI, with all competing/network updaters suppressed.
                os.environ['RECOMPLAUNCHER'] = '1'
                namespace = runpy.run_path(str(ROOT / 'launcher.pyw'), run_name='dojo_self_test')
                root = tk.Tk(className='dojo')
                namespace['Launcher'](root)
                root.after(200, root.destroy)
                root.mainloop()
            print('Bundled Python, Tcl/Tk, x86_64 SDL and i686 execution: OK')
            return
        # This runs before the first build, so missing i686 support has a useful explanation.
        try:
            subprocess.run([str(ROOT / 'toolchain/probe-i686'), '--execution-only'], check=True,
                           capture_output=True)
        except (OSError, subprocess.CalledProcessError) as e:
            raise RuntimeError('Dojo needs x86 32-bit execution support and the host i686 glibc loader '
                               '(glibc 2.31 or newer). Enable your distribution\'s multilib support. ' + str(e)) from e
        sys.argv[0] = str(ROOT / 'launcher.pyw')
        runpy.run_path(sys.argv[0], run_name='__main__')
    except Exception:
        detail = traceback.format_exc()
        print(detail, file=sys.stderr)
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk(className='dojo')
            root.withdraw()
            messagebox.showerror('Dojo could not start', detail)
            root.destroy()
        except Exception:
            # Last resort for a broken GUI runtime, without assuming a particular desktop.
            for command in (['zenity', '--error', '--text=' + detail], ['kdialog', '--error', detail]):
                try:
                    subprocess.run(command, check=False)
                    break
                except OSError:
                    continue
        sys.exit(1)


if __name__ == '__main__':
    main()
