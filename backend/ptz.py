from __future__ import annotations

from dataclasses import dataclass

from backend.models import PTZAction

try:
    from onvif import ONVIFCamera
except Exception:  # pragma: no cover
    ONVIFCamera = None


@dataclass
class _PTZConnection:
    camera: object
    media: object
    ptz: object
    profile_token: str


class PTZController:
    zoom_velocity = 0.5

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password

        self._last_action: PTZAction = PTZAction.stop
        self._is_moving = False
        self._connection: _PTZConnection | None = None

    def _connect(self) -> _PTZConnection:
        if ONVIFCamera is None:
            raise RuntimeError("Biblioteca ONVIF nao instalada")

        if self._connection is not None:
            return self._connection

        camera = ONVIFCamera(self.host, self.port, self.username, self.password)
        media = camera.create_media_service()
        ptz = camera.create_ptz_service()
        profiles = media.GetProfiles()
        if not profiles:
            raise RuntimeError("Camera ONVIF sem perfis de media")

        profile_token = profiles[0].token
        self._connection = _PTZConnection(
            camera=camera,
            media=media,
            ptz=ptz,
            profile_token=profile_token,
        )
        return self._connection

    def _velocity_for_action(self, action: PTZAction) -> dict[str, dict[str, float]]:
        if action == PTZAction.up:
            return {"PanTilt": {"x": 0.0, "y": 0.6}}
        if action == PTZAction.down:
            return {"PanTilt": {"x": 0.0, "y": -0.6}}
        if action == PTZAction.left:
            return {"PanTilt": {"x": -0.6, "y": 0.0}}
        if action == PTZAction.right:
            return {"PanTilt": {"x": 0.6, "y": 0.0}}
        if action == PTZAction.zoom_in:
            return {
                "PanTilt": {"x": 0.0, "y": 0.0},
                "Zoom": {
                    "x": self.zoom_velocity,
                    "space": "http://www.onvif.org/ver10/tptz/ZoomSpaces/VelocityGenericSpace",
                },
            }
        if action == PTZAction.zoom_out:
            return {
                "PanTilt": {"x": 0.0, "y": 0.0},
                "Zoom": {
                    "x": -self.zoom_velocity,
                    "space": "http://www.onvif.org/ver10/tptz/ZoomSpaces/VelocityGenericSpace",
                },
            }
        return {"PanTilt": {"x": 0.0, "y": 0.0}}

    @property
    def last_action(self) -> PTZAction:
        return self._last_action

    @property
    def is_moving(self) -> bool:
        return self._is_moving

    def execute(self, action: PTZAction) -> str:
        self._last_action = action
        try:
            connection = self._connect()
            if action == PTZAction.stop:
                connection.ptz.Stop(
                    {
                        "ProfileToken": connection.profile_token,
                        "PanTilt": True,
                        "Zoom": True,
                    }
                )
                self._is_moving = False
                return "Movimento PTZ parado"

            connection.ptz.ContinuousMove(
                {
                    "ProfileToken": connection.profile_token,
                    "Velocity": self._velocity_for_action(action),
                }
            )
            self._is_moving = True
            return f"Movimento PTZ continuo iniciado: {action.value}"
        except Exception as exc:
            self._is_moving = False
            return f"Falha no PTZ ONVIF: {exc}"

    def get_presets(self) -> list[dict[str, str]]:
        connection = self._connect()
        presets = connection.ptz.GetPresets({"ProfileToken": connection.profile_token})
        return [
            {
                "token": str(preset.token),
                "name": str(getattr(preset, "Name", preset.token)),
            }
            for preset in presets
        ]

    def goto_preset(self, preset_token: str) -> str:
        self._last_action = PTZAction.stop
        try:
            connection = self._connect()
            connection.ptz.GotoPreset(
                {
                    "ProfileToken": connection.profile_token,
                    "PresetToken": preset_token,
                }
            )
            self._is_moving = True
            return f"Movimento para preset iniciado: {preset_token}"
        except Exception as exc:
            self._is_moving = False
            return f"Falha no preset ONVIF: {exc}"
