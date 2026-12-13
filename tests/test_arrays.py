"""Check array lookups and engine layouts after build_vs2022.bat."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_layout import check_layout

HCC = Path(__file__).resolve().parents[1] / 'release' / 'hcc.exe'
MODES = ((), ('-fte',))
MARKERS = 'void end_sys_globals; void end_sys_fields;\n'
FETCH_F = 80  # PR_COMP.H


def compile_case(source, flags=(), error=None):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
        (root / 'case.hc').write_text(source)
        p = subprocess.run([HCC, '-progdefs', *flags], cwd=root, capture_output=True, text=True)
        if error is not None:
            if not p.returncode or error not in p.stdout + p.stderr:
                raise AssertionError('Expected rejection mentioning ' + error + '\n' + p.stdout + p.stderr)
            return
        if p.returncode:
            raise AssertionError(p.stdout + p.stderr)
        data = (root / 'progs.dat').read_bytes()
        check_layout(data)
        return data, (root / 'progdefs.h').read_text()


class Arrays(unittest.TestCase):
    def test_read_only(self):
        for flags in MODES:
            writes = ['a[0] = 5', '(a[0]) += 1', 'a[1] (+) 1', 'a = 1',
                      'local float x; x = (a[0] = 4)']
            if flags:
                writes += ['++a[0]', '(a[1])--']
            for write in writes:
                with self.subTest(flags=flags, write=write):
                    src = 'float a[2] = {3,8}; void() f = {' + write + ';};'
                    compile_case(MARKERS + src, flags, error='assignment not allowed to arrays')

    def test_fetch_types(self):
        for flags in MODES:
            for base, index, error in [('float a;', '0', 'not an array'),
                                       ('float a[2];', '"bad"', 'array index'),
                                       ('float a[2];', "'1 2 3'", 'array index')]:
                with self.subTest(flags=flags, base=base, index=index):
                    src = base + ' float() f = {return a[' + index + '];};'
                    compile_case(MARKERS + src, flags, error=error)

    def test_function_signature(self):
        src = MARKERS + 'float(float n) a[2]; float() f = {return a[1](3);};'
        compile_case(src)
        compile_case(src.replace('(3)', '("bad")'), error='type mismatch on parm')

    def test_declarations(self):
        for flags in MODES:
            for src in ['float a[2]; float a;', 'float a; float a[2];',
                        'float a[2]; float a[1];', '.float a[2]; .float a;',
                        'void() f = {local float a[2]; local float a;};']:
                with self.subTest(flags=flags, src=src):
                    compile_case(MARKERS + src, flags, error='array redefinition')

    def test_local_shadow(self):
        for declaration in ['float a;', 'vector a;', 'float a[3];']:
            with self.subTest(declaration=declaration):
                src = declaration + ' float() f = {local float a[2] = {3,8}; return a[1];};'
                data, _ = compile_case(MARKERS + src, ('-fte',))
                h = struct.unpack_from('<15i', data)
                start, base, size = struct.unpack_from('<3i', data, h[8] + 36)
                self.assertEqual(size, 3)
                self.assertEqual(struct.unpack_from('<i2f', data, h[12] + 4 * base), (1, 3, 8))
                self.assertEqual(struct.unpack_from('<2H', data, h[2] + 8 * start), (FETCH_F, base + 1))

    def test_hidden_argument_in_global_layout(self):
        for kind, width in [('float', 1), ('vector', 3)]:
            src = '%s a; void(%s a) f = {}; float b; ' % (kind, kind)
            data, header = compile_case(src + MARKERS)
            h = struct.unpack_from('<15i', data)
            start, base, size = struct.unpack_from('<3i', data, h[8]+36)
            self.assertEqual(size, width)
            self.assertIn('func_t\tf;\n' + '\tint\t:32;\n' * width + '\tfloat\tb;', header)
            defs = struct.iter_unpack('<HHi', data[h[4]+8:h[4]+8*h[5]])
            offset, = [ofs for _, ofs, n in defs if data[h[10]+n:h[10]+n+2] == b'b\0']
            self.assertEqual(offset, base+width)

    def test_system_arrays(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                src = ('vector v[2]; float b; void end_sys_globals; '
                       '.float a[2]; .vector pos[2]; .float x,y,z,w; void end_sys_fields;')
                data, header = compile_case(src, flags)
                self.assertIn('int\t:32;\n\tvec3_t\tv[2];\n\tfloat\tb;', header)
                self.assertIn('float\ta[2];\n\tvec3_t\tpos[2];\n\tfloat\tx;', header)
                h = struct.unpack_from('<15i', data)
                self.assertEqual(h[14], 12)
                fields = struct.iter_unpack('<HHi', data[h[6] + 8:h[6] + h[7] * 8])
                self.assertEqual([offset for _, offset, _ in fields], [0, 2, 8, 9, 10, 11])
                other, _ = compile_case(src.replace('a[2]', 'a[3]'), flags)
                self.assertNotEqual(data[4:8], other[4:8])

    def test_ordinary_arrays(self):
        src = ('float a[2] = {3,8}; vector v[2]; entity e[2]; .float hp; '
               'float(float i) f = {local float n; n = a[i]; e[i].hp = n; return n;}; '
               'vector() g = {return v[1];};')
        for flags in MODES:
            data, header = compile_case(MARKERS + src, flags)
            ref, expected = compile_case(MARKERS, flags)
            self.assertEqual(header, expected)
            self.assertEqual(data[4:8], ref[4:8])


if __name__ == '__main__':
    unittest.main()
