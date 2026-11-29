"""Exercise real generated code; no disc, i686 execution or matchmaking needed."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
ASSEMBLY = '''    section .text
    xdef Clean
    xdef Dirty
    xdef Nested
    xdef Inner
    xref NativeCallback
Clean:
    addu v0,a0,a1
    addu v0,v0,a2
    addu v0,v0,a3
    jr ra
    nop
Dirty:
    move v0,t0
    jr ra
    nop
Nested:
    addiu sp,sp,-8
    sw ra,4(sp)
    li t0,123
    jal NativeCallback
    nop
    lw ra,4(sp)
    addiu sp,sp,8
    addu v0,v0,t0
    jr ra
    nop
Inner:
    li v0,7
    jr ra
    nop
'''
DRIVER = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "probe.c"
int g_pcScreenMargin=380;
unsigned char g_psxScratch[1024];
void SaveStateAddDeadStack(void *b,unsigned n,const unsigned *p) {(void)b;(void)n;(void)p;}
void AsmBadJump(u32 pc,const char *site,const u32 *regs) {abort();}
u32 NativeCallback(u32 a,u32 b,u32 c,u32 d) {return Inner(0,0,0,0,0,0,0,0,0,0);}
int main(int argc,char **argv) {
    R[8]=0x12345678u;
    if(argc!=2) return 10;
#ifdef DOJO_ASM_DIAGNOSTICS
    if(strcmp(argv[1],"errno")==0) {
        sRegisterProbe.initialized=0;
        errno=EIO;
        RegisterProbeInit();
        return errno!=EIO;
    }
#endif
    if(strcmp(argv[1],"clean")==0) return Clean(1,2,3,4,0,0,0,0,0,0)!=10;
    if(strcmp(argv[1],"binding")==0) {
        Clean(1,2,3,4,0,0,0,0,0,0);
        printf("printf=%llx\n",(unsigned long long)(uintptr_t)printf);
        return 0;
    }
    if(strcmp(argv[1],"nested")==0) return Nested(0,0,0,0,0,0,0,0,0,0)!=130;
    if(strcmp(argv[1],"dirty")==0) {
        printf("result=%08x\n",(unsigned)Dirty(0,0,0,0,0,0,0,0,0,0));
        return 0;
    }
    return 11;
}
'''


@unittest.skipUnless(os.name != 'nt' and shutil.which('clang') and shutil.which('llvm-readobj'),
                     'Native Clang/LLVM fixture required')
class RegisterProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='dojo register probe ü ')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        (cls.root / 'probe.s').write_text(ASSEMBLY)
        subprocess.run([sys.executable, str(ROOT / 'tools/mips2c.py'), str(cls.root / 'probe.c'),
                        str(cls.root / 'probe.s')], check=True, capture_output=True, timeout=30)
        (cls.root / 'driver.c').write_text(DRIVER)
        for enabled in (False, True):
            output = cls.root / ('diagnostic' if enabled else 'normal')
            args = ['clang', '-std=gnu11', '-O1', '-fno-pie', '-no-pie', '-g', '-idirafter',
                    str(ROOT / 'sdk/include'), '-include', str(ROOT / 'src/sim_sections.h')]
            if enabled:
                args.append('-DDOJO_ASM_DIAGNOSTICS=1')
            subprocess.run([*args, str(cls.root / 'driver.c'), '-o', str(output)],
                           check=True, capture_output=True, timeout=30)

    def run_probe(self, mode, seed=None, enabled=True):
        env = {k: v for k, v in os.environ.items() if k != 'DOJO_ASM_REGISTER_PROBE'}
        if seed is not None:
            env['DOJO_ASM_REGISTER_PROBE'] = seed
        return subprocess.run([str(self.root / ('diagnostic' if enabled else 'normal')), mode],
                              env=env, capture_output=True, text=True, timeout=10)

    def test_normal_build_ignores_probe_environment_and_has_no_probe_storage(self):
        result = self.run_probe('dirty', '0xa5a55a5a', enabled=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'result=12345678')
        self.assertNotIn('asm-register-probe:', result.stderr)
        symbols = subprocess.check_output(['llvm-readobj', '--symbols', str(self.root / 'normal')], text=True)
        self.assertNotIn('sRegisterProbe', symbols)

    def test_fresh_arguments_override_poison_and_nested_call_does_not_reseed_bank(self):
        for mode in ('clean', 'nested'):
            for seed in ('observe', '0xa5a55a5a', '0x11111111'):
                result = self.run_probe(mode, seed)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('outer=1 poisoned=' + ('0' if seed == 'observe' else '1'), result.stderr)
                if mode == 'nested':
                    self.assertIn('entries=2', result.stderr)

    def test_deliberate_persistent_register_dependency_is_detectable(self):
        original = self.run_probe('dirty', 'observe')
        changed = self.run_probe('dirty', '0xa5a55a5a')
        self.assertEqual(original.returncode, 0)
        self.assertEqual(changed.returncode, 0)
        self.assertEqual(original.stdout.strip(), 'result=12345678')
        self.assertNotEqual(changed.stdout, original.stdout)
        self.assertIn('poisoned=1', changed.stderr)

    def test_invalid_seed_is_a_readable_failure(self):
        for seed in ('0', '-1', '4294967296', 'garbage'):
            result = self.run_probe('clean', seed)
            self.assertEqual(result.returncode, 2)
            self.assertIn('invalid seed', result.stderr)

    def test_probe_configuration_preserves_host_errno(self):
        for seed in ('observe', '0xa5a55a5a'):
            result = self.run_probe('errno', seed)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_report_records_this_process_printf_binding(self):
        result = self.run_probe('binding', 'observe')
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = result.stdout.strip()
        self.assertRegex(expected, r'^printf=[0-9a-f]+$')
        self.assertIn(' ' + expected, result.stderr)

    def test_probe_configuration_stays_outside_simulation_sections(self):
        data = json.loads(subprocess.check_output(['llvm-readobj', '--symbols', '--elf-output-style=JSON',
                                                   str(self.root / 'diagnostic')], text=True))[0]
        records = [r['Symbol'] for r in data['Symbols']]
        bank = next(r for r in records if r['Name']['Name'] == 'R')
        self.assertEqual(bank['Section']['Name'], '.bss$sim')
        probe = [r for r in records if r['Name']['Name'].startswith('sRegisterProbe')]
        self.assertTrue(probe)
        for record in probe:
            self.assertNotIn(record['Section']['Name'], ('.bss$sim', '.data$sim'))


if __name__ == '__main__':
    unittest.main()
