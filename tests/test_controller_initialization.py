"""Test the actual pinned polling function without a disc, display or game runtime."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location('dojo_simulation_source_fix', ROOT / 'tools/prepare_simulation_sources.py')
fix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fix)


def pad_source():
    candidates = [ROOT / 'decomp/src/pad.c']
    cache = ROOT / 'build/crossplay/linux-diagnostic/CMakeCache.txt'
    if cache.is_file():
        for line in cache.read_text().splitlines():
            if line.startswith('DOJO_DECOMP_DIR:PATH='):
                candidates.append(Path(line.split('=', 1)[1]) / 'src/pad.c')
    return next((p for p in candidates if p.is_file()), None)


PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define TARGET_PC 1
#define PC_LAST_SUBTICK lastSubtick
#define PAD_PORT_COUNT 2
#define PAD_ANALOG_AXIS_COUNT 4
enum { PAD_TYPE_MOUSE=1, PAD_TYPE_NEGCON=2, PAD_TYPE_KONAMI_GUN=3, PAD_TYPE_DIGITAL=4,
       PAD_TYPE_ANALOG_JOYSTICK=5, PAD_TYPE_NAMCO_GUN=6, PAD_TYPE_ANALOG_CONTROLLER=7, PAD_TYPE_MULTITAP=8 };
typedef struct { short type[2], connected[2]; unsigned held,pressed,released,notHeld;
                 unsigned char analog[2][4]; } PadInputFrame;
typedef union { unsigned word[2]; struct { unsigned char status,id,high,low,analog[4]; } data; } PadPacket;
_Static_assert(sizeof(PadInputFrame)==32,"frame shape");
PadInputFrame gPadState;
static PadPacket receive[2];
static void *gPadReceiveBuffers[2]={&receive[0],&receive[1]};
static int lastSubtick=1;
void ExchangeLinkInputPacket(PadInputFrame *input) { (void)input; }
'''
DRIVER = r'''
int main(void) {
    int nonzero=0;
    for(int disconnected=0;disconnected<2;disconnected++) {
        memset(&gPadState,0,sizeof(gPadState));
        for(int port=0;port<2;port++) {
            receive[port].data.status=disconnected ? 255 : 0;
            receive[port].data.id=0x41;
            receive[port].data.high=receive[port].data.low=255;
        }
        PollControllers();
        if(gPadState.held || gPadState.pressed || gPadState.released || gPadState.notHeld!=~0u) return 2;
        for(int port=0;port<2;port++) {
            if(gPadState.type[port]!=4 || gPadState.connected[port] != !disconnected) return 3;
            for(int axis=0;axis<4;axis++) nonzero += gPadState.analog[port][axis]!=0;
        }
    }
    lastSubtick=0;
    gPadState.held=123;gPadState.pressed=gPadState.released=1;
    PollControllers();
    if(gPadState.held!=123 || gPadState.pressed || gPadState.released) return 4;
    printf("%d\n",nonzero);
    return 0;
}
'''


class SourceFixTests(unittest.TestCase):
    def test_unknown_source_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected pinned'):
            fix.controller_source(fix.PAD_BEFORE + '\n}\n')

    @unittest.skipUnless(pad_source() and shutil.which('gcc'), 'Pinned decomp source/GCC unavailable; no disc required')
    def test_actual_digital_and_disconnected_polling_defines_all_analog_bytes(self):
        original = pad_source().read_text()
        patched = fix.controller_source(original)
        self.assertEqual(patched.replace(fix.PAD_AFTER, fix.PAD_BEFORE, 1), original)
        with tempfile.TemporaryDirectory(prefix='dojo pad regression ü ') as temp:
            root = Path(temp)
            results = []
            for name, source in (('original', original), ('patched', patched)):
                start = source.index('void PollControllers(void)\n{')
                end = source.index('\n}\n', start) + 3
                file, executable = root / (name + '.c'), root / name
                file.write_text(PRELUDE + source[start:end] + DRIVER)
                # Poison auto storage in this test only, making the original undefined
                # bytes observable. The game's compiler/options are not changed.
                subprocess.run(['gcc', '-std=gnu11', '-O1', '-ftrivial-auto-var-init=pattern', str(file),
                                '-o', str(executable)], check=True, capture_output=True, timeout=30)
                results.append(int(subprocess.check_output([str(executable)], text=True, timeout=10)))
            self.assertGreater(results[0], 0)
            self.assertEqual(results[1], 0)


if __name__ == '__main__':
    unittest.main()
