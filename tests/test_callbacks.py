"""Check callback conversions against HCC and optional, pinned FTEQCC builds."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_fields import HCC, MODES, compile_case
from test_recursion import compile_program

# Each case uses the same source with both compilers.
DISCARD = ('entity e; .void() use; float count; '
           'float() show={count=count+1;return 7;}; '
           'float() test={e.use=show;e.use();return count;};')
MISSING = ('entity e; .void(entity a,float damage) pain; '
           'void(entity a,float kind,float damage) hurt={}; '
           'void() test={e.pain=hurt;};')
REVERSE = 'entity e; .float() value; void() f={}; void() test={e.value=f;};'
CYCLE = 'void() cycle=[++ 27 .. 18] {};'


def compile_output(command, source):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
        (root / 'case.hc').write_text('void end_sys_globals;void end_sys_fields;\n' + source)
        return subprocess.run(command, cwd=root, capture_output=True, text=True)


class Callbacks(unittest.TestCase):
    def test_discard_result(self):
        for flags in MODES:
            for src in (DISCARD,
                        'void(float n) cb=:2; float(...) f=:1; void() test={cb=f;};',
                        'void(float a) cb={}; float(float a) f={return a;}; void() test={cb=f;};',
                        'entity e; .void(float a) cb; vector() f={return \'1 2 3\';}; '
                        'void() test={e.cb=f;};'):
                with self.subTest(flags=flags, src=src):
                    if '-fte' not in flags:
                        compile_case(src, flags, error='incompatible callback return type')
                        continue
                    result = compile_output([HCC, *flags], src)
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertEqual(result.stdout.count('callback discards'), 1, result.stdout)
                    compile_case(src, flags)

    def test_discard_keeps_indirect_call(self):
        # PR_COMP.H opcodes for e.use=show followed by e.use().
        address, storep_fnc, load_fnc, call0 = 30, 42, 29, 51
        for flags in (('-fte',), ('-fte', '-noot')):
            with self.subTest(flags=flags):
                funcs, _ = compile_program(DISCARD, flags)
                code = funcs['test'][2]
                self.assertEqual([s[0] for s in code[:4]], [address, storep_fnc, load_fnc, call0])
                self.assertEqual(code[0][3], code[1][2])
                self.assertEqual(code[2][3], code[3][1])

    def test_unsafe_conversions(self):
        for flags in MODES:
            for src in (MISSING, REVERSE,
                        'void(...) cb=:2; float(float n) f=:1; void() test={cb=f;};',
                        'entity e; .void() use; float(float n) f=:1; void() test={e.use=f;};',
                        'void(float n) cb=:2; float(entity a) f=:1; void() test={cb=f;};',
                        'void(float n) cb=:2; float(vector v) f=:1; void() test={cb=f;};',
                        'void(void() a) cb=:2; float(float() b) f=:1; void() test={cb=f;};',
                        '.void() a; .float() b; void() test={a=b;};'):
                with self.subTest(flags=flags, src=src):
                    compile_case(src, flags, error='incompatible callback')

    def test_reversed_cycle(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                if '-fte' not in flags:
                    compile_case(CYCLE, flags, error='bad frame order')
                    continue
                result = compile_output([HCC, *flags], CYCLE)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn('this cycle counts down', result.stdout)
                self.assertEqual(compile_program(CYCLE, flags),
                                 compile_program(CYCLE.replace('++', '--'), flags))


class FteReference(unittest.TestCase):
    def check_reference(self, variable, warning, reject_cycle):
        if not os.getenv(variable):
            self.skipTest('Set ' + variable + ' to run this FTEQCC comparison')
        command = [Path(os.environ[variable]).resolve(), '-Th2']
        # Both upstream versions warn even for the two cases HCC deliberately rejects.
        for src in (DISCARD, MISSING, REVERSE):
            with self.subTest(src=src):
                result = compile_output(command, src)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn(warning, result.stdout + result.stderr)
        result = compile_output(command, CYCLE)
        self.assertEqual(result.returncode != 0, reject_cycle, result.stdout)
        if reject_cycle:
            self.assertIn('backwards range', result.stdout + result.stderr)

    def test_r5630(self):
        self.check_reference('FTEQCC_5630', 'warning F307', False)

    def test_f09ac7c(self):
        self.check_reference('FTEQCC_F09AC7C', 'warning F314', True)


if __name__ == '__main__':
    unittest.main()
