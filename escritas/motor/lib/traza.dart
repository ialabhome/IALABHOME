/// Por qué el motor contestó eso. **El informe que manda el usuario cuando algo
/// falla y no lo tienes delante.**
///
/// La forma: un bloque de campos fijos —quién ganó, qué entidad, de dónde salió
/// el dato, por qué se descartaron las otras— y debajo los pasos numerados,
/// rellenos con lo que decide este motor.
///
/// Y aquí no hay que inventar nada: los motivos ya existían y no los veía
/// nadie. Cada [Coincidencia] lleva sus puntos y sus razones, y el árbitro
/// lleva la confianza de cada módulo. Esto solo es el cable.
///
/// **Apagada no cuesta nada.** Mientras [activa] sea `null` cada punto de
/// enganche es una comparación contra `null` y se acabó: la app la enciende
/// solo cuando alguien abre el Debug, no en cada frase.
///
/// **No ejecuta nada y no sale sola.** Es texto, se lee y se comparte cuando el
/// usuario quiere. El PIN que decide quién la ve está en `pin.dart`.
library;

import 'entidades.dart';

/// De dónde salió el dato. Es la pregunta del usuario del 12 de agosto —«te doy
/// acceso a mis hass y tú no miras dentro»— convertida en un campo.
enum Fuente {
  /// `/api/states`. El estado vivo, tal cual lo publica Home Assistant.
  estado('HA_STATE'),

  /// `/api/services`. Qué servicios existen de verdad en esta casa.
  servicios('SERVICIOS'),

  /// Lovelace por websocket: qué hay puesto en las tarjetas.
  paneles('LOVELACE'),

  /// Registro de dispositivos por websocket: `device_id` y disparadores.
  registro('REGISTRO'),

  /// Lo que la app tenía guardado en memoria, no recién pedido.
  cache('APP_CACHE');

  const Fuente(this.etiqueta);
  final String etiqueta;
}

/// Una búsqueda de entidad con todo lo que se miró.
class Busqueda {
  Busqueda(this.texto, this.candidatas);

  /// El trozo de frase por el que se buscó, ya limpio de umbrales y verbos.
  final String texto;

  /// Todas las que puntuaron, de más a menos. Sin recortar: recortar es cosa
  /// de quien lo enseña, no de quien lo guarda.
  final List<Coincidencia> candidatas;
}

/// Qué se buscó, qué se eligió y qué se quedó fuera.
class Resolucion {
  Resolucion(this.papel, this.texto, this.elegidas, this.busquedas);

  /// `SITUACION 1`, `ACCION 2`… para poder señalar la línea que está mal.
  final String papel;
  final String texto;
  final List<Entidad> elegidas;
  final List<Busqueda> busquedas;

  /// Las candidatas de todas las búsquedas de esta resolución, sin repetir y
  /// de más puntos a menos.
  List<Coincidencia> get candidatas {
    final vistas = <String>{};
    final todas = <Coincidencia>[];
    for (final b in busquedas) {
      for (final c in b.candidatas) {
        if (vistas.add(c.entidad.id)) todas.add(c);
      }
    }
    todas.sort((a, b) => b.puntos.compareTo(a.puntos));
    return todas;
  }
}

class Traza {
  Traza._(this.pregunta) : cuando = DateTime.now();

  /// La traza que se está llenando, o `null` si el debug está apagado.
  static Traza? activa;

  static Traza empezar(String pregunta) => activa = Traza._(pregunta);

  static void apagar() => activa = null;

  final String pregunta;
  final DateTime cuando;

  String idioma = '';
  bool soloLectura = true;

  /// Qué se leyó de Home Assistant y en qué estado estaba, en palabras de la
  /// app: `estados`, `servicios`, `paneles`, `mandos`.
  final Map<String, String> fuentes = <String, String>{};

  /// El recorrido, en orden. Lo escriben el motor y la app.
  final List<String> pasos = <String>[];

  /// Lo que dijo el árbitro: quién gana, con qué confianza y por qué.
  String? veredicto;

  /// Cada requisito y cada acción con su entidad elegida.
  final List<Resolucion> resoluciones = <Resolucion>[];

  /// Lo que el motor no entendió. Se enseña siempre: es la diferencia entre
  /// decir «no lo tienes» e inventarse una entidad.
  List<String> avisos = const [];

  /// El YAML generado, o los comentarios que explican por qué no hay ninguno.
  String yaml = '';

  /// LO QUE LEYÓ EL USUARIO, entero.
  ///
  /// Sin esto el informe decía «tipo=noEntiendo» y ahí se quedaba: no había
  /// forma de saber QUÉ se le contestó —«Hay varios aparatos posibles. Di
  /// cuál: …»— que es justo lo que hay que leer para entender el fallo.
  String respuesta = '';

  /// Las búsquedas que todavía no se ha dicho para qué eran.
  final List<Busqueda> _sueltas = <Busqueda>[];

  /// Cuántas resoluciones lleva cada papel, para numerarlas.
  final Map<String, int> _cuenta = <String, int>{};

  // ── Los enganches. Todos estáticos y todos mudos si no hay traza ─────────

  static void paso(String mensaje) {
    final t = activa;
    if (t == null) return;
    final m = mensaje.trim();
    if (m.isNotEmpty) t.pasos.add(m);
  }

  static void fuente(String cual, String detalle) {
    activa?.fuentes[cual] = detalle.trim();
  }

  /// Lo llama [Instalacion.buscar] con todo lo que puntuó.
  static void buscada(String texto, List<Coincidencia> candidatas) {
    final t = activa;
    if (t == null || candidatas.isEmpty) return;
    t._sueltas.add(Busqueda(texto.trim(), List.unmodifiable(candidatas)));
  }

  /// Lo llama el resolutor de destino cuando ya ha elegido. Se lleva consigo
  /// las búsquedas sueltas: son las que hizo para decidir esto.
  static void resuelta(String papel, String texto, List<Entidad> elegidas) {
    final t = activa;
    if (t == null) return;
    final n = (t._cuenta[papel] = (t._cuenta[papel] ?? 0) + 1);
    t.resoluciones.add(Resolucion(
      '$papel $n',
      texto.trim(),
      List.unmodifiable(elegidas),
      List.unmodifiable(t._sueltas),
    ));
    t._sueltas.clear();
  }

  /// Las búsquedas que no acabaron en ninguna elección se tiran: eran intentos
  /// de otro camino y enseñarlas solo confunde.
  static void olvidarSueltas() => activa?._sueltas.clear();

  // ── El informe ───────────────────────────────────────────────────────────

  static const String marca = '--- IALABHOME DEBUG ---';

  /// Cuántas candidatas perdedoras se enseñan por resolución. Con 31 sensores
  /// de temperatura, enseñarlas todas es no enseñar ninguna.
  static const int _maxDescartes = 6;

  String formatear() {
    final b = StringBuffer()
      ..writeln(marca)
      ..writeln('CUANDO=${cuando.toLocal().toIso8601String().split('.').first}')
      ..writeln('PREGUNTA=${_o(pregunta)}')
      ..writeln('IDIOMA=${_o(idioma)} · SOLO LECTURA=${soloLectura ? 'si' : 'NO'}')
      ..writeln('FUENTES=${fuentes.isEmpty ? '—' : fuentes.entries.map((e) => '${e.key} ${e.value}').join(' · ')}')
      ..writeln('VEREDICTO=${_o(veredicto)}');

    for (final r in resoluciones) {
      b
        ..writeln()
        ..writeln('${r.papel}  «${r.texto}»');
      if (r.elegidas.isEmpty) {
        b.writeln('  ENTITY=— · NO SE ELIGIO NINGUNA');
      }
      for (final e in r.elegidas) {
        final c = r.candidatas.where((x) => x.entidad.id == e.id).toList();
        b
          ..writeln('  ENTITY=${e.id}')
          ..writeln('  FRIENDLY_NAME=${_o(e.nombre)} · STATE=${_o(e.estado)}'
              '${e.clase.isEmpty ? '' : ' · CLASE=${e.clase}'}'
              ' · SOURCE=${Fuente.estado.etiqueta}')
          ..writeln('  MOTIVO=${c.isEmpty ? 'nombrada sin competencia' : '${c.first.puntos} pts · ${c.first.razones.join(', ')}'}');
      }
      final elegidas = {for (final e in r.elegidas) e.id};
      final perdedoras =
          r.candidatas.where((c) => !elegidas.contains(c.entidad.id)).toList();
      if (perdedoras.isEmpty) {
        b.writeln('  DESCARTE=— (no competia nadie mas)');
      } else {
        for (var i = 0; i < perdedoras.length && i < _maxDescartes; i++) {
          final c = perdedoras[i];
          b.writeln('  ${i == 0 ? 'DESCARTE' : '        '}='
              '${c.entidad.id} · ${c.puntos} pts · ${c.razones.join(', ')}');
        }
        if (perdedoras.length > _maxDescartes) {
          b.writeln('         =… y ${perdedoras.length - _maxDescartes} mas '
              'por debajo de ${perdedoras[_maxDescartes - 1].puntos} pts');
        }
      }
    }

    if (avisos.isNotEmpty) {
      b.writeln();
      for (final a in avisos) {
        b.writeln('AVISO=$a');
      }
    }

    if (pasos.isNotEmpty) {
      b
        ..writeln()
        ..writeln('--- PASOS ---');
      for (var i = 0; i < pasos.length; i++) {
        b.writeln('${i + 1}. ${pasos[i]}');
      }
    }

    if (respuesta.trim().isNotEmpty) {
      b
        ..writeln()
        ..writeln('--- RESPUESTA ---')
        ..writeln(respuesta.trim());
    }

    if (yaml.trim().isNotEmpty) {
      b
        ..writeln()
        ..writeln('--- YAML ---')
        ..writeln(yaml.trim());
    }
    return b.toString().trimRight();
  }

  static String _o(String? v) =>
      (v == null || v.trim().isEmpty) ? '—' : v.trim();

  /// La respuesta del usuario, sin el bloque de debug pegado detrás.
  ///
  /// Del motor viejo, y por un motivo suyo: la traza se colaba en lo que leía
  /// el usuario. Aquí la traza va por su puerta —nunca dentro de la respuesta—
  /// pero esto se conserva porque el informe se pega en chats y correos.
  static String sinTraza(String texto) {
    final i = texto.indexOf(marca);
    return i < 0 ? texto.trim() : texto.substring(0, i).trimRight();
  }
}
