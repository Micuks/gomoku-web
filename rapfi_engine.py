"""
Rapfi engine wrapper.

Defaults to a local host binary extracted from the Docker image so gameplay
does not spawn per-session Docker clients and JSON logs.
"""

import atexit
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional, Tuple


BOARD_SIZE = 15
BLACK = 1
WHITE = 2
EMPTY = 0

LOCAL_RAPFI_DIR = Path(__file__).resolve().parent / "local-rapfi"
LOCAL_RAPFI_LAUNCHER = LOCAL_RAPFI_DIR / "run-rapfi.sh"
DOCKER_CMD = ["docker", "run", "--rm", "-i", "rapfi-engine"]


class RapfiEngine:
    """Wrapper for Rapfi gomoku engine."""

    def __init__(self, time_limit: int = 3000, thread_num: int = 4):
        self.time_limit = time_limit
        self.thread_num = thread_num
        self.lock = threading.Lock()
        self._process: Optional[subprocess.Popen[str]] = None
        self._started = False
        self._game_initialized = False
        self._board_size = BOARD_SIZE
        self._use_docker = os.environ.get("RAPFI_USE_DOCKER") == "1"
        self._debug = os.environ.get("RAPFI_DEBUG") == "1"

    def _log(self, message: str) -> None:
        if self._debug:
            print(message, flush=True)

    def _build_command(self) -> list[str]:
        if not self._use_docker and LOCAL_RAPFI_LAUNCHER.exists():
            return [str(LOCAL_RAPFI_LAUNCHER)]
        return DOCKER_CMD

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        if self._use_docker:
            return env
        lib_dir = LOCAL_RAPFI_DIR / "lib"
        if lib_dir.exists():
            current = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = f"{lib_dir}{':' + current if current else ''}"
        return env

    def start(self) -> None:
        if self._started:
            return

        with self.lock:
            if self._started:
                return

            self._process = subprocess.Popen(
                self._build_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=str(LOCAL_RAPFI_DIR) if not self._use_docker else None,
                env=self._build_env(),
            )
            self._started = True
            self._log("Rapfi engine process started")
            atexit.register(self.stop)

    def new_game(self, board_size: int = BOARD_SIZE) -> None:
        if not self._started:
            self.start()

        with self.lock:
            self._board_size = board_size
            self._send_command(f"START {board_size}")
            assert self._process and self._process.stdin
            self._process.stdin.write(f"INFO timeout_turn {self.time_limit}\n")
            self._process.stdin.write("INFO timeout_match 60000\n")
            self._process.stdin.flush()
            self._game_initialized = True

    def ai_first(self) -> Tuple[int, int]:
        if not self._game_initialized:
            self.new_game()

        with self.lock:
            response = self._send_command("BEGIN", timeout=self._move_timeout())
            return self._parse_move_response(response)

    def opponent_move(self, row: int, col: int) -> Tuple[int, int]:
        if not self._game_initialized:
            raise RuntimeError("Game not initialized, call new_game() first")

        with self.lock:
            response = self._send_command(f"TURN {col},{row}", timeout=self._move_timeout())
            return self._parse_move_response(response)

    def move_from_board(self, board: list[list[int]]) -> Tuple[int, int]:
        if not self._started:
            self.start()

        with self.lock:
            self._board_size = len(board)
            self._send_command(f"START {self._board_size}")
            assert self._process and self._process.stdin
            self._process.stdin.write(f"INFO timeout_turn {self.time_limit}\n")
            self._process.stdin.write("INFO timeout_match 60000\n")
            self._process.stdin.write("BOARD\n")
            for row, cells in enumerate(board):
                for col, stone in enumerate(cells):
                    if stone != EMPTY:
                        self._process.stdin.write(f"{col},{row},{stone}\n")
            self._process.stdin.write("DONE\n")
            self._process.stdin.flush()
            self._game_initialized = True
            response = self._read_response(timeout=self._move_timeout())
            return self._parse_move_response(response)

    def stop(self) -> None:
        if not self._started:
            return

        with self.lock:
            if not self._started:
                return
            try:
                if self._process:
                    try:
                        self._send_command("END", timeout=1)
                    except Exception:
                        pass
                    self._process.terminate()
                    try:
                        self._process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        self._process.kill()
            finally:
                self._process = None
                self._started = False
                self._game_initialized = False

    def _send_command(self, command: str, timeout: int = 30) -> str:
        if not self._process or not self._process.stdin or not self._process.stdout:
            raise RuntimeError("Engine not started")
        if not command:
            raise ValueError("Empty Rapfi command")

        self._log(f"[rapfi] >> {command}")
        self._process.stdin.write(command + "\n")
        self._process.stdin.flush()
        return self._read_response(timeout)

    def _read_response(self, timeout: int = 30) -> str:
        if not self._process or not self._process.stdout:
            raise RuntimeError("Engine not started")
        start_time = time.time()
        response = ""
        while time.time() - start_time < timeout:
            line = self._process.stdout.readline()
            if line:
                response += line
                stripped = line.strip()
                self._log(f"[rapfi] << {stripped}")
                if not stripped:
                    continue
                if re.match(r"^\d+,\d+$", stripped):
                    break
                if re.match(r"^[A-O]\d+$", stripped.upper()):
                    break
                if stripped.startswith("ERROR") or stripped == "OK" or stripped == "UNKNOWN":
                    break
            elif self._process.poll() is not None:
                break
            else:
                time.sleep(0.01)

        return response

    def _move_timeout(self) -> int:
        return max(10, self.time_limit // 1000 + 10)

    def _parse_move_response(self, response: str) -> Tuple[int, int]:
        for line in response.split("\n"):
            stripped = line.strip()
            if "," in stripped and re.match(r"^\d+,\d+$", stripped):
                try:
                    return self.coord_to_index(stripped)
                except ValueError:
                    continue
            if re.match(r"^[A-O]\d+$", stripped.upper()):
                try:
                    return self.coord_to_index(stripped)
                except ValueError:
                    continue

        center = self._board_size // 2
        return (center, center)

    def coord_to_index(self, coord: str) -> Tuple[int, int]:
        coord = coord.strip()
        if "," in coord:
            parts = coord.split(",")
            if len(parts) == 2:
                try:
                    col = int(parts[0])
                    row = int(parts[1])
                    return (row, col)
                except ValueError:
                    pass

        match = re.match(r"^([A-O])\s*(\d+)$", coord.upper())
        if match:
            col_char = match.group(1)
            row_num = int(match.group(2))
            col = ord(col_char) - ord("A")
            if col > 7:
                col -= 1
            row = row_num - 1
            return (row, col)

        raise ValueError(f"Invalid coordinate format: {coord}")

    def index_to_coord(self, row: int, col: int) -> str:
        col_char = chr(ord("A") + col)
        if col >= 8:
            col_char = chr(ord("A") + col + 1)
        return f"{col_char}{row + 1}"


_engine: Optional[RapfiEngine] = None


def get_engine() -> RapfiEngine:
    global _engine
    if _engine is None:
        _engine = RapfiEngine(time_limit=2000)
    return _engine


def start_engine() -> RapfiEngine:
    engine = get_engine()
    engine.start()
    return engine


def stop_engine() -> None:
    global _engine
    if _engine:
        _engine.stop()
        _engine = None


def best_move(board: list, player: int) -> Tuple[int, int]:
    engine = get_engine()
    if not engine._started:
        engine.start()
    raise NotImplementedError("Use RapfiEngine.new_game() and RapfiEngine.opponent_move()")
