// Hablar con IALABHOME: leer estados y panel, mandar órdenes y escuchar los cambios en directo.
import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'idioma.dart';

class SinPermiso implements Exception {
  @override
  String toString() => tr('La sesión de este móvil ya no vale: hay que emparejarlo otra vez.');
}

class Api {
  final String base; // https://micasa.midominio.es o http://192.168.1.20:8123
  final Map<String, String> cabeceras;
  Api(this.base, this.cabeceras);

  Uri u(String ruta) => Uri.parse('$base$ruta');

  Future<dynamic> get(String ruta, {Duration espera = const Duration(seconds: 20)}) async {
    final r = await http.get(u(ruta), headers: cabeceras).timeout(espera);
    if (r.statusCode == 401) throw SinPermiso();
    if (r.statusCode != 200) throw Exception(tr('IALABHOME contesta ${r.statusCode}'));
    return jsonDecode(utf8.decode(r.bodyBytes));
  }

  Future<Map<String, dynamic>> post(String ruta, Map<String, dynamic> datos,
      {Duration espera = const Duration(seconds: 30)}) async {
    final r = await http
        .post(u(ruta), headers: {...cabeceras, 'Content-Type': 'application/json'}, body: jsonEncode(datos))
        .timeout(espera);
    if (r.statusCode == 401) throw SinPermiso();
    final j = jsonDecode(utf8.decode(r.bodyBytes));
    final m = j is Map<String, dynamic> ? j : <String, dynamic>{'ok': r.statusCode == 200};
    if (m['ok'] == false || r.statusCode >= 400) {
      throw Exception((m['error'] ?? tr('IALABHOME contesta ${r.statusCode}')).toString());
    }
    return m;
  }

  /// Una orden a un aparato: toggle, turn_on, open_cover, set_temperature…
  Future<void> accion(String id, String accion, [Object? valor]) =>
      post('/api/accion', {'id': id, 'accion': accion, 'valor': valor});

  /// Los cambios en directo (cada línea «data: {...}» del canal /eventos).
  Stream<Map<String, dynamic>> eventos() async* {
    final cliente = http.Client();
    try {
      final rq = http.Request('GET', u('/eventos'))..headers.addAll(cabeceras);
      final r = await cliente.send(rq).timeout(const Duration(seconds: 20));
      if (r.statusCode == 401) throw SinPermiso();
      if (r.statusCode != 200) throw Exception('eventos: ${r.statusCode}');
      await for (final linea in r.stream.transform(utf8.decoder).transform(const LineSplitter())) {
        if (!linea.startsWith('data: ')) continue;
        try {
          final m = jsonDecode(linea.substring(6));
          if (m is Map<String, dynamic>) yield m;
        } catch (_) {}
      }
    } finally {
      cliente.close();
    }
  }
}
