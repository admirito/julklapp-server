"""The rules behind the chess cards: enough to replay a puzzle."""

import pydantic

FILES = "abcdefgh"
#: The figures chess books print instead of letters, which differ per language.
FIGURINES = {"K": "♔", "Q": "♕", "R": "♖", "B": "♗", "N": "♘", "P": ""}

#: Square name to piece letter: upper case for White, lower case for Black.
type Board = dict[str, str]


class Solved(pydantic.BaseModel):
    """A chess puzzle, played to its end."""

    #: What the reader sees, after the opponent's first move.
    start: Board
    end: Board
    white_to_move: bool
    #: Such as "1. ♕d1-h5 ♔e8-e7" and "2. ♕h5-f7#".
    moves: list[str]


def _board(position: str) -> Board:
    """The board part of a FEN string."""
    board = {}
    for row, squares in enumerate(position.split("/")):
        column = 0
        for char in squares:
            if char.isdigit():
                column += int(char)
            else:
                board[f"{FILES[column]}{8 - row}"] = char
                column += 1
    return board


def _play(board: Board, move: str) -> str:
    """Make a move such as "e7e8q" on the board; returns it as a chess book writes it."""
    start, end, promotion = move[:2], move[2:4], move[4:]
    piece = board.pop(start)
    takes = end in board
    if piece in "Pp" and start[0] != end[0] and not takes:  # en passant
        del board[f"{end[0]}{start[1]}"]
        takes = True
    if piece in "Kk" and abs(FILES.index(start[0]) - FILES.index(end[0])) == 2:  # castling
        short = end[0] == "g"
        row = start[1]
        board[f"{'f' if short else 'd'}{row}"] = board.pop(f"{'h' if short else 'a'}{row}")
        board[end] = piece
        return "0-0" if short else "0-0-0"
    board[end] = (promotion.upper() if piece.isupper() else promotion) if promotion else piece
    became = FIGURINES[promotion.upper()] if promotion else ""
    return f"{FIGURINES[piece.upper()]}{start}{'x' if takes else '-'}{end}{became}"


def solve_chess(fen: str, moves: list[str]) -> Solved:
    """Replay a Lichess puzzle: its first move is the opponent's, the rest is the solution."""
    position, side = fen.split()[:2]
    board = _board(position)
    _play(board, moves[0])
    start = dict(board)
    white = side == "b"
    played = [_play(board, move) for move in moves[1:]]
    played[-1] += "#"
    numbered = []
    for i in range(0, len(played), 2):
        number = f"{i // 2 + 1}. " + ("" if white else "... ")
        numbered.append(number + " ".join(played[i : i + 2]))
    return Solved(start=start, end=board, white_to_move=white, moves=numbered)
