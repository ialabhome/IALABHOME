/// Quién contesta a una frase. **Aquí se decide, y en un solo sitio.**
///
/// EL FALLO DEL MOTOR VIEJO, y la razón de que exista este fichero:
///
/// Allí había decenas de módulos mirando el texto crudo por su cuenta, cada
/// uno capaz de reclamar la frase entera, y **ganaba el primero que casaba**.
/// El usuario tiene 73 automatizaciones nombradas en español llano —«puerta
/// cerrada», «apaga aire», «Apaga aire 7:30 menos carga SBU»—, así que el
/// gestor de automatizaciones reconocía casi cualquier frase. Resultado: una
/// frase con seis aparatos, cinco condiciones y un verbo de acción acababa en
/// «Automatización *Puerta cerrada* ya estaba activada», y el constructor no
/// llegaba a ejecutarse nunca.
///
/// No era que el motor analizara mal la frase: es que otro módulo la contestó
/// antes de analizarla.
///
/// LO QUE SE HACE AQUÍ: nadie reclama nada. Cada módulo **puntúa** —«esto
/// encaja conmigo, con esta confianza, por estas razones»— y un árbitro
/// único elige. Y las razones se enseñan: si elige mal, se ve POR QUÉ eligió
/// mal en vez de tener que adivinarlo leyendo código.
library;

import 'automatizacion.dart';
import 'entidades.dart';
import 'servicios.dart';
import 'texto.dart';
import 'traza.dart';

enum Modulo {
  /// Crear una automatización nueva.
  constructor,

  /// Activar, desactivar o revisar una automatización que ya existe.
  gestor,

  /// Nadie sabe. Mejor decirlo que inventar.
  ninguno,
}

class Candidatura {
  Candidatura(this.modulo, this.confianza, this.razones);

  final Modulo modulo;
  final int confianza;
  final List<String> razones;

  @override
  String toString() =>
      '${modulo.name.padRight(12)} ${confianza.toString().padLeft(3)}  '
      '${razones.join(' · ')}';
}

class Veredicto {
  Veredicto(this.ganador, this.candidaturas, this.automatizacion);

  final Modulo ganador;
  final List<Candidatura> candidaturas;

  /// Solo si gana el constructor.
  final Automatizacion? automatizacion;

  @override
  String toString() {
    final b = StringBuffer('VEREDICTO: ${ganador.name}\n');
    for (final c in candidaturas) {
      b.writeln('  ${c.modulo == ganador ? '→' : ' '} $c');
    }
    return b.toString().trimRight();
  }
}

/// Verbos que ordenan gestionar una automatización, no un aparato.
final _verbosGestion = RegExp(
  r'\b(activa|activar|desactiva|desactivar|habilita|deshabilita|'
  r'pausa|reanuda|borra|elimina|renombra|duplica|revisa|'
  r'enable|disable|pause|resume|review)\b',
  caseSensitive: false,
);

/// La palabra «automatización» dicha con todas las letras.
final _diceAutomatizacion = RegExp(
  r'\b(automatizacion(?:es)?|autos?|automation(?:s)?|rutina(?:s)?)\b',
  caseSensitive: false,
);

Veredicto decidir(String texto, Instalacion casa, [Servicios? servicios]) {
  final candidaturas = <Candidatura>[
    _puntuarConstructor(texto, casa, servicios),
    _puntuarGestor(texto, casa),
  ]..sort((a, b) => b.confianza.compareTo(a.confianza));

  final mejor = candidaturas.first;
  // Un empate no se resuelve a cara o cruz: si nadie destaca, nadie contesta.
  final gana = mejor.confianza >= 10 &&
      (candidaturas.length < 2 ||
          mejor.confianza >= candidaturas[1].confianza + 5);

  final modulo = gana ? mejor.modulo : Modulo.ninguno;
  // Las razones ya se calculaban para decidir; enseñarlas es esto y nada mas.
  Traza.activa?.veredicto = '${modulo.name} · '
      '${candidaturas.map((c) => '${c.modulo.name} ${c.confianza}'
          '${c.razones.isEmpty ? '' : ' (${c.razones.join(', ')})'}').join(' · ')}';
  return Veredicto(
    modulo,
    candidaturas,
    modulo == Modulo.constructor ? analizarFrase(texto, casa, servicios) : null,
  );
}

Candidatura _puntuarConstructor(
    String texto, Instalacion casa, Servicios? servicios) {
  final a = analizarFrase(texto, casa, servicios);
  final razones = <String>[];
  var puntos = 0;

  if (a.acciones.isNotEmpty) {
    puntos += 20;
    razones.add('${a.acciones.length} accion(es) con aparato');
  }
  if (a.situacion.isNotEmpty) {
    puntos += a.situacion.length * 8;
    razones.add('${a.situacion.length} requisito(s)');
  }
  if (!a.calendario.vacio) {
    puntos += 8;
    razones.add('calendario');
  }

  // Aparatos DISTINTOS resueltos. Es la señal más fuerte de que se está
  // describiendo algo nuevo: nadie nombra seis aparatos para activar una
  // automatización que ya existe.
  final ids = <String>{
    for (final r in a.situacion) ...r.entidades.map((e) => e.id),
    for (final x in a.acciones) ...x.entidades.map((e) => e.id),
  };
  if (ids.length >= 3) {
    puntos += 15;
    razones.add('${ids.length} entidades distintas');
  }

  if (a.avisos.isNotEmpty) {
    puntos -= a.avisos.length * 10;
    razones.add('-${a.avisos.length} sin resolver');
  }
  if (puntos < 0) puntos = 0;
  if (razones.isEmpty) razones.add('nada reconocible');
  return Candidatura(Modulo.constructor, puntos, razones);
}

Candidatura _puntuarGestor(String texto, Instalacion casa) {
  final razones = <String>[];
  var puntos = 0;

  final dice = _diceAutomatizacion.hasMatch(doblar(texto));
  final verbo = _verbosGestion.hasMatch(doblar(texto));

  if (dice) {
    puntos += 30;
    razones.add('dice «automatizacion»');
  }
  if (verbo) {
    puntos += 10;
    razones.add('verbo de gestion');
  }

  // Coincidencia con el nombre de alguna automatización suya.
  final pedidas = palabras(texto).toSet();
  Entidad? mejor;
  var mejorComunes = 0;
  var mejorSobran = 0;
  for (final e in casa.entidades) {
    if (e.dominio != 'automation') continue;
    final suyas = e.palabrasNombre.toSet();
    final comunes = suyas.intersection(pedidas).length;
    if (comunes < 2 && !(comunes == 1 && suyas.length == 1)) continue;
    if (comunes > mejorComunes) {
      mejorComunes = comunes;
      mejor = e;
      mejorSobran = pedidas.difference(suyas).length;
    }
  }

  if (mejor != null) {
    razones.add('«${mejor.nombre}» comparte $mejorComunes');
    puntos += mejorComunes * 5;

    // LA REGLA QUE FALTABA. Compartir palabras con un nombre no es nombrarlo.
    // «...la puerta esté cerrada...» comparte las dos palabras con la
    // automatización «puerta cerrada», pero la frase dice además persianas,
    // cortinas, humedad, consumo y un aire: todo eso SOBRA respecto al nombre,
    // y es la prueba de que no se habla de esa automatización.
    if (mejorSobran > 0) {
      puntos -= mejorSobran * 6;
      razones.add('-$mejorSobran palabras que el nombre no explica');
    }
  } else {
    razones.add('ningun nombre encaja');
  }

  if (puntos < 0) puntos = 0;
  return Candidatura(Modulo.gestor, puntos, razones);
}
