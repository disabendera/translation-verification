from itertools import combinations
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis import cfg, liveness
from interpreter import Interpreter
from ir import binary
from jvm import emit_class
from lexer import Lexer
from main import FrontendError, analyze_source, compile_source, ensure_runtime, lexer_dfa
from optimizations import optimize


FLAGS = [set(c) for n in range(4) for c in combinations(('const', 'algebraic', 'dce'), n)]
CASES = [
    ('arithmetic', [5], -1), ('arithmetic', [-2], 6),
    ('overflow', [2], -2), ('branch', [-1], -1), ('branch', [2], 1), ('branch', [9], 2),
    ('loop', [0], 0), ('loop', [10], 55), ('fact', [6], 720), ('fact', [13], 1932053504),
    ('even', [8], 1), ('odd', [8], 0), ('forward', [4], [4, 5, 6]),
    ('unpack', [2], 324), ('arrays', [[7, 8]], [14, 17, 2]),
    ('make_array', [5], [5, 6, 7]), ('empty', [], []), ('arrays_equal', [7], 1),
    ('short_circuit', [0], 1), ('short_circuit', [2], 11), ('short_circuit', [-2], 0),
    ('annotations', [3], 3), ('shadow', [8], 13), ('div', [-7, 3], -2),
    ('div', [-2147483648, -1], -2147483648), ('at', [[8, 9], 1], 9),
    ('compare', [3, 3], [1, 0, 0, 1, 0, 1]),
    ('compare', [-5, 4], [0, 1, 1, 1, 0, 0]),
    ('compare', [4, -5], [0, 1, 0, 0, 1, 1]), ('optimized', [10], 16),
]
ERROR_CASES = [
    ('div', [1, 0], 'ArithmeticException'),
    ('at', [[1], -1], 'ArrayIndexOutOfBoundsException'),
    ('at', [[1], 1], 'ArrayIndexOutOfBoundsException'),
    ('set', [[1], -1], 'ArrayIndexOutOfBoundsException'),
    ('set', [[1], 1], 'ArrayIndexOutOfBoundsException'),
    ('dead_div', [0], 'ArithmeticException'),
    ('dead_read', [[1]], 'ArrayIndexOutOfBoundsException'),
    ('dead_call', [0], 'ArithmeticException'),
]


def normalized(value):
    return list(value) if isinstance(value, tuple) else value


class FrontendTests(unittest.TestCase):
    def test_tokens_golden(self):
        lexer = Lexer('x = 12; // skip\nassert x <= 13;', lexer_dfa())
        result = []
        while True:
            token = lexer.next_token()
            result.append((token.kind, token.lexeme, token.line, token.col))
            if token.kind == 'EOF':
                break
        self.assertEqual(result, [
            ('IDENT', 'x', 1, 1), ('=', '=', 1, 3), ('INT', '12', 1, 5), (';', ';', 1, 7),
            ('ASSERT', 'assert', 2, 1), ('IDENT', 'x', 2, 8), ('<=', '<=', 2, 10),
            ('INT', '13', 2, 13), (';', ';', 2, 15), ('EOF', '', 2, 16)])

    def test_ast_golden(self):
        tree = analyze_source('function f(x: int) returns r: int { r = x + 2 * 3; }').to_dict()
        expr = tree['functions'][0]['body']['stmts'][0]['value']
        self.assertEqual(expr, {'kind': 'BinaryOp', 'type': 'int', 'op': '+',
            'left': {'kind': 'Ident', 'type': 'int', 'name': 'x'},
            'right': {'kind': 'BinaryOp', 'type': 'int', 'op': '*',
                'left': {'kind': 'Int', 'type': 'int', 'value': 2},
                'right': {'kind': 'Int', 'type': 'int', 'value': 3}}})

    def test_desugaring_golden(self):
        tree = analyze_source('function f(a: array<int>) returns r: int { b = a; b[0] = 9; r = a[0]; }')
        assignment = tree.functions[0].body.stmts[1].to_dict()
        self.assertEqual(assignment, {'kind': 'Assign',
            'target': {'kind': 'Ident', 'type': 'array<int>', 'name': 'b'},
            'value': {'kind': 'ArrayUpdate', 'type': 'array<int>',
                'base': {'kind': 'Ident', 'type': 'array<int>', 'name': 'b'},
                'index': {'kind': 'Int', 'type': 'int', 'value': 0},
                'value': {'kind': 'Int', 'type': 'int', 'value': 9}}})

    def test_syntax_errors(self):
        for source in ['', 'function f( returns r: int {}',
                       'function f() returns r: int { r = ; }',
                       'function f() returns r: int { r = 1 }',
                       'function f() returns r: int { if 1 { r = 0; } }',
                       'function f() returns r: int { r = @; }',
                       'function f() returns r: int { r = 1; ',
                       'function f() returns r: int { (x,) = (1,2); }']:
            with self.subTest(source=source), self.assertRaisesRegex(FrontendError, r'\d+:\d+'):
                compile_source(source)

    def test_semantic_errors(self):
        sources = [
            ('function f(x: int) returns r: int { x = 1; r = x; }', 'parameter'),
            ('function f(a: array<int>) returns r: int { a[0] = 1; r = 0; }', 'parameter'),
            ('function f(a: array<int>) returns r: int { a = [1]; r = 0; }', 'parameter'),
            ('function f() returns r: int { x = 1; x = [2]; r = 0; }', 'cannot assign'),
            ('function f() returns r: int { r = missing; }', 'undeclared'),
            ('function f() returns r: int { r = g(); }', 'unknown function'),
            ('function f(x: int) returns r: int { r = f(); }', 'expects 1 args'),
            ('function f(x: int) returns r: int { r = f([1]); }', 'argument 1'),
            ('function f(x: int) returns r: int { r = x[0]; }', 'cannot index'),
            ('function f(a: array<int>) returns r: int { r = a[true]; }', 'index must be int'),
            ('function f() returns r: int { if (1) { r = 0; } }', 'condition must be bool'),
            ('function f() returns r: int { return (1, 2); }', 'cannot assign'),
            ('function f() returns (r: int, s: int) { return 1; }', 'cannot assign'),
            ('function f() returns r: int { a, b = 1; r = 0; }', 'tuple assignment'),
            ('function f() returns r: int { a, a = (1,2); r = 0; }', 'duplicate target'),
            ('function f(x: int) returns r: int { x, a = (1,2); r = a; }', 'parameter'),
            ('function f() returns r: int { var a = 1; var a = 2; r = a; }', 'redeclaration'),
            ('function f() returns r: int { return 2147483648; }', 'range'),
            ('function f() returns r: int { return -2147483649; }', 'range'),
            ('function f() returns r: int { assert 1; r = 0; }', 'condition must be bool'),
            ('function f() returns r: int { return len(1); }', 'len expects'),
            ('function f() returns (r: int, a: array<int>) { return 1; }', 'multiple results'),
            ('function f() returns r: int { x = true; r = 0; }', 'locals must'),
            ('function f() returns r: int { if ((1,2) == (1,2)) { r = 0; } }', 'unpack tuples'),
        ]
        for source, expected in sources:
            with self.subTest(expected=expected), self.assertRaisesRegex(FrontendError, expected) as caught:
                compile_source(source)
            self.assertRegex(str(caught.exception), r'\d+:\d+')

    def test_initialization_errors(self):
        for body in ['if (x > 0) { r = 1; }', 'r = r + 1;',
                     'while (x > 0) { r = 1; }']:
            with self.subTest(body=body), self.assertRaisesRegex(FrontendError, 'uninitialized'):
                compile_source(f'function f(x: int) returns r: int {{ {body} }}')

    def test_cfg_and_optimization(self):
        source = (ROOT / 'tests/programs.funny').read_text(encoding='utf-8')
        program = compile_source(source)
        function = next(f for f in program.functions if f.name == 'loop')
        self.assertTrue(any(s <= b.number for b in cfg(function) for s in b.succ))
        for block in liveness(function):
            self.assertEqual(block.live_in, block.use | (block.live_out - block.defs))
        optimized = next(f for f in optimize(program, {'const', 'algebraic', 'dce'}).functions if f.name == 'optimized')
        original = next(f for f in program.functions if f.name == 'optimized')
        self.assertLess(len(optimized.instructions), len(original.instructions))


    def test_local_inference(self):
        tree = analyze_source('function f(a: array<int>) returns r: int { x = 1; var y = x + 1; b = a; b[0] = y; r = x; }')
        body = tree.functions[0].body.stmts
        self.assertEqual(str(body[0].target.inferred_type), 'int')
        self.assertEqual(str(body[1].symbol.type), 'int')
        self.assertEqual(str(body[2].target.inferred_type), 'array<int>')
        self.assertEqual(body[3].value.to_dict()['kind'], 'ArrayUpdate')

    def test_cli_frontend(self):
        common = [sys.executable, str(ROOT / 'main.py')]
        source = str(ROOT / 'examples/frontend.funny')
        checked = subprocess.run([*common, 'check', source], capture_output=True, text=True, timeout=30)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(checked.stdout.strip(), 'OK')
        for kind in ('tokens', 'ast'):
            with self.subTest(kind=kind):
                result = subprocess.run([*common, 'dump', source, '--kind', kind], capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                self.assertEqual(data[-1]['kind'] if kind == 'tokens' else data['kind'], 'EOF' if kind == 'tokens' else 'Program')

class JVMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(x) for x in ('java', 'javac', 'javap')):
            raise RuntimeError('JDK 11+ required: java, javac, javap must be in PATH')
        cls.temp = tempfile.TemporaryDirectory(prefix='funny-jvm-')
        cls.output = Path(cls.temp.name)
        ensure_runtime(cls.output)
        cls.before = compile_source((ROOT / 'tests/programs.funny').read_text(encoding='utf-8'))
        cls.variants = []
        for n, flags in enumerate(FLAGS):
            program = optimize(cls.before, flags)
            name = f'Case{n}'
            (cls.output / (name + '.class')).write_bytes(emit_class(program, name))
            cls.variants.append((name, flags, program))

    @classmethod
    def tearDownClass(cls):
        resolved = cls.output.resolve()
        if resolved.parent != Path(tempfile.gettempdir()).resolve() or not resolved.name.startswith('funny-jvm-'):
            raise RuntimeError('unexpected temporary directory')
        cls.temp.cleanup()

    def run_jvm(self, name, function, args):
        return subprocess.run(['java', '-Xverify:all', '-cp', str(self.output), 'FunnyRunner', name,
                               function, *[json.dumps(a, separators=(',', ':')) for a in args]],
                              capture_output=True, text=True, timeout=20)

    def test_results_all_optimizations(self):
        baseline = self.before.to_dict()
        for name, flags, program in self.variants:
            for function, args, expected in CASES:
                with self.subTest(flags=flags, function=function, args=args):
                    self.assertEqual(normalized(Interpreter(self.before).run(function, args)), expected)
                    self.assertEqual(normalized(Interpreter(program).run(function, args)), expected)
                    result = self.run_jvm(name, function, args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout), expected)
        self.assertEqual(self.before.to_dict(), baseline)

    def test_exceptions_all_optimizations(self):
        for name, flags, program in self.variants:
            for function, args, exception in ERROR_CASES:
                with self.subTest(flags=flags, function=function):
                    for candidate in (self.before, program):
                        with self.assertRaises(ZeroDivisionError if exception == 'ArithmeticException' else IndexError):
                            Interpreter(candidate).run(function, args)
                    result = self.run_jvm(name, function, args)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn('java.lang.' + exception, result.stderr)

    def test_abi_javap(self):
        result = subprocess.run(['javap', '-verbose', '-classpath', str(self.output), 'Case7'],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('public final class Case7', result.stdout)
        self.assertIn('major version: 49', result.stdout)
        self.assertIn('public static int[] triple(int);', result.stdout)
        self.assertIn('public static ImmutableIntArray make_array(int);', result.stdout)
        self.assertIn('(LImmutableIntArray;)[I', result.stdout)
        self.assertEqual(result.stdout.count('flags: (0x0009) ACC_PUBLIC, ACC_STATIC'), len(self.before.functions))

    def test_runtime_defensive_copies_and_java_caller(self):
        source = '''public class RuntimeCheck {
            public static void main(String[] args) {
                int[] raw = {7,8};
                ImmutableIntArray a = ImmutableIntArray.of(raw);
                ImmutableIntArray c = ImmutableIntArray.copyOf(raw);
                raw[0] = 99;
                ImmutableIntArray b = a.with(0, 17);
                int[] result = Case7.arrays(a);
                if (a.get(0) != 7 || c.get(0) != 7 || b.get(0) != 17
                    || result[0] != 14 || result[1] != 17 || a.length() != 2) {
                    throw new AssertionError("copy/ABI mismatch");
                }
                System.out.println("OK");
            }
        }'''
        file = self.output / 'RuntimeCheck.java'
        file.write_text(source, encoding='utf-8')
        compiled = subprocess.run(['javac', '--release', '8', '-cp', str(self.output), str(file)],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        result = subprocess.run(['java', '-Xverify:all', '-cp', str(self.output), 'RuntimeCheck'],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'OK')

    def test_wide_locals_and_large_constants(self):
        declarations = ''.join(f'v{i} = x + {i};' for i in range(270))
        summation = ' + '.join(f'v{i}' for i in range(270))
        program = compile_source(f'function f(x: int) returns r: int {{ {declarations} return {summation}; }}')
        data = emit_class(program, 'Wide')
        self.assertIn(b'\xc4', data)
        (self.output / 'Wide.class').write_bytes(data)
        result = self.run_jvm('Wide', 'f', [1000000])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), 270000000 + sum(range(270)))

    def test_runner_errors(self):
        for function, args in [('unknown', []), ('fact', []), ('fact', [[1]]), ('fact', ['bad'])]:
            with self.subTest(function=function, args=args):
                result = self.run_jvm('Case7', function, args)
                self.assertEqual(result.returncode, 1)

    def test_cli(self):
        source = ROOT / 'examples/demo.funny'
        common = [sys.executable, str(ROOT / 'main.py')]
        for command, extra, expected in [
            ('check', [], 'OK'), ('run', ['unpack', '4'], '45'),
            ('run', ['update', '[7,8]'], '[7, 99]'),
            ('compile', [], str(self.output / 'demo.class')),
            ('dump', ['--kind', 'cfg'], 'function factorial')]:
            with self.subTest(command=command, extra=extra):
                result = subprocess.run([*common, command, str(source), *extra, '-o', str(self.output)],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
