/// Los servicios que existen DE VERDAD en la instalación.
///
/// Sin esto habría que suponer nombres, y suponer es inventar. Lo que hay en
/// la casa del usuario, consultado a su Home Assistant:
///
///   notify.alexa_media                 genérico, necesita `target`
///   notify.alexa_media_echo_salon    uno POR CADA Echo
///   notify.alexa_media_echo_habitacion
///   notify.whatsapp
///   notify.persistent_notification
///   telegram_bot.send_message          NO existe `notify.telegram`
///
/// El motor viejo daba `service: tts.speak` con `entity_id: tts.google_en_com`
/// para hablar por un Echo, y el usuario contestó «no encuentra la entidad
/// notify alexa media, has cagado». Alexa Media Player expone **servicios**,
/// no entidades: nunca aparecen en `states` y no hay nada que resolver ahí.
///
/// Y si el canal que pide no existe —«avísame por telegram» sin telegram
/// configurado— se dice. No se manda por otro sitio.
library;

import 'dart:convert';
import 'dart:io';

import 'entidades.dart';
import 'texto.dart';
import 'vocabulario.dart';

class Servicios {
  Servicios(this.disponibles);

  /// `dominio.servicio` de todo lo que existe.
  final Set<String> disponibles;

  /// Desde la lista TAL COMO LA DEVUELVE `/api/services`.
  static Servicios desdeLista(List<Map<String, dynamic>> crudo) {
    final salida = <String>{};
    for (final d in crudo) {
      final dominio = (d['domain'] ?? '').toString();
      final servicios = d['services'];
      if (servicios is Map) {
        for (final s in servicios.keys) {
          salida.add('$dominio.$s');
        }
      }
    }
    return Servicios(salida);
  }

  static Servicios desdeFichero(String ruta) {
    final f = File(ruta);
    if (!f.existsSync()) return Servicios(const {});
    final crudo = jsonDecode(f.readAsStringSync()) as List<dynamic>;
    final salida = <String>{};
    for (final d in crudo.cast<Map<String, dynamic>>()) {
      final dominio = (d['domain'] ?? '').toString();
      final servicios = d['services'];
      if (servicios is Map) {
        for (final s in servicios.keys) {
          salida.add('$dominio.$s');
        }
      }
    }
    return Servicios(salida);
  }

  bool tiene(String servicio) => disponibles.contains(servicio);

  /// Los `notify.*` que hay.
  List<String> get notificadores =>
      disponibles.where((s) => s.startsWith('notify.')).toList()..sort();
}

/// A dónde mandar un aviso, ya resuelto contra los servicios reales.
class Canal {
  Canal(this.servicio, {this.objetivo, this.anuncio = false});

  /// `notify.alexa_media_echo_salon`, `telegram_bot.send_message`…
  final String servicio;

  /// Solo cuando el servicio genérico lo necesita.
  final String? objetivo;

  /// Alexa: `data: {type: announce}` para que suene como anuncio.
  final bool anuncio;

  @override
  String toString() =>
      servicio + (objetivo == null ? '' : ' → $objetivo');
}

/// Las palabras que nombran un canal de avisos, sueltas.
///
/// El usuario nombra seis automatizaciones asi: «ventana dormitorio telegram»,
/// «puerta_telegram», «salon_telegram». El canal es la ACCION y lo de delante
/// es el disparador, todo en la misma frase y sin verbo. Decir «telegram» ya
/// es decir «avisame por telegram».
/// Las palabras salen del diccionario del idioma. `telegram` y `whatsapp` son
/// marcas y no cambian; «movil» y «telefono» si —`handy`, `mobiel`, `telemovel`—.
RegExp get canalSuelto => RegExp(
      r'\b(?:' + patronDe(Vocabulario.cargar().canales.keys) + r')\b',
      caseSensitive: false,
    );

/// El canal generico que nombra un texto: `telegram`, `whatsapp`, `movil`,
/// `alexa`. Que servicio existe de verdad lo dice Home Assistant, no esto.
String? _canalGenerico(String h) {
  final canales = Vocabulario.cargar().canales;
  // La palabra mas larga primero, por si una es parte de otra.
  final claves = canales.keys.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  for (final k in claves) {
    if (RegExp(r'\b' + RegExp.escape(k).replaceAll(r'\ ', r'\s+') + r'\b')
        .hasMatch(h)) {
      return canales[k];
    }
  }
  return null;
}

/// El texto sin la palabra del canal, para poder buscar el disparador.
String sinCanal(String texto) => quitarPorPosicion(texto, canalSuelto);

/// Resuelve «por alexa», «en el echo del salón», «por telegram»…
///
/// Devuelve `null` si el canal no existe en la casa. Entonces hay que decirlo,
/// no buscar un sustituto: mandar por WhatsApp lo que pidió por Telegram es
/// exactamente el tipo de invención que no queremos.
Canal? resolverCanal(String texto, Servicios servicios, Instalacion casa) {
  final h = doblarDuro(texto);

  final cual = _canalGenerico(h);

  if (cual == 'telegram') {
    return servicios.tiene('telegram_bot.send_message')
        ? Canal('telegram_bot.send_message')
        : null;
  }
  if (cual == 'whatsapp') {
    return servicios.tiene('notify.whatsapp') ? Canal('notify.whatsapp') : null;
  }
  if (cual == 'movil') {
    final movil = servicios.disponibles
        .firstWhere((s) => s.startsWith('notify.mobile_app_'), orElse: () => '');
    return movil.isEmpty ? null : Canal(movil);
  }

  if (cual == 'alexa') {
    // ¿Ha nombrado un Echo concreto? «avisa por alexa salón», «echo
    // habitacion». Se busca su servicio propio, que es mas fiable que el
    // generico con `target`.
    final candidatos = casa
        .buscar(texto, dominios: {'media_player'})
        .where((c) => c.puntos > 0)
        .toList();
    for (final c in candidatos) {
      final propio = 'notify.alexa_media_${c.entidad.id.split('.').last}';
      if (servicios.tiene(propio)) return Canal(propio, anuncio: true);
    }
    // Sin nombrar cual: solo vale si hay UNO. Con dos Echos hay que decir el
    // nombre.
    final todos = servicios.disponibles
        .where((s) =>
            s.startsWith('notify.alexa_media_') &&
            !s.endsWith('_last_called') &&
            !s.endsWith('_this_device'))
        .toList();
    if (todos.length == 1) return Canal(todos.single, anuncio: true);
    return null;
  }

  // Sin canal dicho: la notificación del propio Home Assistant.
  if (servicios.tiene('notify.persistent_notification')) {
    return Canal('notify.persistent_notification');
  }
  return servicios.tiene('notify.notify') ? Canal('notify.notify') : null;
}
