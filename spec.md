# 📄 SPEC — Sistema de Vigilância DIY (PC + App Android)

## 🧾 1. Visão Geral

Sistema de videovigilância composto por:
- Servidor local (PC) responsável por ingestão, processamento e armazenamento
- Aplicação cliente (Android - Flutter) para visualização e controlo

O sistema deve operar exclusivamente em rede local (LAN), sem dependência de serviços cloud.

---

## 🎯 2. Requisitos Funcionais

### 2.1 Live View
- Visualização de stream em tempo real
- Acesso via aplicação Android
- Formato: HLS (HTTP Live Streaming)

---

### 2.2 Gravação por Movimento
- Deteção automática de movimento
- Gravação apenas durante eventos
- Configuração de duração mínima de gravação
- Pré-buffer opcional (futuro)

---

### 2.3 Gestão de Gravações
- Listagem de gravações por data
- Reprodução remota
- Download opcional

---

### 2.4 Controlo PTZ
- Movimento:
  - cima / baixo / esquerda / direita
- Parar movimento
- Zoom (opcional)

---

### 2.5 Estado do Sistema
- Estado da câmara (online/offline)
- Estado do stream
- Estado do servidor

---

## ⚙️ 3. Requisitos Não Funcionais

### 3.1 Performance
- Latência de live view ≤ 5s (HLS)
- CPU usage moderado (sem re-encoding sempre que possível)

---

### 3.2 Fiabilidade
- Reconexão automática ao stream RTSP
- Continuidade de serviço após falha de rede

---

### 3.3 Armazenamento
- Sistema de retenção (ex: 7 dias)
- Limpeza automática de ficheiros antigos

---

### 3.4 Segurança
- Acesso apenas via rede local
- Possibilidade de autenticação futura (token)

---

## 🧱 4. Arquitetura Técnica

### 4.1 Componentes

#### Câmara
- Protocolo: RTSP (stream)
- Protocolo: ONVIF (controlo)

---

#### Servidor (PC)

Módulos:
- Stream Handler
- Motion Detection Engine
- Recording Manager
- API Server
- PTZ Controller

---

#### Cliente (App Flutter)

Módulos:
- Video Player
- PTZ Controller UI
- Recordings Viewer
- Settings

---

## 🔌 5. Interfaces

### 5.1 RTSP Input
Formato:
rtsp://<user>:<password>@<ip>:<port>/<stream>

---

### 5.2 HLS Output
Formato:
http://<server_ip>:8000/stream/stream.m3u8

---

## 🌐 6. API REST

### 6.1 GET /status

#### Response:
```json id="m1xzop"
{
  "camera": "online",
  "stream": "active",
  "recording": "idle"
}
6.2 GET /stream
Response:
{
  "url": "/stream/stream.m3u8"
}
6.3 GET /recordings
Response:
[
  {
    "filename": "2026-05-03_10-30-00.mp4",
    "timestamp": "2026-05-03T10:30:00"
  }
]
6.4 GET /recordings/{filename}
Stream ou download do ficheiro
6.5 POST /ptz
Request:
{
  "action": "left"
}
Actions suportadas:
up
down
left
right
stop
🎥 7. Pipeline de Vídeo
7.1 Streaming

RTSP → FFmpeg → HLS

Sem re-encoding:

codec copy (H264)
7.2 Gravação

RTSP → FFmpeg → Segmentação MP4

Parâmetros:

segment_time: 300s (configurável)
7.3 Deteção de Movimento

Algoritmo:

Frame differencing
Conversão para grayscale
Threshold binário
Área mínima de movimento
🧠 8. Lógica de Movimento
Estados:
Idle
Motion Detected
Recording
Transições:

Idle → Motion Detected
Motion Detected → Recording
Recording → Idle (timeout)

Parâmetros:
sensitivity_threshold
min_motion_area
recording_duration
📁 9. Estrutura de Ficheiros
/project
  /backend
    main.py
    motion.py
    ptz.py
    stream.py
  /recordings
    /YYYY-MM-DD
  /frontend (flutter)
📱 10. App Flutter
10.1 Dependências
video_player
http
10.2 Screens
Live Screen
Video player (HLS)
Estado da ligação
PTZ Screen
Botões direcionais
Recordings Screen
Lista de vídeos
Player
Settings Screen
IP do servidor
🔄 11. Gestão de Erros
RTSP disconnect → retry automático
API offline → retry + feedback UI
falha gravação → log
🧪 12. Testes
Unitários
deteção de movimento
API endpoints
Integração
RTSP → HLS
App → API
🚀 13. Deploy
Backend
correr como serviço (Windows/Linux)
auto-start
App
APK local (instalação manual)
🔮 14. Extensões Futuras
Multi-câmara
Notificações push
WebRTC (baixa latência)
Autenticação (JWT)
Dashboard web
📌 15. Critérios de Sucesso
Stream visível no telemóvel
PTZ funcional
Gravações disponíveis
Sistema estável por >24h