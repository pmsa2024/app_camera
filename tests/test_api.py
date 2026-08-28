from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_get_status() -> None:
    response = client.get("/status")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {
        "camera",
        "stream",
        "recording",
        "backoff_seconds",
        "ffmpeg_running",
        "ffmpeg_last_error",
        "active_input_profile",
        "fallback_input_profile",
        "no_segments_restarts",
        "profile_switch_count",
        "recent_events",
    }
    assert payload["active_input_profile"] in {"balanced", "compatible"}
    assert payload["fallback_input_profile"] in {"balanced", "compatible"}


def test_get_stream() -> None:
    response = client.get("/stream")
    assert response.status_code == 200
    assert response.json() == {"url": "/stream/stream.m3u8"}


def test_get_stream_ready() -> None:
    response = client.get("/stream-ready")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {
        "ready",
        "segment_age_seconds",
        "restart_count",
        "last_restart_reason",
    }


def test_get_stream_diagnostics() -> None:
    response = client.get("/stream-diagnostics")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {
        "ready",
        "segment_age_seconds",
        "restart_count",
        "last_restart_reason",
        "backoff_seconds",
        "ffmpeg_running",
        "ffmpeg_last_error",
        "active_input_profile",
        "fallback_input_profile",
        "no_segments_restarts",
        "profile_switch_count",
        "recent_events",
    }
    assert payload["active_input_profile"] in {"balanced", "compatible"}
    assert payload["fallback_input_profile"] in {"balanced", "compatible"}


def test_stream_profile_roundtrip() -> None:
    initial = client.get("/stream-profile")
    assert initial.status_code == 200
    current = initial.json()
    assert set(current.keys()) == {
        "input_profile",
        "fallback_input_profile",
        "no_segments_profile_switch_threshold",
    }

    flipped_input = "compatible" if current["input_profile"] == "balanced" else "balanced"
    updated = client.post(
        "/stream-profile",
        json={
            "input_profile": flipped_input,
            "fallback_input_profile": "compatible",
            "no_segments_profile_switch_threshold": 2,
        },
    )
    assert updated.status_code == 200
    payload = updated.json()
    assert payload["input_profile"] in {"balanced", "compatible"}
    assert payload["fallback_input_profile"] in {"balanced", "compatible"}
    assert payload["no_segments_profile_switch_threshold"] >= 1

    restored = client.post(
        "/stream-profile",
        json=current,
    )
    assert restored.status_code == 200


def test_ptz() -> None:
    response = client.post("/ptz", json={"action": "left"})
    assert response.status_code == 200
    payload = response.json()
    assert "success" in payload
    assert payload["action"] == "left"


def test_ptz_zoom_in() -> None:
    response = client.post("/ptz", json={"action": "zoom_in"})
    assert response.status_code == 200
    assert response.json()["action"] == "zoom_in"


def test_ptz_zoom_out() -> None:
    response = client.post("/ptz", json={"action": "zoom_out"})
    assert response.status_code == 200
    assert response.json()["action"] == "zoom_out"


def test_ptz_stop() -> None:
    response = client.post("/ptz", json={"action": "stop"})
    assert response.status_code == 200
    assert response.json()["action"] == "stop"


def test_ptz_presets() -> None:
    response = client.get("/ptz/presets")
    assert response.status_code == 200
    assert isinstance(response.json(), list)
    assert all({"token", "name"} <= set(item) for item in response.json())


def test_recordings_list() -> None:
    response = client.get("/recordings")
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload, list)
    if payload:
        item = payload[0]
        assert "id" in item
        assert "filename" in item
        assert "videoUrl" in item
        assert "startTime" in item
        assert "endTime" in item
        assert "duration" in item
        assert "sizeBytes" in item
        assert "width" in item
        assert "height" in item
        assert "fps" in item
        assert "codec" in item
        assert item["triggerType"] == "motion"
        assert item["layout"] == "vertical"
        assert item["content"] == "CAM1 + CAM2"
        assert item["camera1"]["name"] == "CAM1"
        assert item["camera2"]["name"] == "CAM2"


def test_recordings_storage() -> None:
    response = client.get("/recordings/storage")
    assert response.status_code == 200
    payload = response.json()
    assert set(payload.keys()) == {
        "usedBytes",
        "maxBytes",
        "usedGb",
        "maxGb",
        "usagePercent",
        "recordingsCount",
        "retentionDays",
        "autoPurge",
    }
    assert payload["maxGb"] >= 1
    assert payload["recordingsCount"] >= 0
    assert payload["autoPurge"] is True


def test_motion_status() -> None:
    response = client.get("/motion/status")
    assert response.status_code == 200
    payload = response.json()
    assert "enabled" in payload
    assert "active" in payload
    assert "message" in payload
    assert "state" in payload
    assert "person_detector_enabled" in payload
    assert "consecutive_detections" in payload
    assert "consecutive_absences" in payload
    assert "pixel_motion_last" in payload
    assert "detection_interval_seconds" in payload


def test_motion_config_roundtrip() -> None:
    response = client.get("/motion/config")
    assert response.status_code == 200

    updated = client.post(
        "/motion/config",
        json={
            "sensitivity_threshold": 30,
            "min_motion_area": 1800,
            "recording_duration": 14,
        },
    )
    assert updated.status_code == 200
    payload = updated.json()
    assert payload["sensitivity_threshold"] == 30
    assert payload["min_motion_area"] == 1800
    assert payload["recording_duration"] == 14
