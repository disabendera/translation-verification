from pathlib import Path
import json
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from main import FrontendError, analyze_source, lexer_dfa
from lexer import Lexer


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
                    analyze_source(source)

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
                    analyze_source(source)
                self.assertRegex(str(caught.exception), r'\d+:\d+')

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
