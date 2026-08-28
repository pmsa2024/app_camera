from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PersonDetection:
    confidence: float
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)

    @property
    def is_person(self) -> bool:
        return True

    @property
    def x1(self) -> float:
        return self.box[0]

    @property
    def y1(self) -> float:
        return self.box[1]

    @property
    def x2(self) -> float:
        return self.box[2]

    @property
    def y2(self) -> float:
        return self.box[3]

    @property
    def width(self) -> float:
        return max(0.0, self.box[2] - self.box[0])

    @property
    def height(self) -> float:
        return max(0.0, self.box[3] - self.box[1])


def _non_max_suppression(
    boxes: list[list[float]],
    scores: list[float],
    iou_threshold: float = 0.45,
) -> list[int]:
    if not boxes:
        return []
    order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
    kept: list[int] = []
    while order:
        current = order.pop(0)
        kept.append(current)
        remaining: list[int] = []
        x1, y1, x2, y2 = boxes[current]
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        for index in order:
            ix1, iy1, ix2, iy2 = boxes[index]
            intersection = max(0.0, min(x2, ix2) - max(x1, ix1)) * max(
                0.0, min(y2, iy2) - max(y1, iy1)
            )
            other_area = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            union = area + other_area - intersection
            if union <= 0.0 or intersection / union <= iou_threshold:
                remaining.append(index)
        order = remaining
    return kept


class PersonDetector:
    def __init__(
        self,
        model_path: str,
        confidence: float = 0.50,
        iou_threshold: float = 0.45,
        min_box_size: float = 8.0,
    ) -> None:
        configured_path = Path(model_path)
        self.model_path = (
            configured_path
            if configured_path.is_absolute()
            else Path(__file__).resolve().parent.parent / configured_path
        )
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"Person detection model not found: {self.model_path}"
            )
        self.confidence = float(confidence)
        self.iou_threshold = float(iou_threshold)
        self.min_box_size = float(min_box_size)
        self._session = ort.InferenceSession(
            str(self.model_path),
            providers=["CPUExecutionProvider"],
        )
        self._input = self._session.get_inputs()[0]
        logger.info(
            "PERSON_DETECTOR_INITIALIZED model=%s confidence=%.2f iou=%.2f min_size=%.1f providers=%s",
            self.model_path,
            self.confidence,
            self.iou_threshold,
            self.min_box_size,
            self._session.get_providers(),
        )

    def _prepare(self, frame: np.ndarray) -> tuple[np.ndarray, float, int, int]:
        height, width = frame.shape[:2]
        input_height = (
            self._input.shape[2] if isinstance(self._input.shape[2], int) else 640
        )
        input_width = (
            self._input.shape[3] if isinstance(self._input.shape[3], int) else 640
        )
        scale = min(input_width / width, input_height / height)
        resized_width = max(1, round(width * scale))
        resized_height = max(1, round(height * scale))
        resized = cv2.resize(frame, (resized_width, resized_height))
        pad_x = (input_width - resized_width) // 2
        pad_y = (input_height - resized_height) // 2
        canvas = np.full((input_height, input_width, 3), 114, dtype=np.uint8)
        canvas[pad_y : pad_y + resized_height, pad_x : pad_x + resized_width] = resized
        tensor = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
        return np.expand_dims(tensor, axis=0), scale, pad_x, pad_y

    def detect_all(self, frame: Any) -> list[PersonDetection]:
        if frame is None or not isinstance(frame, np.ndarray) or frame.size == 0:
            return []
        tensor, scale, pad_x, pad_y = self._prepare(frame)
        output = self._session.run(None, {self._input.name: tensor})[0]
        predictions = np.squeeze(output)
        if predictions.ndim != 2:
            raise RuntimeError(f"Unexpected YOLO output shape: {output.shape}")
        if predictions.shape[0] < predictions.shape[1]:
            predictions = predictions.T

        frame_height, frame_width = frame.shape[:2]
        raw_boxes: list[list[float]] = []
        raw_scores: list[float] = []

        for prediction in predictions:
            if prediction.shape[0] < 5:
                continue
            class_scores = prediction[4:]
            class_id = int(np.argmax(class_scores))
            score = float(class_scores[class_id])
            if class_id != 0 or score < self.confidence:
                continue

            cx, cy, w, h = prediction[:4]
            x1 = max(0.0, (float(cx - w / 2) - pad_x) / scale)
            y1 = max(0.0, (float(cy - h / 2) - pad_y) / scale)
            x2 = min(float(frame_width), (float(cx + w / 2) - pad_x) / scale)
            y2 = min(float(frame_height), (float(cy + h / 2) - pad_y) / scale)

            box_w = max(0.0, x2 - x1)
            box_h = max(0.0, y2 - y1)
            if box_w < self.min_box_size or box_h < self.min_box_size:
                continue

            raw_boxes.append([x1, y1, x2, y2])
            raw_scores.append(score)

        if not raw_boxes:
            return []

        kept_indices = _non_max_suppression(
            raw_boxes, raw_scores, self.iou_threshold
        )
        results: list[PersonDetection] = []
        for idx in kept_indices:
            box = raw_boxes[idx]
            results.append(
                PersonDetection(
                    confidence=raw_scores[idx],
                    box=(box[0], box[1], box[2], box[3]),
                )
            )
        # Sort by confidence descending
        results.sort(key=lambda d: d.confidence, reverse=True)
        return results

    def detect(self, frame: Any) -> PersonDetection | None:
        detections = self.detect_all(frame)
        if not detections:
            return None
        return detections[0]