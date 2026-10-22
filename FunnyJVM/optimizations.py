from copy import deepcopy
from dataclasses import replace

from analysis import liveness
from ir import binary, constant, unary


PASSES = {"const", "algebraic", "dce"}


def propagate(function):
    code = []
    for block in liveness(function):
        known = {}
        for original in block.instructions:
            ins = replace(original, args=tuple(known.get(arg, arg) for arg in original.args))
            if ins.op in {"binop", "unop"} and all(a.kind == "const" for a in ins.args):
                try:
                    values = [a.literal for a in ins.args]
                    result = (binary(ins.operator, *values) if ins.op == "binop"
                              else unary(ins.operator, *values))
                    ins = replace(ins, op="copy", args=(constant(result),), operator=None)
                except ZeroDivisionError:
                    pass
            if ins.dst is not None:
                known.pop(ins.dst, None)
                if ins.op == "copy" and ins.args[0].kind == "const":
                    known[ins.dst] = ins.args[0]
            code.append(ins)
    function.instructions = code


def algebraic(function):
    code = []
    for ins in function.instructions:
        if ins.op == "binop":
            a, b = ins.args
            op = ins.operator
            zero, one = constant(0), constant(1)
            result = None
            if (op in {"+", "-"} and b == zero) or (op == "*" and b == one):
                result = a
            elif (op == "+" and a == zero) or (op == "*" and a == one):
                result = b
            elif op == "*" and zero in (a, b):
                result = zero
            if result is not None:
                ins = replace(ins, op="copy", args=(result,), operator=None)
        code.append(ins)
    function.instructions = code


def dce(function):
    code = []
    for block in liveness(function):
        live = set(block.live_out)
        kept = []
        for ins in reversed(block.instructions):
            if ins.dst is not None and ins.dst not in live and ins.removable():
                continue
            live = ins.uses() | (live - ins.defs())
            kept.append(ins)
        code.extend(reversed(kept))
    function.instructions = code


def optimize(program, selected=()):
    selected = set(selected)
    if selected - PASSES:
        raise ValueError(f"unknown optimizations: {', '.join(sorted(selected - PASSES))}")
    result = deepcopy(program)
    for function in result.functions:
        while True:
            before = list(function.instructions)
            for name, run in (("const", propagate), ("algebraic", algebraic), ("dce", dce)):
                if name in selected:
                    run(function)
            if before == function.instructions:
                break
    return result
