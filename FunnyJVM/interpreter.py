from ir import binary, unary


class ExecutionError(Exception):
    pass


class Interpreter:
    def __init__(self, program, limit=100000):
        self.functions = {f.name: f for f in program.functions}
        self.limit = limit

    def run(self, name, args=()):
        self.steps = 0
        return self.call(name, args)

    def call(self, name, args):
        function = self.functions[name]
        if len(args) != len(function.params):
            raise ExecutionError('wrong argument count')
        env = {p: tuple(a) if p.type == 'array<int>' else a for p, a in zip(function.params, args)}
        labels = {ins.target: n for n, ins in enumerate(function.instructions) if ins.op == 'label'}

        def read(value):
            return value.literal if value.kind == 'const' else env[value]

        def index(array, i):
            if not 0 <= i < len(array):
                raise IndexError('array index out of bounds')
            return array[i]

        pc = 0
        while pc < len(function.instructions):
            self.steps += 1
            if self.steps > self.limit:
                raise ExecutionError('step limit exceeded')
            ins = function.instructions[pc]
            values = [read(a) for a in ins.args]
            op = ins.op
            if op == 'copy':
                env[ins.dst] = values[0]
            elif op == 'binop':
                env[ins.dst] = binary(ins.operator, *values)
            elif op == 'unop':
                env[ins.dst] = unary(ins.operator, values[0])
            elif op == 'goto':
                pc = labels[ins.target]
                continue
            elif op == 'cond':
                condition = binary(ins.operator, *values) if len(values) == 2 else values[0]
                if len(values) == 1 and ins.operator == 'not':
                    condition = not condition
                if condition:
                    pc = labels[ins.target]
                    continue
            elif op == 'call':
                env[ins.dst] = self.call(ins.callee, values)
            elif op in {'array_new', 'tuple_new'}:
                env[ins.dst] = tuple(values)
            elif op in {'load_index', 'tuple_get'}:
                env[ins.dst] = index(*values)
            elif op == 'array_with':
                array, i, value = values
                index(array, i)
                env[ins.dst] = array[:i] + (value,) + array[i + 1:]
            elif op == 'array_len':
                env[ins.dst] = len(values[0])
            elif op == 'return_tuple':
                return values[0]
            elif op == 'return':
                return values[0] if len(function.results) == 1 else tuple(values)
            elif op != 'label':
                raise ExecutionError(f'unknown instruction: {op}')
            pc += 1
        raise ExecutionError('reached end without return')
