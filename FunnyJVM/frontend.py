from functools import lru_cache

from funny_lexer import build_funny
from lexer import Lexer
from parser import Parser
from semantic import SemanticAnalyzer


class FrontendError(Exception):
    pass


@lru_cache(maxsize=1)
def lexer_dfa():
    return build_funny()[2]


def analyze_source(text):
    parser = Parser(Lexer(text, lexer_dfa()))
    tree = parser.parse()
    if parser.errors:
        raise FrontendError('\n'.join(parser.errors))
    errors = SemanticAnalyzer().analyze(tree)
    if errors:
        raise FrontendError('\n'.join(map(str, errors)))
    return tree
