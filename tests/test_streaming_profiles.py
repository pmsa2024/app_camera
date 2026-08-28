from __future__ import annotations

from backend.streaming import StreamHandler


def test_switches_to_fallback_profile_after_no_segments_threshold(tmp_path) -> None:
    handler = StreamHandler(
        stream_root=tmp_path,
        rtsp_url="rtsp://demo:demo@192.168.1.10:554/11",
        input_profile="balanced",
        fallback_input_profile="compatible",
        no_segments_profile_switch_threshold=1,
    )

    switched = handler._maybe_switch_input_profile("no_segments_after_start")

    assert switched is True
    assert handler.diagnostics()["active_input_profile"] == "compatible"
    assert handler.diagnostics()["profile_switch_count"] == 1


def test_does_not_switch_profile_for_other_reasons(tmp_path) -> None:
    handler = StreamHandler(
        stream_root=tmp_path,
        rtsp_url="rtsp://demo:demo@192.168.1.10:554/11",
        input_profile="balanced",
        fallback_input_profile="compatible",
        no_segments_profile_switch_threshold=1,
    )

    switched = handler._maybe_switch_input_profile("profile_config_updated")

    assert switched is False
    assert handler.diagnostics()["active_input_profile"] == "balanced"
    assert handler.diagnostics()["profile_switch_count"] == 0


def test_switches_to_fallback_profile_for_stale_segments(tmp_path) -> None:
    handler = StreamHandler(
        stream_root=tmp_path,
        rtsp_url="rtsp://demo:demo@192.168.1.10:554/11",
        input_profile="balanced",
        fallback_input_profile="compatible",
    )

    switched = handler._maybe_switch_input_profile("stale_segments")

    assert switched is True
    assert handler.diagnostics()["active_input_profile"] == "compatible"
    assert handler.diagnostics()["profile_switch_count"] == 1


def test_stream_command_contains_crops_and_four_hls_outputs(tmp_path) -> None:
    handler = StreamHandler(
        stream_root=tmp_path,
        rtsp_url="rtsp://demo:demo@192.168.1.10:554/11",
    )

    command = handler._stream_command()
    command_text = " ".join(command)

    assert command.count("-i") == 1
    assert "crop=2304:1296:0:0" in command_text
    assert "crop=2304:1296:0:1296" in command_text
    assert str(tmp_path / "cam1" / "stream.m3u8") in command
    assert str(tmp_path / "cam2" / "stream.m3u8") in command
    assert command.count("-f") == 4
