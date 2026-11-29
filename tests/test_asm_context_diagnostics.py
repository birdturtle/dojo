"""Exercise generated code on a harmless native fixture, not the game or disc."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
ASSEMBLY = '''    section .text
    xdef Probe
    xref ObserveDepth
Probe:
    addiu sp, sp, -8
    sw ra, 4(sp)
    jal ObserveDepth
    nop
    lw ra, 4(sp)
    addiu sp, sp, 8
    jr ra
    nop
'''
DRIVER = r'''
#include <stdlib.h>
#include "probe.c"
int g_pcScreenMargin=380;
unsigned char g_psxScratch[1024];
void SaveStateAddDeadStack(void *base,unsigned size,const unsigned *sp) { (void)base;(void)size;(void)sp; }
void AsmBadJump(u32 pc,const char *site,const u32 *regs) { abort(); }
static unsigned calls;
u32 ObserveDepth(u32 a,u32 b,u32 c,u32 d) {
    calls++;
#ifdef DOJO_ASM_DIAGNOSTICS
    if(sContextDepth != calls) abort();
#endif
    if(calls==1 && Probe(0,0,0,0,0,0,0,0,0,0)!=42) abort();
#ifdef DOJO_ASM_DIAGNOSTICS
    if(sContextDepth != 1 && sContextDepth != 2) abort();
#endif
    return 42;
}
int main(void) {
    u32 result=Probe(0,0,0,0,0,0,0,0,0,0);
#ifdef DOJO_ASM_DIAGNOSTICS
    if(sContextDepth!=0) return 1;
#endif
    return result!=42 || calls!=2;
}
'''


@unittest.skipUnless(os.name != 'nt' and shutil.which('gcc') and shutil.which('nm'), 'POSIX native GCC/nm fixture required')
class AsmContextTest(unittest.TestCase):
    def test_nested_calls_are_observed_and_default_build_has_no_counter(self):
        with tempfile.TemporaryDirectory(prefix='dojo asm context ü ') as temp:
            root = Path(temp)
            (root / 'probe.s').write_text(ASSEMBLY)
            subprocess.run([sys.executable, str(ROOT / 'tools/mips2c.py'), str(root / 'probe.c'), str(root / 'probe.s')],
                           check=True, capture_output=True, timeout=30)
            (root / 'driver.c').write_text(DRIVER)
            for enabled in (False, True):
                with self.subTest(diagnostics=enabled):
                    executable = root / ('enabled' if enabled else 'default')
                    command = ['gcc', '-std=gnu11', '-O1', '-fno-pie', '-no-pie', '-idirafter', str(ROOT / 'sdk/include')]
                    if enabled:
                        command.append('-DDOJO_ASM_DIAGNOSTICS=1')
                    subprocess.run([*command, str(root / 'driver.c'), '-o', str(executable)],
                                   check=True, capture_output=True, timeout=30)
                    subprocess.run([str(executable)], check=True, capture_output=True, timeout=10)
                    symbols = subprocess.check_output(['nm', '--defined-only', str(executable)], text=True)
                    self.assertEqual('sContextDepth' in symbols, enabled)


if __name__ == '__main__':
    unittest.main()
