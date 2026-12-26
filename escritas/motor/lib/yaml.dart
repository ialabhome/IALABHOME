/// Genera el YAML de Home Assistant.
///
/// REGLAS:
///
/// **1. Si la situación tiene varios requisitos, van todos dentro del
/// disparador, y ADEMÁS se repiten en `condition:`.** Un `platform: template`
/// se cumple en el instante en que la plantilla pasa de falsa a verdadera. Con
/// dos disparadores, el segundo puede saltar cuando el primero ya no se
/// cumple, así que hay que volver a comprobar la situación entera antes de
/// actuar. Repetirla no es redundante: es lo que impide que actúe a destiempo.
///
/// **1 bis. AFINADA:** *«la regla debe
/// aplicarse solo cuando el bloque `trigger:` no garantiza por sí mismo toda la
/// situación necesaria para ejecutar la acción; un `for:` no es por sí mismo
/// otro disparador»*. Si el disparador es UNA sola plantilla con la situación
/// entera —o un `state` único que ya lleva su `for:`— al saltar, la situación
/// es cierta: repetirla debajo es evaluar lo mismo dos veces en el mismo
/// instante. Se repite cuando hay varias entradas en `trigger:`, o cuando
/// alguna dispara sin mirar la situación: una hora, una franja, el sol o un
/// mando. Y entonces se repite **haya uno o diez requisitos**: con «de 8:00 a
/// 22:00, puerta abierta, apaga aire» el reloj saltaba a las ocho y apagaba el
/// aire sin mirar la puerta.
///
/// **2. Sin comparador escrito, igualdad exacta.** «humedad 80%» es `== 80`.
/// Solo «más de» / «menos de» generan `>` / `<`. Ver `valor.dart`.
///
/// **3. Una `condition: time` no reevalúa al entrar en la franja.** Si a las
/// 8:30 ya se cumple todo y nada cambia, a las 9:00 no salta nadie: el reloj
/// no despierta a la automatización, solo le da permiso. Por eso la franja va
/// como condición Y ADEMÁS como `platform: time at:` de su hora de entrada.
///
/// Las magnitudes se leen a una variable y se validan con `is_number` antes de
/// comparar. Sin eso, un sensor que devuelve `unavailable` revienta la
/// plantilla y la automatización deja de funcionar sin decir por qué.
library;

import 'automatizacion.dart';
import 'calendario.dart';
import 'entidades.dart';
import 'texto.dart';
import 'valor.dart';
import 'vocabulario.dart';

/// Una llamada a un servicio de Home Assistant, lista para ejecutar.
///
/// Una ORDEN DIRECTA —«apaga luz recibidor»— no es una automatización: se hace
/// ahora y no se guarda nada. La app necesita las llamadas montadas, no un
/// YAML que tenga que volver a leer.
class Llamada {
  const Llamada(this.servicio, this.entidades, [this.datos = const {}]);

  /// `switch.turn_off`, `climate.set_temperature`…
  final String servicio;

  /// A qué entidades. Puede ser más de una: «apaga todas las luces».
  final List<String> entidades;

  /// `{'temperature': 22}`, `{'position': 70}`… Vacío casi siempre.
  final Map<String, Object> datos;

  String get dominio => servicio.split('.').first;

  @override
  String toString() =>
      '$servicio ${entidades.join(', ')}${datos.isEmpty ? '' : ' $datos'}';
}

String generarYaml(Automatizacion a) {
  // REGLA DEL USUARIO: si no entiende algo, no construye NADA. Antes, con
  // «manolo por 10s, apaga aire salón» se quedaba con la mitad que si
  // entendia y montaba una automatizacion que el usuario no habia pedido.
  // Media frase entendida no es una automatizacion a medias: es una frase que
  // no se ha entendido.
  if (a.avisos.isNotEmpty) {
    final lineas = a.avisos.map((v) => '#   $v').join('\n');
    final cabecera = Vocabulario.cargar()
        .msg('no_se_genera', {'n': '${a.avisos.length}'});
    return '# $cabecera\n$lineas';
  }
  // Una orden directa no es una automatizacion: no lleva disparador ni
  // condiciones, solo las llamadas a servicio. Se devuelven tal cual, listas
  // para ejecutar o para pegar en un script.
  if (a.esOrdenDirecta) {
    final b = StringBuffer();
    for (final accion in a.acciones) {
      b.write(_accion(accion, a));
    }
    return b.toString().trimRight();
  }
  // A MEDIAS, PERO DICIENDO QUE SE HA ENTENDIDO.
  //
  // Doce automatizaciones del usuario se llaman solo por su disparador —«fuga
  // de agua cocina», «hay humo», «puerta abierta»—: la accion vive dentro de
  // la automatizacion, no en el nombre. Responder «falta la accion» es un
  // callejon sin salida; decir QUE se ha entendido convierte eso en media
  // conversacion, y el usuario solo tiene que completar la otra mitad.
  if (!a.completa) {
    final voc = Vocabulario.cargar();
    if (a.situacion.isNotEmpty) {
      final que = a.situacion.map(_enPalabras).join(', ');
      return '# ${voc.msg('falta_accion_pero', {'situacion': que})}';
    }
    if (a.acciones.isNotEmpty) {
      final que = a.acciones.map((x) => '${_verbo(x.tipo)} ${_sobre(x)}').join(', ');
      return '# ${voc.msg('falta_situacion_pero', {'accion': que})}';
    }
    // UN MANDO ES UNA SITUACION. «boton dos clicks» a secas contestaba «falta
    // la situacion» teniendola delante: el mando estaba reconocido, con su
    // `device_id` y su subtipo. Lo que falta es la accion.
    final m = a.disparadorDispositivo;
    if (m != null) {
      return '# ${voc.msg('falta_accion_pero', {
            'situacion': '${m.nombre} ${m.subtipo ?? m.tipo}',
          })}';
    }
    return '# ${voc.msg(a.situacion.isEmpty ? 'falta_situacion' : 'falta_accion')}';
  }

  final b = StringBuffer();
  b.writeln('alias: ${_alias(a)}');
  b.writeln('description: ${Vocabulario.cargar().etq('generado')}');
  b.writeln('mode: single');

  final vars = <String, String>{};
  final terminos = [
    for (final r in a.situacion) ..._terminos(r, vars),
  ];
  final compuesto = a.situacion.length > 1;

  b.writeln('trigger:');
  // Un mando no publica estado: emite un evento. El `device_id` viene del
  // registro de dispositivos, y el subtipo de lo que ese aparato ofrece.
  final m = a.disparadorDispositivo;
  final calendarioDispara = _disparadorCalendario(a.calendario);
  // Cuantos requisitos llevan su propia espera: cada uno sale como disparador
  // aparte, con su `for:`, porque eso no cabe dentro de la plantilla.
  final conEspera =
      compuesto ? a.situacion.where((r) => r.duracion != null).length : 0;
  if (m != null) {
    b.writeln('  - domain: ${m.dominio}');
    b.writeln('    device_id: ${m.deviceId}');
    b.writeln('    type: ${m.tipo}');
    if (m.subtipo != null) b.writeln('    subtype: ${m.subtipo}');
    b.writeln('    trigger: device');
  }
  // La hora de entrada de la franja, como disparador. Ver la regla 3.
  b.write(calendarioDispara);
  if (compuesto) {
    b.write(_plantilla(
        '  - platform: template\n    value_template: >-', vars, terminos));
    // EL `for:` ES DE SU CONDICIÓN, NO DE TODA LA SITUACIÓN.
    //
    // AUDITORÍA: poniendo `for:` en el `platform:
    // template`, Home Assistant exige que **toda** la situación aguante ese
    // rato —persianas, cortinas, humedad, lluvia y la puerta—, cuando lo que se
    // pidió es que la PUERTA lleve 20 segundos abierta. No es lo mismo y casi
    // nunca se cumple.
    //
    // Cada requisito con duración va como su propio `platform: state` con su
    // `for:`. Así cada espera es la suya, y la plantilla de arriba sigue
    // vigilando el resto. La `condition:` de abajo vuelve a exigirlo todo.
    for (final r in a.situacion) {
      if (r.duracion == null) continue;
      b.write(_disparadorSimple(r));
    }
  } else if (a.situacion.isNotEmpty) {
    b.write(_disparadorSimple(a.situacion.single));
  }

  // ¿HACE FALTA REPETIR LA SITUACIÓN EN `condition:`?
  //
  // La regla 1 se mantiene, pero AFINADA. Su corrección (2026-08-16): «la regla
  // debe aplicarse solo cuando el bloque trigger: no garantiza por sí mismo
  // toda la situación necesaria para ejecutar la acción; un for: no es por sí
  // mismo otro disparador».
  //
  // Y es exacto. Si el `trigger:` es UNA sola plantilla con la situación
  // entera, al saltar esa plantilla es cierta: repetirla debajo es evaluarla
  // dos veces en el mismo instante para nada. Lo mismo con un `state` único que
  // ya lleva su `for:`: ese disparador ES la situación.
  //
  // Donde la regla sí protege, y ahí sigue igual que estaba:
  //   · varias entradas en `trigger:` —la plantilla mas el `for:` de alguien—,
  //     porque una puede saltar cuando la otra ya no se cumple;
  //   · una hora, una franja o el sol, que disparan sin mirar nada;
  //   · un mando, que dispara porque lo han pulsado.
  final entradas = (m != null ? 1 : 0) +
      (calendarioDispara.isEmpty ? 0 : 1) +
      (compuesto ? 1 + conEspera : (a.situacion.isEmpty ? 0 : 1));
  final disparaSinLaSituacion = m != null || calendarioDispara.isNotEmpty;
  // CON UN SOLO REQUISITO TAMBIEN. Aqui esto pedia `compuesto`, y por eso
  // «de 8:00 a 22:00, puerta abierta, apaga aire salón» salia sin comprobar
  // la puerta: a las 8:00 saltaba el reloj y apagaba el aire estuviera como
  // estuviera. Un requisito solo es una situacion igual que cinco.
  final repetirSituacion =
      a.situacion.isNotEmpty && (entradas > 1 || disparaSinLaSituacion);

  final franja = _condicionCalendario(a.calendario);
  if (repetirSituacion || franja.isNotEmpty) {
    b.writeln('condition:');
    // La franja y los días primero: fuera de horario no se mira nada más.
    b.write(franja);
    if (repetirSituacion) {
      b.write(_plantilla(
          '  - condition: template\n    value_template: >-', vars, terminos));
      // La plantilla dice que la puerta está abierta, pero no que lleve 20
      // segundos: eso no se puede escribir dentro. Si el que dispara es otro
      // requisito —el consumo baja de 1000 W— la espera de la puerta se
      // saltaría. Va como condición aparte, con su `for:`.
      for (final r in a.situacion) {
        if (r.duracion == null || r.esGrupo) continue;
        b.writeln('  - condition: state');
        b.writeln('    entity_id: ${r.entidades.single.id}');
        b.writeln('    state: "${_estadoHa(r.entidades.single, r.estado)}"');
        // (un climate con `for:` no llega aqui: sale por plantilla arriba)
        b.writeln('    for: "${r.duracion!.ha}"');
      }
    }
  }

  b.writeln('action:');
  for (final accion in a.acciones) {
    b.write(_accion(accion, a));
  }

  return b.toString().trimRight();
}

/// Un alias que se entienda de un vistazo en la lista de Home Assistant.
///
/// Nada de «4 cover»: el usuario tiene 73 automatizaciones y las nombra en
/// español llano —«puerta cerrada», «cierra persiana 15:00»—. El alias tiene
/// que decir la situación y la acción, no el dominio de HA.
String _alias(Automatizacion a) {
  final acc0 = a.acciones.first;
  final sobre0 = _sobre(acc0);

  // Una automatización puede no tener situación: «a las 9:00 enciende el aire»
  // solo tiene hora. El alias se hace entonces con el calendario.
  if (a.situacion.isEmpty && a.disparadorDispositivo != null) {
    final m = a.disparadorDispositivo!;
    return '${_capitalizar(m.nombre)} ${m.subtipo ?? m.tipo} · '
        '${_verbo(acc0.tipo)} $sobre0';
  }
  if (a.situacion.isEmpty) {
    final c = a.calendario;
    final desfase = c.desfaseSegundos == 0
        ? ''
        : ' ${c.desfaseSegundos < 0 ? '-' : '+'}${c.desfaseSegundos.abs() ~/ 60} min';
    final cuando = c.evento != null
        ? '${Vocabulario.cargar().etq(c.evento!)}$desfase'
        : c.instante != null
            ? '${Vocabulario.cargar().etq('a_las')} '
                '${c.instante!.substring(0, 5)}'
            : c.tieneFranja
                ? Vocabulario.cargar().etq('de_a', {
                    'a': c.desde!.substring(0, 5),
                    'b': c.hasta!.substring(0, 5),
                  })
                : c.dias.join('/');
    return '$cuando · ${_verbo(acc0.tipo)} $sobre0';
  }

  final r = a.situacion.first;
  final que = r.esGrupo ? _raizComun(r) : r.entidades.first.nombre;
  final estado = r.valor != null
      ? '${r.valor!.simbolo} ${_numConUnidad(r.valor!)}'
      : _enPalabra(r.estado, r.esGrupo);
  final acc = a.acciones.first;
  return '${_capitalizar(que)} $estado · ${_verbo(acc.tipo)} ${_sobre(acc)}';
}

/// QUE ENTIDAD SE HA ELEGIDO, DICHA POR SU `entity_id`.
///
/// AUDITORIA: «el resumen oculta la entidad elegida»,
/// «el usuario no sabe que sensor ha entendido el motor». Y con un grupo era
/// peor que oculto, era enganoso: «Temperaturas > 32» parece la frase que el
/// escribio —«temperatura fuera»— cuando dentro habia seis sensores.
///
/// El nombre no basta para revisar: dos aparatos suyos se llaman igual y el
/// `entity_id` es lo unico que no se repite. Va DETRAS de la linea entera y no
/// pegado al nombre a proposito: hay reglas que reescriben «nombre + estado»
/// —«pir invitados detectado»— buscando las dos palabras juntas.
///
/// No lleva ni una palabra de ningun idioma: son identificadores de Home
/// Assistant, iguales en los seis.
String _cuales(List<Entidad> entidades) {
  if (entidades.isEmpty) return '';
  final ids = entidades.map((e) => e.id).toList();
  if (ids.length == 1) return '   [${ids.single}]';
  return '   [${ids.length}: ${ids.join(', ')}]';
}

/// Un requisito dicho en cristiano, para poder ensenarlo.
String _enPalabras(Requisito r) {
  final quien = r.esGrupo ? _raizComun(r) : r.entidades.first.nombre;
  final que = r.valor != null
      ? '${r.valor!.simbolo} ${_numConUnidad(r.valor!)}'
      : _enPalabra(r.estado, r.esGrupo);
  final cuanto = r.duracion == null
      ? ''
      : ' ${Vocabulario.cargar().etq('durante')} ${r.duracion}';
  return '$quien $que$cuanto';
}

/// Sobre que actua: el aparato, cuantos, o el canal si es un aviso.
String _sobre(Accion a) {
  if (a.tipo == TipoAccion.opcion && a.opcion != null) {
    return '${a.opcion!.entidad.nombre} «${a.opcion!.opcion}»';
  }
  if (a.tipo == TipoAccion.notificar) {
    // El NOMBRE del canal, no el del servicio. «avisar send_message» no dice
    // nada; «avisar telegram» si. `telegram_bot.send_message` -> «telegram»,
    // `notify.alexa_media_echo_salon` -> «echo salón».
    final srv = a.canal?.servicio ?? '';
    if (srv.isEmpty) return Vocabulario.cargar().etq('verbo_notificar');
    final dominio = srv.split('.').first;
    final nombre = srv.split('.').last;
    if (dominio.endsWith('_bot')) {
      return dominio.substring(0, dominio.length - 4);
    }
    for (final p in ['alexa_media_', 'mobile_app_']) {
      if (nombre.startsWith(p)) {
        return nombre.substring(p.length).replaceAll('_', ' ');
      }
    }
    return nombre.replaceAll('_', ' ');
  }
  if (a.entidades.isEmpty) return '';
  return a.entidades.length > 1
      ? '${a.entidades.length} ${Vocabulario.cargar().etq('aparatos')}'
      : a.entidades.first.nombre;
}

/// «persiana invitados», «persiana salón»… → «persianas».
String _raizComun(Requisito r) {
  final primeras = r.entidades
      .map((e) => e.nombre.trim().split(RegExp(r'\s+')).first.toLowerCase())
      .toSet();
  if (primeras.length == 1) {
    final p = primeras.first;
    return p.endsWith('s') ? p : '${p}s';
  }
  return '${r.entidades.length} ${r.entidades.first.dominio}';
}

/// El estado dicho en el idioma de la app. Se llamaba `_enCastellano` y hacia
/// justo eso: escribir «abierta» aunque la app fuera en aleman. El plural
/// tambien es del idioma —en ingles y aleman no se pluraliza el adjetivo—.
String _enPalabra(String? estado, bool plural) {
  final voc = Vocabulario.cargar();
  final s = voc.etq('estado_${estado ?? 'on'}');
  return plural ? '$s${voc.etq('estado_plural')}' : s;
}

String _verbo(TipoAccion t) =>
    Vocabulario.cargar().etq('verbo_${t.name}');

String _capitalizar(String s) =>
    s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

String _plantilla(
    String cabecera, Map<String, String> vars, List<String> terminos) {
  final b = StringBuffer()..writeln(cabecera);
  for (final e in vars.entries) {
    b.writeln('      {% set ${e.value} = ${e.key} %}');
  }
  b.writeln('      {{');
  for (var i = 0; i < terminos.length; i++) {
    b.writeln('        ${i == 0 ? '' : 'and '}${terminos[i]}');
  }
  b.writeln('      }}');
  return b.toString();
}

/// Los términos Jinja de un requisito. Un grupo aporta uno por entidad: «las
/// cuatro persianas cerradas» son cuatro comprobaciones unidas por `and`, no
/// una sobre un grupo inventado.
List<String> _terminos(Requisito r, Map<String, String> vars) {
  final salida = <String>[];
  final union = r.cualquiera ? '\n        or ' : '\n        and ';
  for (final e in r.entidades) {
    if (r.valor != null) {
      final lectura = r.atributo != null
          ? "state_attr('${e.id}', '${r.atributo}')"
          : "states('${e.id}')";
      final nombreVar = 'v_${_variable(e.id)}_${vars.length}';
      vars[lectura] = nombreVar;
      salida.add('is_number($nombreVar) and '
          '($nombreVar | float) ${r.valor!.simbolo} ${_numDe(r.valor!, r.entidades)}');
    } else {
      salida.add(_encendidoNoEsOn(e, r.estado)
          ? "not is_state('${e.id}', 'off')"
          : "is_state('${e.id}', '${_estadoHa(e, r.estado)}')");
    }
  }
  // «CUALQUIERA de las persianas» une los suyos con `or` y va entre
  // parentesis: dentro manda el `or`, fuera se sigue exigiendo todo lo demas.
  if (r.cualquiera && salida.length > 1) {
    return ['(${salida.join(union)})'];
  }
  return salida;
}

/// El estado REAL que publica esa entidad para lo que el usuario ha dicho.
///
/// «la puerta cerrada» y «la persiana cerrada» se dicen igual y no valen lo
/// mismo. Por ejemplo:
///
///   binary_sensor.puerta_contact  →  off      (no «closed»)
///   cover.persiana_salon          →  open
///
/// La interfaz enseña «Abierto» en el contacto por su `device_class`, pero el
/// estado que hay que escribir en el YAML es `on`. Poner `to: "open"` en un
/// `binary_sensor` genera una automatización que no salta nunca — y no avisa:
/// simplemente no ocurre nada, que es el peor fallo posible.
/// «ENCENDIDO» EN UN CLIMATIZADOR NO ES `on`.
///
/// CASO REAL. «apaga el aire salón SI ESTA ENCENDIDO»
/// generaba `is_state('climate.aire_salon', 'on')`, y su aire publica `cool`.
/// Sus modos son `off`, `heat`, `cool`, `dry`, `fan_only`, `heat_cool` — lo
/// dice el propio aparato en `hvac_modes`— y `on` no esta entre ellos. Esa
/// comparacion es falsa SIEMPRE: YAML valido que no salta jamas, que es el peor
/// fallo posible.
///
/// Apagado si es un estado suyo de verdad, asi que:
///
///     encendido  ->  not is_state('climate.x', 'off')
///     apagado    ->  is_state('climate.x', 'off')
///
/// Y por eso un climate «encendido» no puede ir como `platform: state`: no hay
/// ningun `to:` que signifique «cualquier cosa menos off». Va por plantilla.
bool _encendidoNoEsOn(Entidad e, String? generico) =>
    e.dominio == 'climate' && (generico ?? 'on') != 'off' && generico != 'closed';

String _estadoHa(Entidad e, String? generico) {
  // Apagado si existe en un climatizador; encendido no. Ver [_encendidoNoEsOn].
  if (e.dominio == 'climate') {
    return (generico == 'off' || generico == 'closed') ? 'off' : 'on';
  }
  final g = generico ?? 'on';
  const binarios = {
    'binary_sensor', 'switch', 'light', 'input_boolean', 'fan',
    'automation', 'siren', 'humidifier',
  };
  if (binarios.contains(e.dominio)) {
    return switch (g) {
      'closed' || 'off' => 'off',
      _ => 'on',
    };
  }
  if (e.dominio == 'cover') {
    return switch (g) {
      'closed' || 'off' => 'closed',
      _ => 'open',
    };
  }
  if (e.dominio == 'lock') {
    return switch (g) {
      'closed' || 'off' => 'locked',
      _ => 'unlocked',
    };
  }
  return g;
}

/// REGLA DEL USUARIO: una `condition: time` no despierta a nadie.
///
/// «Si a las 8:30 ya se cumple todo y nada cambia, a las 9:00 no salta nadie.»
/// Cierto: el reloj solo da permiso, no reevalua. Por eso la hora de ENTRADA
/// de la franja se escribe ademas como disparador. Es el otro orden posible:
/// todo cumplido antes, y la hora llegando despues.
String _disparadorCalendario(Calendario c) {
  final b = StringBuffer();
  // El sol tiene disparador propio. Una hora fija no vale: el anochecer se
  // mueve casi tres horas entre junio y diciembre.
  if (c.evento != null) {
    b.writeln('  - platform: sun');
    b.writeln('    event: ${c.evento}');
    if (c.desfaseSegundos != 0) b.writeln('    offset: "${c.desfaseHa}"');
  }
  final hora = c.instante ?? c.desde;
  if (hora != null) {
    b.writeln('  - platform: time');
    b.writeln('    at: "$hora"');
  }
  return b.toString();
}

/// La franja y los dias, como condicion: fuera de horario no se actua.
String _condicionCalendario(Calendario c) {
  if (!c.tieneFranja && c.dias.isEmpty) return '';
  final b = StringBuffer('  - condition: time\n');
  if (c.tieneFranja) {
    // `after` es inclusivo y `before` exclusivo en Home Assistant.
    b.writeln('    after: "${c.desde}"');
    b.writeln('    before: "${c.hasta}"');
  }
  if (c.dias.isNotEmpty) {
    b.writeln('    weekday:');
    for (final d in c.dias) {
      b.writeln('      - $d');
    }
  }
  return b.toString();
}

String _num(Valor v) =>
    v.numero == v.numero.roundToDouble() ? '${v.numero.round()}' : '${v.numero}';

/// El número con su unidad, para leerlo.
///
/// Los símbolos van pegados —«30%», «25°»—, que es como se escriben; las
/// unidades con letras, separadas. Pegando siempre salía «Radiacion solar >
/// 500vatios» en el alias y en el resumen que se le enseña al usuario.
String _numConUnidad(Valor v) {
  final u = v.unidad.trim();
  if (u.isEmpty) return _num(v);
  final simbolo = !RegExp('^[a-z]', caseSensitive: false).hasMatch(u);
  return simbolo ? '${_num(v)}$u' : '${_num(v)} $u';
}

String _variable(String entityId) =>
    entityId.split('.').last.replaceAll(RegExp(r'[^a-z0-9_]'), '_');

String _disparadorSimple(Requisito r) {
  final b = StringBuffer();
  if (r.valor != null && r.atributo == null) {
    final clave = r.valor!.comparador == Comparador.mayor ? 'above' : 'below';
    if (r.valor!.esIgualdad) {
      // Igualdad exacta: `numeric_state` no sabe comparar por igual, así que
      // va por plantilla. Es la regla 2 del usuario, y es la diferencia entre
      // «humedad 80%» y «humedad más de 80%».
      final vars = <String, String>{};
      final t = _terminos(r, vars);
      return _plantilla(
          '  - platform: template\n    value_template: >-', vars, t);
    }
    b.writeln('  - platform: numeric_state');
    b.write(_entityIdYaml(r.entidades));
    b.writeln('    $clave: ${_numDe(r.valor!, r.entidades)}');
    return b.toString();
  }
  if (r.valor != null) {
    final vars = <String, String>{};
    final t = _terminos(r, vars);
    return _plantilla(
        '  - platform: template\n    value_template: >-', vars, t);
  }
  // OJO CON LOS GRUPOS. Un `platform: state` con varias entidades salta cuando
  // CUALQUIERA de ellas cambia a ese estado. Eso es justo lo que se quiere en
  // «cualquiera de las persianas cerrada», y justo lo contrario de «TODAS las
  // persianas cerradas», que exige las cuatro a la vez.
  //
  // Como el estado por defecto es «todas», un grupo va por plantilla salvo que
  // el usuario haya pedido «cualquiera».
  if (r.entidades.length > 1 && !r.cualquiera) {
    final vars = <String, String>{};
    final t = _terminos(r, vars);
    return _plantilla(
        '  - platform: template\n    value_template: >-', vars, t);
  }

  // UN CLIMATIZADOR NO SE PONE «on». Ver [_encendidoNoEsOn]: no hay ningun
  // `to:` que signifique «encendido», asi que va por plantilla.
  if (_encendidoNoEsOn(r.entidades.first, r.estado)) {
    final vars = <String, String>{};
    final t = _terminos(r, vars);
    return _plantilla(
        '  - platform: template\n    value_template: >-', vars, t);
  }

  b.writeln('  - platform: state');
  b.write(_entityIdYaml(r.entidades));
  // «pase DE cerrada A abierta»: el `from:` exige que venga de ahi. Sin el,
  // saltaria desde cualquier estado, incluido `unavailable`.
  if (r.estadoDesde != null) {
    b.writeln('    from: "${_estadoHa(r.entidades.first, r.estadoDesde)}"');
  }
  b.writeln('    to: "${_estadoHa(r.entidades.first, r.estado)}"');
  // La permanencia: «puerta abierta 20s» no salta al abrirla, sino cuando
  // lleva 20 segundos abierta.
  if (r.duracion != null) b.writeln('    for: "${r.duracion!.ha}"');
  return b.toString();
}

String _entityIdYaml(List<Entidad> entidades) {
  if (entidades.length == 1) return '    entity_id: ${entidades.single.id}\n';
  final b = StringBuffer('    entity_id:\n');
  for (final e in entidades) {
    b.writeln('      - ${e.id}');
  }
  return b.toString();
}

String _accion(Accion a, Automatizacion auto) {
  final b = StringBuffer();

  // El retardo va ANTES de la llamada: «apaga el aire dentro de 10 minutos»
  // dispara ya y espera. No confundir con el `for:` del disparador, que espera
  // a que la situacion aguante.
  if (a.retardo != null) {
    b.writeln('  - delay: "${a.retardo!.ha}"');
  }

  // Elegir una opcion de un `select`. El texto va EXACTO: Home Assistant no
  // acepta «sbu», acepta «Solar/Battery/Utility».
  if (a.tipo == TipoAccion.opcion && a.opcion != null) {
    b.writeln('  - service: ${a.opcion!.entidad.dominio}.select_option');
    b.writeln('    target:');
    b.writeln('      entity_id: ${a.opcion!.entidad.id}');
    b.writeln('    data:');
    b.writeln('      option: "${a.opcion!.opcion}"');
    return b.toString();
  }

  // Un aviso no tiene aparato: tiene canal y mensaje. Y el mensaje va tal cual
  // lo escribio el usuario, sin reescribir.
  // Elegir una opcion de un `select`. El texto va EXACTO: Home Assistant no
  // acepta «sbu», acepta «Solar/Battery/Utility».
  if (a.tipo == TipoAccion.opcion && a.opcion != null) {
    b.writeln('  - service: ${a.opcion!.entidad.dominio}.select_option');
    b.writeln('    target:');
    b.writeln('      entity_id: ${a.opcion!.entidad.id}');
    b.writeln('    data:');
    b.writeln('      option: "${a.opcion!.opcion}"');
    return b.toString();
  }

  if (a.tipo == TipoAccion.notificar) {
    final c = a.canal!;
    b.writeln('  - service: ${c.servicio}');
    b.writeln('    data:');
    if (c.objetivo != null) {
      b.writeln('      target:');
      b.writeln('        - ${c.objetivo}');
    }
    // SIN MENSAJE, SE CUENTA LA SITUACION. «avisa por telegram» dice por donde
    // avisar, no que decir; mandar un mensaje vacio es no avisar de nada. Se
    // usa el titulo, que ya describe lo que ha pasado y esta en su idioma.
    final texto = (a.mensaje ?? '').trim().isNotEmpty
        ? a.mensaje!.trim()
        : auto.situacion.isNotEmpty
            // Solo la situacion: quien recibe el aviso quiere saber QUE ha
            // pasado, no que se ha hecho con ello.
            ? _capitalizar(_enPalabras(auto.situacion.first))
            : _alias(auto);
    b.writeln('      message: "${texto.replaceAll('"', r'\"')}"');
    if (c.anuncio) {
      // Alexa: sin esto lo lee en voz normal; con `announce` suena como aviso.
      b.writeln('      data:');
      b.writeln('        type: announce');
    }
    return b.toString();
  }

  final dominio = a.entidades.first.dominio;

  // UNA ORDEN PUEDE LLEVAR APARATOS DE DISTINTA CLASE.
  //
  // «enciende la luz del garaje y el extractor del garaje» son un
  // `switch` y un `fan`. El servicio salia del PRIMERO —`switch.turn_on`— y se
  // le aplicaba tambien al ventilador: Home Assistant rechaza esa llamada y el
  // YAML parece correcto, que es la peor forma de fallar.
  final variosDominios =
      a.entidades.map((e) => e.dominio).toSet().length > 1;

  String servicio;
  switch (a.tipo) {
    case TipoAccion.encender:
      servicio = variosDominios
          ? 'homeassistant.turn_on'
          : (dominio == 'climate' ? 'climate.turn_on' : '$dominio.turn_on');
    case TipoAccion.apagar:
      servicio = variosDominios
          ? 'homeassistant.turn_off'
          : (dominio == 'climate' ? 'climate.turn_off' : '$dominio.turn_off');
    case TipoAccion.abrir:
      servicio = 'cover.open_cover';
    case TipoAccion.cerrar:
      servicio = 'cover.close_cover';
    case TipoAccion.posicion:
      servicio = 'cover.set_cover_position';
    case TipoAccion.pulsar:
      // Cada uno con el suyo: un boton se pulsa, un script se lanza, una
      // escena se aplica.
      servicio = switch (dominio) {
        'button' || 'input_button' => '$dominio.press',
        'script' => 'script.turn_on',
        'scene' => 'scene.turn_on',
        _ => 'homeassistant.turn_on',
      };
    case TipoAccion.notificar:
    case TipoAccion.opcion:
      servicio = 'notify.notify'; // no se llega: se tratan mas arriba
    case TipoAccion.desconocida:
      servicio = 'homeassistant.turn_on';
  }

  // UN SCRIPT SE LANZA, DIGA LO QUE DIGA EL VERBO.
  //
  // «cierra ventanas por del sol» es un script suyo llamado exactamente asi.
  // Al dejar que los scripts pudieran ser objetivo de «cerrar», salia
  // `cover.close_cover` apuntando a `script.sol`: un servicio de persiana
  // sobre un script. Home Assistant lo rechaza, y el YAML parece correcto.
  // El DOMINIO manda sobre el verbo cuando el aparato no tiene ese servicio.
  const seLanzan = <String, String>{
    'script': 'script.turn_on',
    'scene': 'scene.turn_on',
    'button': 'button.press',
    'input_button': 'input_button.press',
  };
  final propio = seLanzan[dominio];
  if (propio != null) servicio = propio;

  void llamada(String srv, [Map<String, String> datos = const {}]) {
    b.writeln('  - service: $srv');
    b.writeln('    target:');
    if (a.entidades.length == 1) {
      b.writeln('      entity_id: ${a.entidades.single.id}');
    } else {
      b.writeln('      entity_id:');
      for (final e in a.entidades) {
        b.writeln('        - ${e.id}');
      }
    }
    if (datos.isNotEmpty) {
      b.writeln('    data:');
      datos.forEach((k, v) => b.writeln('      $k: $v'));
    }
  }

  // «PONER» NO ES SIEMPRE UNA PERSIANA.
  //
  // «pon el aire salón a 22 grados» es `posicion`, y salia una llamada a
  // `cover.set_cover_position` apuntando a un `climate`: un servicio de
  // persiana sobre un climatizador. Home Assistant lo rechaza, y lo peor es que
  // la llamada buena —`climate.set_temperature`— salia justo debajo, asi que
  // parecia bien de un vistazo.
  //
  // Un `posicion` solo se escribe como persiana si el aparato ES una persiana.
  // En lo demas, el ajuste manda: la temperatura, la velocidad o el modo se
  // escriben mas abajo con su propio servicio.
  final esPersiana = dominio == 'cover';
  if (a.tipo == TipoAccion.posicion && !esPersiana) {
    // No se llama a nada aqui: los ajustes de abajo son la accion.
  } else if (a.tipo == TipoAccion.posicion && a.ajustes.posicion != null) {
    llamada(servicio, {'position': '${a.ajustes.posicion}'});
  } else {
    llamada(servicio);
  }

  // Los ajustes del climatizador van en llamadas aparte, cada una con su
  // servicio. Meterlos en `climate.turn_on` no funciona: HA no los acepta ahí.
  if (dominio == 'climate') {
    if (a.ajustes.hvac != null) {
      llamada('climate.set_hvac_mode', {'hvac_mode': a.ajustes.hvac!});
    }
    if (a.ajustes.ventilador != null) {
      llamada('climate.set_fan_mode', {'fan_mode': a.ajustes.ventilador!});
    }
    if (a.ajustes.temperatura != null) {
      llamada('climate.set_temperature', {
        'temperature': a.ajustes.temperatura! ==
                a.ajustes.temperatura!.roundToDouble()
            ? '${a.ajustes.temperatura!.round()}'
            : '${a.ajustes.temperatura}'
      });
    }
  }
  return b.toString();
}

/// Lo que se ha entendido, en cristiano, para enseñarlo ANTES del YAML.
///
/// El motor viejo preguntaba «¿es correcto?» con el disparador y la acción
/// escritos en palabras, y solo generaba el YAML tras confirmar. Saltar directo
/// al YAML obliga a leer YAML para saber si acertó, y eso no lo hace nadie de
/// un vistazo.
/// Los ajustes del aire EN EL IDIOMA DE LA APP: «modo frío, ventilador
/// fuerte, 20°». Antes salía «modo=cool ventilador=high temp=20.0», las
/// palabras de Home Assistant en inglés, y la voz las leía mezcladas con el
/// español. El YAML sigue llevando cool/high: eso es para Home Assistant.
String _ajustesEnPalabras(Ajustes j) {
  final v = Vocabulario.cargar();
  String etq(String clave, String siNo) {
    final t = v.etiquetas[clave];
    return (t == null || t.trim().isEmpty) ? siNo : t;
  }

  String valor(String prefijo, String crudo, Map<String, String> mapa) {
    final t = v.etiquetas['$prefijo$crudo'];
    if (t != null && t.trim().isNotEmpty) return t;
    for (final e in mapa.entries) {
      if (e.value == crudo) return e.key;
    }
    return crudo.replaceAll('_', ' ');
  }

  String numero(double n) =>
      n == n.roundToDouble() ? '${n.round()}' : '$n';
  return [
    if (j.hvac != null)
      '${etq('ajuste_modo', 'modo')} ${valor('modo_', j.hvac!, v.modosClima)}',
    if (j.ventilador != null)
      '${etq('ajuste_ventilador', 'ventilador')} '
          '${valor('vel_', j.ventilador!, v.velocidades)}',
    if (j.temperatura != null) '${numero(j.temperatura!)}°',
    if (j.posicion != null)
      '${etq('ajuste_posicion', 'posición')} ${j.posicion} %',
  ].join(', ');
}

String resumenDe(Automatizacion a) {
  final b = StringBuffer();
  final m = a.disparadorDispositivo;
  if (m != null) {
    b.writeln('✓ ${_capitalizar(m.nombre)} → ${m.subtipo ?? m.tipo}');
  }
  if (!a.calendario.vacio) {
    final c = a.calendario;
    if (c.evento != null) {
      b.writeln('✓ ${Vocabulario.cargar().etq(c.evento!)}'
          '${c.desfaseSegundos == 0 ? '' : ' ${c.desfaseHa}'}');
    }
    if (c.instante != null) {
      b.writeln('✓ ${Vocabulario.cargar().etq('a_las')} '
          '${c.instante!.substring(0, 5)}');
    }
    if (c.tieneFranja) {
      b.writeln('✓ ${Vocabulario.cargar().etq('de_a', {
            'a': c.desde!.substring(0, 5),
            'b': c.hasta!.substring(0, 5),
          })}');
    }
    if (c.dias.isNotEmpty) b.writeln('✓ ${c.dias.join('/')}');
  }
  for (final r in a.situacion) {
    b.writeln('✓ ${_capitalizar(_enPalabras(r))}${_cuales(r.entidades)}');
  }
  for (final x in a.acciones) {
    final ajustes = x.ajustes.vacio ? '' : '  (${_ajustesEnPalabras(x.ajustes)})';
    // EN UN AVISO, LO QUE HAY QUE COMPROBAR ES EL TEXTO.
    //
    // CASO REAL: en los detalles salia «→ Avisar
    // telegram» y ya. Todas las demas lineas llevan su `[entity_id]` para poder
    // revisarlas, y justo la del aviso se quedaba sin lo unico revisable que
    // tiene. Y es lo que mas facil se tuerce: el canal se resuelve contra los
    // servicios que existen, pero el mensaje sale de las palabras del usuario.
    final dicho = x.tipo == TipoAccion.notificar &&
            (x.mensaje ?? '').trim().isNotEmpty
        ? ': «${x.mensaje!.trim()}»'
        : '';
    // EL RETARDO SE VE EN EL DETALLE, NO SOLO EN EL YAML.
    //
    // «enciende la luz por un minuto» genera un apagado con `delay:`. En el
    // detalle salia «Apagar luz recibidor» a secas y no habia forma de saber
    // cuando se apaga sin abrir el YAML. La etiqueta sale del diccionario, asi
    // que se dice en el idioma de la app como todo lo demas.
    final espera = x.retardo == null
        ? ''
        : '  (${Vocabulario.cargar().etq('pasados')} ${x.retardo})';
    b.writeln('→ ${_capitalizar(_verbo(x.tipo))} ${_sobre(x)}$dicho$ajustes'
        '$espera'
        '${x.tipo == TipoAccion.notificar ? '' : _cuales(x.entidades)}');
  }
  // LO QUE NO SE HA USADO, DICHO EN LA MISMA PANTALLA.
  //
  // Se enseña DEBAJO de lo entendido y con la frase suya entre comillas, para
  // que sepa exactamente que trozo se ha quedado fuera y pueda reescribirlo.
  // Callarlo es presentar como correcta una automatizacion a la que le falta
  // algo que el escribio.
  for (final x in a.noUsados) {
    b.writeln('⚠ ${Vocabulario.cargar().etq('no_usado')}: «$x»');
  }
  // Las notas van con el mismo aviso visual pero ya traen la frase entera:
  // «No responde ahora mismo: «Solar assistant»...».
  for (final x in a.notas) {
    b.writeln('⚠ $x');
  }
  return b.toString().trimRight();
}

/// El número EN LA UNIDAD DEL SENSOR, no en la que se escribió.
///
/// AUDITORÍA: «consumo casa menos de 1kw» generaba
/// `< 1`, pero `sensor.iammeter_power` publica vatios: eso es «menos de 1 W»,
/// no «menos de 1 kW». La automatización sale perfecta y compara contra un
/// número mil veces menor.
///
/// Home Assistant dice en qué unidad publica cada sensor
/// (`unit_of_measurement`). Si el usuario escribe otra, se convierte. Los
/// prefijos son universales —kW es kW en los seis idiomas—, así que la tabla va
/// aquí y no en el diccionario.
double _enUnidadDelSensor(Valor v, List<Entidad> entidades) {
  final dicha = doblarDuro(v.unidad).replaceAll(' ', '');
  if (dicha.isEmpty || entidades.length != 1) return v.numero;
  final suya = doblarDuro(
    (entidades.single.atributos['unit_of_measurement'] ?? '').toString(),
  ).replaceAll(' ', '');
  if (suya.isEmpty || suya == dicha) return v.numero;

  // Cuántas unidades base vale cada una. Solo prefijos, no cambios de
  // magnitud: convertir grados a kelvin o Wh a W sería inventar.
  double? factor(String u) {
    const base = {'w', 'wh', 'a', 'v', 'va', 'hz', 'b', 'm', 'l', 'g', 'pa'};
    if (base.contains(u)) return 1;
    if (u.length > 1) {
      final resto = u.substring(1);
      if (base.contains(resto)) {
        return switch (u[0]) {
          'k' => 1000,
          'm' => 0.001,
          'g' => 1000000,
          'u' => 0.000001,
          _ => null,
        };
      }
    }
    return null;
  }

  final f1 = factor(dicha);
  final f2 = factor(suya);
  if (f1 == null || f2 == null || f2 == 0) return v.numero;
  return v.numero * f1 / f2;
}

/// El número ya convertido, escrito sin decimales si no hacen falta.
String _numDe(Valor v, List<Entidad> entidades) {
  final n = _enUnidadDelSensor(v, entidades);
  return n == n.roundToDouble() ? '${n.round()}' : '$n';
}

/// Las llamadas a servicio de una orden directa, ya montadas.
///
/// Una orden —«apaga luz recibidor»— se ejecuta ahora y no se guarda. La app
/// necesita las llamadas, no un YAML que tenga que volver a leer. Usa las
/// MISMAS reglas que el YAML: un script se lanza, un climatizador tiene sus
/// servicios propios y una persiana con altura es `set_cover_position`.
List<Llamada> llamadasDe(Automatizacion a) {
  final salida = <Llamada>[];
  for (final acc in a.acciones) {
    if (acc.tipo == TipoAccion.notificar) {
      final c = acc.canal;
      if (c == null) continue;
      salida.add(Llamada(c.servicio, const [], {
        'message': (acc.mensaje ?? '').trim().isEmpty
            ? _alias(a)
            : acc.mensaje!.trim(),
        if (c.objetivo != null) 'target': c.objetivo!,
        if (c.anuncio) 'data': {'type': 'announce'},
      }));
      continue;
    }
    if (acc.tipo == TipoAccion.opcion && acc.opcion != null) {
      salida.add(Llamada(
        '${acc.opcion!.entidad.dominio}.select_option',
        [acc.opcion!.entidad.id],
        {'option': acc.opcion!.opcion},
      ));
      continue;
    }
    if (acc.entidades.isEmpty) continue;

    // CADA APARATO CON SU SERVICIO.
    //
    // «enciende la luz del garaje y el extractor del garaje» es un
    // `switch` y un `fan` en la misma orden. El servicio salia del PRIMERO y
    // se le mandaba a los dos: `switch.turn_on` sobre `fan.extractor`, que
    // Home Assistant rechaza. Aqui no vale `homeassistant.turn_on` como en el
    // YAML: una orden directa se ejecuta llamando al servicio, y lo limpio es
    // una llamada por dominio.
    final porDominio = <String, List<String>>{};
    for (final e in acc.entidades) {
      (porDominio[e.dominio] ??= []).add(e.id);
    }
    if (porDominio.length > 1 &&
        (acc.tipo == TipoAccion.encender || acc.tipo == TipoAccion.apagar)) {
      final sufijo = acc.tipo == TipoAccion.encender ? 'turn_on' : 'turn_off';
      porDominio.forEach((dom, suyos) {
        salida.add(Llamada('$dom.$sufijo', suyos));
      });
      continue;
    }

    final ids = acc.entidades.map((e) => e.id).toList();
    final dominio = acc.entidades.first.dominio;
    const seLanzan = <String, String>{
      'script': 'script.turn_on',
      'scene': 'scene.turn_on',
      'button': 'button.press',
      'input_button': 'input_button.press',
    };
    final propio = seLanzan[dominio];
    final servicio = propio ??
        switch (acc.tipo) {
          TipoAccion.encender => '$dominio.turn_on',
          TipoAccion.apagar => '$dominio.turn_off',
          TipoAccion.abrir => 'cover.open_cover',
          TipoAccion.cerrar => 'cover.close_cover',
          TipoAccion.posicion => 'cover.set_cover_position',
          _ => 'homeassistant.turn_on',
        };

    final esPersiana = dominio == 'cover';
    if (acc.tipo == TipoAccion.posicion && !esPersiana) {
      // La orden son los ajustes de abajo, no una llamada de persiana.
    } else if (acc.tipo == TipoAccion.posicion && acc.ajustes.posicion != null) {
      salida.add(Llamada(servicio, ids, {'position': acc.ajustes.posicion!}));
    } else {
      salida.add(Llamada(servicio, ids));
    }

    if (dominio == 'climate') {
      if (acc.ajustes.hvac != null) {
        salida.add(Llamada(
            'climate.set_hvac_mode', ids, {'hvac_mode': acc.ajustes.hvac!}));
      }
      if (acc.ajustes.ventilador != null) {
        salida.add(Llamada('climate.set_fan_mode', ids,
            {'fan_mode': acc.ajustes.ventilador!}));
      }
      if (acc.ajustes.temperatura != null) {
        salida.add(Llamada('climate.set_temperature', ids,
            {'temperature': acc.ajustes.temperatura!}));
      }
    }
  }
  return salida;
}
