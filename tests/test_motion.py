from __future__ import annotations

import time

from backend.motion import MotionState, MotionWatcher
from backend.person_detector import PersonDetection


def create_watcher(
    starts: list[bool],
    ends: list[bool],
    confirm_frames: int = 2,
    absence_frames: int = 3,
    cooldown_seconds: float = 2.0,
) -> MotionWatcher:
    return MotionWatcher(
        rtsp_url="rtsp://camera",
        recording_duration=12,
        on_motion_start=lambda: starts.append(True),
        on_motion_end=lambda: ends.append(True),
        person_detection_interval_seconds=0,
        person_detection_confirm_frames=confirm_frames,
        person_detection_absence_frames=absence_frames,
        person_detection_cooldown_seconds=cooldown_seconds,
    )


def test_motion_without_person_does_not_start_recording() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(starts, ends)

    watcher._handle_person_detection(None)
    watcher._handle_person_detection(None)

    assert not starts
    assert not watcher.is_motion_active
    assert watcher.state == MotionState.IDLE


def test_isolated_person_detection_does_not_start_recording() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(starts, ends, confirm_frames=2)

    # 1 single detection (e.g. laundry flapped or noise)
    watcher._handle_person_detection(PersonDetection(0.75))
    assert watcher.state == MotionState.CONFIRMING_ENTRY
    assert not watcher.is_motion_active
    assert not starts

    # Followed by negative detection -> cancels back to IDLE
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.IDLE
    assert not watcher.is_motion_active
    assert not starts


def test_two_consecutive_person_detections_start_once() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(starts, ends, confirm_frames=2)

    watcher._handle_person_detection(PersonDetection(0.80))
    assert not starts
    assert watcher.state == MotionState.CONFIRMING_ENTRY

    watcher._handle_person_detection(PersonDetection(0.85))
    assert starts == [True]
    assert watcher.is_motion_active
    assert watcher.state == MotionState.ACTIVE

    # Further positive detections keep it active without duplicate starts
    watcher._handle_person_detection(PersonDetection(0.90))
    assert starts == [True]
    assert watcher.is_motion_active
    assert watcher.state == MotionState.ACTIVE


def test_person_exit_transitions_to_cooldown_and_ends() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    # 2 to confirm, 3 absences to enter cooldown, 0.1s cooldown for fast test
    watcher = create_watcher(
        starts, ends, confirm_frames=2, absence_frames=3, cooldown_seconds=0.1
    )

    # Entry
    watcher._handle_person_detection(PersonDetection(0.80))
    watcher._handle_person_detection(PersonDetection(0.85))
    assert watcher.state == MotionState.ACTIVE
    assert watcher.is_motion_active

    # Person leaves: 1st and 2nd absences keep ACTIVE
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.ACTIVE
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.ACTIVE

    # 3rd absence confirms exit -> transitions to COOLDOWN
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.COOLDOWN
    # In cooldown, recording is still active to capture the departure
    assert watcher.is_motion_active
    assert not ends

    # Wait for cooldown to expire
    time.sleep(0.15)
    watcher._check_cooldown_expiry()

    assert watcher.state == MotionState.IDLE
    assert not watcher.is_motion_active
    assert starts == [True]
    assert ends == [True]


def test_isolated_detection_during_cooldown_does_not_cancel_exit() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(
        starts, ends, confirm_frames=2, absence_frames=2, cooldown_seconds=0.2
    )

    # Confirm entry
    watcher._handle_person_detection(PersonDetection(0.80))
    watcher._handle_person_detection(PersonDetection(0.85))
    assert watcher.state == MotionState.ACTIVE

    # Confirm exit
    watcher._handle_person_detection(None)
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.COOLDOWN

    # Isolated false positive during cooldown (e.g. wind blowing laundry)
    watcher._handle_person_detection(PersonDetection(0.55))
    assert watcher.state == MotionState.COOLDOWN  # still in cooldown!

    # Next frame is None
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.COOLDOWN

    # After cooldown expires, motion cleanly ends
    time.sleep(0.25)
    watcher._check_cooldown_expiry()

    assert watcher.state == MotionState.IDLE
    assert not watcher.is_motion_active
    assert ends == [True]


def test_confirmed_reentry_during_cooldown_resumes_active_recording() -> None:
    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(
        starts, ends, confirm_frames=2, absence_frames=2, cooldown_seconds=1.0
    )

    # Confirm entry
    watcher._handle_person_detection(PersonDetection(0.80))
    watcher._handle_person_detection(PersonDetection(0.85))
    assert watcher.state == MotionState.ACTIVE

    # Confirm exit -> enters cooldown
    watcher._handle_person_detection(None)
    watcher._handle_person_detection(None)
    assert watcher.state == MotionState.COOLDOWN

    # Person returns: 2 consecutive detections
    watcher._handle_person_detection(PersonDetection(0.82))
    assert watcher.state == MotionState.COOLDOWN
    watcher._handle_person_detection(PersonDetection(0.88))
    assert watcher.state == MotionState.ACTIVE  # Reentry confirmed!

    # Cooldown was cancelled, recording never stopped
    assert not ends
    assert watcher.is_motion_active


def test_motion_watcher_reconnects_after_consecutive_read_failures() -> None:
    from unittest.mock import MagicMock, patch
    import numpy as np

    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(starts, ends)

    # First capture: fails 15 times
    cap1 = MagicMock()
    cap1.isOpened.return_value = True
    cap1.read.side_effect = [(False, None)] * 15

    # Second capture: succeeds
    cap2 = MagicMock()
    cap2.isOpened.return_value = True
    dummy_frame = np.zeros((100, 100, 3), dtype=np.uint8)
    cap2.read.return_value = (True, dummy_frame)

    created = [cap1, cap2]
    watcher._create_capture = lambda: created.pop(0) if created else cap2

    sleep_calls = 0

    def mock_sleep(seconds: float) -> None:
        nonlocal sleep_calls
        sleep_calls += 1
        # Stop loop after second capture gets called
        if cap2.read.called:
            watcher._stop_event.set()

    with patch("time.sleep", side_effect=mock_sleep):
        watcher._run_loop()

    # Cap1 was released due to 15 failures
    assert cap1.release.call_count >= 1
    # Cap2 was created and read
    assert cap2.read.call_count >= 1


def test_motion_watcher_does_not_reconnect_if_read_recovers() -> None:
    from unittest.mock import MagicMock, patch
    import numpy as np

    starts: list[bool] = []
    ends: list[bool] = []
    watcher = create_watcher(starts, ends)

    dummy_frame = np.zeros((100, 100, 3), dtype=np.uint8)

    cap = MagicMock()
    cap.isOpened.return_value = True
    # 5 failures (< 15 threshold), then recovery with good frames
    cap.read.side_effect = [
        (False, None),
        (False, None),
        (False, None),
        (False, None),
        (False, None),
        (True, dummy_frame),
        (True, dummy_frame),
    ]

    create_count = 0

    def mock_create():
        nonlocal create_count
        create_count += 1
        return cap

    watcher._create_capture = mock_create

    def mock_sleep(seconds: float) -> None:
        if cap.read.call_count >= 6:
            watcher._stop_event.set()

    with patch("time.sleep", side_effect=mock_sleep):
        watcher._run_loop()

    # Capture was only created once at startup, never reconnected
    assert create_count == 1
    # Release only called once at the end of loop
    assert cap.release.call_count == 1


def test_motion_watcher_processes_frame_after_reconnect() -> None:
    from unittest.mock import MagicMock, patch
    import numpy as np

    starts: list[bool] = []
    ends: list[bool] = []
    detector_mock = MagicMock()
    # Detection returns PersonDetection with conf=0.9
    detector_mock.detect.return_value = PersonDetection(0.90)

    watcher = create_watcher(starts, ends, confirm_frames=2)
    watcher.person_detector = detector_mock

    cap1 = MagicMock()
    cap1.isOpened.return_value = True
    cap1.read.side_effect = [(False, None)] * 15

    cap2 = MagicMock()
    cap2.isOpened.return_value = True
    f1 = np.zeros((100, 100, 3), dtype=np.uint8)
    f2 = np.ones((100, 100, 3), dtype=np.uint8) * 255  # huge pixel difference
    cap2.read.side_effect = [
        (True, f1),
        (True, f2),
        (True, f1),
        (True, f2),
    ]

    created = [cap1, cap2]
    watcher._create_capture = lambda: created.pop(0) if created else cap2

    def mock_sleep(seconds: float) -> None:
        if len(starts) >= 1:
            watcher._stop_event.set()

    with patch("time.sleep", side_effect=mock_sleep):
        watcher._run_loop()

    # Verified: after reconnect, valid frames processed, person detected and recording started!
    assert starts == [True]
    assert watcher.is_motion_active