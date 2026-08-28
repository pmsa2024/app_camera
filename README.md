# Sistema de Vigilancia DIY (Implementacao Inicial)

Implementacao inicial seguindo a ordem definida:

1. RTSP -> HLS (prioridade maxima)
2. Gravacao base via FFmpeg (sem OpenCV)
3. Flutter completo (Live, PTZ, Gravacoes, Definicoes)
4. OpenCV motion
5. PTZ ONVIF

## Estado atual

- Backend FastAPI com endpoints:
  - `GET /status`
  - `GET /stream`
  - `GET /stream-ready`
  - `GET /stream-diagnostics`
  - `GET /stream-profile`
  - `POST /stream-profile`
  - `GET /recordings`
  - `GET /recordings/{filename}`
  - `POST /recordings/start`
  - `POST /recordings/stop`
  - `POST /ptz`
  - `GET /motion/status`
  - `POST /motion/start`
  - `POST /motion/stop`
- Pipeline RTSP -> HLS real com FFmpeg e auto-restart.
- Health-check com auto-recuperacao e restart limpo do pipeline de stream.
- Backoff progressivo para evitar loop agressivo quando a camara esta indisponivel.
- Endpoint de diagnostico curto para recovery (`/stream-diagnostics`).
- Perfil de entrada RTSP com fallback automatico para modo compativel apos falhas repetidas sem segmentos.
- Pipeline de gravacao continua segmentada em MP4 com FFmpeg.
- Deteccao de movimento com OpenCV para acionar gravacao por evento.
- PTZ ONVIF real com modo continuous move + stop.
- App Flutter completa em `frontend/lib/main.dart`:
  - Live view
  - PTZ com press and hold (tap down move, tap up/cancel stop)
  - Lista de gravacoes real com player
  - Definicoes persistentes (IP/porta)
- Watchdog FFmpeg no arranque para limpar processos presos.
- Limpeza automatica de gravacoes por retenção em segundo plano.

## Estrutura

- `backend/main.py`: API e ciclo de vida
- `backend/streaming.py`: RTSP -> HLS
- `backend/recordings.py`: gravacao segmentada + listagem
- `backend/ptz.py`: ONVIF continuous move + stop
- `backend/watchdog.py`: limpeza de processos ffmpeg presos
- `frontend/lib/main.dart`: app Flutter com 4 ecras

## Como correr (quando Python estiver ativo no terminal)

### 1) Backend

```powershell
cd d:\app_camera
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

### 2) Validar stream

- API: `http://<PC_IP>:8000/stream`
- HLS: `http://<PC_IP>:8000/stream/stream.m3u8`

### 3) Validar gravacoes

- Pasta: `backend/recordings/YYYY-MM-DD/*.mp4`
- API: `GET /recordings`

### 4) Flutter

Em `frontend`, cria/projeta a app Flutter completa ou integra estes ficheiros base:

- `pubspec.yaml`
- `lib/main.dart`

Depois corre com:

```powershell
flutter pub get
flutter run
```

## Deploy Always-On (Windows + NSSM)

Foi adicionado suporte de servico Windows com NSSM.

Scripts:

- `scripts/windows/install-service.ps1`
- `scripts/windows/service-status.ps1`
- `scripts/windows/uninstall-service.ps1`
- `scripts/windows/install-cloudflare-tunnel.ps1`
- `scripts/windows/cloudflare-tunnel-status.ps1`
- `scripts/windows/download-cloudflared.ps1`

### Instalar servico

Podes correr diretamente; o script tenta elevar privilegios com UAC automaticamente:

```powershell
Set-Location d:\app_camera
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-service.ps1
```

Servico default: `AppCameraBackend`

Parametros uteis:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-service.ps1 -ServiceName AppCameraBackend -BindHost 0.0.0.0 -Port 8000 -ProjectRoot d:\app_camera
```

Defaults recomendados no servico NSSM:

- `STREAM_INPUT_PROFILE=compatible`
- `STREAM_FALLBACK_INPUT_PROFILE=compatible`
- `STREAM_NO_SEGMENTS_PROFILE_SWITCH_THRESHOLD=2`

Podes sobrescrever no install:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-service.ps1 -StreamInputProfile balanced -StreamFallbackInputProfile compatible -NoSegmentsProfileSwitchThreshold 3
```

### Ver estado e logs

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\service-status.ps1
```

### Remover servico

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\uninstall-service.ps1
```

Tambem usa elevacao automatica por UAC quando necessario.

## Acesso remoto (Cloudflare Tunnel)

Para acesso fora de casa sem abrir portas no router, recomenda-se Cloudflare Tunnel.

### Pre-requisitos

- Dominio ja gerido no Cloudflare (ex: `ruapc.uk`)
- Backend funcional localmente em `http://127.0.0.1:8000`
- `cloudflared` instalado no Windows

### Instalar tunnel como servico

Se ainda nao tens `cloudflared`, descarrega para a pasta do projeto:

```powershell
Set-Location d:\app_camera
powershell -ExecutionPolicy Bypass -File .\scripts\windows\download-cloudflared.ps1
```

Depois executa o setup do tunnel:

Script one-click:

```powershell
Set-Location d:\app_camera
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-cloudflare-tunnel.ps1 -TunnelName app-camera -Hostname camera.ruapc.uk -OriginUrl http://127.0.0.1:8000
```

Tambem podes usar o wrapper CMD:

```cmd
d:\app_camera\scripts\windows\install-cloudflare-tunnel.cmd -TunnelName app-camera -Hostname camera.ruapc.uk -OriginUrl http://127.0.0.1:8000
```

O script faz:

- login Cloudflare (se necessario)
- criacao do tunnel (se ainda nao existir)
- DNS route para o hostname publico
- geracao do `config.yml` em `%USERPROFILE%\.cloudflared`
- instalacao e arranque do servico `cloudflared`

### Modo simplificado com Tunnel Token (sem login no browser)

Se preferires, cria o Tunnel no dashboard Cloudflare e copia o **Tunnel Token**.

```powershell
Set-Location d:\app_camera
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-cloudflare-tunnel.ps1 -TunnelName app-camera -Hostname camera.ruapc.uk -OriginUrl http://127.0.0.1:8000 -TunnelToken "<COLOCA_AQUI_O_TOKEN>"
```

Neste modo, o script instala o servico com `cloudflared service install <token>` e evita o passo de login local.

### Ver estado do tunnel

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\cloudflare-tunnel-status.ps1 -Hostname camera.ruapc.uk
```

### URL final para a app

- Host: `camera.ruapc.uk`
- Porta: `443` (HTTPS)

Notas:

- O script aponta para `http://127.0.0.1:8000` por defeito. Mantem o backend estavel nessa porta para simplificar.
- Para producao, recomenda-se adicionar autenticacao (Cloudflare Access ou auth no backend).

## Notas

- Nesta fase nao ha autenticacao (LAN only).
- Modo estavel por defeito: `RECORDING_MODE=continuous`.
- Arranque por defeito: stream e gravacao continua ativos (`AUTO_START_RECORDING=true`).
- Limite de armazenamento por defeito: 16 GB (`RECORDINGS_MAX_GB=16`); ao atingir o limite, as gravacoes mais antigas sao removidas.
- A gravacao continua usa a URL HTTP HLS local do live para evitar uma segunda ligacao RTSP e bloqueios da playlist no Windows.
- As gravacoes sao convertidas para H.264 com keyframes regulares, para gerar MP4 independentes e compativeis com Windows e Android.
- Para gravar manualmente, use `Iniciar gravacao` no ecrã Live; os ficheiros aparecem em `backend/recordings/YYYY-MM-DD/`.
- Para ativar modo por movimento: `RECORDING_MODE=motion` (depende da camara suportar ligacoes RTSP simultaneas com boa estabilidade).
- Tuning de robustez:
  - `FFMPEG_WATCHDOG_ENABLED=true`
  - `STREAM_RETRY_DELAY_SECONDS=5`
  - `STREAM_RETRY_MAX_DELAY_SECONDS=90`
  - `STREAM_STALE_THRESHOLD_SECONDS=20`
  - `STREAM_STARTUP_GRACE_SECONDS=20`
  - `STREAM_NETWORK_PROBE_TIMEOUT_SECONDS=1.3`
  - `STREAM_RW_TIMEOUT_SECONDS=10`
  - `STREAM_INPUT_PROFILE=balanced` (`balanced` ou `compatible`)
  - `STREAM_FALLBACK_INPUT_PROFILE=compatible`
  - `STREAM_NO_SEGMENTS_PROFILE_SWITCH_THRESHOLD=3`
  - `RECORDING_RETRY_DELAY_SECONDS=3`
  - `RETENTION_CLEANUP_INTERVAL_SECONDS=60`
- Logs de recuperacao (curtos e acionaveis):
  - `FFMPEG_START`
  - `FFMPEG_STOP`
  - `RESTART_REASON`
  - `STREAM_PROFILE_SWITCH`
  - `FFMPEG_OPTION_DISABLED`
- Configuracao runtime do perfil de stream (sem reiniciar servico):
  - `GET /stream-profile`
  - `POST /stream-profile`
- Deploy Windows:
  - NSSM instalado via winget
  - servico com restart automatico e rotacao de logs
