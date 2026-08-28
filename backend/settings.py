from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def _resolve_ffmpeg_binary() -> str:
    explicit = os.getenv("FFMPEG_BINARY")
    if explicit:
        return explicit

    candidates = [
        str(
            Path.home()
            / "AppData"
            / "Local"
            / "Microsoft"
            / "WinGet"
            / "Packages"
            / "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"
            / "ffmpeg-8.1-full_build"
            / "bin"
            / "ffmpeg.exe"
        ),
        str(
            Path.home()
            / "AppData"
            / "Local"
            / "Microsoft"
            / "WinGet"
            / "Links"
            / "ffmpeg.exe"
        ),
    ]

    detected = shutil.which("ffmpeg")
    if detected:
        return detected

    for candidate in candidates:
        if Path(candidate).exists():
            return candidate

def _resolve_ffprobe_binary() -> str:
    explicit = os.getenv("FFPROBE_BINARY")
    if explicit:
        return explicit

    candidates = [
        str(
            Path.home()
            / "AppData"
            / "Local"
            / "Microsoft"
            / "WinGet"
            / "Packages"
            / "Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe"
            / "ffmpeg-8.1-full_build"
            / "bin"
            / "ffprobe.exe"
        ),
        str(
            Path.home()
            / "AppData"
            / "Local"
            / "Microsoft"
            / "WinGet"
            / "Links"
            / "ffprobe.exe"
        ),
    ]

    detected = shutil.which("ffprobe")
    if detected:
        return detected

    for candidate in candidates:
        if Path(candidate).exists():
            return candidate

    return "ffprobe"


def _resolve_cors_origins() -> list[str]:
    defaults = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://192.168.1.195:3000",
        "https://frontend-camera.pages.dev",
    ]
    configured = os.getenv("CORS_ORIGINS")
    if configured:
        for origin in configured.split(","):
            cleaned = origin.strip()
            if cleaned and cleaned not in defaults:
                defaults.append(cleaned)
    return defaults


class Settings:
    host: str = os.getenv("APP_HOST", "0.0.0.0")
    port: int = int(os.getenv("APP_PORT", "8000"))

    camera_rtsp_url: str = os.getenv(
        "CAMERA_RTSP_URL", "rtsp://perf:et6wh6@192.168.1.10:554/11"
    )
    camera_onvif_host: str = os.getenv("CAMERA_ONVIF_HOST", "192.168.1.10")
    camera_onvif_port: int = int(os.getenv("CAMERA_ONVIF_PORT", "8899"))
    camera_onvif_user: str = os.getenv("CAMERA_ONVIF_USER", "perf")
    camera_onvif_password: str = os.getenv("CAMERA_ONVIF_PASSWORD", "et6wh6")

    recordings_root: Path = Path(os.getenv("RECORDINGS_ROOT", "backend/recordings"))
    stream_root: Path = Path(os.getenv("STREAM_ROOT", "backend/stream"))

    retention_days: int = int(os.getenv("RETENTION_DAYS", "7"))
    retention_cleanup_interval_seconds: int = int(
        os.getenv("RETENTION_CLEANUP_INTERVAL_SECONDS", "60")
    )

    ffmpeg_watchdog_enabled: bool = os.getenv("FFMPEG_WATCHDOG_ENABLED", "true").lower() == "true"

    ffmpeg_binary: str = _resolve_ffmpeg_binary()
    ffprobe_binary: str = _resolve_ffprobe_binary()
    cors_origins: list[str] = _resolve_cors_origins()

    hls_time_seconds: int = int(os.getenv("HLS_TIME_SECONDS", "1"))
    hls_list_size: int = int(os.getenv("HLS_LIST_SIZE", "12"))
    stream_retry_delay_seconds: int = int(os.getenv("STREAM_RETRY_DELAY_SECONDS", "5"))
    stream_retry_max_delay_seconds: int = int(os.getenv("STREAM_RETRY_MAX_DELAY_SECONDS", "90"))
    stream_stale_threshold_seconds: int = int(os.getenv("STREAM_STALE_THRESHOLD_SECONDS", "20"))
    stream_startup_grace_seconds: int = int(os.getenv("STREAM_STARTUP_GRACE_SECONDS", "20"))
    stream_network_probe_timeout_seconds: float = float(
        os.getenv("STREAM_NETWORK_PROBE_TIMEOUT_SECONDS", "1.3")
    )
    stream_rw_timeout_seconds: int = int(os.getenv("STREAM_RW_TIMEOUT_SECONDS", "10"))
    stream_input_profile: str = os.getenv("STREAM_INPUT_PROFILE", "balanced")
    stream_fallback_input_profile: str = os.getenv(
        "STREAM_FALLBACK_INPUT_PROFILE", "compatible"
    )
    stream_no_segments_profile_switch_threshold: int = int(
        os.getenv("STREAM_NO_SEGMENTS_PROFILE_SWITCH_THRESHOLD", "3")
    )

    recording_segment_seconds: int = int(os.getenv("RECORDING_SEGMENT_SECONDS", "60"))
    recording_retry_delay_seconds: int = int(os.getenv("RECORDING_RETRY_DELAY_SECONDS", "3"))
    recordings_max_gb: int = int(os.getenv("RECORDINGS_MAX_GB", "16"))

    recording_mode: str = os.getenv("RECORDING_MODE", "continuous")
    auto_start_recording: bool = os.getenv("AUTO_START_RECORDING", "true").lower() == "true"

    motion_enabled: bool = os.getenv("MOTION_ENABLED", "true").lower() == "true"
    motion_sensitivity_threshold: int = int(os.getenv("MOTION_SENSITIVITY_THRESHOLD", "25"))
    motion_min_area: int = int(os.getenv("MOTION_MIN_AREA", "1500"))
    motion_recording_duration: int = int(os.getenv("MOTION_RECORDING_DURATION", "12"))

    person_detection_enabled: bool = os.getenv("PERSON_DETECTION_ENABLED", "true").lower() == "true"
    person_detection_model: str = os.getenv("PERSON_DETECTION_MODEL", "models/yolo11n.onnx")
    person_detection_confidence: float = float(os.getenv("PERSON_DETECTION_CONFIDENCE", "0.50"))
    person_detection_interval_seconds: float = float(
        os.getenv("PERSON_DETECTION_INTERVAL_SECONDS", "1.0")
    )
    person_detection_confirm_frames: int = int(
        os.getenv("PERSON_DETECTION_CONFIRM_FRAMES", "2")
    )
    person_detection_absence_frames: int = int(
        os.getenv("PERSON_DETECTION_ABSENCE_FRAMES", "4")
    )
    person_detection_cooldown_seconds: float = float(
        os.getenv("PERSON_DETECTION_COOLDOWN_SECONDS", "8.0")
    )
    person_detection_iou_threshold: float = float(
        os.getenv("PERSON_DETECTION_IOU_THRESHOLD", "0.45")
    )
    person_detection_min_box_size: float = float(
        os.getenv("PERSON_DETECTION_MIN_BOX_SIZE", "8.0")
    )

    vapid_public_key: str = os.getenv("VAPID_PUBLIC_KEY", "")
    vapid_private_key: str = os.getenv("VAPID_PRIVATE_KEY", "")
    vapid_subject: str = os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")
    notifications_data_path: Path = Path(
        os.getenv("NOTIFICATIONS_DATA_PATH", "backend/data/notifications.json")
    )
    notifications_enabled: bool = (
        os.getenv("NOTIFICATIONS_ENABLED", "true").lower() == "true"
    )


settings = Settings()

