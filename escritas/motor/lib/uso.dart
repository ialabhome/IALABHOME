/// Lo que el usuario usa DE VERDAD, contado de sus propias automatizaciones.
///
/// IDEA DEL USUARIO: «si el motor lee mis dashboards y tarjetas, y autos,
/// habra radiacion solar». Es la respuesta a las ambigüedades que ningún
/// diccionario puede resolver:
///
///   «apaga el aire»       → tiene dos, pero `climate.aire_salon` sale en 7
///                            automatizaciones suyas y el otro en ninguna
///   «avisa por alexa»     → dos Echos, y `media_player.echo_salon` sale en 5
///
/// **Esto NO inventa nada.** No añade entidades ni palabras: solo desempata
/// entre cosas que ya existen y que el usuario ya ha nombrado él mismo. Si dos
/// candidatas empatan, gana la que él usa. Si la que pide no existe, sigue
/// diciéndose que no existe.
///
/// Es una cuarta capa sobre las tres de antes:
///   1. diccionario del idioma   — escrito, por idioma
///   2. nombres reales           — de Home Assistant
///   3. nombres inventados       — de Home Assistant
///   4. **lo que usa**           — de sus automatizaciones  ← esta
library;

import 'dart:convert';
import 'dart:io';

class Uso {
  Uso(this.veces, [Map<String, int>? enPaneles])
      : paneles = enPaneles ?? const {};

  /// `entity_id` → en cuántas automatizaciones aparece.
  final Map<String, int> veces;

  /// `entity_id` → en cuántos paneles de Lovelace aparece.
  ///
  /// Señal más ancha que las automatizaciones: en esta casa hay 130 entidades
  /// en tarjetas y solo 31 en automatizaciones. Y más débil por entidad: poner
  /// algo en un panel es mirarlo; usarlo en una automatización es haberlo
  /// escrito.
  final Map<String, int> paneles;

  static Uso vacio() => Uso(const {});

  static Map<String, int> _leer(String ruta) {
    final f = File(ruta);
    if (!f.existsSync()) return const {};
    final j = jsonDecode(f.readAsStringSync()) as Map<String, dynamic>;
    return {
      for (final e in j.entries)
        e.key: e.value is int ? e.value as int : int.tryParse('${e.value}') ?? 0,
    };
  }

  /// Desde los recuentos ya calculados, sin tocar el disco.
  static Uso desdeMapas(Map<String, int> autos, Map<String, int> paneles) =>
      Uso(autos, paneles);

  static Uso desdeFichero(String ruta, {String? rutaPaneles}) =>
      Uso(_leer(ruta), rutaPaneles == null ? null : _leer(rutaPaneles));

  /// Puntos de desempate. Crece despacio a propósito: es un empujón, no un
  /// atajo. Una entidad muy usada no debe ganarle a otra que el usuario ha
  /// nombrado con todas las letras.
  int puntosDe(String entityId) {
    final n = veces[entityId] ?? 0;
    final p = paneles[entityId] ?? 0;
    var total = 0;
    if (n >= 5) {
      total += 20;
    } else if (n >= 3) {
      total += 12;
    } else if (n >= 1) {
      total += 5;
    }
    if (p >= 2) {
      total += 8;
    } else if (p >= 1) {
      total += 5;
    }
    // Con techo: por muy usada que sea, nunca puede ganarle a un nombre dicho
    // con todas las letras (que vale 100).
    return total > 24 ? 24 : total;
  }

  /// Por qué suma, para poder enseñarlo.
  String? motivoDe(String entityId) {
    final n = veces[entityId] ?? 0;
    final p = paneles[entityId] ?? 0;
    if (n == 0 && p == 0) return null;
    final partes = <String>[
      if (n > 0) '$n autos',
      if (p > 0) '$p paneles',
    ];
    return 'la usas en ${partes.join(' y ')}';
  }

  bool get vacia => veces.isEmpty;

  @override
  String toString() => '${veces.length} entidades usadas';
}
