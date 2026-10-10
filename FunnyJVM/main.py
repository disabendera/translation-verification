import argparse
import json
from pathlib import Path
import sys

from ast_nodes import to_json
from frontend import FrontendError, analyze_source, lexer_dfa
from lexer import Lexer


def main(argv=None):
    cli = argparse.ArgumentParser(description='Funny T0: lexer, parser, typed AST')
    cli.add_argument('command', choices=['check', 'dump'])
    cli.add_argument('file', type=Path)
    cli.add_argument('--kind', choices=['tokens', 'ast'], default='ast')
    args = cli.parse_args(argv)
    try:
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
        print('OK' if args.command == 'check' else to_json(tree))
        return 0
    except FrontendError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
