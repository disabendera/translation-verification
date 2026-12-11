import re
import struct


def u2(n):
    return struct.pack('>H', n)


def u4(n):
    return struct.pack('>I', n)


def descriptor(type_):
    if type_ == 'int' or type_ == 'bool':
        return 'I'
    if type_ == 'array<int>':
        return 'LImmutableIntArray;'
    if type_.startswith('tuple<'):
        return '[I'
    raise ValueError(f'unsupported JVM type: {type_}')


def signature(function):
    return '(' + ''.join(descriptor(p.type) for p in function.params) + ')' + descriptor(function.return_type)


class Pool:
    def __init__(self):
        self.entries = []
        self.index = {}

    def add(self, key, payload):
        if key not in self.index:
            if len(self.entries) >= 65534:
                raise ValueError('JVM constant pool limit exceeded')
            self.entries.append(payload)
            self.index[key] = len(self.entries)
        return self.index[key]

    def utf(self, text):
        data = text.encode('ascii')
        return self.add(('utf', text), b'\x01' + u2(len(data)) + data)

    def cls(self, name):
        return self.add(('class', name), b'\x07' + u2(self.utf(name)))

    def integer(self, value):
        return self.add(('int', value), b'\x03' + struct.pack('>i', value))

    def method(self, owner, name, desc):
        cls = self.cls(owner)
        nt = self.add(('nt', name, desc), b'\x0c' + u2(self.utf(name)) + u2(self.utf(desc)))
        return self.add(('method', owner, name, desc), b'\x0a' + u2(cls) + u2(nt))


class Code:
    def __init__(self, pool):
        self.pool = pool
        self.data = bytearray()
        self.labels = {}
        self.fixups = []
        self.serial = 0

    def emit(self, op, extra=b''):
        self.data.append(op)
        self.data.extend(extra)

    def fresh(self):
        self.serial += 1
        return f'@{self.serial}'

    def mark(self, label):
        self.labels[label] = len(self.data)

    def branch(self, op, label):
        self.fixups.append((len(self.data), label))
        self.emit(op, b'\0\0')

    def local(self, op, slot):
        if slot <= 255:
            self.emit(op, bytes([slot]))
        else:
            self.emit(0xc4, bytes([op]) + u2(slot))

    def push(self, value):
        value = int(value)
        if -1 <= value <= 5:
            self.emit(3 + value)
        elif -128 <= value <= 127:
            self.emit(0x10, struct.pack('>b', value))
        elif -32768 <= value <= 32767:
            self.emit(0x11, struct.pack('>h', value))
        else:
            self.emit(0x13, u2(self.pool.integer(value)))

    def invoke(self, owner, name, desc, static=False):
        self.emit(0xb8 if static else 0xb6, u2(self.pool.method(owner, name, desc)))

    def finish(self):
        if len(self.data) > 65535:
            raise ValueError('JVM method code exceeds 65535 bytes')
        for offset, label in self.fixups:
            delta = self.labels[label] - offset
            if not -32768 <= delta <= 32767:
                raise ValueError('JVM branch exceeds supported signed 16-bit offset')
            self.data[offset + 1:offset + 3] = struct.pack('>h', delta)
        return bytes(self.data)


def emit_class(program, class_name):
    if not re.fullmatch(r'[A-Za-z_$][A-Za-z0-9_$]*', class_name):
        raise ValueError('class name must be an ASCII JVM identifier')
    if class_name in {'ImmutableIntArray', 'FunnyRunner'}:
        raise ValueError('class name conflicts with the runtime')
    if len(program.functions) > 65535:
        raise ValueError('JVM method count limit exceeded')
    pool = Pool()
    this_class, super_class = pool.cls(class_name), pool.cls('java/lang/Object')
    code_name = pool.utf('Code')
    line_name = pool.utf('LineNumberTable')
    methods = []
    functions = {f.name: f for f in program.functions}
    for function in program.functions:
        values = list(function.params)
        values += sorted(function.values() - set(values), key=lambda v: (v.name, v.kind))
        slots = {v: n for n, v in enumerate(values)}
        if len(slots) > 65535:
            raise ValueError('JVM local variable limit exceeded')
        code = Code(pool)
        lines = []

        def load(value):
            if value.kind == 'const':
                code.push(value.literal)
            else:
                code.local(0x15 if descriptor(value.type) == 'I' else 0x19, slots[value])

        def store(value):
            code.local(0x36 if descriptor(value.type) == 'I' else 0x3a, slots[value])

        def array(args):
            code.push(len(args))
            code.emit(0xbc, b'\x0a')
            for i, value in enumerate(args):
                code.emit(0x59)
                code.push(i)
                load(value)
                code.emit(0x4f)

        def comparison(args, operator, target):
            for value in args:
                load(value)
            if args[0].type == 'array<int>':
                code.invoke('ImmutableIntArray', 'equals', '(Ljava/lang/Object;)Z')
                code.branch(0x9a if operator == '==' else 0x99, target)
            else:
                code.branch({'==': 0x9f, '!=': 0xa0, '<': 0xa1, '>=': 0xa2,
                             '>': 0xa3, '<=': 0xa4}[operator], target)

        for ins in function.instructions:
            if ins.position and ins.position.line <= 65535 and ins.op != 'label':
                row = (len(code.data), ins.position.line)
                if not lines or lines[-1][0] != row[0]:
                    lines.append(row)
            op, args = ins.op, ins.args
            if op == 'label':
                code.mark(ins.target)
            elif op == 'goto':
                code.branch(0xa7, ins.target)
            elif op == 'copy':
                load(args[0])
                store(ins.dst)
            elif op == 'binop':
                if ins.operator in {'+', '-', '*', '/'}:
                    for value in args:
                        load(value)
                    code.emit({'+': 0x60, '-': 0x64, '*': 0x68, '/': 0x6c}[ins.operator])
                else:
                    yes, end = code.fresh(), code.fresh()
                    comparison(args, ins.operator, yes)
                    code.push(0)
                    code.branch(0xa7, end)
                    code.mark(yes)
                    code.push(1)
                    code.mark(end)
                store(ins.dst)
            elif op == 'unop':
                load(args[0])
                if ins.operator == '-':
                    code.emit(0x74)
                else:
                    code.push(1)
                    code.emit(0x82)
                store(ins.dst)
            elif op == 'cond':
                if len(args) == 2:
                    comparison(args, ins.operator, ins.target)
                else:
                    load(args[0])
                    code.branch(0x99 if ins.operator == 'not' else 0x9a, ins.target)
            elif op == 'call':
                for value in args:
                    load(value)
                code.invoke(class_name, ins.callee, signature(functions[ins.callee]), static=True)
                store(ins.dst)
            elif op in {'array_new', 'tuple_new'}:
                array(args)
                if op == 'array_new':
                    code.invoke('ImmutableIntArray', 'of', '([I)LImmutableIntArray;', static=True)
                store(ins.dst)
            elif op in {'load_index', 'array_with', 'array_len', 'tuple_get'}:
                for value in args:
                    load(value)
                if op == 'tuple_get':
                    code.emit(0x2e)
                else:
                    method, desc = {
                        'load_index': ('get', '(I)I'),
                        'array_with': ('with', '(II)LImmutableIntArray;'),
                        'array_len': ('length', '()I'),
                    }[op]
                    code.invoke('ImmutableIntArray', method, desc)
                store(ins.dst)
            elif op == 'return_tuple':
                load(args[0])
                code.emit(0xb0)
            elif op == 'return':
                if len(function.results) > 1:
                    array(args)
                else:
                    load(args[0])
                code.emit(0xac if function.return_type == 'int' else 0xb0)
            else:
                raise ValueError(f'unsupported JVM instruction {op}')
        data = code.finish()
        line_data = u2(len(lines)) + b''.join(u2(offset) + u2(line) for offset, line in lines)
        max_stack = max([8] + [len(i.args) + 4 for i in function.instructions if i.op == 'call'])
        body = u2(max_stack) + u2(len(slots)) + u4(len(data)) + data + u2(0)
        body += u2(1) + u2(line_name) + u4(len(line_data)) + line_data
        methods.append(u2(0x0009) + u2(pool.utf(function.name)) + u2(pool.utf(signature(function)))
                       + u2(1) + u2(code_name) + u4(len(body)) + body)
    return (b'\xca\xfe\xba\xbe' + u2(0) + u2(49) + u2(len(pool.entries) + 1)
            + b''.join(pool.entries) + u2(0x0031) + u2(this_class) + u2(super_class)
            + u2(0) + u2(0) + u2(len(methods)) + b''.join(methods) + u2(0))
