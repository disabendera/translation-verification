import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

from analysis import cfg_text
from ast_nodes import to_json
from definite import check_initialized
from frontend import FrontendError, analyze_source, lexer_dfa
from ir_gen import Generator
from jvm import emit_class
from lexer import Lexer
from optimizations import PASSES, optimize


ROOT = Path(__file__).resolve().parent


def compile_source(text):
    program = Generator().generate(analyze_source(text))
    errors = check_initialized(program)
    if errors:
        raise FrontendError('\n'.join(errors))
    return program


def ensure_runtime(output):
    sources = sorted((ROOT / 'runtime').glob('*.java'))
    classes = [output / (p.stem + '.class') for p in sources]
    if all(p.exists() for p in classes) and min(p.stat().st_mtime for p in classes) >= max(p.stat().st_mtime for p in sources):
        return
    if not shutil.which('javac'):
        raise ValueError('javac not found; install JDK 11+ and add its bin directory to PATH')
    result = subprocess.run(['javac', '--release', '8', '-encoding', 'UTF-8', '-d', str(output),
                             *map(str, sources)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError('runtime compilation failed:\n' + result.stderr)


def build(file, output, class_name=None, passes=()):
    name = class_name or file.stem
    before = compile_source(file.read_text(encoding='utf-8-sig'))
    after = optimize(before, set(passes))
    data = emit_class(after, name)
    output.mkdir(parents=True, exist_ok=True)
    ensure_runtime(output)
    target = output / (name + '.class')
    target.write_bytes(data)
    return target, before, after


def main(argv=None):
    cli = argparse.ArgumentParser(description='Funny → JVM: compile, run, check, dump')
    cli.add_argument('command', choices=['compile', 'run', 'check', 'dump'])
    cli.add_argument('file', type=Path)
    cli.add_argument('function', nargs='?')
    cli.add_argument('arguments', nargs='*', help='JSON ints or arrays, e.g. 5 "[1,2]"')
    cli.add_argument('-o', '--output', type=Path, default=Path('build'))
    cli.add_argument('--class-name')
    cli.add_argument('--opt', default='const,algebraic,dce', help='comma separated; empty string disables all')
    cli.add_argument('--kind', choices=['tokens', 'ast', 'ir', 'ir-opt', 'cfg'], default='ir')
    args = cli.parse_args(argv)
    passes = set(filter(None, args.opt.split(',')))
    if passes - PASSES:
        cli.error('unknown optimization: ' + ', '.join(sorted(passes - PASSES)))
    if args.command == 'run' and not args.function:
        cli.error('run requires a function name')
    if args.command != 'run' and (args.function or args.arguments):
        cli.error('function and arguments are only allowed for run')
    try:
        if args.command in {'compile', 'run'}:
            target, before, after = build(args.file, args.output, args.class_name, passes)
            if args.command == 'compile':
                print(target.resolve())
                return 0
            if not shutil.which('java'):
                raise ValueError('java not found; install JDK 11+ and add its bin directory to PATH')
            result = subprocess.run(['java', '-Xverify:all', '-cp', str(args.output.resolve()),
                                     'FunnyRunner', target.stem, args.function, *args.arguments], timeout=30)
            return result.returncode
        text = args.file.read_text(encoding='utf-8-sig')
        if args.command == 'dump' and args.kind == 'tokens':
            lexer = Lexer(text, lexer_dfa())
            tokens = []
            while True:
                token = lexer.next_token()
                tokens.append(vars(token))
                if token.kind == 'EOF':
                    break
            print(json.dumps(tokens, ensure_ascii=False, indent=2))
            return int(any(t['kind'] == 'ERROR' for t in tokens))
        tree = analyze_source(text)
        before = Generator().generate(tree)
        errors = check_initialized(before)
        if errors:
            raise FrontendError('\n'.join(errors))
        if args.command == 'check':
            print('OK')
        elif args.kind == 'ast':
            print(to_json(tree))
        elif args.kind == 'cfg':
            print('\n\n'.join(cfg_text(f) for f in optimize(before, passes).functions))
        else:
            print(json.dumps((optimize(before, passes) if args.kind == 'ir-opt' else before).to_dict(),
                             ensure_ascii=False, indent=2))
        return 0
    except FrontendError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError, subprocess.TimeoutExpired) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
