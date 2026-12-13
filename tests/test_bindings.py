"""Verify the argument layout consumed by EnterFunction, including unused slots."""
import struct
import unittest

from check_layout import check_layout
from test_fields import MODES, compile_case


def compile_layout(src, flags=()):
    data, _ = compile_case('void end_sys_fields;\n' + src, flags)
    h = struct.unpack_from('<15i', data)

    def name(index):
        start = h[10] + index
        return data[start:data.index(b'\0', start)].decode('ascii')

    defs = {}
    for kind, ofs, index in struct.iter_unpack('<HHi', data[h[4]+8:h[4]+8*h[5]]):
        defs.setdefault(name(index), []).append(ofs)
    functions = {}
    for f in struct.iter_unpack('<7i8B', data[h[8]+36:h[8]+36*h[9]]):
        first = struct.unpack_from('<4H', data, h[2]+8*f[0])
        functions[name(f[4])] = (f[1], f[2], f[7:7+f[6]], first)
    return functions, defs


class Bindings(unittest.TestCase):
    def test_layout_checks(self):
        src = 'void end_sys_fields; float(float a, float b) f={return b;};'
        data, _ = compile_case(src)
        h = struct.unpack_from('<15i', data)
        broken = bytearray(data)
        struct.pack_into('<i', broken, h[8]+36+8, 1)
        with self.assertRaisesRegex(AssertionError, 'arguments'):
            check_layout(broken)
        broken = bytearray(data)
        start = struct.unpack_from('<i', data, h[8]+36)[0]
        struct.pack_into('<H', broken, h[2]+8*start+2, h[13]-1)
        with self.assertRaisesRegex(AssertionError, 'three words'):
            check_layout(broken)

    def test_global_alias(self):
        for flags in MODES:
            # routine15406 puts health and health:routine15406 in the same hash bucket.
            for fn in ('f', 'routine15406'):
                with self.subTest(flags=flags, fn=fn):
                    funcs, defs = compile_layout(
                        'float health; float(float health, float n) ' + fn +
                        ' = {return health + n;};', flags)
                    base, size, widths, first = funcs[fn]
                    self.assertEqual((size, widths), (2, (1, 1)))
                    self.assertEqual(first[1], base if '-fte' in flags else defs['health'][0])
                    self.assertEqual(first[2], base+1)

    def test_neighboring_function_and_literal(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, defs = compile_layout("""
float health;
float(float health) f = {return health;};
float() g = {return 4;};
float(float health) h = {return 40 + 2;};
""", flags)
                for fn in ('f', 'h'):
                    self.assertEqual(funcs[fn][1], 1)
                self.assertGreaterEqual(defs['g'][0], funcs['f'][0]+1)
                self.assertGreaterEqual(funcs['h'][3][1], funcs['h'][0]+1)

    def test_all_positions_and_widths(self):
        # One build per mode covers both declaration forms and all eight positions.
        for flags in MODES:
            source, expected = [], {}
            for classic in (True, False):
                for count in range(1, 9):
                    for position in range(count):
                        for kind, width in [('vector', 3), ('float', 1)]:
                            fn = 'f%d' % len(expected)
                            args = ['float p%d' % i for i in range(count)]
                            args[position] = kind + ' value'
                            params = ', '.join(args)
                            if classic:
                                source.append('void(%s) %s = {};' % (params, fn))
                            else:
                                source.append('void %s(%s) {}' % (fn, params))
                            widths = [1]*count
                            widths[position] = width
                            expected[fn] = tuple(widths)
            # Each declaration reuses a same-typed global at the chosen position.
            for kind in ('vector', 'float'):
                src = [s for s in source if kind + ' value' in s]
                funcs, defs = compile_layout(kind + ' value;\n' + '\n'.join(src), flags)
                self.assertEqual(len(funcs), len(src))
                for fn, (base, size, widths, _) in funcs.items():
                    with self.subTest(fn=fn, flags=flags):
                        self.assertEqual(widths, expected[fn])
                        self.assertEqual(size, sum(widths))
                        self.assertGreaterEqual(base, defs[fn][0]+1)

    def test_parameter_limit(self):
        args = ', '.join('float p%d' % i for i in range(9))
        for style in ('void(%s) f = {};', 'void f(%s) {}'):
            compile_case('void end_sys_fields; ' + style % args, error='more than eight')

    def test_callback_names(self):
        for style in ('float(float a, void(float x) cb) f = {return a;};',
                      'float f(float a, void(float x) cb) {return a;}'):
            for flags in MODES:
                with self.subTest(style=style, flags=flags):
                    funcs, _ = compile_layout(style, flags)
                    base, size, widths, first = funcs['f']
                    self.assertEqual((size, widths, first[1]), (2, (1, 1), base))

    def test_mixed_alias(self):
        for kind, field in [('float', 'a'), ('vector', 'a_y')]:
            with self.subTest(kind=kind):
                src = '%s a; void(%s a, .float %s) f = {};' % (kind, kind, field)
                compile_case('void end_sys_fields; ' + src, error='already in use')

    def test_duplicates(self):
        for flags in MODES:
            for params in ('float p, float p', 'vector v, float v_y', 'float v_y, vector v'):
                with self.subTest(flags=flags, params=params):
                    compile_case('void end_sys_fields; void(' + params + ') f = {};', flags,
                                 error='already in use')
            compile_case('void end_sys_fields; float p; void(float p, float p) f = {};',
                         flags, error='already in use')

    def test_vector_components(self):
        for axis in 'xyz':
            for flags in MODES:
                field = 'value_' + axis
                for src in ('float %s; vector value;', '.float %s; .vector value;',
                            'void() f = {local float %s; local vector value;};'):
                    with self.subTest(flags=flags, src=src, field=field):
                        compile_case('void end_sys_fields; ' + src % field, flags, error=field)
                # value_y and value_y:routine3733 collide in the hash table.
                for body in ('void(vector value, float n) routine3733 = {};',
                             'void() routine3733 = {local vector value; local float n;};'):
                    src = 'float ' + field + '; ' + body
                    if '-fte' in flags:
                        funcs, defs = compile_layout(src, flags)
                        base = funcs['routine3733'][0]
                        self.assertEqual(defs[field][-1], base + 'xyz'.index(axis))
                        self.assertEqual(defs['n'], [base+3])
                    else:
                        compile_case('void end_sys_fields; ' + src, flags, error=field)
        compile_layout('vector v; vector v; float v_y;')


if __name__ == '__main__':
    unittest.main()
