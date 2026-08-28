# 📡 BLUEPRINT — Sistema de Vigilância DIY (PC + App Android)

## 🎯 Objetivo Final
Criar um sistema próprio de vigilância com:
- 📷 Câmara IP (RTSP + ONVIF)
- 💻 PC como servidor (NVR)
- 📱 App Android (Flutter) para controlo e visualização

Funcionalidades principais:
- Live view em tempo real
- Controlo PTZ
- Gravação por deteção de movimento (não contínua)
- Acesso a gravações no telemóvel
- Sistema sem dependência de cloud

---

# 🧭 Arquitetura Geral

[Câmara IP]
   ↓ (RTSP / ONVIF)
[Servidor PC - NVR]
   ↓ (HTTP API + HLS)
[App Flutter (Android)]

---

# 💻 COMPONENTE 1 — SERVIDOR (PC)

## 🧱 Stack Tecnológica
- Python
- FastAPI (API REST)
- FFmpeg (stream + gravação)
- OpenCV (deteção de movimento)
- ONVIF (controlo PTZ)

---

## 📡 Inputs
- RTSP:
  rtsp://user:password@IP:554/11

- ONVIF:
  IP + porta (ex: 8899)

---

## 🎥 Módulo de Streaming

### Objetivo:
Converter RTSP → HLS para acesso via app

### Processo:
RTSP → FFmpeg → HLS (.m3u8 + .ts)

### Output:
http://PC_IP:8000/stream/stream.m3u8

---

## 💾 Módulo de Gravação

### Tipo:
Gravação por deteção de movimento

### Lógica:
1. Captura frames com OpenCV
2. Compara frames consecutivos
3. Se diferença > threshold:
   - iniciar gravação
   - gravar X segundos

### Armazenamento:

/recordings/
YYYY-MM-DD/
HH-MM-SS.mp4


---

## 🔍 Módulo de Deteção de Movimento

### Técnica:
- Frame differencing
- Threshold binário
- Área mínima de movimento

### Parâmetros configuráveis:
- Sensibilidade
- Tempo de gravação após deteção
- Delay entre eventos

---

## 🎮 Módulo PTZ

### Comunicação:
ONVIF

### Ações:
- Up
- Down
- Left
- Right
- Stop
- Zoom (opcional)

---

## 🌐 API REST

### Endpoints:

#### 🎥 Stream
GET /stream
→ devolve URL HLS

---

#### 📂 Gravações
GET /recordings
→ lista ficheiros

GET /recordings/{file}
→ stream/download

---

#### 🎮 PTZ
POST /ptz
Body:
{
  "action": "left"
}

---

#### ⚙️ Estado
GET /status
→ online/offline
→ estado da câmara

---

# 📱 COMPONENTE 2 — APP ANDROID (FLUTTER)

## 🧱 Stack
- Flutter (Dart)
- video_player (HLS)
- http (API calls)

---

## 📺 Ecrã 1 — Live View

### Elementos:
- Player de vídeo (HLS)
- Botão fullscreen
- Indicador online/offline

---

## 🎮 Ecrã 2 — Controlo PTZ

### UI:
- Botões direcionais (↑ ↓ ← →)
- Botão STOP

### Ação:
Chamadas HTTP:
POST /ptz

---

## 📂 Ecrã 3 — Gravações

### Funcionalidades:
- Lista por data
- Scroll
- Preview (opcional)
- Player integrado

---

## ⚙️ Ecrã 4 — Configurações

- IP do servidor
- Porta
- Credenciais (se necessário)

---

# 🔄 FLUXO DE FUNCIONAMENTO

1. Câmara envia stream RTSP
2. PC:
   - converte para HLS
   - analisa movimento
   - grava eventos
3. App:
   - consome stream HLS
   - envia comandos PTZ
   - consulta gravações

---

# ⚠️ DESAFIOS & SOLUÇÕES

## ❌ RTSP instável
✔ implementar reconexão automática

## ❌ Latência (HLS ~3-5s)
✔ aceitável para vigilância
✔ WebRTC (futuro)

## ❌ Disco cheio
✔ política de limpeza automática
(ex: apagar > 7 dias)

## ❌ CPU usage alto
✔ usar FFmpeg copy (sem re-encode)
✔ otimizar OpenCV

---

# 🚀 FASES DE DESENVOLVIMENTO

## Fase 1 — Base
- RTSP → HLS
- API básica
- ver stream no browser

---

## Fase 2 — App
- Flutter live view
- ligação ao servidor

---

## Fase 3 — Gravação
- deteção de movimento
- guardar ficheiros

---

## Fase 4 — PTZ
- integração ONVIF
- controlo via app

---

## Fase 5 — Refinamento
- UI melhorada
- notificações
- limpeza automática

---

# 🔮 EVOLUÇÃO FUTURA

- Multi-câmara
- Notificações push
- Dashboard web
- Integração com sensores (IoT)
- Sistema tipo SCADA

---

# 🧠 VISÃO FINAL

Transformar:
"uma câmara barata com app limitada"

em:

👉 Sistema de vigilância autónomo  
👉 Controlado por ti  
👉 Escalável  
👉 Sem dependência de cloud  

---

# ✅ RESULTADO

✔ PC funciona como NVR profissional  
✔ App leve, rápida e sem publicidade  
✔ Total controlo sobre dados e gravações  
✔ Base sólida para evoluir para produto real  
