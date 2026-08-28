# Especificacao tecnica do backend

## 1. Objetivo

O backend e o servidor local do sistema de vigilancia. As responsabilidades principais sao:

- ligar a camara IP atraves de RTSP;
- converter o video RTSP para HLS com FFmpeg;
- publicar a playlist HLS e os segmentos por HTTP;
- gravar video continuamente em ficheiros MP4;
- limitar o espaco ocupado pelas gravacoes;
- disponibilizar a API consumida pela aplicacao Flutter;
- controlar PTZ atraves de ONVIF;
- detetar movimento quando esse modo esta ativo;
- recuperar automaticamente de falhas do FFmpeg ou da rede.

A arquitetura e local-first: a camara comunica com o PC, e o Flutter comunica com o PC atraves da rede local.

## 2. Arquitetura geral

```mermaid
flowchart LR
    C[Camara IP]
    F1[FFmpeg live]
    HLS[HLS playlist + TS segments]
    F2[FFmpeg recording]
    MP4[MP4 recordings]
    API[REST API]
    APP[Flutter Android]
    ONVIF[ONVIF PTZ]

    C -->|RTSP| F1
    F1 --> HLS
    HLS -->|HTTP HLS| APP
    HLS --> F2
    F2 --> MP4
    API --> APP
    APP -->|HTTP REST| API
    API --> F1
    API --> F2
    API -->|ONVIF| ONVIF
    ONVIF --> C
```

Componentes principais:

| Componente | Ficheiro | Responsabilidade |
|---|---|---|
| API | `backend/main.py` | FastAPI, endpoints e ciclo de vida |
| Configuracao | `backend/settings.py` | Variaveis de ambiente e valores por defeito |
| Stream | `backend/streaming.py` | RTSP para HLS, watchdog e recovery |
| Gravacoes | `backend/recordings.py` | MP4 segmentados, listagem e quota |
| Processo FFmpeg | `backend/ffmpeg_runner.py` | Arranque e paragem de processos |
| Movimento | `backend/motion.py` | Deteccao por diferenca de frames |
| PTZ | `backend/ptz.py` | Controlo ONVIF |
| Watchdog global | `backend/watchdog.py` | Limpeza de processos FFmpeg presos |

## 3. Como o backend vai buscar o video

A camara disponibiliza um endereco RTSP, por exemplo:

```text
rtsp://utilizador:password@192.168.1.10:554/11
```

No arranque, `StreamHandler` cria um processo FFmpeg. O processo usa TCP para RTSP e produz:

```text
backend/stream/stream.m3u8
backend/stream/segment_000000.ts
backend/stream/segment_000001.ts
...
```

O perfil `balanced` tenta preservar o codec com `-c:v copy`. Se a saida nao produzir segmentos ou ficar stale, o backend muda para `compatible`, que reencoda para H.264 com keyframes regulares. Este perfil e mais pesado para o CPU, mas e mais compativel com clientes e cameras diferentes.

A playlist e publicada pelo FastAPI nesta URL:

```text
http://192.168.1.195:8000/stream/stream.m3u8
```

O diretorio fisico e montado como StaticFiles em `/stream`.

## 4. Como o Flutter recebe o video

O Flutter nao recebe RTSP diretamente. O fluxo e:

1. Flutter chama `GET /stream`.
2. Backend responde com o caminho da playlist:

```json
{
  "url": "/stream/stream.m3u8"
}
```

3. Flutter junta o caminho ao endereco configurado do servidor:

```text
http://192.168.1.195:8000/stream/stream.m3u8
```

4. `video_player` usa o ExoPlayer no Android para abrir a playlist HLS.
5. O player consulta repetidamente a playlist e descarrega os ficheiros `.ts` indicados nela.

A aplicacao espera primeiro por `GET /stream-ready`. Isto evita tentar abrir o player antes de existirem segmentos.

O Android precisa de:

- permissao `INTERNET`;
- acesso a HTTP local, configurado com `usesCleartextTraffic="true"`;
- telemovel e PC na mesma rede ou numa rede com acesso ao PC;
- porta TCP 8000 permitida na firewall do Windows.

## 5. Gravacao continua

### 5.1 Comportamento atual

A configuracao por defeito e:

```text
RECORDING_MODE=continuous
AUTO_START_RECORDING=true
```

No arranque do backend:

1. o live RTSP para HLS e iniciado;
2. quando o HLS fica pronto, o pipeline de gravacao inicia;
3. o gravador le a playlist atraves de HTTP local:

```text
http://127.0.0.1:8000/stream/stream.m3u8
```

A gravacao nao abre uma segunda ligacao RTSP a camara. Isto e importante porque algumas cameras limitam o numero de sessoes RTSP simultaneas.

O FFmpeg da gravacao reencoda o video para H.264 e cria ficheiros MP4 independentes. O intervalo por defeito e de 60 segundos:

```text
backend/recordings/YYYY-MM-DD/YYYY-MM-DD_HH-MM-SS.mp4
```

Cada MP4 deve ser finalizado antes de aparecer na lista da API. O backend verifica a presenca do indice `moov` para evitar disponibilizar ficheiros ainda em escrita.

### 5.2 Espaco reservado

O limite por defeito e 16 GB:

```text
RECORDINGS_MAX_GB=16
```

A cada 60 segundos, o `RetentionCleaner`:

1. remove ficheiros com mais dias do que `RETENTION_DAYS`;
2. calcula o tamanho total dos MP4 restantes;
3. se o total exceder a quota, remove os ficheiros mais antigos primeiro.

A quota e uma politica de limpeza, nao uma particao fisica do disco. O Windows continua a ver o disco normal; o sistema apenas impede que esta pasta ultrapasse aproximadamente o limite configurado.

### 5.3 Ciclo de gravacao

```mermaid
stateDiagram-v2
    [*] --> AguardarHLS
    AguardarHLS --> Gravar: playlist pronta
    Gravar --> Gravar: processo ativo e saida atualizada
    Gravar --> ReiniciarGravacao: processo terminou ou saida stale
    ReiniciarGravacao --> AguardarHLS
    Gravar --> Parado: stop explicito ou shutdown
    Parado --> Gravar: start explicito
```

## 6. Gravacao por movimento

O modo por movimento e opcional. Para o ativar:

```text
RECORDING_MODE=motion
MOTION_ENABLED=true
```

Neste modo, o backend inicia `MotionWatcher`, que usa OpenCV e uma ligacao RTSP para:

1. ler frames;
2. converter para escala de cinzentos;
3. aplicar blur;
4. comparar o frame atual com o anterior;
5. aplicar threshold e dilatacao;
6. procurar contornos com area suficiente;
7. iniciar gravacao quando existe movimento;
8. parar depois de `MOTION_RECORDING_DURATION` segundos sem movimento.

No modo `motion`, a gravacao continua automatica e parada. Quando o movimento e detetado, o mesmo pipeline de gravacao e iniciado; quando termina, e parado.

A deteccao de movimento usa RTSP diretamente e pode exigir que a camera aceite uma segunda sessao. Para cameras que nao suportam sessoes simultaneas, o modo recomendado e `continuous`.

## 7. API REST

Endereco base usado neste sistema:

```text
http://192.168.1.195:8000
```

### 7.1 Estado geral

`GET /status`

Resposta:

```json
{
  "camera": "online",
  "stream": "active",
  "recording": "recording"
}
```

Valores habituais:

- `camera`: `online` ou `offline`;
- `stream`: `active`, `warming` ou `offline`;
- `recording`: `recording`, `idle` ou `motion_recording`.

### 7.2 Stream

`GET /stream`

Resposta:

```json
{
  "url": "/stream/stream.m3u8"
}
```

`GET /stream-ready`

Resposta:

```json
{
  "ready": true,
  "segment_age_seconds": 0.8,
  "restart_count": 0,
  "last_restart_reason": "none"
}
```

`GET /stream/stream.m3u8`

Devolve a playlist HLS. Os segmentos referenciados sao obtidos em `/stream/segment_XXXXXX.ts`.

O backend desativa cache HTTP em `/stream/` para que o player receba sempre a playlist atualizada.

### 7.3 Diagnostico do stream

`GET /stream-diagnostics`

Inclui:

```json
{
  "ready": true,
  "segment_age_seconds": 0.8,
  "restart_count": 0,
  "last_restart_reason": "none",
  "backoff_seconds": 5,
  "ffmpeg_running": true,
  "ffmpeg_last_error": "",
  "active_input_profile": "compatible",
  "fallback_input_profile": "compatible",
  "no_segments_restarts": 0,
  "profile_switch_count": 1,
  "recent_events": []
}
```

Este endpoint e o primeiro ponto de diagnostico quando o video nao aparece.

### 7.4 Perfil de entrada

`GET /stream-profile`

Consulta o perfil ativo.

`POST /stream-profile`

Exemplo:

```json
{
  "input_profile": "compatible",
  "fallback_input_profile": "compatible",
  "no_segments_profile_switch_threshold": 2
}
```

Perfis:

- `balanced`: menor uso de CPU, tenta fazer copy do codec;
- `compatible`: reencoda para H.264 e produz keyframes regulares.

### 7.5 Gravacoes

`GET /recordings`

Lista apenas MP4 finalizados:

```json
[
  {
    "filename": "2026-08-23_10-41-24.mp4",
    "timestamp": "2026-08-23T10:42:17.860848"
  }
]
```

`GET /recordings/{filename}`

Faz streaming/download do ficheiro MP4:

```text
http://192.168.1.195:8000/recordings/2026-08-23_10-41-24.mp4
```

`POST /recordings/start`

Inicia a gravacao manualmente:

```json
{
  "success": true,
  "recording": "recording",
  "message": "Pipeline de gravacao iniciada"
}
```

`POST /recordings/stop`

Para a gravacao manualmente. A gravacao so volta a iniciar por um novo `start` ou quando o servico for reiniciado com `AUTO_START_RECORDING=true`.

### 7.6 Movimento

`GET /motion/status`

Devolve se o detector esta ativo e se existe movimento.

`POST /motion/start`

Para o pipeline continuo e inicia a deteccao.

`POST /motion/stop`

Para a deteccao e, se `AUTO_START_RECORDING=true`, volta a iniciar a gravacao.

`GET /motion/config`

Consulta:

```json
{
  "sensitivity_threshold": 25,
  "min_motion_area": 1500,
  "recording_duration": 12
}
```

`POST /motion/config`

Exemplo:

```json
{
  "sensitivity_threshold": 30,
  "min_motion_area": 1800,
  "recording_duration": 14
}
```

### 7.7 PTZ

`POST /ptz`

Exemplo:

```json
{
  "action": "left"
}
```

Acoes suportadas:

```text
up
down
left
right
stop
```

O backend comunica com a camara usando ONVIF. O Flutter envia o comando no inicio do toque e envia `stop` quando o toque termina ou e cancelado.

## 8. Ciclo de vida do servico

O backend e executado por Uvicorn. Em Windows, o projeto usa NSSM para manter o processo como servico:

```text
Servico: AppCameraBackend
Host: 0.0.0.0
Porta: 8000
Utilizador: LocalSystem
Arranque: automatico
```

No startup:

1. limpa processos FFmpeg presos, se `FFMPEG_WATCHDOG_ENABLED=true`;
2. inicia o pipeline RTSP para HLS;
3. inicia gravacao continua quando aplicavel;
4. limpa gravacoes antigas e acima da quota;
5. inicia o cleaner de retencao.

No shutdown:

1. para o cleaner;
2. para o detector de movimento;
3. para o stream;
4. para a gravacao.

Para reiniciar o servico e necessario PowerShell como administrador:

```powershell
Restart-Service -Name AppCameraBackend -Force
```

## 9. Recuperacao de falhas

### Stream sem segmentos

Se nao aparecerem segmentos dentro do periodo de arranque, o backend regista `no_segments_after_start`, aguarda com backoff e pode mudar de `balanced` para `compatible`.

### Playlist stale

Se a playlist nao for atualizada durante `STREAM_STALE_THRESHOLD_SECONDS`, o stream e reiniciado. Antes do reinicio, a gravacao e parada para nao manter ficheiros HLS bloqueados no Windows. Depois do stream voltar, a gravacao e retomada.

### FFmpeg terminou

O `FFmpegRunner` e monitorizado. Se o processo termina, o stream ou gravador e iniciado novamente. Erros de arranque ficam disponiveis em `ffmpeg_last_error` e nos logs do servico.

### Backoff

Os reinicios nao sao feitos num loop agressivo. O atraso cresce ate `STREAM_RETRY_MAX_DELAY_SECONDS` e volta ao valor inicial quando o stream recupera.

### Ficheiros MP4 incompletos

Ficheiros em escrita podem existir fisicamente, mas nao sao considerados disponiveis enquanto nao tiverem um indice MP4 finalizado. A listagem da API filtra ficheiros pequenos ou sem `moov`.

## 10. Configuracao

Principais variaveis:

| Variavel | Por defeito | Funcao |
|---|---:|---|
| `APP_HOST` | `0.0.0.0` | Interface HTTP |
| `APP_PORT` | `8000` | Porta HTTP |
| `CAMERA_RTSP_URL` | endereco da camara | Entrada RTSP |
| `FFMPEG_BINARY` | deteccao automatica | Executavel FFmpeg |
| `STREAM_INPUT_PROFILE` | `balanced` | Perfil inicial do live |
| `STREAM_FALLBACK_INPUT_PROFILE` | `compatible` | Perfil de fallback |
| `HLS_TIME_SECONDS` | `2` | Duracao alvo dos segmentos HLS |
| `HLS_LIST_SIZE` | `12` | Segmentos mantidos na playlist |
| `STREAM_STALE_THRESHOLD_SECONDS` | `20` | Idade maxima da playlist |
| `STREAM_STARTUP_GRACE_SECONDS` | `20` | Tolerancia inicial |
| `STREAM_RETRY_DELAY_SECONDS` | `5` | Backoff inicial |
| `STREAM_RETRY_MAX_DELAY_SECONDS` | `90` | Backoff maximo |
| `RECORDING_MODE` | `continuous` | Continuo ou movimento |
| `AUTO_START_RECORDING` | `true` | Gravar automaticamente |
| `RECORDING_SEGMENT_SECONDS` | `60` | Duracao dos MP4 |
| `RECORDING_RETRY_DELAY_SECONDS` | `3` | Verificacao do gravador |
| `RECORDINGS_MAX_GB` | `16` | Quota de armazenamento |
| `RETENTION_DAYS` | `7` | Retencao temporal |
| `RETENTION_CLEANUP_INTERVAL_SECONDS` | `60` | Frequencia da limpeza |
| `MOTION_ENABLED` | `true` | Disponibilidade do detector |
| `MOTION_SENSITIVITY_THRESHOLD` | `25` | Threshold de movimento |
| `MOTION_MIN_AREA` | `1500` | Area minima de movimento |
| `MOTION_RECORDING_DURATION` | `12` | Segundos sem movimento antes de parar |
| `RECORDINGS_ROOT` | `backend/recordings` | Pasta dos MP4 |
| `STREAM_ROOT` | `backend/stream` | Pasta HLS |

## 11. Arranque manual

A partir da raiz do projeto:

```powershell
cd d:\app_camera
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Com o servico NSSM instalado, normalmente nao e necessario iniciar Uvicorn manualmente.

## 12. Testes e diagnostico

Testes backend:

```powershell
D:\app_camera\.venv\Scripts\python.exe -m pytest tests -q
```

Validacoes uteis:

```powershell
Invoke-RestMethod http://192.168.1.195:8000/status
Invoke-RestMethod http://192.168.1.195:8000/stream-ready
Invoke-RestMethod http://192.168.1.195:8000/stream-diagnostics
Invoke-RestMethod http://192.168.1.195:8000/recordings
```

Validar um MP4 no PC:

```powershell
ffprobe -v error -show_format -show_streams caminho\para\ficheiro.mp4
```

Ver logs do servico:

```powershell
Get-Content d:\app_camera\logs\backend-service.err.log -Tail 100
Get-Content d:\app_camera\logs\backend-service.out.log -Tail 100
```

## 13. Estrutura de armazenamento

```text
backend/
  stream/
    stream.m3u8
    segment_000000.ts
    segment_000001.ts
    ...
  recordings/
    2026-08-23/
      2026-08-23_10-41-24.mp4
      2026-08-23_10-42-35.mp4
```

A pasta `stream` e temporaria e pode ser reconstruida pelo FFmpeg. A pasta `recordings` contem os videos persistentes sujeitos a retencao e quota.

## 14. Limites conhecidos

- HLS tem alguns segundos de latencia e nao e um protocolo de baixa latencia.
- A gravacao H.264 reencodada usa mais CPU do que `codec copy`, mas gera MP4 mais compativeis.
- O modo de movimento usa uma sessao RTSP adicional e pode nao ser adequado para cameras com limite de sessoes.
- Nao existe autenticacao na API nesta fase; o acesso deve ficar limitado a uma LAN confiavel ou ser protegido por uma camada externa.
- O servico depende de a firewall permitir a porta TCP 8000.
- O estado `recording` representa o processo de gravacao ativo; a confirmacao de ficheiros finalizados deve ser feita em `/recordings`.

## 15. Resumo do fluxo completo

```text
Camara RTSP
  -> FFmpeg live
  -> backend/stream/stream.m3u8 + segmentos TS
  -> FastAPI /stream/stream.m3u8
  -> Flutter video_player / ExoPlayer

HLS local por HTTP
  -> FFmpeg gravador H.264
  -> MP4 de 60 segundos
  -> RecordingManager
  -> limpeza por dias e por quota de 16 GB
  -> GET /recordings
  -> Flutter lista e reproduz GET /recordings/{filename}
```
