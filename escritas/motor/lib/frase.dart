/// El análisis único de la frase. Se hace UNA vez y manda.
///
/// En el motor viejo no existía esto: cada módulo releía el texto original con
/// sus propias expresiones regulares, y lo que uno reescribía el siguiente ya
/// no lo veía igual. De ahí salían fallos imposibles de seguir, como que un
/// trozo de la acción («el aire») acabara resuelto como categoría colectiva y
/// encendiera dos climatizadores.
///
/// Aquí la frase se parte una vez en segmentos, cada uno guarda **cómo** se
/// cortó, y a partir de ahí nadie vuelve a mirar el texto crudo.
library;

import 'calendario.dart';
import 'duracion.dart';
import 'texto.dart';
import 'valor.dart';
import 'vocabulario.dart';

/// Por dónde se cortó un segmento respecto al anterior.
///
/// Importa, y mucho. Una coma separa cosas de verdad; una «y» muchas veces no
/// —«ventilador alto **y** temperatura de 23 grados» son dos ajustes del mismo
/// aparato, no dos acciones—. Guardar el tipo de corte permite volver a unir
/// más adelante sin tener que readivinar la frase.
enum Corte {
  inicio,
  coma,
  conjuncion,

  /// «entonces», «así que»: separa de verdad, y siempre acción.
  entonces,
}

class Segmento {
  Segmento({
    required this.texto,
    required this.corte,
    required this.posicion,
  })  : doblado = doblarDuro(texto),
        duracion = duracionDe(texto),
        // El tiempo se saca ANTES de buscar magnitudes. Si no, «puerta
        // abierta 20s» lee el 20 como un umbral sobre un contacto, que no
        // publica ningun numero: la automatizacion no salta nunca.
        valores = valoresDe(sinDuracion(texto));

  /// Tal cual lo escribió el usuario. No se toca nunca.
  final String texto;

  /// Doblado, para comparar.
  final String doblado;

  final Corte corte;

  /// Orden dentro de la frase, empezando en 0.
  final int posicion;

  /// Los números con su comparador y unidad que aparecen en este segmento.
  final List<Valor> valores;

  /// «20s», «2 minutos», «media hora». Nunca es una magnitud.
  final Duracion? duracion;

  List<String> get palabrasContenido => palabras(texto);

  bool get vacio => doblado.isEmpty;

  @override
  String toString() => '[$posicion ${corte.name}] «$texto»'
      '${valores.isEmpty ? '' : ' ${valores.join(' · ')}'}'
      '${duracion == null ? '' : ' durante $duracion'}';
}

class Frase {
  Frase._(this.original, this.segmentos);

  /// La frase entera, tal cual. Un mensaje dictado se cita desde aquí.
  final String original;

  final List<Segmento> segmentos;

  // «entonces», «así que»: corta de verdad. Del diccionario del idioma, que
  // en alemán es «dann» y en neerlandés «dan».
  static RegExp get _entonces => RegExp(
        r'\b(?:' +
            patronDe(Vocabulario.cargar().conectorFuerte.keys) +
            r')\b',
        caseSensitive: false,
      );

  // «y» / «e» como separador. Se corta, pero marcándolo como conjunción para
  // poder deshacerlo: es el corte que más veces sobra.
  static RegExp get _conjuncion => RegExp(
        r'\s+(?:' + patronDe(Vocabulario.cargar().conectorY.keys) + r')\s+',
        caseSensitive: false,
      );

  static Frase analizar(String textoDictado) {
    // Los números escritos con letras se pasan a cifra ANTES de cortar nada:
    // «cuarenta y cinco» lleva dentro una «y», que es justo por donde se
    // parte la frase, y partido ahí no queda ningún número.
    final texto = expandirNumeros(textoDictado);
    final segmentos = <Segmento>[];
    var posicion = 0;

    void crear(String texto, Corte corte) => segmentos.add(
          Segmento(texto: texto, corte: corte, posicion: posicion++),
        );

    void anadir(String trozo, Corte corte) {
      final limpio = trozo.trim().replaceAll(RegExp(r'^[,;\s]+|[,;\s]+$'), '');
      if (limpio.isEmpty) return;

      // UMBRAL Y ACCION PEGADOS, SIN COMA.
      //
      // «radiation mas de 600 aires on» es como escribe el usuario de verdad.
      // Sin coma todo cae en un segmento, y entonces el 600 deja de ser un
      // disparador `numeric_state above: 600` y acaba como `== 600` dentro de
      // una plantilla: sobre un sensor de radiacion eso no salta JAMAS. Es el
      // peor fallo posible, porque el YAML es valido y no da ningun error.
      //
      // Se corta justo detras del umbral cuando lo que viene despues es una
      // accion —un verbo o un estado—. Es la coma que no escribio.
      var fin = finDeUmbralExplicito(limpio);
      // «abierta MAS DE 10 MINUTOS avisame»: si detras del numero va una
      // unidad de tiempo, no era un umbral sino una duracion, y la unidad es
      // suya. Cortando antes de ella, «minutos» se iba con la accion y el 10
      // acababa como `> 10`. Con coma ya
      // salia bien: esto es la coma que no escribio, un poco mas alla.
      if (fin != null && fin < limpio.length) {
        final cola = limpio.substring(fin);
        final hueco = cola.length - cola.trimLeft().length;
        final unidad = RegExp(
                r'^(?:' + patronDe(Vocabulario.cargar().tiempo.keys) + r')\b')
            .firstMatch(doblar(cola.trimLeft()));
        if (unidad != null) fin = fin + hueco + unidad.end;
      }
      if (fin != null && fin < limpio.length) {
        final resto = limpio.substring(fin).trim();
        if (resto.isNotEmpty && _pareceAccion(resto)) {
          crear(limpio.substring(0, fin).trim(), corte);
          crear(resto, Corte.coma);
          return;
        }
      }

      // SITUACION Y ORDEN PEGADAS, SIN COMA.
      //
      // «cuando todas las persianas estén cerradas ENCIENDE el aire», «puerta
      // cerrada 20s ENCIENDE luz salón», «30 minutos antes del amanecer
      // ENCIENDE la calefacción». Es como escribe la gente, y sin la coma todo
      // caia en un segmento que no era ni situacion ni accion.
      final orden = _dondeEmpiezaLaOrden(limpio);
      if (orden != null) {
        crear(limpio.substring(0, orden).trim(), corte);
        crear(limpio.substring(orden).trim(), Corte.coma);
        return;
      }

      // LA ORDEN DELANTE Y EL DISPARADOR DETRAS.
      //
      // Todo lo de arriba da por hecho que lo primero es la situacion, porque
      // asi escribe el usuario: «puerta abierta 20s, apaga aire». Sus 103
      // automatizaciones estan asi y ninguna lleva un «cuando».
      //
      // Pero el editor de Home Assistant llama a sus tres secciones WHEN / AND
      // IF / THEN DO, y en los foros la gente escribe «turn on the kitchen
      // light when motion is detected». Al reves. Y sin nada que cortara la
      // frase, TODO caia dentro de la accion: «enciende el aire cuando la
      // temperatura pase de 32» no era una automatizacion, era una ORDEN
      // DIRECTA que encendia el aire en ese momento —y se tragaba el 32 como
      // temperatura del climatizador—. Seis de nueve frases bien escritas
      // ejecutaban algo en vez de guardarlo.
      //
      // Su regla, textual (2026-08-16): «la regla seria accion primero,
      // enciende aire, y reaccion despues, temperatura mas de 32».
      final situacion = _dondeEmpiezaLaSituacion(limpio);
      if (situacion != null) {
        crear(limpio.substring(0, situacion).trim(), corte);
        crear(limpio.substring(situacion).trim(), Corte.coma);
        return;
      }

      crear(limpio, corte);
    }

    // Primero por comas y punto y coma, que son los cortes fuertes. Los puntos
    // suspensivos tambien: son una pausa, y el usuario los escribe.
    final porComas = texto.split(RegExp(r'[,;…]|\.\.\.'));
    for (var i = 0; i < porComas.length; i++) {
      final trozo = porComas[i];
      final corteBase = i == 0 ? Corte.inicio : Corte.coma;

      // Dentro de cada trozo, «entonces» manda sobre «y». Pero nunca se corta
      // por dentro de un comparador: ver [tramosDeComparador].
      final conEntonces = _partirFuera(trozo, _entonces);
      for (var j = 0; j < conEntonces.length; j++) {
        final sub = conEntonces[j];
        final corteSub = j == 0 ? corteBase : Corte.entonces;

        final porY = _partirFuera(sub, _conjuncion);
        for (var k = 0; k < porY.length; k++) {
          anadir(porY[k], k == 0 ? corteSub : Corte.conjuncion);
        }
      }
    }

    return Frase._(texto, segmentos);
  }

  /// Todos los valores de la frase, en orden.
  List<Valor> get valores =>
      [for (final s in segmentos) ...s.valores];

  @override
  String toString() => segmentos.join('\n');
}

/// Parte por [separador], SALTANDOSE lo que caiga dentro de un comparador.
///
/// Sin esto, en neerlandes «meer DAN 600» se partia en dos: «dan» es a la vez
/// «que» de comparacion y «entonces» de conector. Lo mismo puede pasarle a
/// cualquier idioma donde una palabra haga los dos papeles.
List<String> _partirFuera(String texto, RegExp separador) {
  final prohibidos = tramosDeComparador(texto);
  bool dentro(int i) =>
      prohibidos.any((t) => i >= t.inicio && i < t.fin);

  final trozos = <String>[];
  var desde = 0;
  for (final m in separador.allMatches(texto)) {
    if (dentro(m.start)) continue;
    trozos.add(texto.substring(desde, m.start));
    desde = m.end;
  }
  trozos.add(texto.substring(desde));
  return trozos;
}

/// ¿Este trozo suelto pide que se haga algo? Un verbo —«apaga»— o un estado
/// —«on», «encendido»— bastan. No se mira si el aparato existe: eso es trabajo
/// de otro, y aqui solo se decide donde cortar.
bool _pareceAccion(String texto) {
  final voc = Vocabulario.cargar();
  for (final p in palabras(texto)) {
    if (voc.verbos.containsKey(p) || voc.estados.containsKey(p)) return true;
  }
  return false;
}

/// Dónde empieza la orden dentro de un segmento que ya venía describiendo una
/// situación, o `null` si no hay tal cosa.
///
/// TRES CANDADOS, y los tres hacen falta:
///
/// 1. **El verbo no puede ser también un estado.** «radiation mas de 600 aires
///    ON» lleva «on», que es verbo y estado a la vez; ese caso lo resuelve el
///    corte por umbral, no este.
/// 2. **El verbo no puede ser de aviso.** El canal va DELANTE cuando se dice
///    «echo salón habla puerta abierta», y cortar ahí dejaba el Echo huérfano.
/// 3. **Delante tiene que haber una situación de verdad** —un estado, un
///    umbral, una duración o algo de calendario—. Sin esto, «lanza enciende tv»
///    se partiría en dos, y «enciende tv» es el nombre de un script suyo.
int? _dondeEmpiezaLaOrden(String texto) {
  final voc = Vocabulario.cargar();

  // Se recorren las palabras SOBRE EL TEXTO ORIGINAL. Doblarlo entero y contar
  // ahi no vale: `doblarDuro` quita signos y junta espacios, asi que el indice
  // dejaria de señalar al mismo sitio y el corte caeria donde no es.
  for (final m in RegExp(r'[^\s]+').allMatches(texto)) {
    final inicio = m.start;
    if (inicio == 0) continue; // Un imperativo al principio no parte nada.
    final palabra = doblarDuro(m.group(0)!);
    if (palabra.isEmpty) continue;

    final papel = voc.verbos[palabra];
    if (papel == null || papel == 'notificar') continue;
    if (voc.estados.containsKey(palabra)) continue;

    // 4. La orden tiene que tener OBJETO. «riego 19:00 Off» acaba en un
    //    verbo suelto: cortando ahi, el «Off» se queda sin aparato al que
    //    aplicarse y se pierde una automatizacion que antes salia entera.
    final despues = texto.substring(m.end);
    if (palabras(despues).isEmpty) continue;

    final antes = texto.substring(0, inicio);
    if (!_describeSituacion(antes)) continue;
    return inicio;
  }
  return null;
}

/// ¿Este segmento empieza declarando un disparador? «cuando la puerta esté
/// abierta», «when motion is detected».
///
/// Hace falta fuera de aquí: un trozo suelto detrás de un aviso era siempre el
/// TEXTO del aviso —«echo salón habla, puerta abierta»— y desde que la orden
/// puede ir delante también puede ser el disparador. La palabra lo dice.
bool empiezaPorDisparador(String texto) {
  final voc = Vocabulario.cargar();
  if (voc.disparador.isEmpty) return false;
  final marcas = voc.disparador.keys.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  return RegExp('^(?:${patronDe(marcas)})\\b', caseSensitive: false)
      .hasMatch(doblar(texto).trimLeft());
}

/// Dónde empieza el disparador dentro de un segmento que empezó mandando, o
/// `null` si no hay tal cosa.
///
/// Es el espejo de [_dondeEmpiezaLaOrden], y lleva sus mismos candados vueltos
/// del revés:
///
/// 1. **Delante tiene que haber una orden de verdad**: un verbo de acción. Sin
///    esto, «cuando la puerta esté abierta» —que ya empieza por la situación—
///    se partiría por su propio «cuando» y no quedaría nada delante.
/// 2. **Detrás tiene que haber algo**. «apaga el aire cuando» no dice cuándo.
/// 3. **La marca no puede estar al principio**, por lo mismo que el punto 1.
/// 4. **Si la marca es ambigua** —«si», «se», «als», que también son reflexivo
///    o condicional de otra cosa— lo de detrás tiene que describir una
///    situación de verdad. Es la misma cautela que los días «seguros» del
///    calendario: una marca fiable corta sola, una dudosa necesita respaldo.
///
/// Ojo con lo que NO abre un disparador: un número pelado. «enciende el aire
/// del salón y temperatura de 23 grados» es una orden con un ajuste, y sigue
/// siéndolo. Lo que abre la reacción es el comparador, la duración o la hora
/// —y eso ya lo miran los dos cortes de arriba—; aquí manda la palabra.
int? _dondeEmpiezaLaSituacion(String texto) {
  final voc = Vocabulario.cargar();
  if (voc.disparador.isEmpty) return null;

  // De la marca más larga a la más corta: «en cuanto» tiene que ganar a
  // «cuando» si algún idioma las solapa.
  final marcas = voc.disparador.keys.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  final rx = RegExp(
    r'\b(?:' + patronDe(marcas) + r')\b',
    caseSensitive: false,
  );

  // Se busca sobre el texto DOBLADO —el diccionario va sin acentos— y se corta
  // sobre el original: `doblar` cambia letras, nunca la longitud.
  final doblado = doblar(texto);
  for (final m in rx.allMatches(doblado)) {
    if (m.start == 0) continue;
    final antes = texto.substring(0, m.start);
    final despues = texto.substring(m.end);
    if (palabras(despues).isEmpty) continue;
    if (!_mandaAlgo(antes)) continue;

    final marca = doblarDuro(m.group(0)!);
    // «apaga luz cocina tras 5 minutos SIN movimiento pasillo»: la negacion
    // tambien abre la situacion, si lo de detras nombra una clase de sensor.
    final esNegacion = voc.negacion.containsKey(marca);
    if (voc.disparador[marca] != 'seguro' &&
        !_describeSituacion(despues) &&
        !(esNegacion && _nombraClase(despues))) {
      continue;
    }
    // Y EL TIEMPO DE DELANTE ES DE LA SITUACION, NO UNA ESPERA DE LA ORDEN.
    // «tras 5 minutos sin movimiento» son cinco minutos SIN movimiento: se
    // corta antes del tiempo para que vaya con el «sin».
    if (esNegacion) {
      final t = _tiempoAlFinal(antes);
      if (t != null && _mandaAlgo(texto.substring(0, t))) return t;
    }
    return m.start;
  }
  return null;
}

/// ¿Nombra el trozo una clase de sensor? «movimiento pasillo», «motion hall».
bool _nombraClase(String texto) {
  final voc = Vocabulario.cargar();
  final ps = palabras(texto);
  return voc.clases.keys.any((c) => !c.contains(' ') && ps.contains(c));
}

/// Dónde empieza un tiempo que cierra el trozo —«tras 5 minutos», «after 5
/// minutes», «5 min»—, o `null` si el trozo no acaba en un tiempo.
int? _tiempoAlFinal(String texto) {
  final voc = Vocabulario.cargar();
  final delante = patronDe([...voc.antesDeTiempo.keys, ...voc.retardo.keys]);
  final unidades = patronDe(voc.tiempo.keys);
  final m = RegExp(
    '(?:\\b(?:$delante)\\s+)?\\d+(?:[.,]\\d+)?\\s*(?:$unidades)\\s*\$',
    caseSensitive: false,
  ).firstMatch(doblar(texto));
  return m?.start;
}

/// ¿Ese trozo da una orden? Un verbo de acción, del tipo que sea —incluido el
/// de avisar: «avísame por telegram cuando la puerta esté abierta»—.
bool _mandaAlgo(String texto) {
  final voc = Vocabulario.cargar();
  return palabras(texto).any(voc.verbos.containsKey);
}

/// ¿Ese trozo describe una situación? Un estado, un umbral con comparador, una
/// duración o algo de calendario. Es lo que separa «puerta cerrada 20s» —que sí
/// la describe— de «lanza», que no.
bool _describeSituacion(String texto) {
  final voc = Vocabulario.cargar();
  if (duracionDe(texto) != null) return true;
  if (valoresDe(texto).any((v) => !v.esIgualdad)) return true;
  if (!calendarioDe(texto).vacio) return true;
  if (palabras(texto).any(voc.estados.containsKey)) return true;
  // Un clic tambien es una situacion: «boton dos clicks enciende ventilador»
  // es un mando disparando una orden, no una orden con palabras raras delante.
  final doblado = doblarDuro(texto);
  if (voc.clics.keys.any(doblado.contains)) return true;
  // «SI HAY MOVIMIENTO en el recibidor enciende la luz», «CUANDO HAYA movimiento
  // ... enciende». CASO REAL: sin coma no se partia,
  // porque «movimiento» no es un estado sino una clase de sensor, y la frase
  // entera caia en un trozo que no era ni situacion ni orden. Si el trozo ABRE
  // con una marca de disparador, es una situacion: con una segura basta; con
  // una dudosa —«si»— ademas tiene que nombrar una clase de sensor.
  if (!empiezaPorDisparador(texto)) return false;
  final marcas = voc.disparador.keys.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  final m = RegExp('^(?:${patronDe(marcas)})\\b', caseSensitive: false)
      .firstMatch(doblar(texto).trimLeft());
  if (m == null) return false;
  if (voc.disparador[doblarDuro(m.group(0)!)] == 'seguro') return true;
  final ps = palabras(texto);
  return voc.clases.keys.any((c) => !c.contains(' ') && ps.contains(c));
}
