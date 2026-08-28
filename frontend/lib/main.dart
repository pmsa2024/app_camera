import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:video_player/video_player.dart';

const _prefsHostKey = 'server_host';
const _prefsPortKey = 'server_port';

void main() {
  runApp(const CameraApp());
}

class CameraApp extends StatelessWidget {
  const CameraApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'App Camera DIY',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF0B5D3F)),
        useMaterial3: true,
      ),
      debugShowCheckedModeBanner: false,
      home: const AppShell(),
    );
  }
}

class AppShell extends StatefulWidget {
  const AppShell({super.key});

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  String _host = '192.168.1.100';
  int _port = 8000;
  bool _ready = false;

  String get _baseUrl => 'http://$_host:$_port';

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    final prefs = await SharedPreferences.getInstance();
    setState(() {
      _host = prefs.getString(_prefsHostKey) ?? _host;
      _port = prefs.getInt(_prefsPortKey) ?? _port;
      _ready = true;
    });
  }

  Future<void> _saveSettings(String host, int port) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefsHostKey, host);
    await prefs.setInt(_prefsPortKey, port);
    setState(() {
      _host = host;
      _port = port;
    });
  }

  @override
  Widget build(BuildContext context) {
    if (!_ready) {
      return const Scaffold(
        body: Center(child: CircularProgressIndicator()),
      );
    }

    return HomeTabs(
      baseUrl: _baseUrl,
      host: _host,
      port: _port,
      onSaveSettings: _saveSettings,
    );
  }
}

class HomeTabs extends StatefulWidget {
  const HomeTabs({
    super.key,
    required this.baseUrl,
    required this.host,
    required this.port,
    required this.onSaveSettings,
  });

  final String baseUrl;
  final String host;
  final int port;
  final Future<void> Function(String host, int port) onSaveSettings;

  @override
  State<HomeTabs> createState() => _HomeTabsState();
}

class _HomeTabsState extends State<HomeTabs> {
  int _currentIndex = 0;

  @override
  Widget build(BuildContext context) {
    final pages = [
      LiveTab(baseUrl: widget.baseUrl),
      PTZTab(baseUrl: widget.baseUrl),
      RecordingsTab(baseUrl: widget.baseUrl),
      SettingsTab(
        host: widget.host,
        port: widget.port,
        onSave: widget.onSaveSettings,
      ),
    ];

    return Scaffold(
      appBar: AppBar(
        title: Text('App Camera DIY - ${widget.baseUrl}'),
      ),
      body: pages[_currentIndex],
      bottomNavigationBar: NavigationBar(
        selectedIndex: _currentIndex,
        onDestinationSelected: (index) {
          setState(() {
            _currentIndex = index;
          });
        },
        destinations: const [
          NavigationDestination(icon: Icon(Icons.live_tv), label: 'Live'),
          NavigationDestination(icon: Icon(Icons.control_camera), label: 'PTZ'),
          NavigationDestination(icon: Icon(Icons.video_library), label: 'Gravacoes'),
          NavigationDestination(icon: Icon(Icons.settings), label: 'Definicoes'),
        ],
      ),
    );
  }
}

class LiveTab extends StatefulWidget {
  const LiveTab({super.key, required this.baseUrl});

  final String baseUrl;

  @override
  State<LiveTab> createState() => _LiveTabState();
}

class _LiveTabState extends State<LiveTab> {
  VideoPlayerController? _playerController;
  String _status = 'Aguarda ligacao';
  bool _loading = false;
  bool _recording = false;

  Future<http.Response> _getStreamEndpointWithRetry() async {
    Object? lastError;
    for (var attempt = 1; attempt <= 5; attempt++) {
      try {
        final response = await http
            .get(Uri.parse('${widget.baseUrl}/stream'))
            .timeout(const Duration(seconds: 4));
        return response;
      } catch (e) {
        lastError = e;
        if (attempt < 5) {
          await Future<void>.delayed(const Duration(milliseconds: 900));
        }
      }
    }
    throw lastError ?? Exception('Falha ao contactar endpoint /stream');
  }

  Future<VideoPlayerController> _initPlayerWithRetry(String streamUrl) async {
    Object? lastError;
    for (var attempt = 1; attempt <= 3; attempt++) {
      final controller = VideoPlayerController.networkUrl(
        Uri.parse(streamUrl),
        httpHeaders: const {
          'Cache-Control': 'no-cache',
          'Pragma': 'no-cache',
        },
      );
      try {
        await controller.initialize();
        return controller;
      } catch (e) {
        lastError = e;
        await controller.dispose();
        if (attempt < 3) {
          await Future<void>.delayed(const Duration(milliseconds: 1100));
        }
      }
    }
    throw lastError ?? Exception('Falha ao inicializar video player');
  }

  @override
  void dispose() {
    _playerController?.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(covariant LiveTab oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.baseUrl != widget.baseUrl) {
      _playerController?.dispose();
      _playerController = null;
      _status = 'Servidor alterado, liga novamente';
    }
  }

  Future<void> _connectLive() async {
    setState(() {
      _loading = true;
      _status = 'A aguardar stream pronto...';
    });

    try {
      final streamReady = await _waitStreamReady();
      if (!streamReady) {
        setState(() {
          _status = 'Stream ainda nao esta pronto, a tentar ligar na mesma...';
        });
      }

        final response = await _getStreamEndpointWithRetry();
      if (response.statusCode != 200) {
        setState(() {
          _loading = false;
          _status = 'Falha API: ${response.statusCode}';
        });
        return;
      }

      final payload = jsonDecode(response.body) as Map<String, dynamic>;
      final streamPath = payload['url']?.toString() ?? '';
      if (streamPath.isEmpty) {
        setState(() {
          _loading = false;
          _status = 'Resposta sem URL de stream';
        });
        return;
      }
      final streamUrl = streamPath.startsWith('http')
          ? streamPath
          : '${widget.baseUrl}$streamPath';

      final old = _playerController;
      final next = await _initPlayerWithRetry(streamUrl);
      await next.play();
      next.setLooping(true);
      old?.dispose();

      setState(() {
        _playerController = next;
        _loading = false;
        _status = 'Live ativa';
      });
    } catch (e) {
      setState(() {
        _loading = false;
        _status = 'Erro de ligacao: $e';
      });
    }
  }

  Future<void> _setRecording(bool shouldRecord) async {
    setState(() {
      _status = shouldRecord ? 'A iniciar gravacao...' : 'A parar gravacao...';
    });

    try {
      final action = shouldRecord ? 'start' : 'stop';
      final response = await http
          .post(Uri.parse('${widget.baseUrl}/recordings/$action'))
          .timeout(const Duration(seconds: 8));
      if (response.statusCode != 200) {
        setState(() {
          _status = 'Falha gravacao: ${response.statusCode}';
        });
        return;
      }

      final payload = jsonDecode(response.body) as Map<String, dynamic>;
      final active = payload['recording']?.toString() == 'recording';
      setState(() {
        _recording = active;
        _status = payload['message']?.toString() ??
            (active ? 'Gravacao ativa' : 'Gravacao parada');
      });
    } catch (e) {
      setState(() {
        _status = 'Erro na gravacao: $e';
      });
    }
  }

  Future<bool> _waitStreamReady() async {
    for (var i = 0; i < 10; i++) {
      try {
        final response = await http
          .get(Uri.parse('${widget.baseUrl}/stream-ready'))
            .timeout(const Duration(seconds: 2));

        if (response.statusCode == 404) {
          // Compatibilidade com versoes antigas do backend.
          return true;
        }

        if (response.statusCode == 200) {
          final payload = jsonDecode(response.body) as Map<String, dynamic>;
          final ready = payload['ready'] == true;
          if (ready) {
            return true;
          }
        }
      } catch (_) {
      }

      await Future<void>.delayed(const Duration(milliseconds: 700));
    }

    return false;
  }

  @override
  Widget build(BuildContext context) {
    final controller = _playerController;

    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          FilledButton.icon(
            onPressed: _loading ? null : _connectLive,
            icon: const Icon(Icons.play_arrow),
            label: Text(_loading ? 'A ligar...' : 'Ligar Live'),
          ),
          const SizedBox(height: 8),
          FilledButton.icon(
            onPressed: () => _setRecording(!_recording),
            icon: Icon(_recording ? Icons.stop : Icons.fiber_manual_record),
            label: Text(_recording ? 'Parar gravacao' : 'Iniciar gravacao'),
          ),
          const SizedBox(height: 10),
          Text('Estado: $_status'),
          const SizedBox(height: 14),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(14),
              child: ColoredBox(
                color: Colors.black,
                child: controller != null && controller.value.isInitialized
                    ? FittedBox(
                        fit: BoxFit.contain,
                        child: SizedBox(
                          width: controller.value.size.width,
                          height: controller.value.size.height,
                          child: VideoPlayer(controller),
                        ),
                      )
                    : const Center(
                        child: Text(
                          'Sem video',
                          style: TextStyle(color: Colors.white70),
                        ),
                      ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class PTZTab extends StatefulWidget {
  const PTZTab({super.key, required this.baseUrl});

  final String baseUrl;

  @override
  State<PTZTab> createState() => _PTZTabState();
}

class _PTZTabState extends State<PTZTab> {
  String _status = 'Pronto';

  Future<void> _sendPTZ(String action) async {
    try {
      final response = await http
          .post(
            Uri.parse('${widget.baseUrl}/ptz'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'action': action}),
          )
          .timeout(const Duration(seconds: 6));

      if (response.statusCode != 200) {
        setState(() {
          _status = 'Falha PTZ: ${response.statusCode}';
        });
        return;
      }

      final payload = jsonDecode(response.body) as Map<String, dynamic>;
      setState(() {
        _status = payload['message']?.toString() ?? 'Comando enviado';
      });
    } catch (e) {
      setState(() {
        _status = 'Erro PTZ: $e';
      });
    }
  }

  Widget _ptzButton({required IconData icon, required String action}) {
    return GestureDetector(
      onTapDown: (_) => _sendPTZ(action),
      onTapUp: (_) => _sendPTZ('stop'),
      onTapCancel: () => _sendPTZ('stop'),
      child: Container(
        width: 78,
        height: 78,
        decoration: BoxDecoration(
          color: Theme.of(context).colorScheme.primaryContainer,
          borderRadius: BorderRadius.circular(16),
        ),
        child: Icon(icon, size: 34),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        children: [
          const SizedBox(height: 12),
          _ptzButton(icon: Icons.keyboard_arrow_up, action: 'up'),
          const SizedBox(height: 10),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              _ptzButton(icon: Icons.keyboard_arrow_left, action: 'left'),
              const SizedBox(width: 20),
              _ptzButton(icon: Icons.stop, action: 'stop'),
              const SizedBox(width: 20),
              _ptzButton(icon: Icons.keyboard_arrow_right, action: 'right'),
            ],
          ),
          const SizedBox(height: 10),
          _ptzButton(icon: Icons.keyboard_arrow_down, action: 'down'),
          const SizedBox(height: 18),
          Text('Estado PTZ: $_status'),
        ],
      ),
    );
  }
}

class RecordingItemModel {
  RecordingItemModel({required this.filename, required this.timestamp});

  final String filename;
  final DateTime timestamp;
}

class RecordingsTab extends StatefulWidget {
  const RecordingsTab({super.key, required this.baseUrl});

  final String baseUrl;

  @override
  State<RecordingsTab> createState() => _RecordingsTabState();
}

class _RecordingsTabState extends State<RecordingsTab> {
  bool _loading = false;
  String _status = 'Aguarda atualizacao';
  List<RecordingItemModel> _recordings = [];

  @override
  void initState() {
    super.initState();
    _loadRecordings();
  }

  @override
  void didUpdateWidget(covariant RecordingsTab oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.baseUrl != widget.baseUrl) {
      _loadRecordings();
    }
  }

  Future<void> _loadRecordings() async {
    setState(() {
      _loading = true;
      _status = 'A carregar...';
    });

    try {
      final response = await http
          .get(Uri.parse('${widget.baseUrl}/recordings'))
          .timeout(const Duration(seconds: 8));
      if (response.statusCode != 200) {
        setState(() {
          _loading = false;
          _status = 'Falha API: ${response.statusCode}';
        });
        return;
      }

      final list = jsonDecode(response.body) as List<dynamic>;
      final parsed = list
          .map((raw) => raw as Map<String, dynamic>)
          .map(
            (item) => RecordingItemModel(
              filename: item['filename']?.toString() ?? '',
              timestamp: DateTime.tryParse(item['timestamp']?.toString() ?? '') ??
                  DateTime.fromMillisecondsSinceEpoch(0),
            ),
          )
          .toList();

      parsed.sort((a, b) => b.timestamp.compareTo(a.timestamp));

      setState(() {
        _recordings = parsed;
        _loading = false;
        _status = parsed.isEmpty ? 'Sem gravacoes' : 'OK';
      });
    } catch (e) {
      setState(() {
        _loading = false;
        _status = 'Erro: $e';
      });
    }
  }

  String _fmtDate(DateTime dt) {
    final y = dt.year.toString().padLeft(4, '0');
    final m = dt.month.toString().padLeft(2, '0');
    final d = dt.day.toString().padLeft(2, '0');
    final hh = dt.hour.toString().padLeft(2, '0');
    final mm = dt.minute.toString().padLeft(2, '0');
    final ss = dt.second.toString().padLeft(2, '0');
    return '$y-$m-$d $hh:$mm:$ss';
  }

  @override
  Widget build(BuildContext context) {
    return RefreshIndicator(
      onRefresh: _loadRecordings,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              FilledButton.icon(
                onPressed: _loading ? null : _loadRecordings,
                icon: const Icon(Icons.refresh),
                label: Text(_loading ? 'A carregar...' : 'Atualizar'),
              ),
              const SizedBox(width: 12),
              Expanded(child: Text('Estado: $_status')),
            ],
          ),
          const SizedBox(height: 12),
          if (_recordings.isEmpty)
            const Padding(
              padding: EdgeInsets.only(top: 20),
              child: Text('Sem gravacoes para mostrar.'),
            ),
          ..._recordings.map(
            (item) => Card(
              child: ListTile(
                leading: const Icon(Icons.play_circle_fill),
                title: Text(item.filename),
                subtitle: Text(_fmtDate(item.timestamp)),
                onTap: () {
                  Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => RecordingPlayerPage(
                        baseUrl: widget.baseUrl,
                        filename: item.filename,
                      ),
                    ),
                  );
                },
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class RecordingPlayerPage extends StatefulWidget {
  const RecordingPlayerPage({
    super.key,
    required this.baseUrl,
    required this.filename,
  });

  final String baseUrl;
  final String filename;

  @override
  State<RecordingPlayerPage> createState() => _RecordingPlayerPageState();
}

class _RecordingPlayerPageState extends State<RecordingPlayerPage> {
  VideoPlayerController? _controller;
  String _status = 'A preparar player...';

  @override
  void initState() {
    super.initState();
    _init();
  }

  Future<void> _init() async {
    final encoded = Uri.encodeComponent(widget.filename);
    final url = '${widget.baseUrl}/recordings/$encoded';

    try {
      final controller = VideoPlayerController.networkUrl(Uri.parse(url));
      await controller.initialize();
      await controller.play();
      setState(() {
        _controller = controller;
        _status = 'A reproduzir';
      });
    } catch (e) {
      setState(() {
        _status = 'Erro no player: $e';
      });
    }
  }

  @override
  void dispose() {
    _controller?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final controller = _controller;

    return Scaffold(
      appBar: AppBar(title: Text(widget.filename)),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(_status),
            const SizedBox(height: 12),
            Expanded(
              child: ClipRRect(
                borderRadius: BorderRadius.circular(12),
                child: ColoredBox(
                  color: Colors.black,
                  child: controller != null && controller.value.isInitialized
                      ? FittedBox(
                          fit: BoxFit.contain,
                          child: SizedBox(
                            width: controller.value.size.width,
                            height: controller.value.size.height,
                            child: VideoPlayer(controller),
                          ),
                        )
                      : const Center(
                          child: CircularProgressIndicator(),
                        ),
                ),
              ),
            ),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: controller == null
                  ? null
                  : () async {
                      if (controller.value.isPlaying) {
                        await controller.pause();
                        setState(() {
                          _status = 'Em pausa';
                        });
                      } else {
                        await controller.play();
                        setState(() {
                          _status = 'A reproduzir';
                        });
                      }
                    },
              icon: Icon(
                controller?.value.isPlaying == true ? Icons.pause : Icons.play_arrow,
              ),
              label: Text(
                controller?.value.isPlaying == true ? 'Pausar' : 'Reproduzir',
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class SettingsTab extends StatefulWidget {
  const SettingsTab({
    super.key,
    required this.host,
    required this.port,
    required this.onSave,
  });

  final String host;
  final int port;
  final Future<void> Function(String host, int port) onSave;

  @override
  State<SettingsTab> createState() => _SettingsTabState();
}

class _SettingsTabState extends State<SettingsTab> {
  late final TextEditingController _hostController;
  late final TextEditingController _portController;
  String _status = 'Ajusta e guarda';

  @override
  void initState() {
    super.initState();
    _hostController = TextEditingController(text: widget.host);
    _portController = TextEditingController(text: widget.port.toString());
  }

  @override
  void didUpdateWidget(covariant SettingsTab oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.host != widget.host) {
      _hostController.text = widget.host;
    }
    if (oldWidget.port != widget.port) {
      _portController.text = widget.port.toString();
    }
  }

  @override
  void dispose() {
    _hostController.dispose();
    _portController.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    var host = _hostController.text.trim();
    var port = int.tryParse(_portController.text.trim());

    // Accept common user input forms: "ip", "ip:port", "http://ip:port".
    if (host.contains('://')) {
      final parsed = Uri.tryParse(host);
      if (parsed != null && parsed.host.isNotEmpty) {
        host = parsed.host;
        if ((port == null || port == 0) && parsed.hasPort) {
          port = parsed.port;
        }
      }
    }

    if (host.contains('/') && !host.contains('://')) {
      host = host.split('/').first;
    }

    if (host.contains(':') && !host.contains(']')) {
      final pieces = host.split(':');
      if (pieces.length == 2) {
        host = pieces[0];
        port ??= int.tryParse(pieces[1]);
      }
    }

    if (host.isEmpty || port == null || port <= 0 || port > 65535) {
      setState(() {
        _status = 'Valores invalidos';
      });
      return;
    }

    await widget.onSave(host, port);
    setState(() {
      _status = 'Definicoes guardadas';
    });
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: _hostController,
            decoration: const InputDecoration(labelText: 'IP do servidor'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: _portController,
            decoration: const InputDecoration(labelText: 'Porta'),
            keyboardType: TextInputType.number,
          ),
          const SizedBox(height: 16),
          FilledButton.icon(
            onPressed: _save,
            icon: const Icon(Icons.save),
            label: const Text('Guardar'),
          ),
          const SizedBox(height: 10),
          Text('Estado: $_status'),
        ],
      ),
    );
  }
}
