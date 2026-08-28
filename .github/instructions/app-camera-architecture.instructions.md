---
description: "Use when implementing or modifying the DIY camera system backend, Flutter client, API contracts, streaming pipeline, motion recording flow, or PTZ control. Enforces architecture and behavior from BLUEPRINT.md and spec.md."
name: "App Camera Architecture Rules"
applyTo: ["backend/**/*.py", "frontend/**/*.dart", "**/*api*.md", "**/*spec*.md"]
---
# App Camera Architecture Rules

- These are project preferences, not hard constraints. Follow them by default unless the task explicitly asks otherwise.
- Prefer a local-first system: LAN operation only, no cloud dependency unless explicitly requested.
- Prefer the 3-part architecture: IP camera (RTSP/ONVIF), PC server (NVR), Flutter Android client.
- Prefer API contract stability. For existing endpoints (`/status`, `/stream`, `/recordings`, `/recordings/{filename}`, `/ptz`), keep request/response shapes backward compatible unless asked to change them.
- Prefer motion-triggered recording over continuous recording.
- Prefer efficient FFmpeg paths (codec copy / avoid unnecessary re-encoding) unless a feature requires re-encode.
- Prefer resiliency for camera/network instability (retry/reconnect paths, clear error logs, safe fallback state).
- Prefer bounded storage with retention and cleanup logic when adding recording features.
- Prefer clear separation of concerns (streaming, motion detection, recording manager, PTZ controller, API layer).
- When behavior changes, prefer updating technical docs so BLUEPRINT/spec stay aligned with implementation.
- For security-sensitive additions (auth, remote access, external services), prefer explicit configuration gates.
