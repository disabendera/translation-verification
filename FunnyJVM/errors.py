from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class Position:
    line: int
    col: int


@dataclass(frozen=True)
class SemanticError:
    position: Position
    message: str

    def __str__(self):
        return f"error: {self.message} at {self.position.line}:{self.position.col}"
