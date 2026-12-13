"""Check assignment expressions that pass a call's result to another operator."""
import unittest

from test_recursion import (ADD_F, ADD_V, CALL1, MODES, OFS_RETURN, STORE_F,
                            STORE_V, compile_program)

CALL0, CALL2 = CALL1 - 1, CALL1 + 1
SOURCE = """
float() one = { return 1; };
float() two = { return 2; };
float(float a, float b) pair = { return 10*a + b; };
vector() first = { return '1 2 3'; };
vector() second = { return '4 5 6'; };
float() argument = { local float x; return pair(x = one(), two()); };
float() chain = { local float x, y; return (x = y = one()) + two(); };
vector() vectors = { local vector v; return (v = first()) + second(); };
float() separate = { local float x; x = one(); return two(); };
float() consumed = { local float x; return pair(x = one(), 2); };
"""


class Assignments(unittest.TestCase):
    def test_assignment_survives_next_call(self):
        for flags in MODES:
            funcs, _ = compile_program(SOURCE, flags)
            for name, consumer, width, count in [
                    ('argument', CALL2, 1, 1), ('chain', ADD_F, 1, 2), ('vectors', ADD_V, 3, 1)]:
                with self.subTest(flags=flags, name=name):
                    base, size, code = funcs[name]
                    first, second = [i for i, st in enumerate(code) if st[0] == CALL0]
                    use, = [st for st in code if st[0] == consumer]
                    left, right = use[2:] if consumer == CALL2 else use[1:3]
                    self.assertEqual(right, OFS_RETURN)
                    self.assertNotEqual(left, OFS_RETURN)
                    self.assertTrue(base + count * width <= left and left + width <= base + size)
                    store = STORE_V if width == 3 else STORE_F
                    copies = [st[2] for st in code[first+1:second] if st[:2] == (store, OFS_RETURN)]
                    self.assertCountEqual(copies, [base + i * width for i in range(count)] + [left])

    def test_field_read_is_not_a_store_target(self):
        src = SOURCE + """
entity self;
.float health;
float() f = { local float x; return pair(self.health, x=one()); };
void write() {self.health=one();}
"""
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(src, flags)
                base, _, code = funcs['f']
                self.assertEqual(code[0][0], 24)  # LOAD_F
                self.assertIn((STORE_F, OFS_RETURN, base, 0), code)
                call, = [st for st in code if st[0] == CALL2]
                self.assertEqual(call[2], code[0][3])
                write = funcs['write'][2]
                self.assertEqual(write[0][0], 30)  # ADDRESS
                self.assertIn((37, OFS_RETURN, write[0][3], 0), write)  # STOREP_F

    def test_nested_field_types(self):
        src = """entity self; .float health; .vector origin;
void f() {self.origin = (self.health=2) * '1 2 3';}
"""
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(src, flags)
                code = funcs['f'][2]
                self.assertEqual([st[0] for st in code if st[0] in (37, 38)], [37, 38])
                self.assertEqual(code[-1][2], code[0][3])

    def test_assignment_keeps_value_before_later_change(self):
        for kind, init, changed, width, store in [
                ('float', '1', '9', 1, STORE_F), ('vector', "'1 2 3'", "'4 5 6'", 3, STORE_V),
                ('string', '"one"', '"two"', 1, 33)]:
            src = f"""
{kind} g={init};
float() change={{g={changed};return 2;}};
{kind}({kind} a,float b) pick={{return a;}};
{kind}() test={{local {kind} x;return pick(x=g,change());}};
void plain() {{local {kind} x; x=g;}}
"""
            for flags in MODES:
                with self.subTest(kind=kind, flags=flags):
                    funcs, _ = compile_program(src, flags)
                    base, size, code = funcs['test']
                    use, = [st for st in code if st[0] == CALL2]
                    saved = use[2]
                    self.assertTrue(base <= saved and saved+width <= base+size)
                    change, = [i for i, st in enumerate(code) if st[0] == CALL0]
                    self.assertTrue(any(st[0] == store and st[2] == saved for st in code[:change]))
                    self.assertEqual(len(funcs['plain'][2]), 1)

    def test_reassign_in_same_expression(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(SOURCE + """
float g;
float() f={local float x; g=1;return pair(x=g,g=9);};
float() h={g=1;return pair(g+=2,g=9);};
""", flags)
                for name in ('f', 'h'):
                    code = funcs[name][2]
                    g = code[0][2]
                    call, = [st for st in code if st[0] == CALL2]
                    self.assertNotEqual(call[2], g)
                    later, = [i for i, st in enumerate(code) if i and st[0] == STORE_F and st[2] == g]
                    self.assertTrue(any(st[0] == STORE_F and st[2] == call[2] for st in code[:later]))

    def test_no_spare_copies(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(SOURCE, flags)
                for name in ('separate', 'consumed'):
                    self.assertEqual([st[0] for st in funcs[name][2]].count(STORE_F), 1)

    def test_original_return_behavior(self):
        funcs, _ = compile_program(SOURCE, ('-noretfix',))
        call, = [st for st in funcs['argument'][2] if st[0] == CALL2]
        self.assertEqual(call[2:], (OFS_RETURN, OFS_RETURN))


if __name__ == '__main__':
    unittest.main()
