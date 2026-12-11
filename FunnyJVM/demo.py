import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent


def command(*args):
    return subprocess.run([sys.executable, str(ROOT / 'main.py'), *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True, timeout=60)


def main():
    source = ROOT / 'examples/defense.funny'
    output = ROOT / 'build/defense-demo'
    output.mkdir(parents=True, exist_ok=True)
    for label, kind in [('tokens', 'tokens'), ('ast', 'ast'), ('tac', 'ir'), ('cfg', 'cfg'), ('opt', 'ir-opt')]:
        result = command('dump', source, '--kind', kind)
        if result.returncode:
            print(result.stderr, file=sys.stderr)
            return 1
        target = output / (label + ('.txt' if kind == 'cfg' else '.json'))
        target.write_text(result.stdout, encoding='utf-8')
        print(f'{label}: {target.relative_to(ROOT)}')
    result = command('compile', source, '-o', output)
    if result.returncode:
        print(result.stderr, file=sys.stderr)
        return 1
    print('compile: ' + result.stdout.strip())
    cases = [('main', ['16'], 4), ('main', ['0'], 0), ('bounds', ['16'], [4, 5]),
             ('unpack', ['16'], 45), ('reverse', ['[1,2,3,4]', '4'], [4, 3, 2, 1]),
             ('inspect', ['[1,2,3,4]', '4'], [1, 4])]
    for function, args, expected in cases:
        result = command('run', source, function, *args, '-o', output)
        if result.returncode or json.loads(result.stdout) != expected:
            print(result.stderr or result.stdout, file=sys.stderr)
            return 1
        print(f'run {function}({", ".join(args)}): {result.stdout.strip()}')
    for function, args, exception in [('divide', ['1', '0'], 'ArithmeticException'),
                                       ('at', ['[1]', '-1'], 'ArrayIndexOutOfBoundsException')]:
        result = command('run', source, function, *args, '-o', output)
        if result.returncode != 2 or exception not in result.stderr:
            print(result.stderr or result.stdout, file=sys.stderr)
            return 1
        print(f'run {function}: expected {exception} (exit 2)')
    result = command('check', ROOT / 'tests/negative/live_type.funny')
    if result.returncode != 1 or 'cannot assign' not in result.stderr:
        print(result.stderr or result.stdout, file=sys.stderr)
        return 1
    print('semantic error: ' + result.stderr.strip())
    print('OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
