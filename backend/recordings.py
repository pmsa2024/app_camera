from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import threading
import time
from collections.abc import Callable
from typing import Any

from backend.ffmpeg_runner import FFmpegRunner

logger = logging.getLogger(__name__)


@dataclass
class RecordingFile:
    filename: str
    timestamp: datetime
    absolute_path: Path
    id: str = ""
    start_time: str = ""
    end_time: str = ""
    duration: float = 0.0
    size_bytes: int = 0
    width: int = 2304
    height: int = 2592
    fps: float = 12.0
    codec: str = "h264"
    trigger_type: str = "motion"


class RecordingManager:
    def __init__(
        self,
        recordings_root: Path,
        retention_days: int = 7,
        max_storage_bytes: int | None = None,
        ffprobe_binary: str = "ffprobe",
    ) -> None:
        self.recordings_root = recordings_root
        self.retention_days = retention_days
        self.max_storage_bytes = max_storage_bytes
        self.ffprobe_binary = ffprobe_binary
        self._metadata_cache: dict[str, tuple[int, float, dict[str, Any]]] = {}
        self._cache_lock = threading.Lock()
        self.recordings_root.mkdir(parents=True, exist_ok=True)

    def _parse_filename_timestamp(self, path: Path) -> datetime:
        stem = path.stem
        try:
            return datetime.strptime(stem, "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            return datetime.fromtimestamp(path.stat().st_mtime)

    def _probe_metadata(self, path: Path) -> dict[str, Any]:
        stat = path.stat()
        file_size = stat.st_size
        mtime = stat.st_mtime
        cache_key = str(path.resolve())

        with self._cache_lock:
            if cache_key in self._metadata_cache:
                cached_size, cached_mtime, cached_data = self._metadata_cache[cache_key]
                if cached_size == file_size and cached_mtime == mtime:
                    return cached_data

        metadata = {
            "duration": 0.0,
            "width": 2304,
            "height": 2592,
            "fps": 12.0,
            "codec": "h264",
        }

        try:
            cmd = [
                self.ffprobe_binary,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,width,height,r_frame_rate,avg_frame_rate,duration",
                "-show_entries",
                "format=duration,size",
                "-of",
                "json",
                str(path),
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            if result.returncode == 0 and result.stdout:
                parsed = json.loads(result.stdout)
                fmt = parsed.get("format", {})
                streams = parsed.get("streams", [])
                video_stream = next(
                    (s for s in streams if s.get("width") or s.get("height")),
                    streams[0] if streams else {},
                )

                duration_val = fmt.get("duration") or video_stream.get("duration")
                if duration_val is not None:
                    try:
                        metadata["duration"] = round(float(duration_val), 3)
                    except (ValueError, TypeError):
                        pass

                if video_stream.get("width"):
                    metadata["width"] = int(video_stream["width"])
                if video_stream.get("height"):
                    metadata["height"] = int(video_stream["height"])
                if video_stream.get("codec_name"):
                    metadata["codec"] = str(video_stream["codec_name"]).lower()

                fps_str = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate")
                if fps_str and "/" in fps_str:
                    try:
                        num, den = fps_str.split("/", 1)
                        if float(den) > 0:
                            metadata["fps"] = round(float(num) / float(den), 2)
                    except (ValueError, ZeroDivisionError):
                        pass
                elif fps_str:
                    try:
                        metadata["fps"] = round(float(fps_str), 2)
                    except ValueError:
                        pass
        except Exception:
            logger.debug("FFPROBE_PROBE_ERROR for %s", path, exc_info=True)

        with self._cache_lock:
            self._metadata_cache[cache_key] = (file_size, mtime, metadata)

        return metadata

    def list_recordings(self) -> list[RecordingFile]:
        entries: list[RecordingFile] = []
        for path in self.recordings_root.rglob("*.mp4"):
            if not self._is_finalized_mp4(path):
                continue
            stat = path.stat()
            ts = self._parse_filename_timestamp(path)
            meta = self._probe_metadata(path)

            start_time_iso = ts.strftime("%Y-%m-%dT%H:%M:%S")
            duration_sec = meta["duration"]
            end_dt = ts + timedelta(seconds=duration_sec)
            if end_dt.microsecond > 0:
                end_time_iso = f"{end_dt.strftime('%Y-%m-%dT%H:%M:%S')}.{end_dt.microsecond // 1000:03d}"
            else:
                end_time_iso = end_dt.strftime("%Y-%m-%dT%H:%M:%S")

            entries.append(
                RecordingFile(
                    id=path.stem,
                    filename=path.name,
                    timestamp=ts,
                    absolute_path=path,
                    start_time=start_time_iso,
                    end_time=end_time_iso,
                    duration=duration_sec,
                    size_bytes=stat.st_size,
                    width=meta["width"],
                    height=meta["height"],
                    fps=meta["fps"],
                    codec=meta["codec"],
                    trigger_type="motion",
                )
            )
        entries.sort(key=lambda item: item.timestamp, reverse=True)
        return entries

    def get_storage_status(self) -> dict[str, Any]:
        valid_files = [
            path
            for path in self.recordings_root.rglob("*.mp4")
            if self._is_finalized_mp4(path)
        ]
        used_bytes = sum(path.stat().st_size for path in valid_files)
        max_bytes = self.max_storage_bytes or (16 * 1024**3)
        used_gb = round(used_bytes / (1024**3), 3)
        max_gb = int(round(max_bytes / (1024**3)))
        usage_percent = (
            round((used_bytes / max_bytes) * 100, 2) if max_bytes > 0 else 0.0
        )
        return {
            "usedBytes": used_bytes,
            "maxBytes": max_bytes,
            "usedGb": used_gb,
            "maxGb": max_gb,
            "usagePercent": usage_percent,
            "recordingsCount": len(valid_files),
            "retentionDays": self.retention_days,
            "autoPurge": True,
        }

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
        if not filename or "/" in filename or "\\" in filename or ".." in filename:
            return None
        if filename.lower() in ("storage", "start", "stop"):
            return None

        candidate = self.recordings_root / filename
        if candidate.exists() and candidate.is_file():
            resolved = candidate.resolve()
            try:
                resolved.relative_to(self.recordings_root.resolve())
                return resolved
            except ValueError:
                return None

        for path in self.recordings_root.rglob(filename):
            if path.is_file():
                resolved = path.resolve()
                try:
                    resolved.relative_to(self.recordings_root.resolve())
                    return resolved
                except ValueError:
                    return None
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
