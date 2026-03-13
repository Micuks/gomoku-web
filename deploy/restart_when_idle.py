from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


QUIET_WINDOW_SECONDS = int(os.environ.get("GOMOKU_DEPLOY_QUIET_WINDOW_SECONDS", "600"))
POLL_INTERVAL_SECONDS = int(os.environ.get("GOMOKU_DEPLOY_POLL_INTERVAL_SECONDS", "30"))
LOG_PATH = Path(os.environ.get("GOMOKU_DEPLOY_LOG", "/tmp/gomoku-idle-deployer.log"))
PID_PATH = Path(os.environ.get("GOMOKU_DEPLOY_PID", "/tmp/gomoku-idle-deployer.pid"))

ACCESS_RE = re.compile(
    r"^(?P<stamp>[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}).*\"(?:GET|POST|HEAD)\s+"
)


def log(message: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(line, flush=True)
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def latest_access_timestamp() -> datetime | None:
    output = subprocess.check_output(
        ["systemctl", "--user", "status", "gomoku-web.service", "--no-pager"],
        text=True,
        stderr=subprocess.STDOUT,
    )
    year = datetime.now().year
    latest: datetime | None = None
    for line in output.splitlines():
        match = ACCESS_RE.match(line.strip())
        if not match:
            continue
        stamp = datetime.strptime(f"{year} {match.group('stamp')}", "%Y %b %d %H:%M:%S")
        latest = stamp if latest is None or stamp > latest else latest
    return latest


def established_connections() -> int:
    output = subprocess.check_output(
        ["ss", "-tan", "state", "established", "( sport = :5000 or dport = :5000 )"],
        text=True,
        stderr=subprocess.STDOUT,
    )
    return sum(1 for line in output.splitlines() if ":5000" in line)


def restart_service() -> None:
    subprocess.check_call(["systemctl", "--user", "restart", "gomoku-web.service"])
    subprocess.check_call(["systemctl", "--user", "is-active", "--quiet", "gomoku-web.service"])


def write_pid() -> None:
    if PID_PATH.exists():
        try:
            existing_pid = int(PID_PATH.read_text(encoding="utf-8").strip())
            os.kill(existing_pid, 0)
        except (OSError, ValueError):
            pass
        else:
            raise SystemExit(f"watcher already running with pid {existing_pid}")
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")


def cleanup_pid() -> None:
    try:
        if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_PATH.unlink()
    except OSError:
        pass


def main() -> int:
    write_pid()
    log(
        "idle deploy watcher started "
        f"(quiet_window={QUIET_WINDOW_SECONDS}s, poll_interval={POLL_INTERVAL_SECONDS}s)"
    )
    try:
        while True:
            latest = latest_access_timestamp()
            now = datetime.now()
            idle_for = None if latest is None else (now - latest).total_seconds()
            established = established_connections()
            if latest is None:
                log("no access log lines found yet, waiting")
            else:
                log(
                    f"latest_access={latest.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"idle_for={int(idle_for)}s established={established}"
                )
            if latest is not None and idle_for is not None and idle_for >= QUIET_WINDOW_SECONDS and established == 0:
                log("quiet window satisfied, restarting gomoku-web.service")
                restart_service()
                log("restart complete, new code is live")
                return 0
            time.sleep(POLL_INTERVAL_SECONDS)
    finally:
        cleanup_pid()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # pragma: no cover
        log(f"watcher failed: {exc}")
        cleanup_pid()
        raise
