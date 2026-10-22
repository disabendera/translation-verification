from analysis import cfg


def check_initialized(program):
    errors = []
    for function in program.functions:
        blocks = cfg(function)
        if not blocks:
            continue
        params = set(function.params)
        universe = function.values()
        incoming = {b.number: set(universe) for b in blocks if b.reachable}
        outgoing = {n: set(universe) for n in incoming}
        changed = True
        while changed:
            changed = False
            for block in blocks:
                if not block.reachable:
                    continue
                sources = [outgoing[p] for p in block.pred if p in outgoing]
                if block.number == 0:
                    sources.append(params)
                before = set.intersection(*sources) if sources else set()
                after = set(before)
                for ins in block.instructions:
                    after |= ins.defs()
                if before != incoming[block.number] or after != outgoing[block.number]:
                    incoming[block.number], outgoing[block.number] = before, after
                    changed = True
        for block in blocks:
            if not block.reachable:
                continue
            known = set(incoming[block.number])
            for ins in block.instructions:
                for value in sorted(ins.uses() - known, key=lambda v: v.name):
                    pos = ins.position
                    where = f"{pos.line}:{pos.col}" if pos else "?:?"
                    errors.append(f"error: '{value.name.split('$')[0]}' may be uninitialized at {where}")
                known |= ins.defs()
    return errors
