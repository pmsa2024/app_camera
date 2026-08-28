from __future__ import annotations

import os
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
