"""Check field parameter slots and the engine's field layout after build_vs2022.bat."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from check_layout import check_layout

HCC = Path(__file__).resolve().parents[1] / 'release' / 'hcc.exe'
MODES = ((), ('-noot',), ('-fte',), ('-fte', '-noot'))
LOAD_F = 24  # PR_COMP.H


def compile_case(source, flags=(), error=None):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
        (root / 'case.hc').write_text('void end_sys_globals;\n' + source)
        p = subprocess.run([HCC, '-progdefs', *flags], cwd=root, capture_output=True, text=True)
        if error is not None:
            if not p.returncode or error not in p.stdout + p.stderr:
                raise AssertionError('Expected rejection mentioning ' + error + '\n' + p.stdout + p.stderr)
            return
        if p.returncode:
            raise AssertionError(p.stdout + p.stderr)
        data = (root / 'progs.dat').read_bytes()
        check_layout(data)
        return data, (root / 'progdefs.h').read_bytes()


class FieldParameters(unittest.TestCase):
    def test_parameter_slots(self):
        for flags in MODES:
            for params, offset in [('.float health, entity e', 0), ('entity e, .float health', 1)]:
                with self.subTest(flags=flags, params=params):
                    src = '.float health, armor;\nvoid end_sys_fields;\n'
                    src += 'float(' + params + ') pick = { return e.health; };'
                    data, _ = compile_case(src, flags)
                    h = struct.unpack_from('<15i', data)
                    self.assertEqual(h[14], 2)
                    start, base, size = struct.unpack_from('<3i', data, h[8] + 36)
                    self.assertEqual(size, 2)
                    load = struct.unpack_from('<3H', data, h[2] + 8 * start)
                    self.assertEqual(load, (LOAD_F, base + 1 - offset, base + offset))

    def test_component_conflicts(self):
        for flags in [(), ('-fte',)]:
            for suffix in 'xyz':
                with self.subTest(flags=flags, suffix=suffix):
                    field = 'pivot_' + suffix
                    src = '.float ' + field + ';\nvoid end_sys_fields;\n'
                    src += 'float(.vector pivot, entity e) pick = { return e.' + field + '; };'
                    compile_case(src, flags, error=field)

    def test_engine_layout(self):
        # A scoped field before end_sys_fields must not change the header or CRC.
        fields = '.float health, armor;\n'
        tail = '.vector origin;\n.float speed;\nvoid end_sys_fields;\n'
        ref, header = compile_case(fields + tail)
        for param in ['.float health', '.vector position']:
            with self.subTest(param=param):
                data, actual = compile_case(fields + 'void(' + param + ') f = {};\n' + tail)
                self.assertEqual(actual, header)
                self.assertEqual(data[4:8], ref[4:8])
                self.assertEqual(data[56:60], ref[56:60])

    def test_mixed_parameter_layout(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                src = '.float health; void end_sys_fields; float value;\n'
                src += 'float(float value, .float health, entity e) pick = {return e.health;};'
                data, _ = compile_case(src, flags)
                h = struct.unpack_from('<15i', data)
                start, base, size = struct.unpack_from('<3i', data, h[8]+36)
                self.assertEqual(size, 3)
                load = struct.unpack_from('<3H', data, h[2]+8*start)
                self.assertEqual(load, (LOAD_F, base+2, base+1))
                src = src.replace('float value;', 'float value_y;').replace('float value,', 'vector value,')
                compile_case(src, flags, error=None if '-fte' in flags else 'value_y')
                compile_case(src.replace(' value,', ' other,'), flags)

    def test_duplicate_field_parameter(self):
        compile_case('void end_sys_fields;\nvoid(.float fld, .float fld) f = {};',
                     error='duplicate field parameter fld')

    def test_local_fields_stay_unsupported(self):
        compile_case('void end_sys_fields;\nvoid() f = { local .float fld; };',
                     error='fields and functions must be global')


if __name__ == '__main__':
    unittest.main()
