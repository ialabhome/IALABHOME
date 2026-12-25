/// Números con comparador y unidad. La regla que costó dos días.
///
/// REGLA DEL USUARIO, textual (2026-08-10):
///   «normalmente, el usuario, mas de 80, menos de 80, igual a 80»
///   «o sea, humedad 80% sale = 80%»
///
/// Es decir: **un número sin comparador delante significa igualdad exacta.**
/// «humedad 80%» es `== 80`, no `> 80`. Solo cuando el usuario escribe «más
/// de», «menos de», «superior a», «inferior a» se genera `>` o `<`. Y «igual
/// a 80» es igualdad explícita, que no es lo mismo que la implícita: si algún
/// día se cambia el comportamiento por defecto, esta hay que respetarla igual.
///
/// El comparador tiene que ir **pegado al número**, no en cualquier parte de
/// la frase. En «persianas abiertas más de 60%, cortinas cerradas 20%» el
/// «más de» es del 60, no del 20.
library;

import 'texto.dart';
import 'vocabulario.dart';

enum Comparador {
  /// Sin comparador escrito: igualdad exacta. El caso por defecto.
  igual,

  /// «igual a 80», «exactamente 80». Igualdad dicha con todas las letras.
  igualExplicito,
  mayor,
  menor,
}

class Valor {
  const Valor({
    required this.numero,
    required this.comparador,
    this.unidad = '',
    required this.textoOriginal,
  });

  final double numero;
  final Comparador comparador;

  /// Tal como la escribió: `%`, `w`, `amperios`, `grados`… Vacía si no puso.
  final String unidad;
  final String textoOriginal;

  bool get esIgualdad =>
      comparador == Comparador.igual || comparador == Comparador.igualExplicito;

  String get simbolo => switch (comparador) {
        Comparador.mayor => '>',
        Comparador.menor => '<',
        _ => '==',
      };

  @override
  String toString() => '$simbolo $numero${unidad.isEmpty ? '' : ' $unidad'}';
}

// Unidades. Los símbolos no pueden llevar \b detrás: `\b` nunca casa después
// de `%` ni de `°`. Ese descuido hacía que «humedad menos de 50%» perdiera el
// porcentaje y acabara mostrándose en grados.
// Las unidades ESCRITAS CON LETRAS son del idioma: «vatios», «watts», «grad».
// Los simbolos no: `%` y `°` se escriben igual en los seis.
const _unidadesSimbolo = r'%|°\s*c?|º\s*c?';

// IRRADIANCIA: LA UNIDAD ENTERA INCLUYE EL 2.
//
// `w` ya existe en el diccionario como unidad de potencia. Si se deja casar
// antes que `w/m2`, el primer match termina en la `w` y `allMatches()` vuelve
// a buscar desde ahi: encuentra el `2` de `m2` como un valor suelto `== 2`.
// Esta unidad compuesta tiene que ir antes que las unidades del diccionario y
// consumir tambien el exponente, sea cifra normal o superindice.
const _unidadRadiacion =
    r'(?:w|watts?|vatios?)\s*(?:/|por)\s*(?:m\s*[2²]|metros?\s+cuadrados?)';

String _unidadCanonica(String unidad) => unidad.isNotEmpty &&
        RegExp('^(?:$_unidadRadiacion)\$', caseSensitive: false)
            .hasMatch(unidad)
    ? 'W/m²'
    : unidad;

// LOS COMPARADORES SON DEL IDIOMA, NO DE DART.
//
// Estaban escritos aqui, solo en español y algo de ingles. Un usuario aleman
// que escriba «ueber 600» se quedaba sin `>` y le salia `== 600`: YAML valido
// que sobre un sensor no salta JAMAS. Ahora salen de `vocabulario/*.json`, los
// seis idiomas de la app, y ampliarlos es una linea sin recompilar.
//
// El diccionario los da como frase -> papel («mas de» -> mayor), igual que los
// verbos. Aqui solo se ordenan de mas larga a mas corta —«mas do que» tiene que
// ganar a «mas que»— y se montan en la expresion.
String _aPatron(Iterable<String> frases) {
  final ordenadas = frases.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  return ordenadas
      .map((f) => RegExp.escape(f).replaceAll(r'\ ', r'\s+'))
      .join('|');
}

Vocabulario? _vocDelRx;
RegExp? _rxCache;

/// La expresion, montada con el diccionario activo. Se rehace sola cuando la
/// app cambia de idioma.
RegExp get _rx {
  final voc = Vocabulario.cargar();
  final cache = _rxCache;
  if (cache != null && identical(_vocDelRx, voc)) return cache;

  Iterable<String> deTipo(String tipo) =>
      voc.comparadores.entries.where((e) => e.value == tipo).map((e) => e.key);

  final unidades = _aPatron(voc.unidades.keys);
  final mayor = _aPatron(deTipo('mayor'));
  final menor = _aPatron(deTipo('menor'));
  final igual = _aPatron(deTipo('igual'));

  // Los tres grupos tienen que existir SIEMPRE, porque el codigo de abajo mira
  // group(1), group(2) y group(3) por su numero. Si un idioma no trae alguno,
  // el grupo lleva `(?!)`, que no casa nunca. Un grupo vacio `()` casaria la
  // cadena vacia y convertiria TODO numero en «mayor».
  String grupo(String p) => p.isEmpty ? '((?!))' : '($p)';
  final delante = [grupo(mayor), grupo(menor), grupo(igual)].join('|');

  // ENTRE EL COMPARADOR Y EL NUMERO CABE UN ARTICULO.
  //
  // CASO REAL: «cuando la temperatura de fuera supere
  // LOS 32 grados, entonces enciende el aire salón» generaba `== 32` —una
  // plantilla que solo es cierta si el sensor marca 32.0 clavado, o sea, que no
  // salta jamas—. Quitando el «los», la misma frase daba `> 32`. Una palabra.
  //
  // El comparador tiene que seguir yendo PEGADO a su numero —«persianas mas de
  // 60%, cortinas 20%»: el «mas de» es del 60—, asi que entre medias solo pasan
  // las palabras que el diccionario ya declara VACIAS: «los», «las», «el»,
  // «de». Ninguna palabra con contenido abre ese hueco.
  //
  // Y sale de los seis ficheros de idioma, no de Dart: en aleman «ueber DIE 32
  // grad» lleva su propio articulo, y ya esta en su `vacias`.
  final vacias = _aPatron(voc.vacias.keys);
  final hueco = vacias.isEmpty ? '' : '(?:\\s+(?:$vacias))*';

  // UNA HORA NO ES UNA MAGNITUD.
  //
  // CASO REAL: «cierra la persiana del salón a las
  // 22:00» bajaba la persiana al 22 %. El disparador de las 22:00 salia
  // perfecto —el calendario lo entiende— pero el «22» tambien se leia como
  // numero suelto, y un numero suelto sobre una persiana es su posicion.
  //
  // Los dos puntos con dos digitos detras son una hora en los seis idiomas, no
  // hay que preguntarle al diccionario: ni el «22» de «22:00» ni el «00» que
  // va detras pueden ser un valor.
  // El `(?!\d)` no sobra: sin el, `\d+` da marcha atras y casa solo el «2» de
  // «22», que ya no lleva los dos puntos pegados y se cuela igual.
  _vocDelRx = voc;
  return _rxCache = RegExp(
    '(?:(?:$delante)$hueco)?'
    // Una cifra pegada a una palabra o a otra cifra no abre una cantidad:
    // `CO2` y `PM2.5` son nombres. La segunda guarda evita que, descartado el
    // 2, se recupere el 5 tras el separador decimal como otro intento.
    r'\s*(?<![a-z\d:])(?<!\d[.,])'
    r'(\d+(?:[.,]\d+)?)(?!\d)(?!\s*:\s*\d)\s*'
    // La alternativa compuesta va primero: `w` por si sola tambien casa en
    // `w/m2`, pero no debe ganar y dejar el exponente fuera del match.
    '((?:$_unidadRadiacion|$_unidadesSimbolo|(?:$unidades)\\b))?',
    caseSensitive: false,
  );
}

/// Los números escritos con letras, pasados a cifra: «quinientos» → `500`.
///
/// EL USUARIO DICTA POR VOZ. Y dictando no salen dígitos: «cuando radiacion
/// solar pase de QUINIENTOS vatios metro cuadrado y consumo este debajo de MIL
/// prende ventilador» acababa en «Radiacion solar encendida», porque sin
/// número no hay umbral y el motor se quedaba con la igualdad a «on».
///
/// Las palabras salen del diccionario del idioma, nunca de aquí: lo único que
/// pone Dart es cómo se juntan, que es igual en los seis —se suma dentro de la
/// centena y se multiplica al llegar a cien o a mil—. Un idioma sin la clave
/// `numeros` sigue funcionando: entenderá solo las cifras.
String expandirNumeros(String texto) {
  final tabla = Vocabulario.cargar().numeros;
  if (tabla.isEmpty) return texto;

  int? valorDe(String palabra) {
    final v = tabla[doblarDuro(palabra)];
    return v == null ? null : int.tryParse(v);
  }

  // La «y» de «cuarenta y cinco» une un número; la de «radiacion 500 y
  // consumo» separa dos requisitos. Se acepta solo entre dos numerales.
  final union = Vocabulario.cargar().conectorY.keys.map(doblarDuro).toSet();

  String tramo(String texto) {
    final trozos = texto.split(RegExp(r'\s+'));
    final salida = <String>[];
    var i = 0;
    while (i < trozos.length) {
      final inicio = i;
      var total = 0;
      var parcial = 0;
      var hay = false;

      while (i < trozos.length) {
        final palabra = trozos[i];
        if (hay && union.contains(doblarDuro(palabra))) {
          // Solo se traga la conjunción si detrás viene otro numeral.
          if (i + 1 < trozos.length && valorDe(trozos[i + 1]) != null) {
            i++;
            continue;
          }
          break;
        }
        final valor = valorDe(palabra);
        if (valor == null) break;
        hay = true;
        if (valor >= 1000) {
          total += (parcial == 0 ? 1 : parcial) * valor;
          parcial = 0;
        } else if (valor == 100) {
          parcial = (parcial == 0 ? 1 : parcial) * 100;
        } else {
          parcial += valor;
        }
        i++;
      }

      if (!hay) {
        salida.add(trozos[inicio]);
        i = inicio + 1;
        continue;
      }
      salida.add('${total + parcial}');
    }
    return salida.join(' ');
  }

  // La puntuación se queda fuera: es la que separa los segmentos, y una coma
  // perdida vale tanto como un número perdido.
  return texto.replaceAllMapped(
    RegExp(r'[^\s,;.…]+(?:[ \t]+[^\s,;.…]+)*'),
    (m) => tramo(m[0]!),
  );
}

/// Dónde acaba el primer umbral **explícito** —«mas de 600», «baje de 20»— o
/// `null` si no hay ninguno.
///
/// Sirve para partir una frase que el usuario escribió sin comas. Solo cuentan
/// `>` y `<`: un número pelado es igualdad y puede ser parte de la acción
/// —«persianas al 65%»—, así que ahí no se corta nada.
///
/// El índice vale sobre el texto original porque `doblar` cambia cada letra por
/// otra, nunca la longitud.
int? finDeUmbralExplicito(String texto) {
  for (final m in _rx.allMatches(doblar(texto))) {
    if (m.group(1) == null && m.group(2) == null) continue;
    return m.end;
  }
  return null;
}

/// Los tramos que ocupa cada comparador escrito, sobre el texto original.
///
/// Sirve para NO cortar la frase por dentro de uno. En neerlandés «meer DAN
/// 600» lleva «dan», que además significa «entonces»: al partir por el
/// conector, «als radiation meer dan 600, zet aire salón uit» se rompía en
/// dos trozos sin sentido y no se entendía nada.
/// EL TRAMO ACABA EN EL NUMERO, NO EN EL ESPACIO DE DETRAS.
///
/// El patron lleva `\s*` detras del numero para poder pegarle la unidad, y
/// cuando no hay unidad ese espacio se queda dentro del tramo. La «y» que
/// separa dos requisitos empieza precisamente ahi —el separador es `\s+y\s+`—,
/// asi que se creia dentro del comparador y la frase NO se partia:
/// «radiacion solar pase de 500 y consumo menor de 1000 enciende ventilador»
/// perdia entera la segunda condicion y la automatizacion saltaba con la casa
/// consumiendo de mas. Solo fallaba cuando el requisito anterior acababa en
/// numero, que es por donde no se miraba.
List<({int inicio, int fin})> tramosDeComparador(String texto) {
  final h = doblar(texto);
  final salida = <({int inicio, int fin})>[];
  for (final m in _rx.allMatches(h)) {
    if (m.group(1) == null && m.group(2) == null && m.group(3) == null) {
      continue;
    }
    var fin = m.end;
    while (fin > m.start && h[fin - 1].trim().isEmpty) {
      fin--;
    }
    salida.add((inicio: m.start, fin: fin));
  }
  return salida;
}

/// El texto sin sus valores, cortando POR POSICIÓN sobre el original.
///
/// Mismo motivo que en `sinDuracion`: los patrones se construyen con el
/// diccionario, que va sin acentos, así que buscan sobre `doblar(texto)`. Al
/// quitarlos con `replaceAll` del texto tal cual lo escribió el usuario, «más
/// de 24» no se encontraba y quedaba un «más» suelto al que el motor buscaba
/// aparato. `doblar` no cambia la longitud: el índice vale en los dos.
String sinValores(String texto) {
  final h = doblar(texto);
  final fuera = _rx.allMatches(h).toList().reversed;
  var salida = texto;
  for (final m in fuera) {
    if (m.end > salida.length) continue;
    salida = '${salida.substring(0, m.start)} ${salida.substring(m.end)}';
  }
  return salida.replaceAll(RegExp(r'\s+'), ' ').trim();
}

/// Todos los valores de un texto, en orden de aparición.
///
/// Se devuelven todos porque una frase puede llevar varios —«humedad menos de
/// 50 %, consumo menor de 10 amperios»— y cada uno pertenece a su segmento.
/// Quedarse con el primero fue otro fallo del motor viejo.
List<Valor> valoresDe(String texto) {
  final h = doblar(texto);
  final salida = <Valor>[];
  for (final m in _rx.allMatches(h)) {
    final numero = double.tryParse(m.group(4)!.replaceAll(',', '.'));
    if (numero == null) continue;
    salida.add(Valor(
      numero: numero,
      comparador: m.group(1) != null
          ? Comparador.mayor
          : m.group(2) != null
              ? Comparador.menor
              : m.group(3) != null
                  ? Comparador.igualExplicito
                  : Comparador.igual,
      unidad: _unidadCanonica((m.group(5) ?? '').trim()),
      textoOriginal: m.group(0)!.trim(),
    ));
  }
  return salida;
}

/// El primer valor, o `null`. Atajo para segmentos de una sola magnitud.
Valor? valorDe(String texto) {
  final v = valoresDe(texto);
  return v.isEmpty ? null : v.first;
}
