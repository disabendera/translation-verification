import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from interpreter import Interpreter
from jvm import emit_class
from lexer import Lexer
from main import FrontendError, analyze_source, compile_source, ensure_runtime, lexer_dfa
from optimizations import optimize


class MemoFrontendTests(unittest.TestCase):
    def test_existing_golden_files(self):
        text = (ROOT / 'examples/frontend.funny').read_text(encoding='utf-8')
        expected_ast = json.loads((ROOT / 'docs/frontend.ast.json').read_text(encoding='utf-8'))
        self.assertEqual(analyze_source(text).to_dict(), expected_ast)
        tokens = []
        lexer = Lexer(text, lexer_dfa())
        while True:
            token = lexer.next_token()
            tokens.append(vars(token))
            if token.kind == 'EOF':
                break
        expected_tokens = json.loads((ROOT / 'docs/frontend.tokens.json').read_text(encoding='utf-8'))
        self.assertEqual(tokens, expected_tokens)

    def test_original_memo_examples(self):
        sqrt = analyze_source((ROOT / 'examples/course/sqrt.funny').read_text(encoding='utf-8'))
        self.assertEqual([p.name for p in sqrt.predicates], ['minus'])
        self.assertEqual(str(sqrt.predicates[0].body.inferred_type), 'bool')
        self.assertEqual(sqrt.functions[0].body.stmts[0].to_dict()['kind'], 'LocalDecl')
        reverse = analyze_source((ROOT / 'examples/course/reverse.funny').read_text(encoding='utf-8'))
        self.assertEqual(reverse.functions[0].ensures.to_dict()['kind'], 'Forall')
        self.assertEqual(str(reverse.functions[0].params[0].declared_type), 'array<int>')

    def test_annotation_scope_and_types(self):
        cases = [
            ('p(x: int) => x\nmain() returns r: int { return 1; }', 'predicate condition must be bool'),
            ('p(x: int) => x > 0\nmain() returns r: int { if (p(1)) { return 1; } else { return 0; } }', 'only allowed in annotations'),
            ('main() returns r: int { if (forall(j: int | j == j)) { return 1; } else { return 0; } }', 'only allowed in annotations'),
            ('main() returns r: int ensures forall(j: int | j == j) and j == 0 { return 1; }', "undeclared 'j'"),
            ('main() returns r: int ensures forall(j: int[] | true) { return 1; }', 'variable must be int'),
            ('main() returns r: int uses x: int { return x; }', 'uninitialized'),
            ('main(a: int[]) returns r: int { a[0] = 1; return 0; }', 'parameter'),
        ]
        for source, expected in cases:
            with self.subTest(expected=expected), self.assertRaisesRegex(FrontendError, expected):
                compile_source(source)

    def test_length_alias_and_uses(self):
        source = 'main(a: int[]) requires length(a) > 0 returns r: int uses x: int { x=length(a); r=x; }'
        self.assertEqual(Interpreter(compile_source(source)).run('main', [[2, 4]]), 2)


class MemoJVMTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(x) for x in ('java', 'javac', 'javap')):
            raise RuntimeError('JDK 11+ required')
        cls.temp = tempfile.TemporaryDirectory(prefix='funny-memo-')
        cls.output = Path(cls.temp.name)
        ensure_runtime(cls.output)
        cls.variants = []
        for source in ('sqrt', 'reverse'):
            before = compile_source((ROOT / f'examples/course/{source}.funny').read_text(encoding='utf-8'))
            for enabled in (False, True):
                program = optimize(before, {'const', 'algebraic', 'dce'} if enabled else set())
                name = source + str(int(enabled))
                (cls.output / (name + '.class')).write_bytes(emit_class(program, name))
                cls.variants.append((source, name, program))
        cls.defense = compile_source((ROOT / 'examples/defense.funny').read_text(encoding='utf-8'))
        (cls.output / 'Defense.class').write_bytes(emit_class(optimize(cls.defense, {'const', 'algebraic', 'dce'}), 'Defense'))

    @classmethod
    def tearDownClass(cls):
        target = cls.output.resolve()
        if target.parent != Path(tempfile.gettempdir()).resolve() or not target.name.startswith('funny-memo-'):
            raise RuntimeError('unexpected temporary directory')
        cls.temp.cleanup()

    def run_jvm(self, name, function, args):
        result = subprocess.run(['java', '-Xverify:all', '-cp', str(self.output), 'FunnyRunner', name,
                                 function, *[json.dumps(a) for a in args]], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_sqrt_and_reverse_on_jvm(self):
        for source, name, program in self.variants:
            cases = [([n], math.isqrt(n)) for n in (0, 1, 2, 15, 16, 17, 1000, 2147395599)] if source == 'sqrt' else [
                ([[1], 1], [1]), ([[1, 2], 2], [2, 1]), ([[3, 4, 5], 3], [5, 4, 3]),
                ([[1, 2, 3, 4], 4], [4, 3, 2, 1])]
            for args, expected in cases:
                with self.subTest(source=source, name=name, args=args):
                    result = Interpreter(program, limit=2000000).run('main', args)
                    self.assertEqual(list(result) if isinstance(result, tuple) else result, expected)
                    self.assertEqual(self.run_jvm(name, 'main', args), expected)

    def test_defense_calls_arrays_and_tuples(self):
        for function, args, expected in [('main', [16], 4), ('bounds', [16], [4, 5]),
                                          ('unpack', [16], 45), ('reverse', [[1, 2, 3, 4], 4], [4, 3, 2, 1]),
                                          ('inspect', [[1, 2, 3, 4], 4], [1, 4])]:
            with self.subTest(function=function):
                self.assertEqual(self.run_jvm('Defense', function, args), expected)

    def test_predicates_and_quantifiers_are_not_executable(self):
        result = subprocess.run(['javap', '-classpath', str(self.output), 'Defense'], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(' minus(', result.stdout)
        changed = (ROOT / 'examples/defense.funny').read_text(encoding='utf-8').replace('invariant y == x * x and minus(x, 1, n)', 'invariant false')
        program = compile_source(changed)
        (self.output / 'FalseInvariant.class').write_bytes(emit_class(program, 'FalseInvariant'))
        self.assertEqual(self.run_jvm('FalseInvariant', 'main', [16]), 4)


if __name__ == '__main__':
    unittest.main(verbosity=2)
