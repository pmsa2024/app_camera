from __future__ import annotations

from typing import Any, Literal
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class PTZAction(str, Enum):
    up = "up"
    down = "down"
    left = "left"
    right = "right"
    zoom_in = "zoom_in"
    zoom_out = "zoom_out"
    stop = "stop"


class PTZRequest(BaseModel):
    action: PTZAction = Field(..., description="Acao PTZ a executar")


class StatusResponse(BaseModel):
    camera: str
    stream: str
    recording: str
    backoff_seconds: int
    ffmpeg_running: bool
    ffmpeg_last_error: str
    active_input_profile: str
    fallback_input_profile: str
    no_segments_restarts: int
    profile_switch_count: int
    recent_events: list[dict[str, Any]]


class StreamResponse(BaseModel):
    url: str


class StreamReadyResponse(BaseModel):
    ready: bool
    segment_age_seconds: float | None
    restart_count: int
    last_restart_reason: str


class StreamDiagnosticsResponse(StreamReadyResponse):
    backoff_seconds: int
    ffmpeg_running: bool
    ffmpeg_last_error: str
    active_input_profile: str
    fallback_input_profile: str
    no_segments_restarts: int
    profile_switch_count: int
    recent_events: list[dict[str, Any]]


class StreamProfileConfigRequest(BaseModel):
    input_profile: Literal["balanced", "compatible"] = Field(
        ..., description="Perfil de entrada RTSP: balanced ou compatible"
    )
    fallback_input_profile: Literal["balanced", "compatible"] = Field(
        ..., description="Perfil de fallback RTSP: balanced ou compatible"
    )
    no_segments_profile_switch_threshold: int = Field(..., ge=1, le=20)


class StreamProfileConfigResponse(BaseModel):
    input_profile: Literal["balanced", "compatible"]
    fallback_input_profile: Literal["balanced", "compatible"]
    no_segments_profile_switch_threshold: int


class CameraInfo(BaseModel):
    name: str
    width: int
    height: int


class RecordingItem(BaseModel):
    id: str
    filename: str
    videoUrl: str
    timestamp: datetime
    startTime: str
    endTime: str
    duration: float
    sizeBytes: int
    width: int
    height: int
    fps: float
    codec: str
    triggerType: str = "motion"
    layout: str = "vertical"
    content: str = "CAM1 + CAM2"
    camera1: CameraInfo | None = None
    camera2: CameraInfo | None = None


class StorageStatusResponse(BaseModel):
    usedBytes: int
    maxBytes: int
    usedGb: float
    maxGb: int
    usagePercent: float
    recordingsCount: int
    retentionDays: int
    autoPurge: bool


class PTZResponse(BaseModel):
    success: bool
    action: PTZAction
    message: str


class PTZPresetResponse(BaseModel):
    token: str
    name: str


class PTZPresetMoveResponse(BaseModel):
    success: bool
    token: str
    message: str


class RecordingControlResponse(BaseModel):
    success: bool
    recording: str
    message: str


class MotionStatusResponse(BaseModel):
    enabled: bool
    active: bool
    message: str
    state: str = "idle"
    person_detector_enabled: bool = False
    last_person_detection_at: str | None = None
    last_person_confidence: float | None = None
    consecutive_detections: int = 0
    consecutive_absences: int = 0
    last_detection_attempt_at: str | None = None
    last_detection_result: bool | None = None
    last_detection_error: str | None = None
    pixel_motion_last: bool = False
    detection_interval_seconds: float = 1.0


class MotionConfigResponse(BaseModel):
    sensitivity_threshold: int
    min_motion_area: int
    recording_duration: int


class MotionConfigRequest(BaseModel):
    sensitivity_threshold: int = Field(..., ge=1, le=255)
    min_motion_area: int = Field(..., ge=10)
    recording_duration: int = Field(..., ge=1, le=1200)


class PushKeys(BaseModel):
    p256dh: str
    auth: str


class PushSubscriptionRequest(BaseModel):
    endpoint: str
    keys: PushKeys


class PushUnsubscribeRequest(BaseModel):
    endpoint: str | None = None
    id: str | None = None


class NotificationStatusResponse(BaseModel):
    enabled: bool
    subscribed: bool = False
    permissionRequired: bool = False
    subscriptions: int
    deviceCount: int = 0
    vapidPublicKey: str | None = None


class NotificationSettingsRequest(BaseModel):
    enabled: bool


class NotificationSettingsResponse(BaseModel):
    enabled: bool
    message: str


class NotificationTestResponse(BaseModel):
    success: bool
    sent: int
    failed: int
    message: str
