from __future__ import annotations

import subprocess
import threading
from pathlib import Path


class FFmpegRunner:
    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._last_launch_error = ""

    def start(self, command: list[str], cwd: Path | None = None) -> None:
        with self._lock:
            if self._process and self._process.poll() is None:
                return

            try:
                self._process = subprocess.Popen(
                    command,
                    cwd=str(cwd) if cwd else None,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    stdin=subprocess.PIPE,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._last_launch_error = ""
            except OSError as exc:
                self._process = None
                self._last_launch_error = str(exc)

    def stop(self) -> None:
        with self._lock:
            if self._process is None:
                return

            if self._process.poll() is None:
                try:
                    if self._process.stdin is not None:
                        self._process.stdin.write("q\n")
                        self._process.stdin.flush()
                except (BrokenPipeError, OSError):
                    pass
                try:
                    self._process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self._process.kill()

            self._process = None

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._process and self._process.poll() is None)

    def last_error(self) -> str:
        with self._lock:
            if self._process is None or self._process.stderr is None:
                return self._last_launch_error
            if self._process.poll() is None:
                return self._last_launch_error

            try:
                return self._process.stderr.read()[-1000:]
            except Exception:
                return self._last_launch_error
