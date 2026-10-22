from dataclasses import dataclass, field

from errors import Position


@dataclass(frozen=True)
class Value:
    kind: str
    name: str
    type: str
    literal: int | bool | None = None

    def __str__(self):
        if self.kind == "const":
            return str(self.literal).lower()
        return self.name

    def to_dict(self):
        return {"kind": self.kind, "type": self.type,
                **({"value": self.literal} if self.kind == "const" else {"name": self.name})}


def constant(value):
    return Value("const", "", "bool" if isinstance(value, bool) else "int", value)


def unary(op, value):
    return not value if op == "not" else int32(-value)


def int32(value):
    return (value + 2**31) % 2**32 - 2**31


def binary(op, a, b):
    if op == "/":
        if b == 0:
            raise ZeroDivisionError("division by zero")
        return int32((abs(a) // abs(b)) * (-1 if (a < 0) != (b < 0) else 1))
    result = {
        "+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
        "==": lambda: a == b, "!=": lambda: a != b,
        "<": lambda: a < b, "<=": lambda: a <= b,
        ">": lambda: a > b, ">=": lambda: a >= b,
    }[op]()
    return int32(result) if op in {"+", "-", "*"} else result


@dataclass
class Instruction:
    op: str
    dst: Value | None = None
    args: tuple[Value, ...] = ()
    operator: str | None = None
    target: str | None = None
    callee: str | None = None
    position: Position | None = None

    def uses(self):
        return {arg for arg in self.args if arg.kind != "const"}

    def defs(self):
        return {self.dst} if self.dst is not None else set()

    def removable(self):
        return self.op in {"copy", "unop"} or (self.op == "binop" and self.operator != "/")

    def __str__(self):
        args = [str(a) for a in self.args]
        if self.op == "label":
            return f"{self.target}:"
        if self.op == "goto":
            return f"goto {self.target}"
        if self.op == "copy":
            return f"{self.dst} = {args[0]}"
        if self.op == "binop":
            return f"{self.dst} = {args[0]} {self.operator} {args[1]}"
        if self.op == "unop":
            return f"{self.dst} = {self.operator} {args[0]}"
        if self.op == "cond":
            condition = (f"{args[0]} {self.operator} {args[1]}" if len(args) == 2
                         else (f"not {args[0]}" if self.operator == "not" else args[0]))
            return f"if {condition} goto {self.target}"
        if self.op == "call":
            return f"{self.dst} = call {self.callee}({', '.join(args)})"
        if self.op == "load_index":
            return f"{self.dst} = {args[0]}[{args[1]}]"
        if self.op == "store_index":
            return f"{args[0]}[{args[1]}] = {args[2]}"
        return f"{self.op} {' '.join(args)}"

    def to_dict(self):
        result = {"op": self.op}
        if self.dst is not None:
            result["dst"] = self.dst.to_dict()
        if self.args:
            result["args"] = [arg.to_dict() for arg in self.args]
        for key in ("operator", "target", "callee"):
            if getattr(self, key) is not None:
                result[key] = getattr(self, key)
        if self.position is not None:
            result["position"] = {"line": self.position.line, "col": self.position.col}
        return result


@dataclass
class Function:
    name: str
    params: list[Value]
    results: list[Value]
    instructions: list[Instruction] = field(default_factory=list)
    contracts: dict = field(default_factory=dict)

    @property
    def return_type(self):
        return self.results[0].type if len(self.results) == 1 else "tuple<int>"

    def values(self):
        values = set(self.params)
        for ins in self.instructions:
            values.update(ins.uses() | ins.defs())
        return values

    def to_dict(self):
        return {"name": self.name, "params": [p.to_dict() for p in self.params],
                "results": [r.to_dict() for r in self.results], "contracts": self.contracts,
                "instructions": [ins.to_dict() for ins in self.instructions]}

    def __str__(self):
        params = ", ".join(f"{p}: {p.type}" for p in self.params)
        body = "\n".join(("" if i.op == "label" else "  ") + str(i)
                         for i in self.instructions)
        return f"function {self.name}({params}) -> {self.return_type}\n{body}"


@dataclass
class Program:
    functions: list[Function]

    def to_dict(self):
        return {"version": 1, "functions": [f.to_dict() for f in self.functions]}

    def __str__(self):
        return "\n\n".join(map(str, self.functions))
