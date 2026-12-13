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
