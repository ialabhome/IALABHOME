/// Horas, franjas, días de la semana y sol.
///
/// REGLA DEL USUARIO, y es la que decide todo lo de aquí:
///
///   «las 9:00 no es un disparador, es una condición»  …y a la vez…
///   una `condition: time` NO provoca reevaluación al entrar en la franja.
///
/// Las dos cosas son ciertas y juntas obligan a hacer lo mismo dos veces. Si a
/// las 8:30 ya se cumple todo y nada cambia, a las 9:00 no salta nadie: el
/// reloj no despierta a la automatización, solo le da permiso. Por eso una
/// franja se escribe **como condición** (fuera de horario no se actúa) **y
/// además como disparador** en su hora de entrada (todo listo antes, la hora
/// llegando después).
///
/// CUIDADO CON LOS NOMBRES: el usuario puede tener una luz llamada «luz
/// domingo». Por eso aquí no se arranca un día de en medio de una frase; solo
/// se reconoce el calendario cuando el segmento **no dice nada más**. Si queda
/// algo que pueda ser un aparato, no es calendario.
///
/// NADA DE ESTO ESTÁ ESCRITO EN DART. Los días, el sol y las palabras de franja
/// salen de `vocabulario/<idioma>.json`, los seis idiomas de la app. Estaban
/// aquí, solo en español: un usuario alemán que dijera «montags» se quedaba sin
/// `weekday:` y la automatización saltaba todos los días de la semana.
library;

import 'texto.dart';
import 'vocabulario.dart';

const _ordenDias = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

class Calendario {
  Calendario({
    this.desde,
    this.hasta,
    this.instante,
    this.dias = const [],
    this.diasSeguros = false,
    this.evento,
    this.desfaseSegundos = 0,
  });

  /// Inicio de la franja, `HH:MM:SS`.
  final String? desde;

  /// Fin de la franja, `HH:MM:SS`.
  final String? hasta;

  /// Una hora suelta: «a las 9:00». Es disparador, sin franja.
  final String? instante;

  /// Días en formato de Home Assistant: `mon`, `tue`…
  final List<String> dias;

  /// `sunrise` o `sunset`. El sol no es una hora fija: cambia cada dia, y por
  /// eso Home Assistant tiene un disparador propio para el.
  final String? evento;

  /// «30 minutos ANTES del amanecer» -> -1800. Positivo si es «despues».
  final int desfaseSegundos;

  /// Los días vienen de una forma que NO puede ser el nombre de un aparato:
  /// «de lunes a viernes», «fin de semana», «entre semana». Un día suelto no
  /// es seguro: el usuario puede tener una luz llamada «luz domingo».
  final bool diasSeguros;

  bool get vacio =>
      desde == null &&
      hasta == null &&
      instante == null &&
      dias.isEmpty &&
      evento == null;

  /// El desfase en el formato de Home Assistant: `-00:30:00`.
  String get desfaseHa {
    final signo = desfaseSegundos < 0 ? '-' : '';
    final t = desfaseSegundos.abs();
    String dd(int n) => n.toString().padLeft(2, '0');
    return '$signo${dd(t ~/ 3600)}:${dd((t % 3600) ~/ 60)}:${dd(t % 60)}';
  }

  bool get tieneFranja => desde != null && hasta != null;

  @override
  String toString() {
    final p = <String>[];
    if (evento != null) {
      p.add(desfaseSegundos == 0 ? evento! : '$evento $desfaseHa');
    }
    if (instante != null) p.add(instante!);
    if (tieneFranja) p.add('$desde → $hasta');
    if (dias.isNotEmpty) p.add(dias.join('/'));
    return p.join(' · ');
  }
}

/// La hora en formato de Home Assistant, o `null` si eso NO es una hora.
///
/// No se recorta al rango: se rechaza. «pon la persiana al 70» decia «al» y un
/// numero, y recortando 70 a 23 salia un `at: "23:00:00"` que el usuario no
/// habia pedido en ninguna parte. Un numero mayor que 23 sin dos puntos no es
/// una hora; es otra cosa —un porcentaje, un umbral— y hay que dejarla pasar.
String? _hora(String crudo) {
  final m = RegExp(r'(\d{1,2})(?::(\d{2}))?').firstMatch(crudo);
  if (m == null) return null;
  final h = int.parse(m.group(1)!);
  if (h > 23) return null;
  final min = int.parse(m.group(2) ?? '0');
  if (min > 59) return null;
  return '${h.toString().padLeft(2, '0')}:${min.toString().padLeft(2, '0')}:00';
}

String _aPatron(Iterable<String> frases) {
  final ordenadas = frases.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  if (ordenadas.isEmpty) return '(?!)';
  return ordenadas
      .map((f) => RegExp.escape(f).replaceAll(r'\ ', r'\s+'))
      .join('|');
}

/// Las expresiones del idioma activo. Se rehacen solas al cambiar de idioma.
class _Reglas {
  _Reglas(this.voc)
      : franja = RegExp(
          '\\b(?:${_aPatron(voc.horaDesde.keys)})\\s+'
          '(?:(?:${_aPatron(voc.horaMarca.keys)})\\s+)?'
          r'(\d{1,2}(?::\d{2})?)\s*'
          '(?:${_aPatron(voc.vaciasCalendario.keys)})?\\s*'
          '(?:${_aPatron(voc.horaHasta.keys)})\\s+'
          '(?:(?:${_aPatron(voc.horaMarca.keys)})\\s+)?'
          r'(\d{1,2}(?::\d{2})?)\b',
          caseSensitive: false,
        ),
        // «a las 9:00», «um 21». Exige la marca o los dos puntos: un «9» suelto
        // en «humedad 9%» no es una hora.
        instante = RegExp(
          '\\b(?:${_aPatron(voc.horaMarca.keys)})\\s+'
          r'(\d{1,2}(?::\d{2})?)\b|\b(\d{1,2}:\d{2})\b',
          caseSensitive: false,
        ),
        // EL SOL. No es una hora: cambia cada dia y cada estacion, por eso Home
        // Assistant trae disparador propio. «Al anochecer cierra las persianas»
        // con una hora fija estaria mal casi todo el ano.
        // Entre «antes» y la palabra del sol caben VARIAS palabras vacias:
        // «antes DEL anochecer», «antes DO anoitecer», «abans DE LA posta de
        // sol». Admitiendo solo una, el desfase se perdia y —peor— el «30
        // minutos» se leia como un `for:`, que es una automatizacion distinta.
        sol = RegExp(
          '(?:'
          r'(\d{1,3})\s*'
          '(${_aPatron(voc.tiempo.keys)})\\s*'
          ')?'
          '(${_aPatron(voc.antesDespues.keys)})?\\s*'
          '(?:(?:${_aPatron(voc.vaciasCalendario.keys)})\\s+)*'
          '\\b(${_aPatron(voc.sol.keys)})\\b',
          caseSensitive: false,
        ),
        rangoDias = RegExp(
          '\\b(?:${_aPatron(voc.horaDesde.keys)})\\s+'
          '(${_aPatron(voc.diasSemana.keys)})\\s+'
          '(?:${_aPatron(voc.horaHasta.keys)})\\s+'
          '(${_aPatron(voc.diasSemana.keys)})\\b',
          caseSensitive: false,
        ),
        grupos = RegExp('\\b(${_aPatron(voc.diasGrupo.keys)})\\b',
            caseSensitive: false),
        vacias = RegExp('\\b(?:${_aPatron(voc.vaciasCalendario.keys)})\\b',
            caseSensitive: false);

  final Vocabulario voc;
  final RegExp franja;
  final RegExp instante;
  final RegExp sol;
  final RegExp rangoDias;
  final RegExp grupos;
  final RegExp vacias;
}

_Reglas? _cache;

_Reglas get _r {
  final voc = Vocabulario.cargar();
  final c = _cache;
  if (c != null && identical(c.voc, voc)) return c;
  return _cache = _Reglas(voc);
}

/// Un día suelto, escrito de forma que no arrastre lo que tiene al lado.
RegExp _rxDia(String dia) =>
    RegExp('\\b${RegExp.escape(dia).replaceAll(r'\ ', r'\s+')}\\b',
        caseSensitive: false);

/// Lo que dice de calendario un texto. Nunca mira si hay aparatos: eso lo
/// decide quien llama, comprobando qué queda tras [sinCalendario].
Calendario calendarioDe(String texto) {
  final h = doblar(texto);
  final r = _r;
  final voc = r.voc;
  String? desde, hasta, instante;

  final f = r.franja.firstMatch(h);
  if (f != null) {
    desde = _hora(f.group(1)!);
    hasta = _hora(f.group(2)!);
    // Si alguno de los dos no es una hora, no hay franja.
    if (desde == null || hasta == null) {
      desde = null;
      hasta = null;
    }
  }
  if (desde == null) {
    // La PRIMERA que sea una hora de verdad, no la primera que lo parezca:
    // «pon la persiana AL 50 a las 9» casaba «al 50», que no es hora, y se
    // perdian las 9.
    for (final i in r.instante.allMatches(h)) {
      instante = _hora(i.group(1) ?? i.group(2)!);
      if (instante != null) break;
    }
  }

  // El sol manda sobre la hora: «30 minutos antes del amanecer» lleva un
  // numero que no es una hora del reloj.
  String? evento;
  var desfase = 0;
  final sol = r.sol.firstMatch(h);
  if (sol != null) {
    evento = voc.sol[sol.group(4)!.replaceAll(RegExp(r'\s+'), ' ')];
    final n = int.tryParse(sol.group(1) ?? '');
    if (n != null) {
      final segundos =
          n * (int.tryParse(voc.tiempo[sol.group(2)!.toLowerCase()] ?? '') ?? 60);
      // Sin decir «antes» o «despues», un desfase escrito se entiende ANTES:
      // «media hora antes» es lo que se dice; «media hora del amanecer», no.
      final cual = voc.antesDespues[sol.group(3)?.toLowerCase() ?? ''];
      desfase = cual == 'despues' ? segundos : -segundos;
      // Con sol, lo que hubiera parecido una hora suelta era el desfase.
      instante = null;
    }
  }

  final dias = <String>{};
  var seguros = false;
  final rango = r.rangoDias.firstMatch(h);
  if (rango != null) {
    final a = _ordenDias.indexOf(voc.diasSemana[rango.group(1)!] ?? '');
    final b = _ordenDias.indexOf(voc.diasSemana[rango.group(2)!] ?? '');
    if (a >= 0 && b >= 0) {
      seguros = true;
      for (var k = 0; k <= (b - a + 7) % 7; k++) {
        dias.add(_ordenDias[(a + k) % 7]);
      }
    }
  } else {
    for (final g in r.grupos.allMatches(h)) {
      final lista = voc.diasGrupo[g.group(1)!.replaceAll(RegExp(r'\s+'), ' ')];
      if (lista == null) continue;
      dias.addAll(lista.split(','));
      seguros = true;
    }
    for (final e in voc.diasSemana.entries) {
      if (_rxDia(e.key).hasMatch(h)) dias.add(e.value);
    }
  }

  final ordenados = _ordenDias.where(dias.contains).toList();
  return Calendario(
    desde: desde,
    hasta: hasta,
    instante: instante,
    dias: ordenados,
    diasSeguros: seguros,
    evento: evento,
    desfaseSegundos: desfase,
  );
}

/// El texto sin nada de calendario. Si queda algo, ese algo puede ser un
/// aparato y el segmento NO es calendario.
String sinCalendario(String texto) {
  final r = _r;
  var s = doblar(texto);
  s = s.replaceAll(r.sol, ' ');
  s = s.replaceAll(r.franja, ' ');
  s = s.replaceAll(r.instante, ' ');
  s = s.replaceAll(r.rangoDias, ' ');
  s = s.replaceAll(r.grupos, ' ');
  for (final d in r.voc.diasSemana.keys) {
    s = s.replaceAll(_rxDia(d), ' ');
  }
  s = s.replaceAll(r.vacias, ' ');
  return s.replaceAll(RegExp(r'[\s,]+'), ' ').trim();
}
