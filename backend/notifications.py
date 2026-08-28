from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from py_vapid.main import b64urlencode
from pywebpush import WebPushException, webpush

logger = logging.getLogger(__name__)


class NotificationService:
    def __init__(
        self,
        data_path: Path,
        vapid_private_key: str = "",
        vapid_public_key: str = "",
        vapid_subject: str = "mailto:admin@example.com",
        enabled: bool = True,
    ) -> None:
        self.data_path = Path(data_path)
        self.vapid_private_key = vapid_private_key.strip()
        self.vapid_public_key = vapid_public_key.strip()
        self.vapid_subject = vapid_subject.strip() or "mailto:admin@example.com"
        self._enabled = enabled
        self._lock = threading.Lock()
        self._vapid_instance: Vapid | None = None

        self._ensure_storage()
        self._load_storage()
        self._init_vapid_keys()

    def _ensure_storage(self) -> None:
        try:
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            if not self.data_path.exists():
                initial_data = {
                    "enabled": self._enabled,
                    "subscriptions": {},
                }
                self._save_raw_data(initial_data)
        except Exception:
            logger.exception("NOTIFICATIONS_STORAGE_INIT_ERROR for %s", self.data_path)

    def _load_storage(self) -> dict[str, Any]:
        with self._lock:
            try:
                if self.data_path.exists():
                    with self.data_path.open("r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            self._enabled = data.get("enabled", self._enabled)
                            return data
            except Exception:
                logger.exception("NOTIFICATIONS_LOAD_ERROR from %s", self.data_path)
            return {"enabled": self._enabled, "subscriptions": {}}

    def _save_raw_data(self, data: dict[str, Any]) -> None:
        temp_path = self.data_path.with_suffix(".tmp")
        with temp_path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        temp_path.replace(self.data_path)

    def _init_vapid_keys(self) -> None:
        """Initializes or loads VAPID keypair with auto-derivation or persistent auto-generation."""
        # 1. If private key is explicitly configured in .env / constructor
        if self.vapid_private_key:
            try:
                if os.path.isfile(self.vapid_private_key):
                    v = Vapid.from_file(self.vapid_private_key)
                elif "BEGIN " in self.vapid_private_key:
                    v = Vapid.from_pem(self.vapid_private_key.encode("utf-8"))
                else:
                    v = Vapid.from_string(self.vapid_private_key)

                self._vapid_instance = v
                raw_pub = v.public_key.public_bytes(
                    encoding=serialization.Encoding.X962,
                    format=serialization.PublicFormat.UncompressedPoint,
                )
                derived_pub = b64urlencode(raw_pub)
                if not self.vapid_public_key or self.vapid_public_key != derived_pub:
                    self.vapid_public_key = derived_pub

                logger.info(
                    "VAPID_KEYS_LOADED_FROM_CONFIG public_key=%s...",
                    self.vapid_public_key[:16] if self.vapid_public_key else "none",
                )
                return
            except Exception:
                logger.exception("VAPID_CONFIG_KEY_LOAD_ERROR")
                self._vapid_instance = None
                return

        # 2. Check if persistent keys exist in data directory
        vapid_file = self.data_path.parent / "vapid_keys.json"
        if vapid_file.exists():
            try:
                with vapid_file.open("r", encoding="utf-8") as f:
                    keys_data = json.load(f)
                    stored_priv = keys_data.get("privateKey", "")
                    stored_pub = keys_data.get("publicKey", "")
                    if stored_priv:
                        if "BEGIN " in stored_priv:
                            v = Vapid.from_pem(stored_priv.encode("utf-8"))
                        else:
                            v = Vapid.from_string(stored_priv)
                        self._vapid_instance = v
                        self.vapid_private_key = stored_priv
                        self.vapid_public_key = stored_pub
                        logger.info(
                            "VAPID_KEYS_LOADED_FROM_STORAGE public_key=%s...",
                            self.vapid_public_key[:16],
                        )
                        return
            except Exception:
                logger.exception("VAPID_STORAGE_KEY_LOAD_ERROR")

        # 3. Auto-generate persistent VAPID keypair if none configured
        try:
            v = Vapid()
            v.generate_keys()
            raw_priv = v.private_key.private_numbers().private_value.to_bytes(32, "big")
            priv_b64 = b64urlencode(raw_priv)
            raw_pub = v.public_key.public_bytes(
                encoding=serialization.Encoding.X962,
                format=serialization.PublicFormat.UncompressedPoint,
            )
            pub_b64 = b64urlencode(raw_pub)

            keys_payload = {
                "privateKey": priv_b64,
                "publicKey": pub_b64,
                "createdAt": datetime.now().isoformat(),
            }
            tmp_key_file = vapid_file.with_suffix(".tmp")
            with tmp_key_file.open("w", encoding="utf-8") as f:
                json.dump(keys_payload, f, indent=2)
            tmp_key_file.replace(vapid_file)

            self._vapid_instance = v
            self.vapid_private_key = priv_b64
            self.vapid_public_key = pub_b64
            logger.info("VAPID_KEYS_AUTO_GENERATED public_key=%s...", pub_b64[:16])
        except Exception:
            logger.exception("VAPID_AUTO_GENERATION_ERROR")
            self._vapid_instance = None

    def _generate_sub_id(self, endpoint: str) -> str:
        return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()[:16]

    @property
    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = enabled
            try:
                data = self._read_data_locked()
                data["enabled"] = enabled
                self._save_raw_data(data)
            except Exception:
                logger.exception("NOTIFICATIONS_SET_ENABLED_ERROR")

    def _read_data_locked(self) -> dict[str, Any]:
        try:
            if self.data_path.exists():
                with self.data_path.open("r", encoding="utf-8") as f:
                    content = json.load(f)
                    if isinstance(content, dict):
                        return content
        except Exception:
            logger.exception("NOTIFICATIONS_READ_LOCKED_ERROR")
        return {"enabled": self._enabled, "subscriptions": {}}

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            data = self._read_data_locked()
            subs = data.get("subscriptions", {})
            active_count = sum(1 for s in subs.values() if s.get("enabled", True))
            return {
                "enabled": self._enabled,
                "subscribed": active_count > 0,
                "permissionRequired": False,
                "subscriptions": active_count,
                "deviceCount": active_count,
                "vapidPublicKey": self.vapid_public_key or None,
            }

    def subscribe(
        self,
        endpoint: str,
        p256dh: str,
        auth: str,
        enabled: bool = True,
    ) -> dict[str, Any]:
        if not endpoint or not p256dh or not auth:
            raise ValueError("Endpoint, p256dh and auth are required for subscription")

        sub_id = self._generate_sub_id(endpoint)
        now_iso = datetime.now().isoformat()

        with self._lock:
            data = self._read_data_locked()
            subs = data.setdefault("subscriptions", {})

            existing = None
            for key, val in subs.items():
                if val.get("endpoint") == endpoint:
                    existing = (key, val)
                    break

            if existing:
                key, val = existing
                val["p256dh"] = p256dh
                val["auth"] = auth
                val["enabled"] = enabled
                val["updatedAt"] = now_iso
                sub_record = val
            else:
                sub_record = {
                    "id": sub_id,
                    "endpoint": endpoint,
                    "p256dh": p256dh,
                    "auth": auth,
                    "enabled": enabled,
                    "createdAt": now_iso,
                    "lastUsedAt": None,
                }
                subs[sub_id] = sub_record

            self._save_raw_data(data)
            logger.info("PUSH_SUBSCRIBE_SUCCESS sub_id=%s endpoint=%s...", sub_id, endpoint[:30])
            return sub_record

    def unsubscribe(
        self,
        endpoint: str | None = None,
        sub_id: str | None = None,
    ) -> bool:
        if not endpoint and not sub_id:
            return False

        with self._lock:
            data = self._read_data_locked()
            subs = data.get("subscriptions", {})

            removed_keys = []
            for key, val in list(subs.items()):
                if (endpoint and val.get("endpoint") == endpoint) or (
                    sub_id and (key == sub_id or val.get("id") == sub_id)
                ):
                    removed_keys.append(key)

            if removed_keys:
                for k in removed_keys:
                    subs.pop(k, None)
                self._save_raw_data(data)
                logger.info("PUSH_UNSUBSCRIBE_SUCCESS removed=%s", removed_keys)
                return True

            return False

    def send_notification(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if not self._enabled:
                logger.debug("PUSH_NOTIFICATIONS_DISABLED - skipping send")
                return {"sent": 0, "failed": 0, "status": "disabled"}

            data = self._read_data_locked()
            subs = dict(data.get("subscriptions", {}))

        active_subs = [s for s in subs.values() if s.get("enabled", True)]
        if not active_subs:
            logger.debug("NO_ACTIVE_SUBSCRIPTIONS - skipping send")
            return {"sent": 0, "failed": 0, "status": "no_subscriptions"}

        if not self._vapid_instance:
            logger.warning("VAPID_KEY_NOT_CONFIGURED - cannot send push notification")
            return {"sent": 0, "failed": len(active_subs), "status": "no_vapid_key"}

        sent_count = 0
        failed_count = 0
        expired_ids: list[str] = []
        now_iso = datetime.now().isoformat()

        payload_json = json.dumps(payload, ensure_ascii=False)

        for sub in active_subs:
            subscription_info = {
                "endpoint": sub["endpoint"],
                "keys": {
                    "p256dh": sub["p256dh"],
                    "auth": sub["auth"],
                },
            }
            try:
                webpush(
                    subscription_info=subscription_info,
                    data=payload_json,
                    vapid_private_key=self._vapid_instance,
                    vapid_claims={"sub": self.vapid_subject},
                    timeout=5.0,
                )
                sent_count += 1
                sub["lastUsedAt"] = now_iso
            except WebPushException as exc:
                failed_count += 1
                response = getattr(exc, "response", None)
                status_code = getattr(response, "status_code", None)
                if status_code in (404, 410):
                    logger.info(
                        "PUSH_SUBSCRIPTION_EXPIRED status=%s sub_id=%s - pruning",
                        status_code,
                        sub.get("id"),
                    )
                    expired_ids.append(sub.get("id"))
                else:
                    logger.warning(
                        "WEBPUSH_EXCEPTION sub_id=%s error=%s",
                        sub.get("id"),
                        exc,
                    )
            except Exception:
                failed_count += 1
                logger.exception("WEBPUSH_SEND_ERROR sub_id=%s", sub.get("id"))

        # Prune expired subscriptions or update lastUsedAt
        if expired_ids or sent_count > 0:
            with self._lock:
                current_data = self._read_data_locked()
                current_subs = current_data.get("subscriptions", {})
                for exp_id in expired_ids:
                    if exp_id in current_subs:
                        current_subs.pop(exp_id, None)
                    else:
                        for k, v in list(current_subs.items()):
                            if v.get("id") == exp_id:
                                current_subs.pop(k, None)

                for sub in active_subs:
                    if sub.get("id") not in expired_ids and sub.get("id") in current_subs:
                        current_subs[sub["id"]]["lastUsedAt"] = sub.get("lastUsedAt")

                self._save_raw_data(current_data)

        logger.info(
            "PUSH_DISPATCH_COMPLETE sent=%d failed=%d pruned=%d",
            sent_count,
            failed_count,
            len(expired_ids),
        )
        return {
            "sent": sent_count,
            "failed": failed_count,
            "status": "ok" if sent_count > 0 else "none_sent",
        }

    def send_motion_alert(
        self,
        timestamp_iso: str | None = None,
        filename: str | None = None,
    ) -> None:
        """Dispatches motion alert in a background thread to prevent blocking."""
        if not self.is_enabled:
            return

        ts = timestamp_iso or datetime.now().isoformat()
        payload = {
            "title": "🚨 CAMERA DIY V2",
            "body": "Movimento detetado — nova gravação iniciada",
            "icon": "/icon-192.png",
            "badge": "/badge-72.png",
            "tag": "motion-alert",
            "data": {
                "url": "/recordings",
                "timestamp": ts,
                "filename": filename,
                "type": "motion",
            },
        }

        thread = threading.Thread(
            target=self.send_notification,
            args=(payload,),
            daemon=True,
            name="WebPushMotionAlert",
        )
        thread.start()

    def send_test_alert(self) -> dict[str, Any]:
        """Dispatches a test notification to verify push delivery."""
        payload = {
            "title": "🔔 Teste de Notificação",
            "body": "O sistema de notificações da CAMERA DIY V2 está operacional.",
            "icon": "/icon-192.png",
            "badge": "/badge-72.png",
            "tag": "test-alert",
            "data": {
                "url": "/recordings",
                "timestamp": datetime.now().isoformat(),
                "type": "test",
            },
        }
        return self.send_notification(payload)
