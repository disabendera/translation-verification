from contextlib import contextmanager
from dataclasses import dataclass

from ast_nodes import (
    ArrayIndex, Assert, Assign, Assume, BinaryOp, Block, Bool, Call,
    Ident, If, Int, Return, UnaryOp, VarDecl, While,
    TupleExpr, TupleAssign, ArrayLiteral, ArrayUpdate, LocalDecl, Forall,
)
from errors import Position, SemanticError
from funny_types import ArrayType, BOOL, ERROR, FuncType, INT, Type, TupleType, unify


@dataclass(frozen=True)
class Symbol:
    name: str
    type: Type
    kind: str
    position: Position
    uid: int


class SymbolTable:
    def __init__(self):
        self.scopes: list[dict[str, Symbol]] = [{}]

    @contextmanager
    def scope(self):
        self.scopes.append({})
        try:
            yield
        finally:
            self.scopes.pop()

    def declare(self, symbol: Symbol) -> bool:
        current = self.scopes[-1]
        if symbol.name in current:
            return False
        current[symbol.name] = symbol
        return True

    def lookup(self, name: str) -> Symbol | None:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None


class SemanticAnalyzer:
    def analyze(self, program) -> list[SemanticError]:
        self.symbols = SymbolTable()
        self.errors: list[SemanticError] = []
        self.next_uid = 0
        self.in_annotation = False
        for predicate in program.predicates:
            signature = FuncType(tuple(p.declared_type for p in predicate.params), BOOL)
            if predicate.name in {"len", "length", "forall"}:
                self.error(predicate.position, f"'{predicate.name}' is reserved")
            self.declare(predicate, signature, "predicate")
        for function in program.functions:
            param_types = tuple(param.declared_type for param in function.params)
            results = tuple(item.declared_type for item in function.returns)
            signature = FuncType(param_types, results[0] if len(results) == 1 else TupleType(results))
            if function.name in {"len", "length", "forall"}:
                self.error(function.position, f"'{function.name}' is reserved")
            if len(results) > 1 and any(t != INT for t in results):
                self.error(function.position, "multiple results must all be int (JVM int[] ABI)")
            if len(param_types) > 255:
                self.error(function.position, "JVM supports at most 255 int/reference parameters")
            self.declare(function, signature, "func")

        for predicate in program.predicates:
            with self.symbols.scope(), self.annotation():
                for param in predicate.params:
                    self.declare(param, param.declared_type, "param")
                self.check_condition(predicate.body, "predicate")
        for function in program.functions:
            self.check_function(function)
        return sorted(self.errors, key=lambda error: error.position)

    def error(self, position, message):
        self.errors.append(SemanticError(position, message))

    @contextmanager
    def annotation(self):
        before = self.in_annotation
        self.in_annotation = True
        try:
            yield
        finally:
            self.in_annotation = before

    def declare(self, node, type_, kind):
        self.next_uid += 1
        symbol = Symbol(node.name, type_, kind, node.position, self.next_uid)
        node.symbol = symbol
        if not self.symbols.declare(symbol):
            self.error(symbol.position, f"redeclaration of '{symbol.name}'")

    def check_function(self, function):
        types = tuple(r.declared_type for r in function.returns)
        self.result_type = types[0] if len(types) == 1 else TupleType(types)
        with self.symbols.scope():
            for param in function.params:
                self.declare(param, param.declared_type, "param")
            if function.requires is not None:
                with self.annotation():
                    self.check_condition(function.requires, "requires")

            for result in function.returns:
                self.declare(result, result.declared_type, "result")
            if function.ensures is not None:
                with self.annotation():
                    self.check_condition(function.ensures, "ensures")

            for stmt in function.body.stmts:
                self.check_stmt(stmt)

    def check_block(self, block):
        with self.symbols.scope():
            for stmt in block.stmts:
                self.check_stmt(stmt)

    def check_condition(self, expr, construct):
        actual = self.infer(expr)
        if unify(BOOL, actual) is None:
            self.error(expr.position, f"{construct} condition must be bool, got {actual}")

    def check_assignment(self, expected, actual, position):
        if unify(expected, actual) is None:
            self.error(position, f"cannot assign {actual} to {expected}")

    def local_type(self, actual, position):
        if actual not in (INT, ArrayType(INT), ERROR):
            self.error(position, "locals must be int or array<int>; unpack multiple results")

    def target(self, node, actual, declare=False):
        symbol = self.symbols.lookup(node.name)
        if declare or symbol is None:
            self.local_type(actual, node.position)
            self.declare(node, actual, "var")
            node.inferred_type = actual
            return
        if symbol.kind == "param":
            self.error(node.position, f"cannot modify parameter '{node.name}'")
        self.check_assignment(self.infer(node), actual, node.position)

    def check_stmt(self, stmt):
        match stmt:
            case LocalDecl(declared_type=declared_type):
                self.declare(stmt, declared_type, "var")
            case VarDecl(declared_type=declared_type, value=value):
                actual = self.infer(value)
                self.local_type(actual, stmt.position)
                if declared_type is not None:
                    self.check_assignment(declared_type, actual, value.position)
                self.declare(stmt, actual if declared_type is None else declared_type, "var")
            case TupleAssign(targets=targets, value=value, declare=declare):
                actual = self.infer(value)
                if not isinstance(actual, TupleType) or len(actual.items) != len(targets):
                    self.error(stmt.position, "tuple assignment arity/type mismatch")
                else:
                    if len({t.name for t in targets}) != len(targets):
                        self.error(stmt.position, "duplicate target in tuple assignment")
                    for target, type_ in zip(targets, actual.items):
                        self.target(target, type_, declare)
            case Assign(target=Ident() as target, value=value):
                self.target(target, self.infer(value))
            case Assign(target=ArrayIndex() as target, value=value):
                self.check_assignment(self.infer(target), self.infer(value), stmt.position)
                if not isinstance(target.base, Ident):
                    self.error(target.position, "array update requires a local array name")
                elif target.base.symbol is not None and target.base.symbol.kind == "param":
                    self.error(target.position, f"cannot modify parameter '{target.base.name}'")
                else:
                    update = ArrayUpdate(target.base, target.index, value, position=target.position)
                    update.inferred_type = target.base.inferred_type
                    stmt.target = target.base
                    stmt.value = update
            case If(cond=cond, then_branch=then_branch, else_branch=else_branch):
                self.check_condition(cond, "if")
                self.check_block(then_branch)
                if else_branch is not None:
                    self.check_block(else_branch)
            case While(cond=cond, body=body, invariant=invariant):
                self.check_condition(cond, "while")
                if invariant is not None:
                    with self.annotation():
                        self.check_condition(invariant, "invariant")
                self.check_block(body)
            case Assert(expr=expr):
                with self.annotation():
                    self.check_condition(expr, "assert")
            case Assume(expr=expr):
                with self.annotation():
                    self.check_condition(expr, "assume")
            case Return(expr=expr):
                self.check_assignment(self.result_type, self.infer(expr), expr.position)
            case Block():
                self.check_block(stmt)
            case _:
                raise TypeError(f"unsupported statement: {type(stmt).__name__}")

    def infer(self, expr) -> Type:
        expr.inferred_type = self.expression_type(expr)
        return expr.inferred_type

    def expression_type(self, expr) -> Type:
        match expr:
            case Forall(binding=binding, body=body):
                if not self.in_annotation:
                    self.error(expr.position, "forall is only allowed in annotations")
                if binding.declared_type != INT:
                    self.error(binding.position, "forall variable must be int")
                with self.symbols.scope():
                    self.declare(binding, binding.declared_type, "bound")
                    self.check_condition(body, "forall")
                return BOOL
            case Int(value=value):
                if not -(2**31) <= value < 2**31:
                    self.error(expr.position, "integer literal outside signed JVM int range")
                return INT
            case TupleExpr(items=items):
                types = tuple(self.infer(item) for item in items)
                if any(t != INT for t in types):
                    self.error(expr.position, "tuple elements must be int")
                return TupleType(types)
            case ArrayLiteral(items=items):
                for item in items:
                    self.check_assignment(INT, self.infer(item), item.position)
                return ArrayType(INT)
            case Bool():
                return BOOL
            case Ident(name=name):
                symbol = self.symbols.lookup(name)
                if symbol is None:
                    self.error(expr.position, f"use of undeclared '{name}'")
                    return ERROR
                if symbol.kind in {"func", "predicate"}:
                    self.error(expr.position, f"function '{name}' must be called")
                    return ERROR
                expr.symbol = symbol
                return symbol.type
            case UnaryOp(op=op, operand=operand):
                expected = BOOL if op == "not" else INT
                actual = self.infer(operand)
                if unify(expected, actual) is None:
                    self.error(expr.position, f"operator '{op}' requires {expected}, got {actual}")
                    return ERROR
                return actual
            case BinaryOp():
                return self.binary_type(expr)
            case ArrayIndex():
                return self.index_type(expr)
            case Call():
                return self.call_type(expr)
            case _:
                raise TypeError(f"unsupported expression: {type(expr).__name__}")

    def binary_type(self, expr) -> Type:
        left = self.infer(expr.left)
        right = self.infer(expr.right)
        op = expr.op
        if op in {"==", "!="}:
            if isinstance(left, TupleType) or isinstance(right, TupleType):
                self.error(expr.position, "unpack tuples before comparison")
                return ERROR
            common = unify(left, right)
            if common is None:
                self.error(expr.position, f"operator '{op}' requires matching types, got {left} and {right}")
            return ERROR if common in (None, ERROR) else BOOL

        expected = BOOL if op in {"and", "or"} else INT
        for actual in (left, right):
            if unify(expected, actual) is None:
                self.error(expr.position, f"operator '{op}' requires {expected}, got {actual}")
                return ERROR
        if ERROR in (left, right):
            return ERROR
        return INT if op in {"+", "-", "*", "/"} else BOOL

    def index_type(self, expr) -> Type:
        base = self.infer(expr.base)
        index = self.infer(expr.index)
        if base != ERROR and not isinstance(base, ArrayType):
            self.error(expr.base.position, f"cannot index {base}")
        if unify(INT, index) is None:
            self.error(expr.index.position, f"array index must be int, got {index}")
        if isinstance(base, ArrayType) and index == INT:
            return base.element
        return ERROR

    def call_type(self, expr) -> Type:
        actual_types = [self.infer(arg) for arg in expr.args]
        if expr.name in {"len", "length"}:
            if actual_types != [ArrayType(INT)]:
                self.error(expr.position, "len expects one array<int> argument")
            return INT
        symbol = self.symbols.lookup(expr.name)
        if symbol is None:
            self.error(expr.position, f"unknown function '{expr.name}'")
            return ERROR
        signature = symbol.type
        expr.symbol = symbol
        if symbol.kind == "predicate" and not self.in_annotation:
            self.error(expr.position, "predicates are only allowed in annotations")
        if not isinstance(signature, FuncType):
            if signature != ERROR:
                self.error(expr.position, f"'{expr.name}' is not a function")
            return ERROR

        arity_matches = len(actual_types) == len(signature.params)
        if not arity_matches:
            self.error(
                expr.position,
                f"function '{expr.name}' expects {len(signature.params)} args, got {len(actual_types)}",
            )
        valid = arity_matches and ERROR not in actual_types
        for number, (expected, actual) in enumerate(zip(signature.params, actual_types), 1):
            if unify(expected, actual) is None:
                self.error(expr.position, f"argument {number} of '{expr.name}': expected {expected}, got {actual}")
                valid = False
        return signature.result if valid else ERROR
