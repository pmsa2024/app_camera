from __future__ import annotations

import os
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.models import (
    CameraInfo,
    MotionConfigRequest,
    MotionConfigResponse,
    MotionStatusResponse,
    NotificationSettingsRequest,
    NotificationSettingsResponse,
    NotificationStatusResponse,
    NotificationTestResponse,
    PTZRequest,
    PTZResponse,
    PTZPresetMoveResponse,
    PTZPresetResponse,
    PushSubscriptionRequest,
    PushUnsubscribeRequest,
    RecordingControlResponse,
    RecordingItem,
    StorageStatusResponse,
    StreamDiagnosticsResponse,
    StreamProfileConfigRequest,
    StreamProfileConfigResponse,
    StatusResponse,
    StreamReadyResponse,
    StreamResponse,
)
from backend.motion import MotionWatcher
from backend.notifications import NotificationService
from backend.person_detector import PersonDetector
from backend.ptz import PTZController
from backend.recordings import ContinuousRecordingPipeline, RecordingManager, RetentionCleaner
from backend.settings import settings
from backend.streaming import StreamHandler
from backend.watchdog import kill_ffmpeg_processes

app = FastAPI(title="DIY Camera NVR API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

@app.middleware("http")
async def disable_hls_cache(request: Request, call_next):
    if request.url.path.startswith("/stream/"):
        request.scope["headers"] = [
            (k, v)
            for (k, v) in request.scope.get("headers", [])
            if k not in (b"if-none-match", b"if-modified-since")
        ]

    response = await call_next(request)

    if request.url.path.startswith("/stream/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        if "etag" in response.headers:
            del response.headers["etag"]
        if "last-modified" in response.headers:
            del response.headers["last-modified"]

    return response

recording_manager = RecordingManager(
    settings.recordings_root,
    settings.retention_days,
    max_storage_bytes=settings.recordings_max_gb * 1024**3,
    ffprobe_binary=settings.ffprobe_binary,
)
stream_handler = StreamHandler(
    stream_root=settings.stream_root,
    rtsp_url=settings.camera_rtsp_url,
    ffmpeg_binary=settings.ffmpeg_binary,
    hls_time_seconds=settings.hls_time_seconds,
    hls_list_size=settings.hls_list_size,
    retry_delay_seconds=settings.stream_retry_delay_seconds,
    retry_max_delay_seconds=settings.stream_retry_max_delay_seconds,
    stale_threshold_seconds=settings.stream_stale_threshold_seconds,
    startup_grace_seconds=settings.stream_startup_grace_seconds,
    network_probe_timeout_seconds=settings.stream_network_probe_timeout_seconds,
    rw_timeout_seconds=settings.stream_rw_timeout_seconds,
    input_profile=settings.stream_input_profile,
    fallback_input_profile=settings.stream_fallback_input_profile,
    no_segments_profile_switch_threshold=settings.stream_no_segments_profile_switch_threshold,
)
recording_pipeline = ContinuousRecordingPipeline(
    rtsp_url=settings.camera_rtsp_url,
    recordings_root=settings.recordings_root,
    ffmpeg_binary=settings.ffmpeg_binary,
    segment_seconds=settings.recording_segment_seconds,
    retry_delay_seconds=settings.recording_retry_delay_seconds,
    input_url=f"http://127.0.0.1:{settings.port}/stream/recording/stream.m3u8",
    input_ready=lambda: stream_handler.is_ready,
)
stream_handler.before_restart = recording_pipeline.stop
stream_handler.after_restart = (
    recording_pipeline.start
    if settings.recording_mode != "motion"
    else None
)
retention_cleaner = RetentionCleaner(
    manager=recording_manager,
    interval_seconds=settings.retention_cleanup_interval_seconds,
)
ptz_controller = PTZController(
    host=settings.camera_onvif_host,
    port=settings.camera_onvif_port,
    username=settings.camera_onvif_user,
    password=settings.camera_onvif_password,
)


notification_service = NotificationService(
    data_path=settings.notifications_data_path,
    vapid_private_key=settings.vapid_private_key,
    vapid_public_key=settings.vapid_public_key,
    vapid_subject=settings.vapid_subject,
    enabled=settings.notifications_enabled,
)


def _on_motion_start() -> None:
    recording_pipeline.start()
    notification_service.send_motion_alert()


def _on_motion_end() -> None:
    recording_pipeline.stop()


motion_watcher = MotionWatcher(
    rtsp_url=settings.camera_rtsp_url,
    sensitivity_threshold=settings.motion_sensitivity_threshold,
    min_motion_area=settings.motion_min_area,
    recording_duration=settings.motion_recording_duration,
    on_motion_start=_on_motion_start,
    on_motion_end=_on_motion_end,
    person_detector=(
        PersonDetector(
            model_path=settings.person_detection_model,
            confidence=settings.person_detection_confidence,
            iou_threshold=settings.person_detection_iou_threshold,
            min_box_size=settings.person_detection_min_box_size,
        )
        if settings.person_detection_enabled
        else None
    ),
    person_detection_interval_seconds=settings.person_detection_interval_seconds,
    person_detection_confirm_frames=settings.person_detection_confirm_frames,
    person_detection_absence_frames=settings.person_detection_absence_frames,
    person_detection_cooldown_seconds=settings.person_detection_cooldown_seconds,
)

recording_control_lock = threading.Lock()


@app.on_event("startup")
def on_startup() -> None:
    if settings.ffmpeg_watchdog_enabled:
        kill_ffmpeg_processes(exclude_pids=[os.getpid()])

    stream_handler.start()
    if settings.recording_mode == "motion" and settings.motion_enabled:
        motion_watcher.start()
    elif settings.auto_start_recording:
        recording_pipeline.start()
    recording_manager.cleanup_old_files()
    retention_cleaner.start()


@app.on_event("shutdown")
def on_shutdown() -> None:
    retention_cleaner.stop()
    motion_watcher.stop()
    stream_handler.stop()
    recording_pipeline.stop()


app.mount("/stream", StaticFiles(directory=settings.stream_root), name="stream")


@app.get("/status", response_model=StatusResponse)
def get_status() -> StatusResponse:
    camera_status = "online" if stream_handler.is_active else "offline"
    stream_status = "active" if stream_handler.is_ready else "warming"
    if not stream_handler.is_ready and stream_handler.last_restart_reason == "camera_unreachable":
        stream_status = "offline"
    recording_status = "recording" if recording_pipeline.is_active else "idle"
    if settings.recording_mode == "motion" and motion_watcher.is_motion_active:
        recording_status = "motion_recording"
    diagnostics = stream_handler.diagnostics()
    return StatusResponse(
        camera=camera_status,
        stream=stream_status,
        recording=recording_status,
        backoff_seconds=int(diagnostics["backoff_seconds"]),
        ffmpeg_running=bool(diagnostics["ffmpeg_running"]),
        ffmpeg_last_error=str(diagnostics["ffmpeg_last_error"]),
        active_input_profile=str(diagnostics["active_input_profile"]),
        fallback_input_profile=str(diagnostics["fallback_input_profile"]),
        no_segments_restarts=int(diagnostics["no_segments_restarts"]),
        profile_switch_count=int(diagnostics["profile_switch_count"]),
        recent_events=list(diagnostics["recent_events"]),
    )


@app.get("/stream", response_model=StreamResponse)
def get_stream() -> StreamResponse:
    return StreamResponse(url=stream_handler.stream_url)


@app.get("/stream-ready", response_model=StreamReadyResponse)
def get_stream_ready() -> StreamReadyResponse:
    state = stream_handler.ready_state()
    return StreamReadyResponse(
        ready=bool(state["ready"]),
        segment_age_seconds=state["segment_age_seconds"],
        restart_count=int(state["restart_count"]),
        last_restart_reason=str(state["last_restart_reason"]),
    )


@app.get("/stream-diagnostics", response_model=StreamDiagnosticsResponse)
def get_stream_diagnostics() -> StreamDiagnosticsResponse:
    state = stream_handler.diagnostics()
    return StreamDiagnosticsResponse(
        ready=bool(state["ready"]),
        segment_age_seconds=state["segment_age_seconds"],
        restart_count=int(state["restart_count"]),
        last_restart_reason=str(state["last_restart_reason"]),
        backoff_seconds=int(state["backoff_seconds"]),
        ffmpeg_running=bool(state["ffmpeg_running"]),
        ffmpeg_last_error=str(state["ffmpeg_last_error"]),
        active_input_profile=str(state["active_input_profile"]),
        fallback_input_profile=str(state["fallback_input_profile"]),
        no_segments_restarts=int(state["no_segments_restarts"]),
        profile_switch_count=int(state["profile_switch_count"]),
        recent_events=list(state["recent_events"]),
    )


@app.get("/stream-profile", response_model=StreamProfileConfigResponse)
def get_stream_profile() -> StreamProfileConfigResponse:
    profile = stream_handler.profile_config()
    return StreamProfileConfigResponse(
        input_profile=str(profile["input_profile"]),
        fallback_input_profile=str(profile["fallback_input_profile"]),
        no_segments_profile_switch_threshold=int(profile["no_segments_profile_switch_threshold"]),
    )


@app.post("/stream-profile", response_model=StreamProfileConfigResponse)
def set_stream_profile(payload: StreamProfileConfigRequest) -> StreamProfileConfigResponse:
    profile = stream_handler.update_profile_config(
        input_profile=payload.input_profile,
        fallback_input_profile=payload.fallback_input_profile,
        no_segments_profile_switch_threshold=payload.no_segments_profile_switch_threshold,
    )
    return StreamProfileConfigResponse(
        input_profile=str(profile["input_profile"]),
        fallback_input_profile=str(profile["fallback_input_profile"]),
        no_segments_profile_switch_threshold=int(profile["no_segments_profile_switch_threshold"]),
    )


@app.get("/recordings", response_model=list[RecordingItem])
def list_recordings() -> list[RecordingItem]:
    recordings = recording_manager.list_recordings()
    return [
        RecordingItem(
            id=item.id,
            filename=item.filename,
            videoUrl=f"/recordings/{item.filename}",
            timestamp=item.timestamp,
            startTime=item.start_time,
            endTime=item.end_time,
            duration=item.duration,
            sizeBytes=item.size_bytes,
            width=item.width,
            height=item.height,
            fps=item.fps,
            codec=item.codec,
            triggerType=item.trigger_type,
            layout="vertical",
            content="CAM1 + CAM2",
            camera1=CameraInfo(
                name="CAM1",
                width=item.width,
                height=item.height // 2,
            ),
            camera2=CameraInfo(
                name="CAM2",
                width=item.width,
                height=item.height // 2,
            ),
        )
        for item in recordings
    ]


@app.get("/recordings/storage", response_model=StorageStatusResponse)
def get_recordings_storage() -> StorageStatusResponse:
    status = recording_manager.get_storage_status()
    return StorageStatusResponse(**status)


@app.get("/recordings/{filename}")
def get_recording(filename: str) -> FileResponse:
    path = recording_manager.resolve_by_name(filename)
    if path is None:
        raise HTTPException(status_code=404, detail="Gravacao nao encontrada")
    return FileResponse(path=Path(path), filename=filename, media_type="video/mp4")


@app.post("/ptz", response_model=PTZResponse)
def ptz_command(payload: PTZRequest) -> PTZResponse:
    msg = ptz_controller.execute(payload.action)
    return PTZResponse(
        success=not msg.lower().startswith("falha"),
        action=payload.action,
        message=msg,
    )


@app.get("/ptz/presets", response_model=list[PTZPresetResponse])
def list_ptz_presets() -> list[PTZPresetResponse]:
    return [PTZPresetResponse(**preset) for preset in ptz_controller.get_presets()]


@app.post("/ptz/preset/{preset_token}", response_model=PTZPresetMoveResponse)
def goto_ptz_preset(preset_token: str) -> PTZPresetMoveResponse:
    message = ptz_controller.goto_preset(preset_token)
    return PTZPresetMoveResponse(
        success=not message.lower().startswith("falha"),
        token=preset_token,
        message=message,
    )


@app.post("/recordings/start", response_model=RecordingControlResponse)
def start_recording() -> RecordingControlResponse:
    with recording_control_lock:
        recording_pipeline.start()
    return RecordingControlResponse(
        success=True,
        recording="recording" if recording_pipeline.is_active else "idle",
        message="Pipeline de gravacao iniciada",
    )


@app.post("/recordings/stop", response_model=RecordingControlResponse)
def stop_recording() -> RecordingControlResponse:
    with recording_control_lock:
        recording_pipeline.stop()
    return RecordingControlResponse(
        success=True,
        recording="recording" if recording_pipeline.is_active else "idle",
        message="Pipeline de gravacao parada",
    )


@app.get("/motion/status", response_model=MotionStatusResponse)
def motion_status() -> MotionStatusResponse:
    diag = motion_watcher.get_diagnostics()
    return MotionStatusResponse(
        enabled=settings.motion_enabled,
        active=motion_watcher.is_motion_active,
        message="Motor de deteccao ativo" if settings.motion_enabled else "Motor de deteccao desativado",
        **diag,
    )


@app.post("/motion/start", response_model=MotionStatusResponse)
def motion_start() -> MotionStatusResponse:
    with recording_control_lock:
        recording_pipeline.stop()
        motion_watcher.start()
    diag = motion_watcher.get_diagnostics()
    return MotionStatusResponse(
        enabled=True,
        active=motion_watcher.is_motion_active,
        message="Deteccao de movimento iniciada",
        **diag,
    )


@app.post("/motion/stop", response_model=MotionStatusResponse)
def motion_stop() -> MotionStatusResponse:
    with recording_control_lock:
        motion_watcher.stop()
        if settings.auto_start_recording:
            recording_pipeline.start()
    diag = motion_watcher.get_diagnostics()
    return MotionStatusResponse(
        enabled=False,
        active=False,
        message="Deteccao de movimento parada",
        **diag,
    )


@app.get("/motion/config", response_model=MotionConfigResponse)
def motion_get_config() -> MotionConfigResponse:
    sensitivity, min_area, duration = motion_watcher.get_config()
    return MotionConfigResponse(
        sensitivity_threshold=sensitivity,
        min_motion_area=min_area,
        recording_duration=duration,
    )


@app.post("/motion/config", response_model=MotionConfigResponse)
def motion_set_config(payload: MotionConfigRequest) -> MotionConfigResponse:
    motion_watcher.update_config(
        sensitivity_threshold=payload.sensitivity_threshold,
        min_motion_area=payload.min_motion_area,
        recording_duration=payload.recording_duration,
    )
    return MotionConfigResponse(
        sensitivity_threshold=payload.sensitivity_threshold,
        min_motion_area=payload.min_motion_area,
        recording_duration=payload.recording_duration,
    )


@app.get("/notifications/status", response_model=NotificationStatusResponse)
def notifications_status() -> NotificationStatusResponse:
    return NotificationStatusResponse(**notification_service.get_status())


@app.post("/notifications/subscribe")
def notifications_subscribe(payload: PushSubscriptionRequest) -> dict:
    sub = notification_service.subscribe(
        endpoint=payload.endpoint,
        p256dh=payload.keys.p256dh,
        auth=payload.keys.auth,
    )
    return {"success": True, "subscription": sub}


@app.post("/notifications/unsubscribe")
def notifications_unsubscribe(payload: PushUnsubscribeRequest) -> dict:
    removed = notification_service.unsubscribe(
        endpoint=payload.endpoint,
        sub_id=payload.id,
    )
    return {"success": removed}


@app.post("/notifications/settings", response_model=NotificationSettingsResponse)
def notifications_settings(
    payload: NotificationSettingsRequest,
) -> NotificationSettingsResponse:
    notification_service.set_enabled(payload.enabled)
    return NotificationSettingsResponse(
        enabled=payload.enabled,
        message="Notificacoes ativadas" if payload.enabled else "Notificacoes desativadas",
    )


@app.post("/notifications/test", response_model=NotificationTestResponse)
def notifications_test() -> NotificationTestResponse:
    result = notification_service.send_test_alert()
    sent = result.get("sent", 0)
    failed = result.get("failed", 0)
    status = result.get("status", "")
    if status == "disabled":
        msg = "Notificacoes estao desativadas globalmente"
        success = False
    elif status == "no_vapid_key":
        msg = "Chave privada VAPID nao configurada no backend"
        success = False
    elif status == "no_subscriptions":
        msg = "Nenhum dispositivo subscrito"
        success = True
    else:
        msg = f"Notificacao de teste enviada: {sent} sucesso(s), {failed} falha(s)"
        success = sent > 0

    return NotificationTestResponse(
        success=success,
        sent=sent,
        failed=failed,
        message=msg,
    )

