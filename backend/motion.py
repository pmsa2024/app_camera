from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

import cv2

from backend.person_detector import PersonDetection, PersonDetector


logger = logging.getLogger(__name__)


class MotionState:
    IDLE = "idle"
    CONFIRMING_ENTRY = "confirming_entry"
    ACTIVE = "active"
    COOLDOWN = "cooldown"


class MotionWatcher:
    def __init__(
        self,
        rtsp_url: str,
        sensitivity_threshold: int = 25,
        min_motion_area: int = 1500,
        recording_duration: int = 12,
        on_motion_start: Callable[[], None] | None = None,
        on_motion_end: Callable[[], None] | None = None,
        person_detector: PersonDetector | None = None,
        person_detection_interval_seconds: float = 1.0,
        person_detection_confirm_frames: int = 2,
        person_detection_absence_frames: int = 4,
        person_detection_cooldown_seconds: float | None = None,
    ) -> None:
        self.rtsp_url = rtsp_url
        self.sensitivity_threshold = sensitivity_threshold
        self.min_motion_area = min_motion_area
        self.recording_duration = recording_duration
        self.on_motion_start = on_motion_start
        self.on_motion_end = on_motion_end
        self.person_detector = person_detector
        self.person_detection_interval_seconds = max(
            0.0, person_detection_interval_seconds
        )
        self.person_detection_confirm_frames = max(
            1, person_detection_confirm_frames
        )
        self.person_detection_absence_frames = max(
            1, person_detection_absence_frames
        )
        self.cooldown_seconds = float(
            person_detection_cooldown_seconds
            if person_detection_cooldown_seconds is not None
            else recording_duration
        )

        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._config_lock = threading.Lock()
        self._state_lock = threading.Lock()

        self._state = MotionState.IDLE
        self._motion_active = False
        self._last_motion_at: datetime | None = None

        self._consecutive_detections = 0
        self._consecutive_absences = 0
        self._cooldown_started_at: float | None = None
        self._reentry_confirmations = 0

        self._last_person_detection_at = 0.0
        self._last_person_detection: PersonDetection | None = None

    @property
    def is_motion_active(self) -> bool:
        with self._state_lock:
            return self._motion_active

    @property
    def state(self) -> str:
        with self._state_lock:
            return self._state

    def _set_motion(self, active: bool) -> None:
        with self._state_lock:
            if active == self._motion_active:
                return
            self._motion_active = active

        logger.info("MOTION_STATE_CHANGE active=%s state=%s", active, self._state)
        if active and self.on_motion_start:
            try:
                self.on_motion_start()
            except Exception:
                logger.exception("ON_MOTION_START_CALLBACK_ERROR")
        elif not active and self.on_motion_end:
            try:
                self.on_motion_end()
            except Exception:
                logger.exception("ON_MOTION_END_CALLBACK_ERROR")

    def _detect_person(self, frame: Any) -> tuple[bool, PersonDetection | None]:
        if self.person_detector is None:
            return False, None
        now = time.monotonic()
        if (
            self.person_detection_interval_seconds > 0
            and now - self._last_person_detection_at
            < self.person_detection_interval_seconds
        ):
            return False, None
        self._last_person_detection_at = now
        try:
            det = self.person_detector.detect(frame)
            self._last_person_detection = det
            return True, det
        except Exception:
            logger.exception("PERSON_DETECTION_ERROR")
            return True, None

    def _handle_person_detection(
        self, detection: PersonDetection | None
    ) -> None:
        with self._state_lock:
            now_dt = datetime.now()

            # 1. State: IDLE or CONFIRMING_ENTRY
            if self._state in (MotionState.IDLE, MotionState.CONFIRMING_ENTRY):
                if detection is not None:
                    self._consecutive_detections += 1
                    self._consecutive_absences = 0
                    if (
                        self._consecutive_detections
                        >= self.person_detection_confirm_frames
                    ):
                        self._state = MotionState.ACTIVE
                        self._last_motion_at = now_dt
                        logger.info(
                            "PERSON_CONFIRMED confidence=%.3f (entry confirmed after %d frames)",
                            detection.confidence,
                            self._consecutive_detections,
                        )
                        # trigger outside lock
                        need_start = True
                    else:
                        self._state = MotionState.CONFIRMING_ENTRY
                        logger.info(
                            "PERSON_DETECTED confidence=%.3f (confirming %d/%d)",
                            detection.confidence,
                            self._consecutive_detections,
                            self.person_detection_confirm_frames,
                        )
                        need_start = False
                else:
                    if self._state == MotionState.CONFIRMING_ENTRY:
                        logger.debug("PERSON_ENTRY_CANCELLED (isolated detection)")
                    self._consecutive_detections = 0
                    self._state = MotionState.IDLE
                    need_start = False

                if need_start:
                    self._set_motion_locked(True)
                return

            # 2. State: ACTIVE
            if self._state == MotionState.ACTIVE:
                if detection is not None:
                    self._consecutive_detections += 1
                    self._consecutive_absences = 0
                    self._last_motion_at = now_dt
                else:
                    self._consecutive_absences += 1
                    self._consecutive_detections = 0
                    logger.debug(
                        "PERSON_ABSENCE frame %d/%d",
                        self._consecutive_absences,
                        self.person_detection_absence_frames,
                    )
                    if (
                        self._consecutive_absences
                        >= self.person_detection_absence_frames
                    ):
                        self._state = MotionState.COOLDOWN
                        self._cooldown_started_at = time.monotonic()
                        self._reentry_confirmations = 0
                        logger.info(
                            "PERSON_EXIT_CONFIRMED (absence for %d frames) -> entering cooldown (%.1fs)",
                            self._consecutive_absences,
                            self.cooldown_seconds,
                        )
                return

            # 3. State: COOLDOWN
            if self._state == MotionState.COOLDOWN:
                if detection is not None:
                    self._reentry_confirmations += 1
                    logger.info(
                        "PERSON_DETECTED_IN_COOLDOWN confidence=%.3f (reentry %d/%d)",
                        detection.confidence,
                        self._reentry_confirmations,
                        self.person_detection_confirm_frames,
                    )
                    if (
                        self._reentry_confirmations
                        >= self.person_detection_confirm_frames
                    ):
                        self._state = MotionState.ACTIVE
                        self._cooldown_started_at = None
                        self._consecutive_detections = self._reentry_confirmations
                        self._consecutive_absences = 0
                        self._last_motion_at = now_dt
                        logger.info(
                            "PERSON_REENTRY_CONFIRMED -> resuming active motion recording"
                        )
                else:
                    # Isolated detection did not confirm reentry, reset reentry counter
                    self._reentry_confirmations = 0

                # Check if cooldown expired
                if self._cooldown_started_at is not None:
                    elapsed = time.monotonic() - self._cooldown_started_at
                    if elapsed >= self.cooldown_seconds:
                        self._state = MotionState.IDLE
                        self._cooldown_started_at = None
                        self._consecutive_detections = 0
                        self._consecutive_absences = 0
                        logger.info(
                            "MOTION_ENDED (cooldown elapsed %.1fs)", elapsed
                        )
                        self._set_motion_locked(False)

    def _set_motion_locked(self, active: bool) -> None:
        if active == self._motion_active:
            return
        self._motion_active = active
        logger.info(
            "MOTION_STATE_CHANGE active=%s state=%s", active, self._state
        )
        if active and self.on_motion_start:
            try:
                self.on_motion_start()
            except Exception:
                logger.exception("ON_MOTION_START_CALLBACK_ERROR")
        elif not active and self.on_motion_end:
            try:
                self.on_motion_end()
            except Exception:
                logger.exception("ON_MOTION_END_CALLBACK_ERROR")

    def _check_cooldown_expiry(self) -> None:
        with self._state_lock:
            if self._state == MotionState.COOLDOWN and self._cooldown_started_at is not None:
                elapsed = time.monotonic() - self._cooldown_started_at
                if elapsed >= self.cooldown_seconds:
                    self._state = MotionState.IDLE
                    self._cooldown_started_at = None
                    self._consecutive_detections = 0
                    self._consecutive_absences = 0
                    logger.info("MOTION_ENDED (cooldown elapsed %.1fs)", elapsed)
                    self._set_motion_locked(False)

    def _run_loop(self) -> None:
        previous_gray = None
        capture = cv2.VideoCapture(self.rtsp_url, cv2.CAP_FFMPEG)

        while not self._stop_event.is_set():
            if not capture.isOpened():
                capture.release()
                time.sleep(1.5)
                capture = cv2.VideoCapture(self.rtsp_url, cv2.CAP_FFMPEG)
                continue

            ok, frame = capture.read()
            if not ok or frame is None:
                time.sleep(0.2)
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (21, 21), 0)

            if previous_gray is None:
                previous_gray = gray
                continue

            delta = cv2.absdiff(previous_gray, gray)
            with self._config_lock:
                threshold_value = self.sensitivity_threshold
                min_area = self.min_motion_area
                recording_duration = self.recording_duration

            threshold = cv2.threshold(
                delta,
                threshold_value,
                255,
                cv2.THRESH_BINARY,
            )[1]
            threshold = cv2.dilate(threshold, None, iterations=2)
            contours, _ = cv2.findContours(
                threshold,
                cv2.RETR_EXTERNAL,
                cv2.CHAIN_APPROX_SIMPLE,
            )

            has_motion = any(cv2.contourArea(c) >= min_area for c in contours)

            if self.person_detector is not None:
                # If person detection is enabled, evaluate when there is pixel motion
                # OR when we are actively tracking a person or cooling down
                current_state = self.state
                should_check = has_motion or current_state != MotionState.IDLE

                if should_check:
                    detection_attempted, detection = self._detect_person(frame)
                    if detection_attempted:
                        self._handle_person_detection(detection)

                self._check_cooldown_expiry()
            else:
                # Pure pixel-difference motion fallback
                if has_motion:
                    self._last_motion_at = datetime.now()
                    self._set_motion(True)

                if self._last_motion_at is not None:
                    idle_seconds = (
                        datetime.now() - self._last_motion_at
                    ).total_seconds()
                    if idle_seconds >= recording_duration:
                        self._set_motion(False)

            previous_gray = gray
            time.sleep(0.08)

        capture.release()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._state_lock:
            self._state = MotionState.IDLE
            self._consecutive_detections = 0
            self._consecutive_absences = 0
            self._cooldown_started_at = None
            self._reentry_confirmations = 0
        self._set_motion(False)

    def update_config(
        self,
        sensitivity_threshold: int,
        min_motion_area: int,
        recording_duration: int,
    ) -> None:
        with self._config_lock:
            self.sensitivity_threshold = sensitivity_threshold
            self.min_motion_area = min_motion_area
            self.recording_duration = recording_duration
            self.cooldown_seconds = float(recording_duration)

    def get_config(self) -> tuple[int, int, int]:
        with self._config_lock:
            return (
                self.sensitivity_threshold,
                self.min_motion_area,
                self.recording_duration,
            )


class MotionDetector:
    def __init__(
        self,
        sensitivity_threshold: int = 25,
        min_motion_area: int = 750,
        recording_duration: int = 10,
    ) -> None:
        self.sensitivity_threshold = sensitivity_threshold
        self.min_motion_area = min_motion_area
        self.recording_duration = recording_duration
        self._recording = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    def mark_motion_detected(self) -> None:
        self._recording = True

    def mark_idle(self) -> None:
        self._recording = False
