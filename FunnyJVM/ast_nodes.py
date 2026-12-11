from __future__ import annotations

import json
from dataclasses import dataclass, field, fields

from errors import Position
from funny_types import Type


@dataclass(kw_only=True)
class Node:
    position: Position
    symbol: object = field(default=None, init=False, repr=False, compare=False)

    def to_dict(self):
        def convert(value):
            if isinstance(value, Node):
                return value.to_dict()
            if isinstance(value, list):
                return [convert(item) for item in value]
            if isinstance(value, Type):
                return str(value)
            return value

        result = {"kind": type(self).__name__}
        if isinstance(self, Expr) and self.inferred_type is not None:
            result["type"] = str(self.inferred_type)
        for item in fields(self):
            if item.name not in {"position", "inferred_type", "symbol"}:
                if item.name == "predicates" and not getattr(self, item.name):
                    continue
                result[item.name] = convert(getattr(self, item.name))
        return result


@dataclass
class Expr(Node):
    inferred_type: Type | None = field(default=None, init=False)


@dataclass
class Program(Node):
    functions: list[Function]
    predicates: list[Predicate] = field(default_factory=list)


@dataclass
class Binding(Node):
    name: str
    declared_type: Type


@dataclass
class Function(Node):
    name: str
    params: list[Binding]
    returns: list[Binding]
    requires: Expr | None
    ensures: Expr | None
    body: Block


@dataclass
class Predicate(Node):
    name: str
    params: list[Binding]
    body: Expr


@dataclass
class LocalDecl(Node):
    name: str
    declared_type: Type


@dataclass
class Forall(Expr):
    binding: Binding
    body: Expr


@dataclass
class Block(Node):
    stmts: list[Node]


@dataclass
class VarDecl(Node):
    name: str
    declared_type: Type | None
    value: Expr


@dataclass
class Assign(Node):
    target: Ident | ArrayIndex
    value: Expr


@dataclass
class If(Node):
    cond: Expr
    then_branch: Block
    else_branch: Block | None


@dataclass
class While(Node):
    cond: Expr
    body: Block
    invariant: Expr | None = None


@dataclass
class Assert(Node):
    expr: Expr


@dataclass
class Assume(Node):
    expr: Expr


@dataclass
class Return(Node):
    expr: Expr


@dataclass
class ArrayIndex(Expr):
    base: Expr
    index: Expr


@dataclass
class BinaryOp(Expr):
    op: str
    left: Expr
    right: Expr


@dataclass
class UnaryOp(Expr):
    op: str
    operand: Expr


@dataclass
class Call(Expr):
    name: str
    args: list[Expr]


@dataclass
class Ident(Expr):
    name: str


@dataclass
class Int(Expr):
    value: int


@dataclass
class Bool(Expr):
    value: bool


@dataclass
class TupleExpr(Expr):
    items: list[Expr]


@dataclass
class ArrayLiteral(Expr):
    items: list[Expr]


@dataclass
class TupleAssign(Node):
    targets: list[Ident]
    value: Expr
    declare: bool = False


@dataclass
class ArrayUpdate(Expr):
    base: Expr
    index: Expr
    value: Expr


def to_json(node):
    return json.dumps(node.to_dict(), ensure_ascii=False, indent=2)
