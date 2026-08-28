from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
import time

from backend.recordings import RecordingManager
from backend.recordings import ContinuousRecordingPipeline


def test_cleanup_oldest_recordings_when_storage_limit_is_exceeded(tmp_path: Path) -> None:
    oldest = tmp_path / "oldest.mp4"
    newest = tmp_path / "newest.mp4"
    oldest.write_bytes(b"a" * 10)
    newest.write_bytes(b"b" * 10)
    now = time.time()
    os.utime(oldest, (now - 10, now - 10))
    os.utime(newest, (now, now))

    manager = RecordingManager(tmp_path, max_storage_bytes=15)
    removed = manager.cleanup_old_files()

    assert removed == 1
    assert not oldest.exists()
    assert newest.exists()


def test_recordings_list_excludes_unfinalized_mp4(tmp_path: Path) -> None:
    valid = tmp_path / "valid.mp4"
    invalid = tmp_path / "invalid.mp4"
    valid.write_bytes(b"mdat" + b"x" * 2000 + b"moov")
    invalid.write_bytes(b"mdat" + b"x" * 2000)

    manager = RecordingManager(tmp_path)

    assert [item.filename for item in manager.list_recordings()] == ["valid.mp4"]


def test_recordings_list_recursive_with_metadata_and_storage(tmp_path: Path) -> None:
    day_dir = tmp_path / "2026-08-28"
    day_dir.mkdir(parents=True, exist_ok=True)
    rec_file = day_dir / "2026-08-28_16-24-16.mp4"
    rec_file.write_bytes(b"mdat" + b"x" * 5000 + b"moov")

    manager = RecordingManager(
        tmp_path,
        retention_days=7,
        max_storage_bytes=16 * 1024**3,
    )
    items = manager.list_recordings()

    assert len(items) == 1
    item = items[0]
    assert item.filename == "2026-08-28_16-24-16.mp4"
    assert item.id == "2026-08-28_16-24-16"
    assert item.start_time == "2026-08-28T16:24:16"
    assert item.width == 2304
    assert item.height == 2592
    assert item.fps == 12.0
    assert item.codec == "h264"
    assert item.trigger_type == "motion"
    assert item.size_bytes > 5000

    storage = manager.get_storage_status()
    assert storage["recordingsCount"] == 1
    assert storage["maxGb"] == 16
    assert storage["retentionDays"] == 7
    assert storage["autoPurge"] is True
    assert storage["usedBytes"] == item.size_bytes


def test_resolve_by_name_blocks_path_traversal(tmp_path: Path) -> None:
    secret_file = tmp_path.parent / "secret.txt"
    secret_file.write_text("secret_data")

    valid_file = tmp_path / "video.mp4"
    valid_file.write_bytes(b"mdat" + b"x" * 2000 + b"moov")

    manager = RecordingManager(tmp_path)

    assert manager.resolve_by_name("../secret.txt") is None
    assert manager.resolve_by_name("..\\secret.txt") is None
    assert manager.resolve_by_name("/etc/passwd") is None
    assert manager.resolve_by_name("storage") is None
    assert manager.resolve_by_name("video.mp4") == valid_file.resolve()


def test_continuous_recording_uses_hls_without_rtsp_transport(tmp_path: Path) -> None:
    pipeline = ContinuousRecordingPipeline(
        "rtsp://camera.example/live",
        tmp_path,
        input_url="http://127.0.0.1:8000/stream/stream.m3u8",
    )

    command = pipeline._recording_command()

    assert "http://127.0.0.1:8000/stream/stream.m3u8" in command
    assert "-rtsp_transport" not in command
    assert command[command.index("-c:v") + 1] == "libx264"
