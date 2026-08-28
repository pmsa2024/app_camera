from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import threading
import time
from collections.abc import Callable

from backend.ffmpeg_runner import FFmpegRunner


@dataclass
class RecordingFile:
    filename: str
    timestamp: datetime
    absolute_path: Path


class RecordingManager:
    def __init__(
        self,
        recordings_root: Path,
        retention_days: int = 7,
        max_storage_bytes: int | None = None,
    ) -> None:
        self.recordings_root = recordings_root
        self.retention_days = retention_days
        self.max_storage_bytes = max_storage_bytes
        self.recordings_root.mkdir(parents=True, exist_ok=True)

    def list_recordings(self) -> list[RecordingFile]:
        entries: list[RecordingFile] = []
        for path in self.recordings_root.rglob("*.mp4"):
            if not self._is_finalized_mp4(path):
                continue
            ts = datetime.fromtimestamp(path.stat().st_mtime)
            entries.append(
                RecordingFile(
                    filename=path.name,
                    timestamp=ts,
                    absolute_path=path,
                )
            )
        entries.sort(key=lambda item: item.timestamp, reverse=True)
        return entries

    def _is_finalized_mp4(self, path: Path) -> bool:
        if path.stat().st_size < 1024:
            return False
        try:
            with path.open("rb") as file_handle:
                file_handle.seek(max(0, path.stat().st_size - 1024 * 1024))
                return b"moov" in file_handle.read()
        except OSError:
            return False

    def resolve_by_name(self, filename: str) -> Path | None:
        candidate = self.recordings_root / filename
        if candidate.exists() and candidate.is_file():
            return candidate

        for path in self.recordings_root.rglob(filename):
            if path.is_file():
                return path
        return None

    def cleanup_old_files(self) -> int:
        threshold = datetime.now() - timedelta(days=self.retention_days)
        removed = 0
        for path in self.recordings_root.rglob("*.mp4"):
            if datetime.fromtimestamp(path.stat().st_mtime) < threshold:
                path.unlink(missing_ok=True)
                removed += 1

        if self.max_storage_bytes is None:
            return removed

        files = sorted(
            (path for path in self.recordings_root.rglob("*.mp4") if path.is_file()),
            key=lambda path: path.stat().st_mtime,
        )
        total_bytes = sum(path.stat().st_size for path in files)
        for path in files:
            if total_bytes <= self.max_storage_bytes:
                break
            file_size = path.stat().st_size
            path.unlink(missing_ok=True)
            total_bytes -= file_size
            removed += 1

        return removed


class ContinuousRecordingPipeline:
    def __init__(
        self,
        rtsp_url: str,
        recordings_root: Path,
        ffmpeg_binary: str = "ffmpeg",
        segment_seconds: int = 60,
        retry_delay_seconds: int = 3,
        input_url: str | None = None,
        input_ready: Callable[[], bool] | None = None,
    ) -> None:
        self.rtsp_url = rtsp_url
        self.input_url = input_url or rtsp_url
        self.input_ready = input_ready
        self.recordings_root = recordings_root
        self.ffmpeg_binary = ffmpeg_binary
        self.segment_seconds = segment_seconds
        self.retry_delay_seconds = retry_delay_seconds

        self._runner = FFmpegRunner()
        self._stop_event = threading.Event()
        self._monitor_thread: threading.Thread | None = None
        self._current_day: str | None = None
        self._state_lock = threading.Lock()
        self._output_stale_after_seconds = max(90, segment_seconds + retry_delay_seconds * 3)

        self.recordings_root.mkdir(parents=True, exist_ok=True)

    @property
    def is_active(self) -> bool:
        return self._runner.is_running()

    def _output_dir_for_today(self) -> Path:
        today = datetime.now().strftime("%Y-%m-%d")
        output_dir = self.recordings_root / today
        output_dir.mkdir(parents=True, exist_ok=True)
        self._current_day = today
        return output_dir

    def _recording_command(self) -> list[str]:
        output_pattern = self._output_dir_for_today() / "%Y-%m-%d_%H-%M-%S.mp4"
        command = [
            self.ffmpeg_binary,
            "-hide_banner",
            "-loglevel",
            "warning",
            "-fflags",
            "+genpts",
            "-i",
            self.input_url,
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-tune",
            "zerolatency",
            "-pix_fmt",
            "yuv420p",
            "-g",
            "60",
            "-keyint_min",
            "60",
            "-sc_threshold",
            "0",
            "-force_key_frames",
            f"expr:gte(t,n_forced*{self.segment_seconds})",
            "-f",
            "segment",
            "-segment_time",
            str(self.segment_seconds),
            "-reset_timestamps",
            "1",
            "-segment_format",
            "mp4",
            "-strftime",
            "1",
            str(output_pattern),
        ]
        if self.input_url.startswith("rtsp://"):
            command[5:5] = ["-rtsp_transport", "tcp"]
        return command

    def _ensure_started(self) -> None:
        if not self.rtsp_url:
            return
        if self.input_ready is not None and not self.input_ready():
            return
        today = datetime.now().strftime("%Y-%m-%d")
        if self._current_day and self._current_day != today and self._runner.is_running():
            self._runner.stop()
        if self._runner.is_running():
            files = list(self.recordings_root.rglob("*.mp4"))
            if files:
                latest_mtime = max(path.stat().st_mtime for path in files)
                if time.time() - latest_mtime <= self._output_stale_after_seconds:
                    return
                self._runner.stop()
            else:
                return
        self._runner.start(self._recording_command())

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            self._ensure_started()
            time.sleep(self.retry_delay_seconds)

    def start(self) -> None:
        with self._state_lock:
            self._stop_event.clear()
            self._ensure_started()
            if self._monitor_thread is None or not self._monitor_thread.is_alive():
                self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
                self._monitor_thread.start()

    def stop(self) -> None:
        with self._state_lock:
            self._stop_event.set()
            self._runner.stop()


class RetentionCleaner:
    def __init__(self, manager: RecordingManager, interval_seconds: int = 900) -> None:
        self.manager = manager
        self.interval_seconds = interval_seconds
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            self.manager.cleanup_old_files()
            time.sleep(self.interval_seconds)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
