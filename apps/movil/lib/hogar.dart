// Lo que sabe la app de la casa: el panel (pestañas y tarjetas) y el estado de cada aparato, en directo.
import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';

class Hogar extends ChangeNotifier {
  Api api;
  Hogar(this.api);

  Map<String, Map<String, dynamic>> estados = {};
  List<Map<String, dynamic>> vistas = [];
  bool conectado = false;
  bool cargado = false;
  String error = '';

  /// Cada aviso que llega de la casa, con cómo estaba antes (para «Las neuronas de la casa»).
  final latidos = StreamController<(Map<String, dynamic>, Map<String, dynamic>?)>.broadcast();

  StreamSubscription<Map<String, dynamic>>? _sub;
  Timer? _aviso, _reintento;
  bool _cerrado = false;

  Map<String, dynamic>? e(String? id) => id == null ? null : estados[id];

  Future<void> cargar() async {
    try {
      final p = await api.get('/api/panel');
      final todo = await api.get('/api/estados');
      vistas = [for (final v in (p is Map ? p['views'] as List? ?? const [] : const [])) Map<String, dynamic>.from(v as Map)];
      estados = {
        for (final x in (todo as Map).entries) x.key as String: Map<String, dynamic>.from(x.value as Map)
      };
      cargado = true;
      error = '';
    } catch (ex) {
      error = ex.toString().replaceFirst('Exception: ', '');
    }
    notifyListeners();
    _escuchar();
  }

  void _escuchar() {
    _sub?.cancel();
    if (_cerrado) return;
    _sub = api.eventos().listen((m) {
      if (!conectado) {
        conectado = true;
        _avisar();
      }
      if (latidos.hasListener) latidos.add((m, m['id'] is String ? estados[m['id']] : null));
      if (m['tipo'] == 'estado' && m['id'] is String) {
        estados[m['id'] as String] = m;
        _avisar();
      } else if (m['tipo'] == 'borrada' && m['id'] is String) {
        estados.remove(m['id']);
        _avisar();
      }
    }, onError: (_) => _caido(), onDone: _caido, cancelOnError: true);
  }

  void _caido() {
    conectado = false;
    _avisar();
    _reintento?.cancel();
    if (!_cerrado) _reintento = Timer(const Duration(seconds: 4), cargar);
  }

  /// Muchos cambios seguidos (Zigbee): se repinta como mucho cada 300 ms.
  void _avisar() {
    if (_aviso != null) return;
    _aviso = Timer(const Duration(milliseconds: 300), () {
      _aviso = null;
      if (!_cerrado) notifyListeners();
    });
  }

  /// Mandar una orden; si falla, devuelve el motivo.
  Future<String?> mandar(String id, String accion, [Object? valor]) async {
    try {
      await api.accion(id, accion, valor);
      return null;
    } catch (ex) {
      return ex.toString().replaceFirst('Exception: ', '');
    }
  }

  @override
  void dispose() {
    _cerrado = true;
    _sub?.cancel();
    _aviso?.cancel();
    _reintento?.cancel();
    latidos.close();
    super.dispose();
  }
}
