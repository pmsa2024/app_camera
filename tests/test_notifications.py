from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from py_vapid import Vapid
from py_vapid.main import b64urlencode
from pywebpush import WebPushException

from backend.main import app, notification_service
from backend.motion import MotionState, MotionWatcher
from backend.notifications import NotificationService
from backend.person_detector import PersonDetection


def test_notification_service_subscribe_and_persistence(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(
        data_path=data_file,
        vapid_private_key="dummy_priv",
        vapid_public_key="dummy_pub",
    )

    sub = service.subscribe(
        endpoint="https://push.example.com/sub/1",
        p256dh="key123",
        auth="auth123",
    )

    assert sub["endpoint"] == "https://push.example.com/sub/1"
    assert sub["p256dh"] == "key123"
    assert sub["auth"] == "auth123"
    assert sub["enabled"] is True
    assert "createdAt" in sub
    assert sub["lastUsedAt"] is None

    # Verify persistent file content
    with data_file.open("r", encoding="utf-8") as f:
        stored = json.load(f)
    assert stored["enabled"] is True
    assert sub["id"] in stored["subscriptions"]


def test_notification_service_update_existing_subscription(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(data_path=data_file)

    sub1 = service.subscribe("https://push.example.com/sub/1", "key1", "auth1")
    created_at = sub1["createdAt"]

    # Update with new keys
    sub2 = service.subscribe("https://push.example.com/sub/1", "key2", "auth2")
    assert sub2["id"] == sub1["id"]
    assert sub2["p256dh"] == "key2"
    assert sub2["auth"] == "auth2"
    assert sub2["createdAt"] == created_at

    status = service.get_status()
    assert status["subscriptions"] == 1
    assert status["deviceCount"] == 1
    assert status["subscribed"] is True


def test_notification_service_unsubscribe(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(data_path=data_file)

    sub1 = service.subscribe("https://push.example.com/sub/1", "k1", "a1")
    sub2 = service.subscribe("https://push.example.com/sub/2", "k2", "a2")

    assert service.get_status()["subscriptions"] == 2
    assert service.get_status()["deviceCount"] == 2

    # Unsubscribe by endpoint
    assert service.unsubscribe(endpoint="https://push.example.com/sub/1") is True
    assert service.get_status()["subscriptions"] == 1

    # Unsubscribe by ID
    assert service.unsubscribe(sub_id=sub2["id"]) is True
    assert service.get_status()["subscriptions"] == 0
    assert service.get_status()["subscribed"] is False

    # Non-existent
    assert service.unsubscribe(sub_id="invalid_id") is False


def test_notification_service_global_enabled_toggle(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(data_path=data_file)

    service.subscribe("https://push.example.com/sub/1", "k1", "a1")

    # Disable
    service.set_enabled(False)
    assert service.is_enabled is False
    assert service.get_status()["enabled"] is False
    # Subscription remains registered
    assert service.get_status()["subscriptions"] == 1

    with patch("backend.notifications.webpush") as mock_webpush:
        res = service.send_notification({"title": "Test"})
        assert res["status"] == "disabled"
        assert res["sent"] == 0
        mock_webpush.assert_not_called()

    # Re-enable
    service.set_enabled(True)
    assert service.is_enabled is True

    with patch("backend.notifications.webpush") as mock_webpush:
        res = service.send_notification({"title": "Test"})
        assert res["sent"] == 1
        mock_webpush.assert_called_once()


def test_notification_service_vapid_auto_derives_public_key(tmp_path: Path) -> None:
    v = Vapid()
    v.generate_keys()
    raw_priv = v.private_key.private_numbers().private_value.to_bytes(32, "big")
    priv_b64 = b64urlencode(raw_priv)

    data_file = tmp_path / "notifications.json"
    service = NotificationService(
        data_path=data_file,
        vapid_private_key=priv_b64,
        vapid_public_key="",  # left empty to test auto-derivation
    )

    status = service.get_status()
    assert status["vapidPublicKey"] is not None
    assert len(status["vapidPublicKey"]) > 40
    assert service._vapid_instance is not None


def test_notification_service_auto_generates_and_persists_vapid_keys(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    # No VAPID keys passed
    service1 = NotificationService(data_path=data_file, vapid_private_key="", vapid_public_key="")

    status1 = service1.get_status()
    assert status1["vapidPublicKey"] is not None
    pub1 = status1["vapidPublicKey"]

    # Verify keys were saved to disk
    keys_file = tmp_path / "vapid_keys.json"
    assert keys_file.exists()

    # Initialize a new service pointing to same directory -> should reload saved keys
    service2 = NotificationService(data_path=data_file, vapid_private_key="", vapid_public_key="")
    assert service2.get_status()["vapidPublicKey"] == pub1


def test_notification_service_multiple_devices(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(data_path=data_file)

    service.subscribe("https://push.example.com/device1", "k1", "a1")
    service.subscribe("https://push.example.com/device2", "k2", "a2")
    service.subscribe("https://push.example.com/device3", "k3", "a3")

    with patch("backend.notifications.webpush") as mock_webpush:
        res = service.send_notification({"title": "Alerta"})
        assert res["sent"] == 3
        assert res["failed"] == 0
        assert mock_webpush.call_count == 3


def test_notification_service_auto_prune_expired_subscriptions(tmp_path: Path) -> None:
    data_file = tmp_path / "notifications.json"
    service = NotificationService(data_path=data_file)

    sub_valid = service.subscribe("https://push.example.com/valid", "k1", "a1")
    sub_expired = service.subscribe("https://push.example.com/expired", "k2", "a2")

    mock_resp_410 = MagicMock()
    mock_resp_410.status_code = 410

    def side_effect(subscription_info, **kwargs):
        if "expired" in subscription_info["endpoint"]:
            exc = WebPushException("Subscription gone")
            exc.response = mock_resp_410
            raise exc
        return MagicMock(status_code=201)

    with patch("backend.notifications.webpush", side_effect=side_effect):
        res = service.send_notification({"title": "Alerta"})
        assert res["sent"] == 1
        assert res["failed"] == 1

    # Check that expired sub was pruned automatically
    status = service.get_status()
    assert status["subscriptions"] == 1
    with data_file.open("r", encoding="utf-8") as f:
        stored = json.load(f)
    assert sub_expired["id"] not in stored["subscriptions"]
    assert sub_valid["id"] in stored["subscriptions"]


def test_api_notification_endpoints(tmp_path: Path) -> None:
    orig_path = notification_service.data_path
    orig_priv = notification_service.vapid_private_key
    orig_pub = notification_service.vapid_public_key
    orig_inst = notification_service._vapid_instance

    notification_service.data_path = tmp_path / "api_test_notifications.json"
    notification_service.vapid_private_key = ""
    notification_service.vapid_public_key = ""
    notification_service._ensure_storage()
    notification_service._load_storage()
    notification_service._init_vapid_keys()

    try:
        client = TestClient(app)

        # GET /notifications/status
        res = client.get("/notifications/status")
        assert res.status_code == 200
        payload = res.json()
        assert payload["enabled"] is True
        assert payload["permissionRequired"] is False
        assert payload["subscribed"] is False
        assert payload["deviceCount"] == 0
        assert payload["vapidPublicKey"] is not None
        assert len(payload["vapidPublicKey"]) > 40
        # CRITICAL SECURITY: private key must NEVER be in response
        assert "vapidPrivateKey" not in payload
        assert "privateKey" not in payload

        # POST /notifications/subscribe
        sub_payload = {
            "endpoint": "https://fcm.googleapis.com/fcm/send/xyz",
            "keys": {
                "p256dh": "dummy_p256dh",
                "auth": "dummy_auth",
            },
        }
        res_sub = client.post("/notifications/subscribe", json=sub_payload)
        assert res_sub.status_code == 200
        data = res_sub.json()
        assert data["success"] is True
        assert data["subscription"]["endpoint"] == sub_payload["endpoint"]

        # Status after subscribe
        status_after_sub = client.get("/notifications/status").json()
        assert status_after_sub["subscriptions"] == 1
        assert status_after_sub["deviceCount"] == 1
        assert status_after_sub["subscribed"] is True

        # POST /notifications/settings (disable)
        res_set = client.post("/notifications/settings", json={"enabled": False})
        assert res_set.status_code == 200
        assert res_set.json()["enabled"] is False

        # POST /notifications/test when disabled
        res_test = client.post("/notifications/test")
        assert res_test.status_code == 200
        assert res_test.json()["success"] is False

        # POST /notifications/settings (enable)
        client.post("/notifications/settings", json={"enabled": True})

        # POST /notifications/test with mock
        with patch("backend.notifications.webpush"):
            res_test_ok = client.post("/notifications/test")
            assert res_test_ok.status_code == 200
            assert res_test_ok.json()["success"] is True
            assert res_test_ok.json()["sent"] == 1

        # POST /notifications/unsubscribe
        res_unsub = client.post(
            "/notifications/unsubscribe",
            json={"endpoint": sub_payload["endpoint"]},
        )
        assert res_unsub.status_code == 200
        assert res_unsub.json()["success"] is True

        # Status after unsubscribe
        assert client.get("/notifications/status").json()["subscriptions"] == 0
        assert client.get("/notifications/status").json()["subscribed"] is False

    finally:
        notification_service.data_path = orig_path
        notification_service.vapid_private_key = orig_priv
        notification_service.vapid_public_key = orig_pub
        notification_service._vapid_instance = orig_inst


def test_motion_watcher_triggers_notification_only_on_new_active_event() -> None:
    notification_mock = MagicMock()
    start_cb_mock = MagicMock()

    def on_motion_start():
        start_cb_mock()
        notification_mock.send_motion_alert()

    watcher = MotionWatcher(
        rtsp_url="rtsp://dummy",
        person_detection_confirm_frames=2,
        person_detection_absence_frames=3,
        person_detection_cooldown_seconds=5.0,
        on_motion_start=on_motion_start,
        on_motion_end=MagicMock(),
    )

    det = PersonDetection(confidence=0.88, box=(10.0, 10.0, 100.0, 200.0))

    # Frame 1: CONFIRMING_ENTRY -> No notification
    watcher._handle_person_detection(det)
    assert watcher.state == MotionState.CONFIRMING_ENTRY
    assert not watcher.is_motion_active
    notification_mock.send_motion_alert.assert_not_called()

    # Frame 2: Confirmed entry -> ACTIVE -> 1 notification sent!
    watcher._handle_person_detection(det)
    assert watcher.state == MotionState.ACTIVE
    assert watcher.is_motion_active
    assert notification_mock.send_motion_alert.call_count == 1

    # Frames 3-10: Person stays detected in scene -> NO new notifications!
    for _ in range(8):
        watcher._handle_person_detection(det)
        assert watcher.state == MotionState.ACTIVE
    assert notification_mock.send_motion_alert.call_count == 1

    # 3 Absence frames: State moves to COOLDOWN -> NO new notifications!
    for _ in range(3):
        watcher._handle_person_detection(None)
    assert watcher.state == MotionState.COOLDOWN
    assert notification_mock.send_motion_alert.call_count == 1

    # Isolated spurious detection during cooldown -> Ignored, no extra notification
    watcher._handle_person_detection(det)
    assert watcher.state == MotionState.COOLDOWN
    assert notification_mock.send_motion_alert.call_count == 1
