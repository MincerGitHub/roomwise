from enum import Enum


class TokenType(Enum):
    """Token classes shared by training and inference."""

    coord = 0
    sep = 1
    eos = 2
    cls = 3
