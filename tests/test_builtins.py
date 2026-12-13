"""Builtin declarations must encode the exact negative entry point or fail."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from test_fields import HCC, MODES, compile_case


class Builtins(unittest.TestCase):
    def test_bad_number(self):
        for flags in MODES:
            for declaration in ('float b0(float n) : ', 'float(float n) b0 = :'):
                for number in ('0', '-0', '0.0', '0x0', '2_0', '-3', '1.5', '.5',
                               '1.00000001', '2147483648', '4294967297', '0x100000001',
                               '16_100000001', '2_2', '1_1', '3_-1', '"3"', ''):
                    with self.subTest(flags=flags, declaration=declaration, number=number):
                        compile_case(declaration + number + ';', flags,
                                     error='builtin number must be a positive integer')

    def test_hash_syntax(self):
        for flags in MODES:
            for declaration in ('float(float n) b0 = #0;', 'void() f = #3;',
                                'float b0(float n) #0;', 'float b0(float n) = #3;'):
                with self.subTest(flags=flags, declaration=declaration):
                    compile_case(declaration, flags, error="use ':' instead of '#'")

    def test_entry_points(self):
        for flags in MODES:
            source = ('$framevalue 7\n$frame b\n'
                      'float first(float n) : 1;\n'
                      'float(float n) second = :3;\n'
                      'void third() : /* comment */ 5.00;\n'
                      'void fourth() : $b;\n'
                      'void fifth() : 0x10;\n'
                      'void sixth() : 2_101;\n'
                      'void large() : 16777217;\n'
                      'void largest() : 2147483647;\n'
                      'void() main = { local float x; x = second(1); };')
            with self.subTest(flags=flags):
                data, _ = compile_case(source, flags)
                h = struct.unpack_from('<15i', data)
                starts = [struct.unpack_from('<i', data, h[8] + i*36)[0]
                          for i in range(1, h[9])]
                self.assertEqual(starts[:-1], [-1, -3, -5, -7, -16, -5, -16777217, -2147483647])
                self.assertTrue(0 < starts[-1] < h[3])

    def test_frame_macros(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                name = 'frame' + 'x'*19
                comment = '/* id */' if '-fte' in flags else ''
                data, _ = compile_case(
                    f'$framevalue 7\n$frame {name} b\nvoid() foo = :$' + name + comment + ';',
                    flags)
                h = struct.unpack_from('<15i', data)
                self.assertEqual(struct.unpack_from('<i', data, h[8]+36)[0], -7)
                compile_case('$frame b\nvoid() foo = :$b;', flags,
                             error='builtin number must be a positive integer')
                compile_case('$frame ' + 'x'*64 + '\n', flags, error='frame name too long')
                compile_case(('$framevalue 0\n$frame ' + 'f '*256 + '\n')*8 + '$framevalue 1\n$frame extra\n',
                             flags, error='too many frame macros')

    def test_listing(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'progs.src').write_text('progs.dat\ntest.hc\n')
            (root / 'test.hc').write_text(
                'void end_sys_globals;\nvoid f() : 3;\nvoid() main = { f(); };\n')
            result = subprocess.run([HCC, '-asm', 'f', 'main'], cwd=root,
                                    capture_output=True, text=True, check=True)
            self.assertIn('Builtin f: 3\nStatements for main:', result.stdout)
            self.assertIn('CALL0', result.stdout)

    def test_failed_build_preserves_output(self):
        for flags in MODES:
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / 'progs.src').write_text('progs.dat\ntest.hc\n')
                (root / 'test.hc').write_text(
                    'void end_sys_globals;\n.float modelindex;\nvoid end_sys_fields;\n'
                    'float b0(float n) : 0;\nvoid() main = { local float x; x = b0(1); };\n')
                output = root / 'progs.dat'
                output.write_bytes(b'old build')
                result = subprocess.run([HCC, *flags, '-nowarnings'], cwd=root,
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('test.hc(4) : builtin number must be a positive integer',
                              result.stdout + result.stderr)
                self.assertEqual(output.read_bytes(), b'old build')


if __name__ == '__main__':
    unittest.main()
