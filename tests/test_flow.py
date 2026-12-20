"""Check loop targets and the placement of switch dispatch tables."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_fields import HCC, compile_case
from test_recursion import MODES, compile_program

GOTO, SWITCH_F, CASE, CASERANGE = 61, 98, 103, 104


def code(body, flags):
    source = 'float k=3; float() test={local float x; x=0;' + body + 'return x;};'
    return compile_program(source, flags)[0]['test'][2]


def warnings(source, flags):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
        (root / 'case.hc').write_text('void end_sys_globals; void end_sys_fields;\n' + source)
        p = subprocess.run([HCC, *flags], cwd=root, capture_output=True, text=True)
        if p.returncode:
            raise AssertionError(p.stdout + p.stderr)
        return [line for line in p.stdout.splitlines() if ' : warning : ' in line]


class Flow(unittest.TestCase):
    def test_unsupported_switch(self):
        for kind, value in [('string', '"a"'), ('vector', "'1 2 3'"),
                            ('entity', 'e'), ('function', 'f')]:
            src = ('entity e; void() f={}; void() test={\nswitch(' + value +
                   ')\n{case ' + value + ':break;}};')
            for flags in MODES:
                with self.subTest(kind=kind, flags=flags):
                    lines = warnings(src, flags)
                    self.assertEqual(len(lines), 1, lines)
                    self.assertIn('case.hc(3)', lines[0])
                    self.assertIn('jsHexen2 cannot run ' + kind + ' switches', lines[0])
            self.assertEqual(warnings(src, ('-nowarnings',)), [])

    def test_multiline_warning_locations(self):
        src = ('void() test={\nswitch\n(\n"x"\n){case "x":break;}\n'
               'switch(3){\ncase 7\n:break;\ncase 5,\n7\n:break;\ncase 6 ..\n4:break;}};')
        lines = warnings(src, ())
        self.assertEqual([line.split(' : ')[0] for line in lines],
                         ['case.hc(3)', 'case.hc(11)', 'case.hc(13)'])
        self.assertIn('previous case on line 8', lines[1])

    def test_case_overlap(self):
        for labels, message in [
                ('3:break;case 3', 'duplicate case'),
                ('-0, 0', 'duplicate case'),
                ('-2 .. 3, 3', 'overlapping case'),
                ('2, 1 .. 4', 'overlapping case'),
                ('3 .. 6, 1 .. 3', 'overlapping case'),
                ('1 .. 5, 2 .. 3', 'overlapping case'),
                ('3 .. 4, 1 .. 6', 'overlapping case'),
                ('1, 2, 1 .. 2', 'overlapping case'),
                ('2 .. 1', 'empty case range')]:
            src = 'float k=3;void() test={switch(k){\ncase ' + labels + ':break;}};'
            for flags in [(), ('-fte', '-oi'), ('-oi', '-noot')]:
                with self.subTest(labels=labels, flags=flags):
                    lines = warnings(src, flags)
                    self.assertEqual(len(lines), 1, lines)
                    self.assertIn('case.hc(3)', lines[0])
                    self.assertIn(message, lines[0])
            self.assertEqual(warnings(src, ('-nowarnings',)), [])

    def test_independent_case_labels(self):
        src = ('float k=3;void() test={switch(k){case 3: switch(3){case 3:break;}'
               'case 4 .. 6, 7 .. 8, k, k .. 9:break;default:break;}'
               'switch(k){case 3:break;} k=7;};')
        for flags in [(), ('-fte', '-oi'), ('-oi', '-noot')]:
            with self.subTest(flags=flags):
                self.assertEqual(warnings(src, flags), [])

    def test_single_statement_loops(self):
        for flags in MODES:
            forms = ['loop %s', 'while(1) %s', 'until(0) %s', 'do %s while(0);',
                     'do %s until(1);', 'while(x<2){while(1) %s x=x+1;}']
            if '-fte' in flags:
                forms.append('for(x=0;x<2;x=x+1) %s')
            for form in forms:
                for body in ('break;', 'if(1) break;', 'if(0) break; else continue;', 'continue;'):
                    with self.subTest(flags=flags, form=form, body=body):
                        self.assertEqual(code(form % body, flags), code(form % ('{' + body + '}'), flags))

    def test_continue_through_switch(self):
        for flags in MODES:
            body = 'while(x<2){x=x+1;switch(x){case 1:continue;default:break;}while(0) break;}'
            stmts = code(body, flags)
            i = next(i for i, st in enumerate(stmts) if st[0] == SWITCH_F) + 1
            self.assertEqual(stmts[i][0], GOTO)
            self.assertEqual((i + stmts[i][1]) & 65535, 1)  # Outer while test, after x=0.

    def test_dispatch(self):
        for flags in MODES:
            for tail in ('x=4;', 'x=4;break;', 'if(x)break;', 'while(0)break;', ''):
                with self.subTest(flags=flags, tail=tail):
                    stmts = code('switch(3){case k:x=7;break;default:' + tail + '}', flags)
                    i = next(i for i, st in enumerate(stmts) if st[0] == SWITCH_F)
                    table = i + stmts[i][2]
                    self.assertEqual(stmts[table][0], CASE)
                    self.assertEqual(stmts[table-1][0], GOTO)
                    self.assertEqual(table-1 + stmts[table-1][1], len(stmts)-1)
                    self.assertLess((table+1 + stmts[table+1][1]) & 65535, table)
            stmts = code('switch(x){case 1,2 .. k:x=7;break;}', flags)
            self.assertEqual([st[0] for st in stmts[-3:-1]], [CASE, CASERANGE])

    def test_range_listing(self):
        src = ('float(float x) probe = { switch(x) {'
               'case 0..1: x=1;break; case 2..3: x=2;break;'
               'case 4..5: x=3;break; case 6..7: x=4;break;'
               'default: x=5;break; } return x; };')
        padding = ''.join(f'float pad{i}[1024];\n' for i in range(32))
        for prefix in ('', padding):
            with self.subTest(high_registers=bool(prefix)), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
                (root / 'case.hc').write_text(prefix + src)
                result = subprocess.run([HCC, '-asm', 'probe'], cwd=root,
                                        capture_output=True, text=True, check=True)
                ranges = [s for s in result.stdout.splitlines() if 'CASERANGE' in s]
                self.assertEqual(len(ranges), 4)
                for i, line in enumerate(ranges):
                    self.assertRegex(line, rf'CASERANGE\s+\d+\(\s*{2*i}\.0\)\s+'
                                           rf'\d+\(\s*{2*i+1}\.0\)\s+branch {i-10}$')

    def test_skipped_calculations(self):
        for flags in MODES:
            for label in ('1+2', '1|2', '1+1 .. 4', '2 .. 2+2', '1, k+1', 'test()'):
                with self.subTest(flags=flags, label=label):
                    src = 'void end_sys_fields; float k=3; float() test={switch(3){case '
                    compile_case(src + label + ':break;}return 0;};', flags, error='case value')

    def test_default_scope(self):
        src = 'void end_sys_fields; void test(){'
        compile_case(src + 'default:;}', error='misplaced default')
        compile_case(src + 'switch(3){default:break;default:break;}}', error='duplicate default')
        compile_case(src + 'switch(3){default:switch(2){default:break;}break;}}')


if __name__ == '__main__':
    unittest.main()
