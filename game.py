from __future__ import annotations

from typing import List


BOARD_SIZE = 15
EMPTY = 0
BLACK = 1
WHITE = 2


def create_board() -> List[List[int]]:
    return [[EMPTY for _ in range(BOARD_SIZE)] for _ in range(BOARD_SIZE)]


def serialize_board(board: List[List[int]]) -> List[List[int]]:
    return [row[:] for row in board]


def opponent(stone: int) -> int:
    return WHITE if stone == BLACK else BLACK


def stone_name(stone: int) -> str:
    if stone == BLACK:
        return "黑棋"
    if stone == WHITE:
        return "白棋"
    return "空"


def is_board_full(board: List[List[int]]) -> bool:
    return all(cell != EMPTY for row in board for cell in row)


def _count_direction(board: List[List[int]], row: int, col: int, dr: int, dc: int, stone: int) -> int:
    count = 0
    r = row + dr
    c = col + dc
    while 0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE and board[r][c] == stone:
        count += 1
        r += dr
        c += dc
    return count


def check_winner(board: List[List[int]], row: int, col: int, stone: int) -> bool:
    for dr, dc in ((1, 0), (0, 1), (1, 1), (1, -1)):
        total = 1
        total += _count_direction(board, row, col, dr, dc, stone)
        total += _count_direction(board, row, col, -dr, -dc, stone)
        if total >= 5:
            return True
    return False


def best_move(board: List[List[int]], player: int) -> tuple[int, int]:
    center = BOARD_SIZE // 2
    if board[center][center] == EMPTY:
        return (center, center)

    for row in range(BOARD_SIZE):
        for col in range(BOARD_SIZE):
            if board[row][col] != EMPTY:
                continue
            board[row][col] = player
            if check_winner(board, row, col, player):
                board[row][col] = EMPTY
                return (row, col)
            board[row][col] = EMPTY

    enemy = opponent(player)
    for row in range(BOARD_SIZE):
        for col in range(BOARD_SIZE):
            if board[row][col] != EMPTY:
                continue
            board[row][col] = enemy
            if check_winner(board, row, col, enemy):
                board[row][col] = EMPTY
                return (row, col)
            board[row][col] = EMPTY

    for radius in range(1, BOARD_SIZE):
        for row in range(max(0, center - radius), min(BOARD_SIZE, center + radius + 1)):
            for col in range(max(0, center - radius), min(BOARD_SIZE, center + radius + 1)):
                if board[row][col] == EMPTY:
                    return (row, col)

    return (0, 0)
