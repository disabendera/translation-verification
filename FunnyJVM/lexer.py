
from dataclasses import dataclass

from funny_lexer import build_funny, step


@dataclass(frozen=True)
class Token:
    kind: str
    lexeme: str
    line: int
    col: int


class Lexer:
    def __init__(self, text, dfa=None):
        self.text = text.replace("\r\n", "\n").replace("\r", "\n")
        self.dfa = dfa if dfa is not None else build_funny()[2]
        self.index = 0
        self.line = self.col = 1
        self.buffer = None

    def peek(self):
        if self.buffer is None:
            self.buffer = self._scan()
        return self.buffer

    def next_token(self):
        token = self.peek()
        self.buffer = None
        return token

    def _consume(self, end):
        lexeme = self.text[self.index:end]
        for char in lexeme:
            if char == "\n":
                self.line += 1
                self.col = 1
            else:
                self.col += 1
        self.index = end
        return lexeme

    def _scan(self):
        while self.index < len(self.text):
            state = self.dfa.start
            cursor = self.index
            best = None
            while cursor < len(self.text):
                state = step(self.dfa, state, self.text[cursor])
                if state == self.dfa.trap:
                    break
                cursor += 1
                if state in self.dfa.accept:
                    best = (cursor, self.dfa.accept[state])

            line, col = self.line, self.col
            if best is None:
                return Token("ERROR", self._consume(self.index + 1), line, col)
            end, (kind, skip) = best
            lexeme = self._consume(end)
            if skip:
                continue
            if kind == "IDENT" and lexeme in {"requires", "ensures", "assert", "assume", "return", "invariant"}:
                kind = lexeme.upper()
            elif kind == "OP":
                kind = lexeme
            return Token(kind, lexeme, line, col)
        return Token("EOF", "", self.line, self.col)
