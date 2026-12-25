/// Las opciones de los `select`: un diccionario que Home Assistant regala.
///
/// Cada `select` publica sus opciones en los atributos. Eso son palabras que el
/// usuario puede decir y que **no hay que escribir en ningún diccionario**,
/// porque cambian con cada instalación:
///
///   select.axpert_output_source_priority_2
///     ['Utility first', 'Solar first', 'Solar/Battery/Utility']
///
/// En la casa de arriba hay 76 `select` con opciones. Es vocabulario propio de
/// esa casa —modos de inversor, velocidades, fuentes— y sale de los datos, no
/// de un fichero.
///
/// LAS SIGLAS TAMBIEN. El usuario dice «SBU» y la opción se llama
/// «Solar/Battery/Utility»: son sus iniciales. Lo explicó él mismo —«sbu,
/// solar, battery utility»— y es como se habla de un inversor. Se aceptan las
/// iniciales de cualquier opción de dos o más palabras.
library;

import 'entidades.dart';
import 'texto.dart';
import 'valor.dart';
import 'vocabulario.dart';

/// Una opción encontrada: qué `select` y qué valor exacto hay que ponerle.
class OpcionElegida {
  OpcionElegida(this.entidad, this.opcion, this.motivo);

  final Entidad entidad;

  /// El texto EXACTO de la opción, tal como lo espera Home Assistant.
  final String opcion;

  final String motivo;

  @override
  String toString() => '${entidad.id} → «$opcion» ($motivo)';
}

/// Las iniciales de una opción de varias palabras: «Solar/Battery/Utility» →
/// `sbu`. Devuelve vacío si es de una sola palabra.
String siglaDe(String opcion) {
  final trozos = doblarDuro(opcion.replaceAll(RegExp(r'[/\-_]'), ' '))
      .split(' ')
      .where((p) => p.length > 1)
      .toList();
  if (trozos.length < 2) return '';
  return trozos.map((p) => p[0]).join();
}

/// ¿La frase nombra ADEMÁS el aparato, aparte de la opción?
///
/// Hace falta cuando la opción es una palabra suelta como «on» o «auto»: sin
/// esto, cualquier frase con «on» encajaría con decenas de `select`.
/// ¿Esa palabra ya significa otra cosa en el idioma?
///
/// «on» y «off» son verbos —encender y apagar— antes que opciones de un
/// `select`. Sin esto, «enchufe baseado ON» dejaba de encender el enchufe y se
/// convertia en «elegir la opcion ON» de sus dos selects de configuracion.
bool _yaEsPalabraDelIdioma(String palabra) {
  final voc = Vocabulario.cargar();
  return voc.verbos.containsKey(palabra) ||
      voc.estados.containsKey(palabra) ||
      voc.presencia.containsKey(palabra);
}

bool _nombraElAparato(
    List<String> dichas, List<String> palabrasOpcion, Entidad e) {
  final otras = dichas.where((p) => !palabrasOpcion.contains(p));
  if (otras.isEmpty) return false;
  final donde = doblarDuro('${e.nombre} ${e.id}');
  return otras.any((p) => donde.split(' ').contains(p));
}

/// Busca una opción de `select` que encaje con lo que se ha dicho.
///
/// Devuelve `null` si no hay ninguna o si hay varias y ninguna destaca: elegir
/// a ciegas el modo de un inversor es de las peores cosas que puede hacer.
OpcionElegida? opcionDe(String texto, Instalacion casa) {
  final dichas = palabras(texto);
  if (dichas.isEmpty) return null;

  // UN NUMERO CON COMPARADOR ES UN UMBRAL, NUNCA UNA OPCION.
  //
  // «si la radiacion menos de 100, avisa» acababa poniendo el cargador del
  // inversor en 100, porque «100» es una de sus opciones. El disparador se
  // quedaba en `to: "on"` y la orden que salia no tenia nada que ver con lo
  // que se pidio. No depende del idioma: quien escribio «menos de» esta
  // comparando, no eligiendo.
  final umbrales = <String>{
    for (final v in valoresDe(texto))
      if (!v.esIgualdad) ...{
        v.numero.toString(),
        v.numero.toStringAsFixed(0),
      },
  };

  final candidatas = <({OpcionElegida elegida, int puntos})>[];

  for (final e in casa.entidades) {
    if (e.dominio != 'select' && e.dominio != 'input_select') continue;
    final opciones = e.atributos['options'];
    if (opciones is! List) continue;

    for (final crudo in opciones) {
      final opcion = crudo.toString();
      if (umbrales.contains(opcion.trim())) continue;
      final doblada = doblarDuro(opcion);
      final palabrasOpcion = palabras(opcion);
      final sigla = siglaDe(opcion);

      // La opción entera dicha tal cual: «solar first».
      //
      // EXIGE DOS PALABRAS O MAS. Una opcion de una sola palabra se colaba por
      // aqui y se saltaba los guardias de abajo: `input_select.airesalon_menu`
      // tiene una opcion llamada «apaga», asi que «Brasil apaga luz» acababa
      // poniendo el menu del aire en «apaga» en vez de tocar ninguna luz. Las
      // de una palabra se juzgan mas abajo, donde se les exige que ademas se
      // nombre el aparato.
      if (palabrasOpcion.length > 1 &&
          palabrasOpcion.every((p) => dichas.contains(p))) {
        candidatas.add((
          elegida: OpcionElegida(e, opcion, 'opcion «$opcion»'),
          puntos: 40 + palabrasOpcion.length * 10,
        ));
        continue;
      }
      // Por sus iniciales: «sbu».
      if (sigla.length >= 2 && dichas.contains(sigla)) {
        candidatas.add((
          elegida: OpcionElegida(e, opcion, 'siglas de «$opcion»'),
          puntos: 45,
        ));
        continue;
      }
      // Una opción de UNA SOLA PALABRA no identifica nada por si misma: «on»
      // es opción de 25 `select` de esta casa —todos los «Power outage
      // memory» y «Indicator mode»—, asi que «extractor on» disparaba una
      // ambigüedad de 25 aparatos. Para elegir una opción corta hay que decir
      // ADEMAS de qué aparato: «pon el ventilador en silencio».
      if (palabrasOpcion.length == 1 &&
          !_yaEsPalabraDelIdioma(doblada) &&
          dichas.contains(doblada) &&
          _nombraElAparato(dichas, palabrasOpcion, e)) {
        candidatas.add((
          elegida: OpcionElegida(e, opcion, 'opcion «$opcion»'),
          puntos: 35,
        ));
      }
    }
  }

  if (candidatas.isEmpty) return null;
  candidatas.sort((a, b) => b.puntos.compareTo(a.puntos));
  if (candidatas.length > 1 &&
      candidatas[0].puntos < candidatas[1].puntos + 5) {
    // Empate: varias entidades aceptan lo mismo. Preguntar, no elegir.
    return null;
  }
  return candidatas.first.elegida;
}

/// Las entidades que aceptarian esa opcion. Sirve para DECIR que hay varias en
/// vez de seguir buscando otra cosa: «pon el axpert en utility first» acababa
/// en `cover.set_cover_position` porque, al no decidirse la opcion, el «pon»
/// seguia su camino y encontraba una persiana. Callarse una ambigüedad y hacer
/// otra cosa es peor que no hacer nada.
List<Entidad> quienesAceptan(String texto, Instalacion casa) {
  final dichas = palabras(texto);
  if (dichas.isEmpty) return const [];
  final salida = <Entidad>[];
  for (final e in casa.entidades) {
    if (e.dominio != 'select' && e.dominio != 'input_select') continue;
    final opciones = e.atributos['options'];
    if (opciones is! List) continue;
    for (final crudo in opciones) {
      final opcion = crudo.toString();
      final ps = palabras(opcion);
      final sigla = siglaDe(opcion);
      final porPalabras = ps.length > 1 && ps.every(dichas.contains);
      final porSigla = sigla.length >= 2 && dichas.contains(sigla);
      final porUna = ps.length == 1 &&
          !_yaEsPalabraDelIdioma(doblarDuro(opcion)) &&
          dichas.contains(doblarDuro(opcion)) &&
          _nombraElAparato(dichas, ps, e);
      if (porPalabras || porSigla || porUna) {
        salida.add(e);
        break;
      }
    }
  }
  return salida;
}
