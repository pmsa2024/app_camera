from __future__ import annotations

from collections.abc import Iterable

import psutil


def kill_ffmpeg_processes(exclude_pids: Iterable[int] | None = None) -> int:
    excluded = set(exclude_pids or [])
    killed = 0

    for process in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        info = process.info
        pid = info.get("pid")
        if pid in excluded:
            continue

        name = (info.get("name") or "").lower()
        exe = (info.get("exe") or "").lower()
        cmdline = " ".join(info.get("cmdline") or []).lower()

        if "ffmpeg" not in name and "ffmpeg" not in exe and "ffmpeg" not in cmdline:
            continue

        try:
            process.kill()
            killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    return killed
