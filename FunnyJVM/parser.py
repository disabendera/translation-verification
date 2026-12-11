
from ast_nodes import (
    Program, Binding, Function, Block, VarDecl, Assign, If, While,
    Assert, Assume, Return, ArrayIndex, BinaryOp, UnaryOp, Call, Ident, Int, Bool,
    TupleExpr, TupleAssign, ArrayLiteral, Predicate, LocalDecl, Forall,
)
from errors import Position
from funny_types import ArrayType, BOOL, INT


class ParseError(Exception):
    pass


STMT_START = {"IDENT", "VAR", "IF", "WHILE", "ASSERT", "ASSUME", "RETURN", "{", "("}
COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}
SCALAR_TYPES = {"int": INT}


def position(token):
    return Position(token.line, token.col)


class Parser:
    def __init__(self, lexer):
        self.lexer = lexer
        self.errors = []
        self.tok = self._read_token()

    def _read_token(self):
        token = self.lexer.next_token()
        while token.kind == "ERROR":
            self.errors.append(
                f"error: invalid character {token.lexeme!r} at {token.line}:{token.col}")
            token = self.lexer.next_token()
        return token

    def advance(self):
        old = self.tok
        self.tok = self._read_token()
        return old

    def fail(self, expected):
        actual = "EOF" if self.tok.kind == "EOF" else repr(self.tok.lexeme)
        self.errors.append(
            f"error: expected {expected}, got {actual} at {self.tok.line}:{self.tok.col}")
        raise ParseError

    def expect(self, kind):
        if self.tok.kind != kind:
            self.fail(repr(kind))
        return self.advance()

    def parse(self):
        start = position(self.tok)
        functions = []
        predicates = []
        if self.tok.kind == "EOF":
            try:
                self.fail("'FUNCTION'")
            except ParseError:
                return Program(functions, position=start)
        while self.tok.kind != "EOF":
            try:
                definition = self.parse_function()
                (predicates if isinstance(definition, Predicate) else functions).append(definition)
            except ParseError:

                while self.tok.kind not in {"FUNCTION", "EOF"}:
                    self.advance()
        if not functions and not self.errors:
            self.errors.append(f"error: expected at least one function at {start.line}:{start.col}")
        return Program(functions, predicates, position=start)

    def parse_function(self):
        if self.tok.kind == "FUNCTION":
            self.advance()
        name = self.expect("IDENT")
        self.expect("(")
        params = []
        if self.tok.kind == "IDENT":
            params.append(self.parse_binding())
            while self.tok.kind == ",":
                self.advance()
                params.append(self.parse_binding())
        self.expect(")")
        if self.tok.kind == "=>":
            self.advance()
            body = self.parse_expr()
            if self.tok.kind == ";":
                self.advance()
            return Predicate(name.lexeme, params, body, position=position(name))
        requires = ensures = None
        if self.tok.kind == "REQUIRES":
            self.advance()
            requires = self.parse_expr()
        self.expect("RETURNS")
        wrapped = self.tok.kind == "("
        if wrapped:
            self.advance()
        returns = [self.parse_binding()]
        while self.tok.kind == ",":
            self.advance()
            returns.append(self.parse_binding())
        if wrapped:
            self.expect(")")
        if self.tok.kind == "REQUIRES" and requires is None:
            self.advance()
            requires = self.parse_expr()
        if self.tok.kind == "ENSURES":
            self.advance()
            ensures = self.parse_expr()
        locals_ = []
        if self.tok.kind == "USES":
            self.advance()
            while True:
                binding = self.parse_binding()
                locals_.append(LocalDecl(binding.name, binding.declared_type, position=binding.position))
                if self.tok.kind != ",":
                    break
                self.advance()
        body = self.parse_block()
        body.stmts[:0] = locals_
        return Function(name.lexeme, params, returns, requires, ensures, body, position=position(name))

    def parse_binding(self):
        name = self.expect("IDENT")
        self.expect(":")
        return Binding(name.lexeme, self.parse_type(), position=position(name))

    def parse_type(self):
        if self.tok.kind == "IDENT":
            lexeme = self.tok.lexeme
            if lexeme in SCALAR_TYPES:
                self.advance()
                if self.tok.kind == "[":
                    self.advance()
                    self.expect("]")
                    return ArrayType(INT)
                return SCALAR_TYPES[lexeme]
            if lexeme == "array":
                self.advance()
                self.expect("<")
                element = self.parse_type()
                self.expect(">")
                if element != INT:
                    self.fail("int array element type")
                return ArrayType(element)
        self.fail("type ('int' or 'array<int>')")

    def parse_block(self):
        start = self.expect("{")
        stmts = []
        while self.tok.kind not in {"}", "EOF", "FUNCTION"}:
            stmt_start = self.tok
            try:
                stmts.append(self.parse_stmt())
            except ParseError:
                self.recover_stmt(stmt_start)
        self.expect("}")
        return Block(stmts, position=position(start))

    def recover_stmt(self, start):
        boundary = {"}", "FUNCTION", "EOF"}
        if self.tok is start and self.tok.kind not in boundary:
            self.advance()
        while self.tok.kind not in STMT_START | boundary | {";"}:
            self.advance()
        if self.tok.kind == ";":
            self.advance()

    def parse_stmt(self):
        kind = self.tok.kind
        if kind == "VAR":
            self.advance()
            name = self.expect("IDENT")
            if self.tok.kind == ",":
                targets = [Ident(name.lexeme, position=position(name))]
                while self.tok.kind == ",":
                    self.advance()
                    item = self.expect("IDENT")
                    targets.append(Ident(item.lexeme, position=position(item)))
                self.expect("=")
                value = self.parse_expr()
                self.expect(";")
                return TupleAssign(targets, value, True, position=position(name))
            declared_type = None
            if self.tok.kind == ":":
                self.advance()
                declared_type = self.parse_type()
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return VarDecl(name.lexeme, declared_type, value, position=position(name))
        if kind == "(":
            start = self.advance()
            targets = []
            while True:
                item = self.expect("IDENT")
                targets.append(Ident(item.lexeme, position=position(item)))
                if self.tok.kind != ",":
                    break
                self.advance()
            self.expect(")")
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return TupleAssign(targets, value, position=position(start))
        if kind == "IDENT":
            name = self.advance()
            target = self.parse_indices(Ident(name.lexeme, position=position(name)))
            if self.tok.kind == "," and isinstance(target, Ident):
                targets = [target]
                while self.tok.kind == ",":
                    self.advance()
                    item = self.expect("IDENT")
                    targets.append(Ident(item.lexeme, position=position(item)))
                self.expect("=")
                value = self.parse_expr()
                self.expect(";")
                return TupleAssign(targets, value, position=position(name))
            self.expect("=")
            value = self.parse_expr()
            self.expect(";")
            return Assign(target, value, position=position(name))
        if kind in {"ASSERT", "ASSUME", "RETURN"}:
            start = self.advance()
            expr = self.parse_expr()
            if kind == "RETURN" and self.tok.kind == ",":
                items = [expr]
                while self.tok.kind == ",":
                    self.advance()
                    items.append(self.parse_expr())
                expr = TupleExpr(items, position=position(start))
            self.expect(";")
            node = {"ASSERT": Assert, "ASSUME": Assume, "RETURN": Return}[kind]
            return node(expr, position=position(start))
        if kind in {"IF", "WHILE"}:
            start = self.advance()
            self.expect("(")
            cond = self.parse_expr()
            self.expect(")")
            invariant = None
            if kind == "WHILE" and self.tok.kind == "INVARIANT":
                self.advance()
                invariant = self.parse_expr()
            body = self.parse_block()
            if kind == "WHILE":
                return While(cond, body, invariant, position=position(start))
            otherwise = None
            if self.tok.kind == "ELSE":
                self.advance()
                otherwise = self.parse_block()
            return If(cond, body, otherwise, position=position(start))
        if kind == "{":
            return self.parse_block()
        self.fail("statement")

    def parse_expr(self):
        return self.parse_binary(self.parse_and, {"OR"})

    def parse_and(self):
        return self.parse_binary(self.parse_not, {"AND"})

    def parse_binary(self, operand, operators):
        left = operand()
        while self.tok.kind in operators:
            op = self.advance()
            left = BinaryOp(op.lexeme, left, operand(), position=position(op))
        return left

    def parse_not(self):
        if self.tok.kind == "NOT":
            op = self.advance()
            return UnaryOp(op.lexeme, self.parse_not(), position=position(op))
        return self.parse_cmp()

    def parse_cmp(self):
        left = self.parse_add()
        if self.tok.kind in COMPARISONS:
            op = self.advance()
            left = BinaryOp(op.lexeme, left, self.parse_add(), position=position(op))
        return left

    def parse_add(self):
        return self.parse_binary(self.parse_mul, {"+", "-"})

    def parse_mul(self):
        return self.parse_binary(self.parse_unary, {"*", "/"})

    def parse_unary(self):
        if self.tok.kind == "-":
            op = self.advance()
            if self.tok.kind == "INT":
                token = self.advance()
                return Int(-int(token.lexeme), position=position(op))
            return UnaryOp(op.lexeme, self.parse_unary(), position=position(op))
        return self.parse_primary()

    def parse_primary(self):
        if self.tok.kind == "[":
            start = self.advance()
            items = []
            if self.tok.kind != "]":
                items.append(self.parse_expr())
                while self.tok.kind == ",":
                    self.advance()
                    items.append(self.parse_expr())
            self.expect("]")
            return ArrayLiteral(items, position=position(start))
        if self.tok.kind == "INT":
            token = self.advance()
            return Int(int(token.lexeme), position=position(token))
        if self.tok.kind in {"TRUE", "FALSE"}:
            token = self.advance()
            return Bool(token.kind == "TRUE", position=position(token))
        if self.tok.kind == "IDENT":
            name = self.advance()
            if name.lexeme == "forall":
                self.expect("(")
                binding = self.parse_binding()
                self.expect("|")
                body = self.parse_expr()
                self.expect(")")
                return Forall(binding, body, position=position(name))
            if self.tok.kind == "(":
                base = Call(name.lexeme, self.parse_arguments(), position=position(name))
            else:
                base = Ident(name.lexeme, position=position(name))
            return self.parse_indices(base)
        if self.tok.kind == "(":
            self.advance()
            result = self.parse_expr()
            if self.tok.kind == ",":
                items = [result]
                while self.tok.kind == ",":
                    self.advance()
                    items.append(self.parse_expr())
                result = TupleExpr(items, position=result.position)
            self.expect(")")
            return result
        self.fail("expression")

    def parse_arguments(self):
        self.expect("(")
        args = []
        if self.tok.kind != ")":
            args.append(self.parse_expr())
            while self.tok.kind == ",":
                self.advance()
                args.append(self.parse_expr())
        self.expect(")")
        return args

    def parse_indices(self, base):
        while self.tok.kind == "[":
            bracket = self.advance()
            index = self.parse_expr()
            self.expect("]")
            base = ArrayIndex(base, index, position=position(bracket))
        return base
