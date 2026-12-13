"""Check the VM's saved range in compiled HexenC. Run after build_vs2022.bat."""
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

HCC = Path(__file__).resolve().parents[1] / 'release' / 'hcc.exe'
MODES = ((), ('-noot',), ('-fte',), ('-fte', '-noot'))
# PR_COMP.H
ADD_F, ADD_V, STORE_F, STORE_V, CALL1 = 6, 7, 31, 32, 52
OFS_RETURN = 1


def compile_program(source, flags):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
        (root / 'case.hc').write_text('void end_sys_globals;\nvoid end_sys_fields;\n' + source)
        p = subprocess.run([HCC, *flags], cwd=root, capture_output=True, text=True)
        if p.returncode:
            raise AssertionError(p.stdout + p.stderr)
        data = (root / 'progs.dat').read_bytes()

    h = struct.unpack_from('<15i', data)
    funcs = {}
    for entry in struct.iter_unpack('<7i8B', data[h[8]+36:h[8]+36*h[9]]):
        start, base, size = entry[:3]
        name = data[h[10]+entry[4]:].split(b'\0', 1)[0].decode('ascii')
        code = []
        for i in range(start, h[3]):
            st = struct.unpack_from('<4H', data, h[2]+8*i)
            if st[0] == 0:
                break
            code.append(st)
        funcs[name] = (base, size, code)
    return funcs, struct.unpack_from('<%df' % h[13], data, h[12])


class Recursion(unittest.TestCase):
    def test_return_and_vector(self):
        src = """
float(float n) fib = {
    if (n < 2) return n;
    return fib(n - 1) + fib(n - 2);
};
vector(float n) triple = { return n * '1 2 3'; };
vector(float n) total = {
    if (n < 1) return triple(0);
    return triple(n) + total(n - 1);
};
"""
        for flags in MODES:
            funcs, _ = compile_program(src, flags)
            for name, store, add, width in [('fib', STORE_F, ADD_F, 1), ('total', STORE_V, ADD_V, 3)]:
                with self.subTest(flags=flags, function=name):
                    base, size, code = funcs[name]
                    # The second call must restore all words read by the addition.
                    i, = [i for i, st in enumerate(code) if st[0] == add]
                    slot = code[i][1]
                    self.assertEqual(code[i-2][:3], (store, OFS_RETURN, slot))
                    self.assertEqual(code[i-1][0], CALL1)
                    self.assertEqual(code[i][2], OFS_RETURN)
                    self.assertGreaterEqual(slot, base + 1)
                    self.assertLessEqual(slot + width, base + size)

    def test_indirect_and_overlapping(self):
        src = """
float back(float n);
float outer(float n) {
    if (n < 1) return n;
    return (n + 11) + ((n + 22) + back(n - 1));
}
float back(float n) { return outer(n); }
float again(float n) { return n + 22; }
"""
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, values = compile_program(src, flags)
                base, size, code = funcs['outer']
                adds = [st for st in code if st[0] == ADD_F]
                slots = [st[3] for st in adds[:2]]
                self.assertEqual([st[1] for st in adds[2:]], slots[::-1])
                self.assertEqual(len(set(slots)), 2)
                for slot in slots:
                    self.assertTrue(base + 1 <= slot < base + size)
                self.assertEqual([values[st[2]] for st in adds[:2]], [11, 22])
                _, other_size, other = funcs['again']
                self.assertEqual(values[other[0][2]], 22)
                self.assertEqual(other_size, 1)

    def test_sequential_calls(self):
        src = """
float(float n) recurse = {
    if (n < 1) return n;
    n = (n + 11) + recurse(n - 1);
    return (n + 22) + recurse(n - 2);
};
"""
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(src, flags)
                base, size, code = funcs['recurse']
                slots = [st[1] for st in code if st[0] == ADD_F and st[2] == OFS_RETURN]
                self.assertEqual(len(slots), 2)
                self.assertEqual(size, 3 if '-noot' in flags else 2)
                self.assertEqual(set(slots), set(range(base + 1, base + size)))

    def test_three_word_reads(self):
        # The VM copies all three words even for a scalar argument or return.
        src = """
float x;
void(float n) foo = { x = n; };
void() test = { foo(x + 1); x = 2; x = 3; };
"""
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, values = compile_program(src, flags)
                call, = [st for st in funcs['test'][2] if st[0] == CALL1]
                self.assertLessEqual(call[2] + 3, len(values))
            with self.subTest(flags=flags, second=True):
                pair = "float x; void(float a, float b) foo = { x = b; }; void() test = { foo(x, x + 1); };"
                funcs, values = compile_program(pair, flags)
                call, = [st for st in funcs['test'][2] if st[0] == CALL1 + 1]
                self.assertLessEqual(call[3] + 3, len(values))
            with self.subTest(flags=flags, result=True):
                funcs, values = compile_program("float x; float() test = { return x + 1; };", flags)
                self.assertLessEqual(funcs['test'][2][-1][1] + 3, len(values))

    def test_stack_cost(self):
        # A long straight-line body shouldn't push its constants or scratch work.
        src = "float(float n) big = {\n"
        src += ''.join('n = n + %d;\n' % i for i in range(100, 2200))
        src += "if (n < 0) return 0;\nreturn (n + 1) + big(n - 1);\n};\n"
        for flags in MODES:
            with self.subTest(flags=flags):
                funcs, _ = compile_program(src, flags)
                base, size, code = funcs['big']
                self.assertEqual(size, 2)
                self.assertEqual(code[-2][1], base + 1)


if __name__ == '__main__':
    unittest.main()
