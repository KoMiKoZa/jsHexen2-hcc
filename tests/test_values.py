"""Check initialization and literal storage in emitted bytecode."""
import unittest
from test_fields import compile_case, MODES
from test_recursion import compile_program


class Values(unittest.TestCase):
    def test_initializer(self):
        for flags in MODES:
            for name in ('x', 'missing'):
                src = 'void end_sys_fields; float x=3; float y=8; '
                with self.subTest(flags=flags, name=name):
                    compile_case(src + 'float z=' + name + ';', flags, error='immediate')
                    local = src + 'float() f={local float z=' + name + '; return z;};'
                    if '-fte' in flags:
                        if name == 'x':
                            compile_case(local, flags)
                    else:
                        compile_case(local, flags, error='immediate')

    def test_definition(self):
        src = 'void end_sys_fields; float() f={return 2;}; float() f '
        compile_case(src + '{return 9;};', ('-fte',), error='redefinition')
        compile_case(src + ';', ('-fte',))

    def test_storage(self):
        for extra in ((), ('-oi',)):
            for mode in MODES:
                flags = mode + extra
                for src in (
                    'string label="label"; string() get={return "label";}; void set(){label="changed";}',
                    'float a=5; float() get={return 5;}; void set(){a+=1;}',
                    "vector v='1 2 3'; vector() get={return '1 2 3';}; void set(){v_x=4;}",
                    'float() get={local float score5185=37; score5185=9; return 37;};',
                    'float() get={local float n=5; n=9; return 5;};',
                ):
                    with self.subTest(flags=flags, src=src):
                        funcs, _ = compile_program(src, flags)
                        literal = funcs['get'][2][-1][1]
                        write = funcs.get('set', funcs['get'])[2][0][2]
                        self.assertNotEqual(literal, write)

    def test_constant_sharing(self):
        funcs, _ = compile_program('float k=5; float() f={return k + 5;};', ('-oi',))
        add = funcs['f'][2][0]
        self.assertEqual(add[1], add[2])


if __name__ == '__main__':
    unittest.main()
