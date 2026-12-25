/// Los dispositivos y los disparadores que ofrece cada uno.
///
/// Hay disparadores que NO son de estado. Un mando no publica una entidad que
/// cambie: emite un evento. Home Assistant lo expone como «disparador de
/// dispositivo», y es como lo monta su propia interfaz y como lo tiene el
/// usuario en sus automatizaciones:
///
///     - domain: mqtt
///       device_id: 0123456789abcdef0123456789abcdef
///       type: action
///       subtype: single
///       trigger: device
///
/// El `device_id` es un hash: no se puede suponer ni deducir. Se trae con
/// `bin/dispositivos.dart` por websocket, junto con los subtipos que ese
/// aparato acepta —el mando de esta casa ofrece `single`, `double` y
/// `rotate_right`—. Y si el subtipo pedido no está, no se inventa.
library;

import 'dart:convert';
import 'dart:io';

import 'texto.dart';
import 'vocabulario.dart';

/// Un disparador de dispositivo, listo para escribir en el YAML.
class DisparadorDispositivo {
  DisparadorDispositivo({
    required this.deviceId,
    required this.dominio,
    required this.tipo,
    required this.subtipo,
    required this.nombre,
  });

  final String deviceId;

  /// `mqtt`, `zha`, `deconz`…
  final String dominio;

  /// `action`, `remote_button_short_press`…
  final String tipo;

  /// `single`, `double`, `rotate_right`…
  final String? subtipo;

  /// El nombre del dispositivo, para poder enseñarlo.
  final String nombre;

  @override
  String toString() => '$nombre → $tipo${subtipo == null ? '' : '/$subtipo'}';
}

class Dispositivos {
  Dispositivos(this.nombres, this.deEntidad, this.disparadores);

  /// `device_id` → nombre visible.
  final Map<String, String> nombres;

  /// `entity_id` → `device_id`.
  final Map<String, String> deEntidad;

  /// `device_id` → lo que ofrece.
  final Map<String, List<Map<String, dynamic>>> disparadores;

  static Dispositivos vacio() => Dispositivos(const {}, const {}, const {});

  /// Desde el JSON ya leido, sin tocar el disco.
  static Dispositivos desdeJson(Map<String, dynamic> j) => Dispositivos(
        (j['nombres'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ?? const {},
        (j['de_entidad'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ??
            const {},
        (j['disparadores'] as Map?)?.map((k, v) => MapEntry(
                  '$k',
                  (v as List).cast<Map<String, dynamic>>(),
                )) ??
            const {},
      );

  static Dispositivos desdeFichero(String ruta) {
    final f = File(ruta);
    if (!f.existsSync()) return vacio();
    final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
    return Dispositivos(
      (j['nombres'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ?? const {},
      (j['de_entidad'] as Map?)?.map((k, v) => MapEntry('$k', '$v')) ?? const {},
      (j['disparadores'] as Map?)?.map((k, v) => MapEntry(
                '$k',
                (v as List).cast<Map<String, dynamic>>(),
              )) ??
          const {},
    );
  }

  bool get vacia => nombres.isEmpty;

  /// Busca el disparador de dispositivo que encaje con la frase.
  ///
  /// Cómo se dicen los clics sale del diccionario del idioma —era una lista en
  /// español dentro de este fichero—: un mando no sabe de «clics», sabe de
  /// `single` y `double`, y esa traducción cambia con el idioma de la app.
  ///
  /// Devuelve `null` si no hay ninguno o si el aparato existe pero no ofrece lo
  /// que se pide: mejor decirlo que escribir un subtipo que ese mando no emite.
  DisparadorDispositivo? buscar(String texto) {
    if (disparadores.isEmpty) return null;
    final dichas = palabras(texto);
    if (dichas.isEmpty) return null;
    final doblado = doblarDuro(texto);

    // PRIMERO QUE SE PIDE, DESPUES QUIEN LO OFRECE.
    //
    // Al reves no funciona: en «boton dos clicks abre cortina salón» el
    // dispositivo «cortina salón» puntua mas alto que «boton» —dos palabras
    // contra una— y como no emite `double`, se rendia. El clic pedido acota
    // quien puede ser.
    final formas = Vocabulario.cargar().clics.entries.toList()
      // La forma mas larga primero: «dos clicks» debe ganar a «click».
      ..sort((a, b) => b.key.length.compareTo(a.key.length));

    final pedidos = <String>[
      for (final f in formas)
        if (doblado.contains(f.key)) f.value,
    ];
    if (pedidos.isEmpty) return null;
    final subtipo = pedidos.first;

    ({String id, int puntos, Map<String, dynamic> t})? mejor;
    for (final e in disparadores.entries) {
      final ofrece = e.value.where((t) => t['subtype']?.toString() == subtipo);
      if (ofrece.isEmpty) continue;
      final nombre = nombres[e.key] ?? '';
      final suyas = palabras(nombre);
      if (suyas.isEmpty) continue;
      final comunes = suyas.where(dichas.contains).length;
      if (comunes == 0) continue;
      final puntos = comunes * 10 - (suyas.length - comunes) * 4;
      if (puntos <= 0) continue;
      if (mejor == null || puntos > mejor.puntos) {
        mejor = (id: e.key, puntos: puntos, t: ofrece.first);
      }
    }
    if (mejor == null) return null;

    return DisparadorDispositivo(
      deviceId: mejor.id,
      dominio: (mejor.t['domain'] ?? 'mqtt').toString(),
      tipo: (mejor.t['type'] ?? 'action').toString(),
      subtipo: subtipo,
      nombre: nombres[mejor.id] ?? mejor.id,
    );
  }
}
