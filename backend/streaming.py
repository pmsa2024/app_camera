from __future__ import annotations

from collections import deque
import logging
import socket
import threading
import time
from datetime import datetime
from pathlib import Path
from collections.abc import Callable
from urllib.parse import urlparse

from backend.ffmpeg_runner import FFmpegRunner


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


class StreamHandler:
    _ALLOWED_INPUT_PROFILES = {"balanced", "compatible"}

    def __init__(
        self,
        stream_root: Path,
        rtsp_url: str,
        ffmpeg_binary: str = "ffmpeg",
        hls_time_seconds: int = 2,
        hls_list_size: int = 6,
        retry_delay_seconds: int = 3,
        retry_max_delay_seconds: int = 45,
        stale_threshold_seconds: int = 20,
        startup_grace_seconds: int = 12,
        network_probe_timeout_seconds: float = 1.3,
        rw_timeout_seconds: int = 10,
        input_profile: str = "balanced",
        fallback_input_profile: str = "compatible",
        no_segments_profile_switch_threshold: int = 3,
        stream_url: str = "/stream/stream.m3u8",
        before_restart: Callable[[], None] | None = None,
        after_restart: Callable[[], None] | None = None,
    ) -> None:
        self.stream_root = stream_root
        self.rtsp_url = rtsp_url
        self.ffmpeg_binary = ffmpeg_binary
        self.hls_time_seconds = hls_time_seconds
        self.hls_list_size = hls_list_size
        self.retry_delay_seconds = retry_delay_seconds
        self.retry_max_delay_seconds = retry_max_delay_seconds
        self.stale_threshold_seconds = stale_threshold_seconds
        self.startup_grace_seconds = startup_grace_seconds
        self.network_probe_timeout_seconds = network_probe_timeout_seconds
        self.rw_timeout_seconds = rw_timeout_seconds
        self._input_profile = self._normalize_input_profile(input_profile)
        self._fallback_input_profile = self._normalize_input_profile(fallback_input_profile)
        self._no_segments_profile_switch_threshold = max(1, no_segments_profile_switch_threshold)
        self.stream_url = stream_url
        self.before_restart = before_restart
        self.after_restart = after_restart
        self._runner = FFmpegRunner()
        self._monitor_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._current_backoff_seconds = retry_delay_seconds
        self._restart_count = 0
        self._last_restart_reason = "none"
        self._last_start_monotonic = 0.0
        self._last_stop_monotonic = 0.0
        self._use_rw_timeout = True
        self._consecutive_no_segments_restarts = 0
        self._profile_switch_count = 0
        self._recent_events: deque[dict[str, object]] = deque(maxlen=60)

        rtsp_parts = urlparse(self.rtsp_url) if self.rtsp_url else None
        self._camera_host = rtsp_parts.hostname if rtsp_parts else None
        self._camera_port = rtsp_parts.port or 554 if rtsp_parts else 554

        self.stream_root.mkdir(parents=True, exist_ok=True)
        (self.stream_root / "cam1").mkdir(parents=True, exist_ok=True)
        (self.stream_root / "cam2").mkdir(parents=True, exist_ok=True)
        (self.stream_root / "recording").mkdir(parents=True, exist_ok=True)

    def _push_event(self, event: str, **data: object) -> None:
        payload: dict[str, object] = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": event,
        }
        payload.update(data)
        self._recent_events.append(payload)

    def _normalize_input_profile(self, profile: str) -> str:
        normalized = (profile or "").strip().lower()
        if normalized in self._ALLOWED_INPUT_PROFILES:
            return normalized
        return "balanced"

    @property
    def is_active(self) -> bool:
        return self.is_ready

    @property
    def is_ready(self) -> bool:
        if not self._runner.is_running():
            return False
        segment_age = self._segment_age_seconds()
        return segment_age is not None and segment_age <= self.stale_threshold_seconds

    @property
    def restart_count(self) -> int:
        return self._restart_count

    @property
    def last_restart_reason(self) -> str:
        return self._last_restart_reason

    def ready_state(self) -> dict[str, object]:
        age = self._segment_age_seconds()
        return {
            "ready": self.is_ready,
            "segment_age_seconds": age,
            "restart_count": self._restart_count,
            "last_restart_reason": self._last_restart_reason,
        }

    def diagnostics(self) -> dict[str, object]:
        state = self.ready_state()
        state["backoff_seconds"] = self._current_backoff_seconds
        state["ffmpeg_running"] = self._runner.is_running()
        state["ffmpeg_last_error"] = self._runner.last_error()
        state["active_input_profile"] = self._input_profile
        state["fallback_input_profile"] = self._fallback_input_profile
        state["no_segments_restarts"] = self._consecutive_no_segments_restarts
        state["profile_switch_count"] = self._profile_switch_count
        state["recent_events"] = list(self._recent_events)
        return state

    def profile_config(self) -> dict[str, object]:
        return {
            "input_profile": self._input_profile,
            "fallback_input_profile": self._fallback_input_profile,
            "no_segments_profile_switch_threshold": self._no_segments_profile_switch_threshold,
        }

    def update_profile_config(
        self,
        *,
        input_profile: str,
        fallback_input_profile: str,
        no_segments_profile_switch_threshold: int,
    ) -> dict[str, object]:
        with self._state_lock:
            next_input_profile = self._normalize_input_profile(input_profile)
            next_fallback_profile = self._normalize_input_profile(fallback_input_profile)
            next_threshold = max(1, int(no_segments_profile_switch_threshold))

            changed = (
                next_input_profile != self._input_profile
                or next_fallback_profile != self._fallback_input_profile
                or next_threshold != self._no_segments_profile_switch_threshold
            )

            self._input_profile = next_input_profile
            self._fallback_input_profile = next_fallback_profile
            self._no_segments_profile_switch_threshold = next_threshold
            self._consecutive_no_segments_restarts = 0

            self._push_event(
                "STREAM_PROFILE_CONFIG_UPDATED",
                input_profile=self._input_profile,
                fallback_input_profile=self._fallback_input_profile,
                no_segments_profile_switch_threshold=self._no_segments_profile_switch_threshold,
                changed=changed,
            )

            if changed:
                self._clean_restart("profile_config_updated")

            return self.profile_config()

    def _segment_age_seconds(self) -> float | None:
        playlist = self.stream_root / "stream.m3u8"
        if not playlist.exists():
            return None

        age = datetime.now() - datetime.fromtimestamp(playlist.stat().st_mtime)
        return max(0.0, age.total_seconds())

    def _camera_reachable(self) -> bool:
        if not self._camera_host:
            self._push_event("NETWORK_PROBE_FAIL", reason="missing_camera_host")
            return False
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.network_probe_timeout_seconds)
        try:
            reachable = sock.connect_ex((self._camera_host, self._camera_port)) == 0
            if not reachable:
                self._push_event(
                    "NETWORK_PROBE_FAIL",
                    host=self._camera_host,
                    port=self._camera_port,
                    timeout_s=self.network_probe_timeout_seconds,
                )
            return reachable
        finally:
            sock.close()

    def _next_backoff(self) -> float:
        current = float(self._current_backoff_seconds)
        self._current_backoff_seconds = int(
            min(self.retry_max_delay_seconds, max(self.retry_delay_seconds, current * 2.0))
        )
        return current

    def _reset_backoff(self) -> None:
        self._current_backoff_seconds = self.retry_delay_seconds

    def _log_restart_reason(self, reason: str, segment_age: float | None) -> None:
        segment_display = "none" if segment_age is None else f"{segment_age:.1f}"
        self._push_event(
            "RESTART_REASON",
            reason=reason,
            segment_age_s=segment_display,
            restart_count=self._restart_count,
        )
        logger.warning(
            "RESTART_REASON reason=%s segment_age_s=%s restart_count=%s",
            reason,
            segment_display,
            self._restart_count,
        )

    def _stream_command(self) -> list[str]:
        legacy_playlist = self.stream_root / "stream.m3u8"
        legacy_segment_pattern = self.stream_root / "segment_%06d.ts"
        cam1_playlist = self.stream_root / "cam1" / "stream.m3u8"
        cam1_segment_pattern = self.stream_root / "cam1" / "segment_%06d.ts"
        cam2_playlist = self.stream_root / "cam2" / "stream.m3u8"
        cam2_segment_pattern = self.stream_root / "cam2" / "segment_%06d.ts"
        recording_playlist = self.stream_root / "recording" / "stream.m3u8"
        recording_segment_pattern = self.stream_root / "recording" / "segment_%06d.ts"
        rw_timeout_us = str(self.rw_timeout_seconds * 1_000_000)
        command = [
            self.ffmpeg_binary,
            "-hide_banner",
            "-loglevel",
            "warning",
        ]

        command.extend([
            "-fflags",
            "+genpts",
            "-analyzeduration",
            "7000000",
            "-probesize",
            "7000000",
            "-rtsp_flags",
            "prefer_tcp",
            "-rtsp_transport",
            "tcp",
            "-i",
            self.rtsp_url,
            "-filter_complex",
            "[0:v]split=4[legacy_in][cam1_in][cam2_in][recording];"
            "[legacy_in]crop=2304:1296:0:0,scale=960:-2[legacy];"
            "[cam1_in]crop=2304:1296:0:0[cam1];"
            "[cam2_in]crop=2304:1296:0:1296[cam2]",
        ])

        force_kf_expr = f"expr:gte(t,n_forced*{self.hls_time_seconds})"
        for label, playlist, segment_pattern in (
            ("legacy", legacy_playlist, legacy_segment_pattern),
            ("cam1", cam1_playlist, cam1_segment_pattern),
            ("cam2", cam2_playlist, cam2_segment_pattern),
            ("recording", recording_playlist, recording_segment_pattern),
        ):
            command.extend([
                "-map",
                f"[{label}]",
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
                str(self.hls_time_seconds * 12),
                "-keyint_min",
                str(self.hls_time_seconds * 12),
                "-sc_threshold",
                "0",
                "-force_key_frames",
                force_kf_expr,
                "-f",
                "hls",
                "-hls_time",
                str(self.hls_time_seconds),
                "-hls_list_size",
                str(self.hls_list_size),
                "-hls_flags",
                "append_list+independent_segments",
                "-hls_segment_filename",
                str(segment_pattern),
                str(playlist),
            ])

        if self._use_rw_timeout:
            command[4:4] = ["-rw_timeout", rw_timeout_us]
        return command

    def _apply_ffmpeg_compat_fallbacks(self, ffmpeg_error: str) -> bool:
        if self._use_rw_timeout and "Option rw_timeout not found" in ffmpeg_error:
            self._use_rw_timeout = False
            self._push_event("FFMPEG_OPTION_DISABLED", option="rw_timeout")
            logger.warning("FFMPEG_OPTION_DISABLED option=rw_timeout")
            return True
        return False

    def _maybe_switch_input_profile(self, reason: str | None) -> bool:
        if reason == "stale_segments":
            self._consecutive_no_segments_restarts = 1
        elif reason == "no_segments_after_start":
            self._consecutive_no_segments_restarts += 1
        else:
            self._consecutive_no_segments_restarts = 0
            return False

        if self._input_profile == self._fallback_input_profile:
            return False

        if (
            reason != "stale_segments"
            and self._consecutive_no_segments_restarts < self._no_segments_profile_switch_threshold
        ):
            return False

        old_profile = self._input_profile
        self._input_profile = self._fallback_input_profile
        self._profile_switch_count += 1
        self._consecutive_no_segments_restarts = 0
        self._push_event(
            "STREAM_PROFILE_SWITCH",
            old_profile=old_profile,
            new_profile=self._input_profile,
            trigger=reason,
            restart_count=self._restart_count,
        )
        logger.warning(
            "STREAM_PROFILE_SWITCH old=%s new=%s trigger=%s restart_count=%s",
            old_profile,
            self._input_profile,
            reason,
            self._restart_count,
        )
        return True

    def _cleanup_old_stream_files(self) -> None:
        for file_path in self.stream_root.rglob("*"):
            if file_path.is_file():
                try:
                    file_path.unlink(missing_ok=True)
                except PermissionError:
                    logger.warning("STREAM_FILE_LOCKED path=%s", file_path)

    def _start_pipeline(self, reason: str) -> bool:
        if self._runner.is_running():
            return True
        self._cleanup_old_stream_files()
        self._runner.start(self._stream_command())
        self._last_start_monotonic = time.monotonic()
        running = self._runner.is_running()
        self._push_event(
            "FFMPEG_START",
            reason=reason,
            running=running,
            restart_count=self._restart_count,
            input_profile=self._input_profile,
        )
        logger.info(
            "FFMPEG_START reason=%s running=%s restart_count=%s profile=%s",
            reason,
            running,
            self._restart_count,
            self._input_profile,
        )
        return running

    def _stop_pipeline(self, reason: str) -> None:
        if not self._runner.is_running():
            return
        self._runner.stop()
        self._last_stop_monotonic = time.monotonic()
        self._push_event("FFMPEG_STOP", reason=reason)
        logger.info("FFMPEG_STOP reason=%s", reason)

    def _clean_restart(self, reason: str) -> bool:
        self._restart_count += 1
        self._last_restart_reason = reason
        self._log_restart_reason(reason, self._segment_age_seconds())
        if self.before_restart is not None:
            self.before_restart()
        self._stop_pipeline(reason=f"{reason}_stop")
        restarted = self._start_pipeline(reason=f"{reason}_start")
        if restarted and self.after_restart is not None:
            self.after_restart()
        return restarted

    def _ensure_started(self) -> tuple[bool, str]:
        if not self.rtsp_url:
            return False, "missing_rtsp_url"
        if self._runner.is_running():
            return True, "already_running"

        if not self._camera_reachable():
            return False, "camera_unreachable"

        if self._start_pipeline(reason="process_not_running"):
            return True, "started"

        return False, "start_failed"

    def _needs_recovery(self) -> tuple[bool, str | None]:
        if not self._runner.is_running():
            return True, "process_not_running"

        segment_age = self._segment_age_seconds()
        if segment_age is None:
            warmup_elapsed = time.monotonic() - self._last_start_monotonic
            if warmup_elapsed > self.startup_grace_seconds:
                return True, "no_segments_after_start"
            return False, None

        if segment_age > self.stale_threshold_seconds:
            warmup_elapsed = time.monotonic() - self._last_start_monotonic
            if warmup_elapsed > self.startup_grace_seconds:
                return True, "stale_segments"

        return False, None

    def _monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            recover, reason = self._needs_recovery()
            if not recover:
                self._consecutive_no_segments_restarts = 0
                self._reset_backoff()
                time.sleep(1.2)
                continue

            self._maybe_switch_input_profile(reason)

            if reason == "process_not_running":
                if self._apply_ffmpeg_compat_fallbacks(self._runner.last_error()):
                    self._push_event("FFMPEG_RECONFIGURE", reason="unsupported_option")

                self._restart_count += 1
                self._last_restart_reason = reason
                self._log_restart_reason(reason, self._segment_age_seconds())

                crashed_quickly = (
                    self._last_start_monotonic > 0.0
                    and (time.monotonic() - self._last_start_monotonic) < self.startup_grace_seconds
                )

                started, start_reason = self._ensure_started()
                if not started:
                    self._last_restart_reason = start_reason
                    self._log_restart_reason(start_reason, self._segment_age_seconds())
                    time.sleep(self._next_backoff())
                    continue

                if crashed_quickly:
                    self._last_restart_reason = "quick_crash"
                    self._log_restart_reason("quick_crash", self._segment_age_seconds())
                    time.sleep(self._next_backoff())
                else:
                    self._reset_backoff()
                    time.sleep(1.0)
                continue

            try:
                restarted = self._clean_restart(reason or "unknown")
            except OSError as exc:
                logger.warning("STREAM_RESTART_FAILED reason=%s error=%s", reason, exc)
                restarted = False
            if restarted:
                self._reset_backoff()
                time.sleep(1.0)
                continue

            delay = self._next_backoff()
            time.sleep(delay)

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
            self._stop_pipeline(reason="manual_stop")
