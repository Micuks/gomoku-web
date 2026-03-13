from __future__ import annotations

import os
from pathlib import Path
import signal
import sys
import time
import uuid
from typing import Optional

from flask import Flask, jsonify, render_template, request

from game import (
    BLACK,
    BOARD_SIZE,
    WHITE,
    check_winner,
    create_board,
    is_board_full,
    opponent,
    serialize_board,
    stone_name,
)


USE_RAPFI = os.environ.get("USE_RAPFI", "true").lower() not in {"0", "false", "no"}
RAPFI_TIME_LIMIT_MS = int(os.environ.get("RAPFI_TIME_LIMIT_MS", "5000"))
RAPFI_RETRY_COUNT = int(os.environ.get("RAPFI_RETRY_COUNT", "1"))
ACTIVE_SESSION_WINDOW_SECONDS = int(os.environ.get("ACTIVE_SESSION_WINDOW_SECONDS", "300"))

try:
    from rapfi_engine import RapfiEngine
except Exception:
    RapfiEngine = None  # type: ignore[assignment]
    USE_RAPFI = False


app = Flask(__name__)
STATIC_DIR = Path(app.static_folder or "static")


def create_rapfi_engine() -> "RapfiEngine":
    return RapfiEngine(time_limit=RAPFI_TIME_LIMIT_MS)


class GameSession:
    def __init__(self, player_first: bool = False):
        self.session_id = str(uuid.uuid4())
        self.board = create_board()
        self.player_stone = BLACK if player_first else WHITE
        self.ai_stone = opponent(self.player_stone)
        self.current_turn = self.player_stone
        self.game_over = False
        self.winner: Optional[int] = None
        self.message = ""
        self.last_activity = time.time()
        self.move_history: list[tuple[int, int]] = []
        self.rapfi_engine: Optional[RapfiEngine] = None

        if USE_RAPFI and RapfiEngine is not None:
            try:
                self.rapfi_engine = create_rapfi_engine()
                self.rapfi_engine.new_game()
                print(f"[Session {self.session_id[:8]}] Rapfi engine initialized")
            except Exception as exc:
                print(f"[Session {self.session_id[:8]}] Rapfi init failed: {exc}")
                self.rapfi_engine = None

    def touch(self) -> None:
        self.last_activity = time.time()

    def cleanup(self) -> None:
        if self.rapfi_engine:
            try:
                self.rapfi_engine.stop()
                print(f"[Session {self.session_id[:8]}] Rapfi engine stopped")
            except Exception as exc:
                print(f"[Session {self.session_id[:8]}] Rapfi stop failed: {exc}")
            self.rapfi_engine = None


class SessionManager:
    def __init__(self, expire_minutes: int = 60):
        self.sessions: dict[str, GameSession] = {}
        self.expire_seconds = expire_minutes * 60

    def create(self, player_first: bool) -> GameSession:
        session = GameSession(player_first)
        self.sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> Optional[GameSession]:
        session = self.sessions.get(session_id)
        if session:
            session.touch()
        return session

    def delete(self, session_id: str) -> None:
        session = self.sessions.pop(session_id, None)
        if session:
            session.cleanup()

    def cleanup_expired(self) -> None:
        now = time.time()
        expired = [
            sid for sid, session in self.sessions.items()
            if now - session.last_activity > self.expire_seconds
        ]
        for sid in expired:
            self.delete(sid)
        if expired:
            print(f"Cleaned up {len(expired)} expired sessions")

    def count_active(self, active_window_seconds: int) -> int:
        now = time.time()
        return sum(
            1
            for session in self.sessions.values()
            if not session.game_over and now - session.last_activity <= active_window_seconds
        )


session_manager = SessionManager()


def build_state_from_session(session: GameSession, ai_move: Optional[tuple[int, int]] = None) -> dict:
    return {
        "session_id": session.session_id,
        "board": serialize_board(session.board),
        "board_size": BOARD_SIZE,
        "player_stone": session.player_stone,
        "ai_stone": session.ai_stone,
        "current_turn": session.current_turn,
        "game_over": session.game_over,
        "winner": session.winner,
        "message": session.message,
        "ai_move": list(ai_move) if ai_move else None,
        "use_rapfi": USE_RAPFI and session.rapfi_engine is not None,
    }


def get_ai_move_with_rapfi(session: GameSession, player_row: int, player_col: int) -> tuple[int, int]:
    if not USE_RAPFI or RapfiEngine is None:
        raise RuntimeError("Rapfi 引擎未启用。")
    last_error: Optional[Exception] = None
    use_board_recovery = session.rapfi_engine is None

    for attempt in range(RAPFI_RETRY_COUNT + 1):
        if session.rapfi_engine is None:
            session.rapfi_engine = create_rapfi_engine()
        try:
            if use_board_recovery or attempt > 0:
                move = session.rapfi_engine.move_from_board(session.board)
            else:
                move = session.rapfi_engine.opponent_move(player_row, player_col)
            if attempt > 0:
                print(f"[Session {session.session_id[:8]}] Rapfi recovered after retry #{attempt}")
            return move
        except Exception as exc:
            print(f"[Session {session.session_id[:8]}] Rapfi move failed on attempt {attempt + 1}: {exc}")
            last_error = exc
            session.cleanup()
            use_board_recovery = True

    raise RuntimeError(
        f"Rapfi 落子失败，已重试 {RAPFI_RETRY_COUNT} 次，请稍后重试或开始新游戏。"
    ) from last_error


def get_ai_first_move_with_rapfi(session: GameSession) -> tuple[int, int]:
    if not USE_RAPFI or RapfiEngine is None:
        raise RuntimeError("Rapfi 引擎未启用。")
    last_error: Optional[Exception] = None

    for attempt in range(RAPFI_RETRY_COUNT + 1):
        if session.rapfi_engine is None:
            session.rapfi_engine = create_rapfi_engine()
            session.rapfi_engine.new_game()
        try:
            move = session.rapfi_engine.ai_first()
            if attempt > 0:
                print(f"[Session {session.session_id[:8]}] Rapfi first move recovered after retry #{attempt}")
            return move
        except Exception as exc:
            print(f"[Session {session.session_id[:8]}] Rapfi first move failed on attempt {attempt + 1}: {exc}")
            last_error = exc
            session.cleanup()

    raise RuntimeError(
        f"Rapfi 首步计算失败，已重试 {RAPFI_RETRY_COUNT} 次，请稍后再试。"
    ) from last_error


def rebuild_rapfi_state(session: GameSession) -> None:
    if not session.rapfi_engine or RapfiEngine is None:
        return
    session.rapfi_engine.stop()
    session.rapfi_engine = create_rapfi_engine()
    session.rapfi_engine.new_game()

    player_black = session.player_stone == BLACK
    for i, (row, col) in enumerate(session.move_history):
        is_player_move = (i % 2 == 0) if player_black else (i % 2 == 1)
        if is_player_move:
            session.rapfi_engine.opponent_move(row, col)


def signal_handler(signum, frame) -> None:  # type: ignore[no-untyped-def]
    print(f"Received signal {signum}, shutting down...")
    for sid in list(session_manager.sessions.keys()):
        session_manager.delete(sid)
    sys.exit(0)


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


@app.get("/")
def index():
    assets = {}
    for filename in ("style.css", "app.js", "favicon.svg"):
        path = STATIC_DIR / filename
        assets[filename] = int(path.stat().st_mtime) if path.exists() else 0
    return render_template("index.html", asset_versions=assets)


@app.get("/api/status")
def status():
    session_manager.cleanup_expired()
    return jsonify({
        "use_rapfi": USE_RAPFI,
        "active_sessions": session_manager.count_active(ACTIVE_SESSION_WINDOW_SECONDS),
        "total_sessions": len(session_manager.sessions),
        "active_session_window_seconds": ACTIVE_SESSION_WINDOW_SECONDS,
        "rapfi_time_limit_ms": RAPFI_TIME_LIMIT_MS,
        "rapfi_retry_count": RAPFI_RETRY_COUNT,
    })


@app.post("/api/new_game")
def new_game():
    session_manager.cleanup_expired()
    data = request.get_json(silent=True) or {}
    player_first = bool(data.get("player_first", True))
    session = session_manager.create(player_first)
    if not USE_RAPFI or RapfiEngine is None or not session.rapfi_engine:
        session_manager.delete(session.session_id)
        return jsonify({"error": "Rapfi 引擎当前不可用，未启用内置兜底 AI。"}), 503

    if player_first:
        session.message = f"新对局开始，你执{stone_name(session.player_stone)}，请先落子。"
        session.current_turn = session.player_stone
        return jsonify(build_state_from_session(session))

    try:
        ai_row, ai_col = get_ai_first_move_with_rapfi(session)
    except RuntimeError as exc:
        session_manager.delete(session.session_id)
        return jsonify({"error": str(exc)}), 503
    session.board[ai_row][ai_col] = session.ai_stone
    session.move_history.append((ai_row, ai_col))
    session.current_turn = session.player_stone
    session.message = f"新对局开始，AI 执{stone_name(session.ai_stone)}先手。"
    return jsonify(build_state_from_session(session, ai_move=(ai_row, ai_col)))


@app.post("/api/move")
def player_move():
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    session = session_manager.get(session_id) if session_id else None
    if not session:
        return jsonify({"error": "会话无效或已过期，请开始新游戏。"}), 400
    if session.game_over:
        return jsonify({"error": "游戏已结束，请开始新游戏。"}), 400

    row = data.get("row")
    col = data.get("col")
    if not isinstance(row, int) or not isinstance(col, int):
        return jsonify({"error": "落子坐标无效。"}), 400
    if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
        return jsonify({"error": "落子超出棋盘范围。"}), 400
    if session.board[row][col] != 0:
        return jsonify({"error": "该位置已有棋子。"}), 400

    session.board[row][col] = session.player_stone
    session.move_history.append((row, col))
    session.current_turn = session.ai_stone

    if check_winner(session.board, row, col, session.player_stone):
        session.game_over = True
        session.winner = session.player_stone
        session.message = "你获胜了！"
        return jsonify(build_state_from_session(session))

    if is_board_full(session.board):
        session.game_over = True
        session.winner = 0
        session.message = "平局。"
        return jsonify(build_state_from_session(session))

    try:
        ai_row, ai_col = get_ai_move_with_rapfi(session, row, col)
    except RuntimeError as exc:
        session.board[row][col] = 0
        session.move_history.pop()
        session.current_turn = session.player_stone
        session.message = str(exc)
        return jsonify({"error": str(exc)}), 503
    session.board[ai_row][ai_col] = session.ai_stone
    session.move_history.append((ai_row, ai_col))
    session.current_turn = session.player_stone

    if check_winner(session.board, ai_row, ai_col, session.ai_stone):
        session.game_over = True
        session.winner = session.ai_stone
        session.message = "AI 获胜。"
        return jsonify(build_state_from_session(session, ai_move=(ai_row, ai_col)))

    if is_board_full(session.board):
        session.game_over = True
        session.winner = 0
        session.message = "平局。"
        return jsonify(build_state_from_session(session, ai_move=(ai_row, ai_col)))

    session.message = "轮到你落子。"
    return jsonify(build_state_from_session(session, ai_move=(ai_row, ai_col)))


@app.post("/api/undo")
def undo_move():
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    session = session_manager.get(session_id) if session_id else None
    if not session:
        return jsonify({"error": "会话无效或已过期。"}), 400
    if session.game_over:
        return jsonify({"error": "游戏已结束，无法悔棋。"}), 400
    if len(session.move_history) < 2:
        return jsonify({"error": "无法悔棋。"}), 400

    for _ in range(2):
        row, col = session.move_history.pop()
        session.board[row][col] = 0

    session.cleanup()

    session.current_turn = session.player_stone
    session.message = "已悔棋，轮到你落子。"
    return jsonify(build_state_from_session(session))


@app.post("/api/resign")
def resign():
    data = request.get_json(silent=True) or {}
    session_id = data.get("session_id")
    session = session_manager.get(session_id) if session_id else None
    if not session:
        return jsonify({"error": "会话无效或已过期。"}), 400

    session.game_over = True
    session.winner = session.ai_stone
    session.message = "你认输了。"
    return jsonify(build_state_from_session(session))


if __name__ == "__main__":
    print(
        f"Starting gomoku web, USE_RAPFI={USE_RAPFI}, "
        f"RAPFI_TIME_LIMIT_MS={RAPFI_TIME_LIMIT_MS}, "
        f"RAPFI_RETRY_COUNT={RAPFI_RETRY_COUNT}"
    )
    app.run(host="127.0.0.1", port=5000)
