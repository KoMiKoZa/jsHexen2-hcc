"""Check function declarations, callback assignments, and field unions."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_fields import HCC, MODES, compile_case


class Declarations(unittest.TestCase):
    def test_nested_function(self):
        for flags in MODES:
            for inner in ('local float inner() {return 7;}', 'local float inner();',
                          'local float() inner={return 7;};'):
                with self.subTest(flags=flags, inner=inner):
                    compile_case('float() test={' + inner + ' return 4;};', flags,
                                 error='functions must be global')
            compile_case('float inner() {return 7;} float() test={return 4;};', flags)

    def test_incompatible_callbacks(self):
        for flags in MODES:
            for target, source in (
                ('float(float a)', 'float(vector v)'),
                ('float(vector v)', 'float(float a)'),
                ('float(float a)', 'float(entity e)'),
                ('float(float a)', 'vector(float a)'),
                ('float(float a)', 'float(float a, float b)'),
                ('void()', 'void(float a)'),
                ('void(...)', 'void(float a)'),
                ('void(void(float a) cb)', 'void(void(vector v) cb)'),
            ):
                with self.subTest(flags=flags, target=target, source=source):
                    compile_case(target + ' f=:1; ' + source + ' g=:2; void() test={f=g;};',
                                 flags, error='incompatible callback')
            compile_case('float(float a) f={return a;};float(vector v) g={return v_y;};'
                         'float p=3,q=42;float() test={f=g;return f(p);};',
                         flags, error='incompatible callback')
            compile_case('entity e; .void(float a) slot; void(vector v) g=:1;'
                         'void() test={e.slot=g;};', flags, error='incompatible callback')

    def test_callback_field_alias(self):
        for flags in MODES:
            for other in ('void(vector v)', 'void()', 'float'):
                with self.subTest(other=other, flags=flags):
                    compile_case('.void(float n) f; .' + other + ' g; void() test={f=g;};',
                                 flags, error='incompatible callback')
            compile_case('.void(float n) f,g; void() test={f=g;};', flags)

    def test_compatible_callbacks(self):
        for flags in MODES:
            compile_case('float(float a) f={return a;};float(float v) g={return v;};'
                         'float() test={f=g;return f(3);};', flags)
            compile_case('entity e; .void(entity a, float damage) pain; void() noop={};'
                         'void(entity a) first={}; void() test={e.pain=noop;e.pain=first;};',
                         flags)

    def test_nested_callbacks(self):
        for flags in MODES:
            with self.subTest(flags=flags):
                compile_case('void(void(...) cb) f={cb();}; void(void(...) cb) g={cb();};'
                             'void() test={f=g;};', flags)
                compile_case('. .void(float a) f,g;void() test={f=g;};', flags)
            for other in ('. .void(vector b)', '.void(float a)', '. .float'):
                with self.subTest(flags=flags, other=other):
                    compile_case('. .void(float a) f; ' + other + ' g; void() test={f=g;};',
                                 flags, error='incompatible callback')

    def test_assignment_call_metadata(self):
        src = ('void(string s) precache_sound=:1, precache_model=:2, f=:3;'
               'string sound="splash.wav", model="thing.mdl";'
               'void() test={local string x; (f=precache_sound)(x=sound);'
               'precache_model(x=model);};')
        for flags in MODES:
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
                (root / 'case.hc').write_text(src)
                result = subprocess.run([HCC, *flags], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout)
                files = (root / 'files.dat').read_text()
                for name in ('splash.wav', 'thing.mdl'):
                    self.assertIn(name, files)
            with self.subTest(flags=flags, builtin=True):
                compile_case('void(float a) f=:1;void(float a) g=:2;void() test={(f=g)(1,2);};',
                             flags, error=None if '-fte' in flags else 'too many parameters')

    def test_legacy_entity_callbacks(self):
        src = ('void end_sys_globals; entity e; .void() think; .void(entity a, float n) pain;'
               'void end_sys_fields; void(float n, vector v) die={};'
               'void() test={e.think=e.pain;e.think=die;};')
        for flags in MODES:
            with self.subTest(flags=flags), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / 'progs.src').write_text('progs.dat\ncase.hc\n')
                (root / 'case.hc').write_text(src)
                result = subprocess.run([HCC, *flags], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(result.stdout.count('callback field supplies no arguments'), 2)

    def test_union_layout(self):
        for flags in MODES:
            union = '.union {float a; float b;};'
            for marker in ('void end_sys_fields;', ''):
                with self.subTest(flags=flags, marker=marker):
                    compile_case(union + '.float c;' + marker, flags,
                                 error='move the union after end_sys_fields')
                    compile_case('.float a,b,c;' + marker, flags)
            head = '.float c; void end_sys_fields;'
            _, header = compile_case(head, flags)
            _, actual = compile_case(head + union, flags)
            self.assertEqual(actual, header)


if __name__ == '__main__':
    unittest.main()
