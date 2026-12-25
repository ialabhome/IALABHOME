/// Autos escritas: IALABHOME le pasa una frase y los aparatos de la casa; el motor de frases
/// la convierte en una auto (YAML). Se queda abierto: una petición JSON por línea en la entrada,
/// una respuesta JSON por línea en la salida.
///
///   {"frase": "...", "estados": [...], "servicios": [...], "idioma": "es"}
///   -> {"ok": true, "yaml": "...", "avisos": [...], "notas": [...], "no_usados": [...],
///       "completa": true, "orden_directa": false, "resumen": "..."}
library;

import 'dart:convert';
import 'dart:io';

import 'package:motor_hass/automatizacion.dart';
import 'package:motor_hass/dispositivos.dart';
import 'package:motor_hass/entidades.dart';
import 'package:motor_hass/servicios.dart';
import 'package:motor_hass/vocabulario.dart';
import 'package:motor_hass/yaml.dart';

final _vocabularios = <String, Vocabulario>{};

void _usarIdioma(String idioma, String carpeta) {
  final v = _vocabularios.putIfAbsent(idioma, () {
    final f = File('$carpeta/vocabulario/$idioma.json');
    final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
    return Vocabulario.desdeJson(j);
  });
  Vocabulario.usar(v, idioma: idioma);
}

Servicios _servicios(List<dynamic> lista) {
  final salida = <String>{};
  for (final d in lista.cast<Map<String, dynamic>>()) {
    final dominio = (d['domain'] ?? '').toString();
    final s = d['services'];
    if (s is Map) {
      for (final k in s.keys) {
        salida.add('$dominio.$k');
      }
    }
  }
  return Servicios(salida);
}

Map<String, dynamic> _responder(Map<String, dynamic> p, String carpeta) {
  _usarIdioma((p['idioma'] ?? 'es').toString(), carpeta);
  final estados = (p['estados'] as List? ?? const []).cast<Map<String, dynamic>>();
  final casa = Instalacion.desdeEstados(estados);
  final srv = _servicios(p['servicios'] as List? ?? const []);
  final a = analizarFrase((p['frase'] ?? '').toString(), casa, srv, Dispositivos.vacio());
  return {
    'ok': true,
    'yaml': generarYaml(a),
    'avisos': a.avisos,
    'notas': a.notas,
    'no_usados': a.noUsados,
    'completa': a.completa,
    'orden_directa': a.esOrdenDirecta,
    'resumen': a.toString(),
    // lo entendido en palabras del idioma, con las esperas («pasados 5 min»)
    'detalle': resumenDe(a),
  };
}

Future<void> main(List<String> args) async {
  // la carpeta de escritas/ (donde está vocabulario/): la da IALABHOME o se saca del propio script
  final carpeta = args.isNotEmpty ? args.first : File(Platform.script.toFilePath()).parent.parent.path;
  await for (final linea in stdin.transform(utf8.decoder).transform(const LineSplitter())) {
    if (linea.trim().isEmpty) continue;
    Map<String, dynamic> r;
    try {
      r = _responder(jsonDecode(linea) as Map<String, dynamic>, carpeta);
    } catch (e) {
      r = {'ok': false, 'error': '$e'};
    }
    stdout.writeln(jsonEncode(r));
    await stdout.flush();
  }
}
