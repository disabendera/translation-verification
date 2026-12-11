import ast_nodes as ast
from funny_types import ERROR
from ir import Function, Instruction, Program, Value, constant


class Generator:
    def generate(self, tree):
        functions = []
        for node in tree.functions:
            self.function = Function(node.name, [self.variable(p) for p in node.params],
                                     [self.variable(r) for r in node.returns])
            self.temps = self.labels = 0
            self.function.contracts = {
                key: getattr(node, key).to_dict() for key in ("requires", "ensures")
                if getattr(node, key) is not None
            }
            self.block(node.body)
            if not self.closed():
                self.emit("return", args=tuple(self.function.results), node=node)
            functions.append(self.function)
        return Program(functions)

    def variable(self, node):
        symbol = node.symbol
        if symbol is None or symbol.type == ERROR:
            raise ValueError("IR requires an AST with resolved symbols and types")
        return Value("var", f"{symbol.name}${symbol.uid}", str(symbol.type))

    def temp(self, type_):
        self.temps += 1
        return Value("temp", f"t{self.temps}", str(type_))

    def label(self):
        self.labels += 1
        return f"{self.function.name}.L{self.labels}"

    def emit(self, op, node=None, **fields):
        self.function.instructions.append(Instruction(
            op, position=node.position if node is not None else None, **fields))

    def mark(self, label):
        self.emit("label", target=label)

    def closed(self):
        return bool(self.function.instructions and
                    self.function.instructions[-1].op in {"return", "return_tuple", "goto"})

    def expression(self, node):
        if node.inferred_type is None or node.inferred_type == ERROR:
            raise ValueError("IR requires a typed expression")
        match node:
            case ast.ArrayUpdate(base=base, index=index, value=value):
                args = (self.expression(base), self.expression(index), self.expression(value))
                result = self.temp(node.inferred_type)
                self.emit("array_with", dst=result, args=args, node=node)
            case ast.ArrayLiteral(items=items) | ast.TupleExpr(items=items):
                args = tuple(self.expression(item) for item in items)
                result = self.temp(node.inferred_type)
                self.emit("array_new" if isinstance(node, ast.ArrayLiteral) else "tuple_new",
                          dst=result, args=args, node=node)
            case ast.Int(value=value) | ast.Bool(value=value):
                return constant(value)
            case ast.Ident():
                return self.variable(node)
            case ast.BinaryOp(op=op) if op in {"and", "or"}:
                result = self.temp(node.inferred_type)
                false, end = self.label(), self.label()
                self.jump(node, false, False)
                self.emit("copy", dst=result, args=(constant(True),), node=node)
                self.emit("goto", target=end)
                self.mark(false)
                self.emit("copy", dst=result, args=(constant(False),), node=node)
                self.mark(end)
                return result
            case ast.BinaryOp(op=op, left=left, right=right):
                args = (self.expression(left), self.expression(right))
                result = self.temp(node.inferred_type)
                self.emit("binop", dst=result, args=args, operator=op, node=node)
            case ast.UnaryOp(op=op, operand=operand):
                arg = self.expression(operand)
                result = self.temp(node.inferred_type)
                self.emit("unop", dst=result, args=(arg,), operator=op, node=node)
            case ast.Call(args=args):
                values = tuple(self.expression(arg) for arg in args)
                result = self.temp(node.inferred_type)
                self.emit("array_len" if node.name in {"len", "length"} else "call", dst=result,
                          args=values, callee=node.name, node=node)
            case ast.ArrayIndex(base=base, index=index):
                args = (self.expression(base), self.expression(index))
                result = self.temp(node.inferred_type)
                self.emit("load_index", dst=result, args=args, node=node)
            case _:
                raise ValueError(f"unsupported expression: {type(node).__name__}")
        return result

    def jump(self, expr, target, when=True):
        if isinstance(expr, ast.UnaryOp) and expr.op == "not":
            self.jump(expr.operand, target, not when)
        elif isinstance(expr, ast.BinaryOp) and expr.op in {"and", "or"}:
            if (expr.op == "or") == when:
                self.jump(expr.left, target, when)
                self.jump(expr.right, target, when)
            else:
                skip = self.label()
                self.jump(expr.left, skip, not when)
                self.jump(expr.right, target, when)
                self.mark(skip)
        elif isinstance(expr, ast.BinaryOp) and expr.op in {"==", "!=", "<", "<=", ">", ">="}:
            inverse = {"==": "!=", "!=": "==", "<": ">=", "<=": ">", ">": "<=", ">=": "<"}
            args = (self.expression(expr.left), self.expression(expr.right))
            self.emit("cond", args=args, operator=expr.op if when else inverse[expr.op],
                      target=target, node=expr)
        else:
            self.emit("cond", args=(self.expression(expr),),
                      operator=None if when else "not", target=target, node=expr)

    def block(self, node):
        for stmt in node.stmts:
            if self.closed():
                break
            self.statement(stmt)

    def statement(self, node):
        match node:
            case ast.TupleAssign(targets=targets, value=value):
                result = self.expression(value)
                values = []
                for i, target in enumerate(targets):
                    temp = self.temp(target.inferred_type)
                    self.emit("tuple_get", dst=temp, args=(result, constant(i)), node=node)
                    values.append(temp)
                for target, item in zip(targets, values):
                    self.emit("copy", dst=self.variable(target), args=(item,), node=node)
            case ast.VarDecl(value=value):
                self.emit("copy", dst=self.variable(node), args=(self.expression(value),), node=node)
            case ast.Assign(target=ast.Ident() as target, value=value):
                self.emit("copy", dst=self.variable(target), args=(self.expression(value),), node=node)
            case ast.Assign(target=ast.ArrayIndex(base=base, index=index), value=value):
                args = (self.expression(base), self.expression(index), self.expression(value))
                self.emit("store_index", args=args, node=node)
            case ast.Block():
                self.block(node)
            case ast.If(cond=cond, then_branch=then, else_branch=otherwise):
                alternate = self.label()
                self.jump(cond, alternate, False)
                self.block(then)
                if otherwise is None:
                    self.mark(alternate)
                else:
                    then_closed = self.closed()
                    end = self.label()
                    if not then_closed:
                        self.emit("goto", target=end)
                    self.mark(alternate)
                    self.block(otherwise)
                    if not then_closed or not self.closed():
                        self.mark(end)
            case ast.While(cond=cond, body=body):
                start, end = self.label(), self.label()
                self.mark(start)
                self.jump(cond, end, False)
                self.block(body)
                if not self.closed():
                    self.emit("goto", target=start)
                self.mark(end)
            case ast.Assert() | ast.Assume() | ast.LocalDecl():
                pass
            case ast.Return(expr=expr):
                if isinstance(expr, ast.TupleExpr):
                    self.emit("return", args=tuple(self.expression(item) for item in expr.items), node=node)
                elif len(self.function.results) > 1:
                    result = self.expression(expr)
                    self.emit("return_tuple", args=(result,), node=node)
                else:
                    self.emit("return", args=(self.expression(expr),), node=node)
            case _:
                raise ValueError(f"unsupported statement: {type(node).__name__}")
