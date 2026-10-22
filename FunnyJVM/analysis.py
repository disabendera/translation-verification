from dataclasses import dataclass, field
from itertools import combinations


@dataclass
class Block:
    number: int
    instructions: list
    succ: set[int] = field(default_factory=set)
    pred: set[int] = field(default_factory=set)
    use: set = field(default_factory=set)
    defs: set = field(default_factory=set)
    live_in: set = field(default_factory=set)
    live_out: set = field(default_factory=set)
    reachable: bool = False


def cfg(function):
    code = function.instructions
    if not code:
        return []
    labels = {}
    for i, ins in enumerate(code):
        if ins.op == "label":
            if ins.target in labels:
                raise ValueError(f"duplicate label: {ins.target}")
            start = i
            while start > 0 and code[start - 1].op == "label":
                start -= 1
            labels[ins.target] = start
    leaders = {0}
    for i, ins in enumerate(code):
        if ins.op in {"goto", "cond"}:
            if ins.target not in labels:
                raise ValueError(f"unknown label: {ins.target}")
            leaders.add(labels[ins.target])
        if ins.op in {"goto", "cond", "return", "return_tuple"} and i + 1 < len(code):
            leaders.add(i + 1)
    starts = sorted(leaders)
    blocks = [Block(n, code[start:end]) for n, (start, end) in enumerate(
        zip(starts, starts[1:] + [len(code)]))]
    owner = {i: block.number for block, start in zip(blocks, starts)
             for i in range(start, start + len(block.instructions))}
    for block in blocks:
        last = block.instructions[-1]
        if last.op in {"goto", "cond"}:
            block.succ.add(owner[labels[last.target]])
        if last.op not in {"goto", "return", "return_tuple"} and block.number + 1 < len(blocks):
            block.succ.add(block.number + 1)
        for successor in block.succ:
            blocks[successor].pred.add(block.number)
    pending = [0]
    while pending:
        block = blocks[pending.pop()]
        if not block.reachable:
            block.reachable = True
            pending.extend(sorted(block.succ, reverse=True))
    return blocks


def liveness(function):
    blocks = cfg(function)
    for block in blocks:
        for ins in block.instructions:
            block.use |= ins.uses() - block.defs
            block.defs |= ins.defs()
    changed = True
    while changed:
        changed = False
        for block in reversed(blocks):
            live_out = set().union(*(blocks[s].live_in for s in block.succ))
            live_in = block.use | (live_out - block.defs)
            if live_in != block.live_in or live_out != block.live_out:
                block.live_in, block.live_out = live_in, live_out
                changed = True
    return blocks


def instruction_liveness(block):
    live = set(block.live_out)
    rows = []
    for ins in reversed(block.instructions):
        after = set(live)
        live = ins.uses() | (live - ins.defs())
        rows.append((ins, set(live), after))
    return list(reversed(rows))


def interference(function):
    graph = {value: set() for value in function.values()}

    def edge(a, b):
        if a != b:
            graph[a].add(b)
            graph[b].add(a)

    for block in liveness(function):
        for ins, before, after in instruction_liveness(block):
            for live in (before, after):
                for a, b in combinations(sorted(live, key=value_key), 2):
                    edge(a, b)
            for dst in ins.defs():
                for other in after:
                    edge(dst, other)
    return graph


def value_key(value):
    return value.name, value.kind, value.type


def color(graph):
    colors = {}
    for value in sorted(graph, key=lambda v: (-len(graph[v]), value_key(v))):
        occupied = {colors[n] for n in graph[value] if n in colors}
        candidate = 1
        while candidate in occupied:
            candidate += 1
        colors[value] = candidate
    return colors


def allocation(function, registers=None):
    graph = interference(function)
    colors = color(graph)
    return {
        "colors": {v.name: colors[v] for v in sorted(colors, key=value_key)},
        "count": max(colors.values(), default=0),
        "spills": [v.name for v in sorted(colors, key=value_key)
                   if registers is not None and colors[v] > registers],
    }


def names(values):
    return ", ".join(v.name for v in sorted(values, key=value_key)) or "-"


def cfg_text(function):
    lines = [f"function {function.name}"]
    for block in liveness(function):
        successors = ", ".join(f"B{s}" for s in sorted(block.succ)) or "-"
        lines.append(f"B{block.number} -> {successors}" + (" [unreachable]" if not block.reachable else ""))
        lines.append(f"  IN: {names(block.live_in)}; OUT: {names(block.live_out)}")
        for ins, _, live_out in instruction_liveness(block):
            lines.append(f"  {ins}    [live-out: {names(live_out)}]")
    return "\n".join(lines)


def graph_text(function):
    graph = interference(function)
    lines = [f"function {function.name}", f"vertices: {names(graph)}"]
    lines.extend(f"{a.name} -- {b.name}" for a in sorted(graph, key=value_key)
                 for b in sorted(graph[a], key=value_key) if value_key(a) < value_key(b))
    return "\n".join(lines)


def metrics(program):
    return {function.name: {
        "instructions": sum(ins.op != "label" for ins in function.instructions),
        "temps": sum(v.kind == "temp" for v in function.values()),
        "blocks": len(cfg(function)),
        "colors": allocation(function)["count"],
    } for function in program.functions}
