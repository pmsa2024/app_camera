from __future__ import annotations

import numpy as np
import pytest

from backend.person_detector import PersonDetection, _non_max_suppression, PersonDetector
from backend.settings import settings


def test_person_detection_dataclass() -> None:
    det = PersonDetection(confidence=0.85, box=(10.0, 20.0, 110.0, 220.0))
    assert det.is_person is True
    assert det.confidence == 0.85
    assert det.x1 == 10.0
    assert det.y1 == 20.0
    assert det.x2 == 110.0
    assert det.y2 == 220.0
    assert det.width == 100.0
    assert det.height == 200.0


def test_non_max_suppression() -> None:
    boxes = [
        [10.0, 10.0, 50.0, 50.0],
        [12.0, 12.0, 50.0, 50.0],  # Overlaps heavily with 0
        [100.0, 100.0, 150.0, 150.0],  # Distinct box
    ]
    scores = [0.80, 0.90, 0.70]
    kept = _non_max_suppression(boxes, scores, iou_threshold=0.45)
    # Box 1 (score 0.90) and Box 2 (score 0.70) should be kept, Box 0 suppressed
    assert 1 in kept
    assert 2 in kept
    assert 0 not in kept


def test_person_detector_loads_model_and_runs() -> None:
    detector = PersonDetector(
        model_path=settings.person_detection_model,
        confidence=0.50,
    )
    # Synthetic blank frame (2592x2304x3)
    blank = np.zeros((2592, 2304, 3), dtype=np.uint8)
    det = detector.detect(blank)
    assert det is None
