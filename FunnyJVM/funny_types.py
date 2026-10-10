from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ScalarType(Enum):
    INT = "int"
    BOOL = "bool"

    def __str__(self):
        return self.value


@dataclass(frozen=True)
class ArrayType:
    element: Type

    def __str__(self):
        return f"array<{self.element}>"


@dataclass(frozen=True)
class FuncType:
    params: tuple[Type, ...]
    result: Type

    def __str__(self):
        params = ", ".join(map(str, self.params))
        return f"func({params}) -> {self.result}"


@dataclass(frozen=True)
class ErrorType:
    def __str__(self):
        return "<error>"


@dataclass(frozen=True)
class TupleType:
    items: tuple

    def __str__(self):
        return "tuple<" + ",".join(map(str, self.items)) + ">"


Type = ScalarType | ArrayType | FuncType | ErrorType
INT = ScalarType.INT
BOOL = ScalarType.BOOL
ERROR = ErrorType()


def unify(expected: Type, actual: Type) -> Type | None:
    if ERROR in (expected, actual):
        return ERROR
    return expected if expected == actual else None
