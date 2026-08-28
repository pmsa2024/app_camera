from __future__ import annotations

import argparse
import os
import time
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort


MODEL_URL = "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n.onnx"
DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "models" / "yolo11n.onnx"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test YOLO person detection on an RTSP stream with ONNX Runtime.")
    parser.add_argument("--rtsp", default=os.getenv("CAMERA_RTSP_URL", "rtsp://perf:et6wh6@192.168.1.10:554/11"))
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--confidence", type=float, default=0.50)
    parser.add_argument("--iou", type=float, default=0.45)
    parser.add_argument("--interval", type=float, default=0.50, help="Seconds between ONNX inferences.")
    parser.add_argument("--image", type=Path, help="Save one annotated JPEG after the first person detection.")
    return parser.parse_args()


def ensure_model(model_path: Path) -> None:
    if model_path.exists():
        return
    model_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading official Ultralytics model to {model_path}: {MODEL_URL}")
    urllib.request.urlretrieve(MODEL_URL, model_path)


def letterbox(frame: np.ndarray, size: int) -> tuple[np.ndarray, float, int, int]:
    height, width = frame.shape[:2]
    scale = min(size / width, size / height)
    resized_width = max(1, round(width * scale))
    resized_height = max(1, round(height * scale))
    resized = cv2.resize(frame, (resized_width, resized_height), interpolation=cv2.INTER_LINEAR)
    pad_x = (size - resized_width) // 2
    pad_y = (size - resized_height) // 2
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[pad_y : pad_y + resized_height, pad_x : pad_x + resized_width] = resized
    return canvas, scale, pad_x, pad_y


def non_max_suppression(boxes: list[list[float]], scores: list[float], iou_threshold: float) -> list[int]:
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
            intersection = max(0.0, min(x2, ix2) - max(x1, ix1)) * max(0.0, min(y2, iy2) - max(y1, iy1))
            other_area = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            union = area + other_area - intersection
            if union == 0.0 or intersection / union <= iou_threshold:
                remaining.append(index)
        order = remaining
    return kept


def detect_person(
    session: ort.InferenceSession,
    frame: np.ndarray,
    confidence_threshold: float,
    iou_threshold: float,
) -> tuple[list[tuple[list[float], float]], np.ndarray]:
    input_meta = session.get_inputs()[0]
    input_shape = input_meta.shape
    input_size = int(input_shape[2]) if isinstance(input_shape[2], int) else 640
    prepared, scale, pad_x, pad_y = letterbox(frame, input_size)
    tensor = prepared[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
    tensor = np.expand_dims(tensor, axis=0)
    output = session.run(None, {input_meta.name: tensor})[0]
    predictions = np.squeeze(output)
    if predictions.ndim != 2:
        raise RuntimeError(f"Unexpected YOLO output shape: {output.shape}")
    if predictions.shape[0] < predictions.shape[1]:
        predictions = predictions.T

    boxes: list[list[float]] = []
    scores: list[float] = []
    for prediction in predictions:
        if prediction.shape[0] < 5:
            continue
        class_scores = prediction[4:]
        class_id = int(np.argmax(class_scores))
        score = float(class_scores[class_id])
        if class_id != 0 or score < confidence_threshold:
            continue
        center_x, center_y, width, height = prediction[:4]
        x1 = (float(center_x - width / 2) - pad_x) / scale
        y1 = (float(center_y - height / 2) - pad_y) / scale
        x2 = (float(center_x + width / 2) - pad_x) / scale
        y2 = (float(center_y + height / 2) - pad_y) / scale
        frame_height, frame_width = frame.shape[:2]
        boxes.append([max(0.0, x1), max(0.0, y1), min(float(frame_width), x2), min(float(frame_height), y2)])
        scores.append(score)

    kept = non_max_suppression(boxes, scores, iou_threshold)
    detections = [(boxes[index], scores[index]) for index in kept]
    annotated = frame.copy()
    for (x1, y1, x2, y2), score in detections:
        cv2.rectangle(annotated, (int(x1), int(y1)), (int(x2), int(y2)), (0, 220, 0), 2)
        cv2.putText(annotated, f"person {score:.2f}", (int(x1), max(20, int(y1) - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 220, 0), 2)
    return detections, annotated


def main() -> int:
    args = parse_args()
    if not 0.0 < args.confidence <= 1.0:
        raise SystemExit("--confidence must be between 0 and 1")
    if args.duration <= 0 or args.interval < 0:
        raise SystemExit("--duration must be positive and --interval cannot be negative")
    if "CPUExecutionProvider" not in ort.get_available_providers():
        raise SystemExit("CPUExecutionProvider is not available in this ONNX Runtime installation")

    ensure_model(args.model)
    session = ort.InferenceSession(str(args.model), providers=["CPUExecutionProvider"])
    print(f"model={args.model}")
    print(f"providers={session.get_providers()}")
    print(f"rtsp={args.rtsp}")

    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
    capture = cv2.VideoCapture(args.rtsp, cv2.CAP_FFMPEG)
    if not capture.isOpened():
        print("ERROR: unable to open RTSP stream")
        return 1

    started = time.monotonic()
    last_inference = 0.0
    frames = 0
    inferences = 0
    last_report = 0.0
    last_count = 0
    last_confidences: list[float] = []
    image_saved = False
    try:
        while time.monotonic() - started < args.duration:
            ok, frame = capture.read()
            if not ok or frame is None:
                print(f"{time.strftime('%H:%M:%S')} frame_read_error")
                time.sleep(0.2)
                continue
            frames += 1
            now = time.monotonic()
            if now - last_inference >= args.interval:
                detections, annotated = detect_person(session, frame, args.confidence, args.iou)
                last_inference = now
                inferences += 1
                last_count = len(detections)
                last_confidences = [score for _, score in detections]
                if args.image and detections and not image_saved:
                    args.image.parent.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(args.image), annotated)
                    print(f"{time.strftime('%H:%M:%S')} saved_image={args.image}")
                    image_saved = True

            if now - last_report >= 1.0:
                elapsed = max(now - started, 0.001)
                fps = frames / elapsed
                confidence_text = ",".join(f"{value:.2f}" for value in last_confidences) or "-"
                print(f"{time.strftime('%H:%M:%S')} persons={last_count} confidence=[{confidence_text}] fps={fps:.2f}")
                last_report = now
    finally:
        capture.release()

    elapsed = max(time.monotonic() - started, 0.001)
    print(f"finished frames={frames} inferences={inferences} fps={frames / elapsed:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
