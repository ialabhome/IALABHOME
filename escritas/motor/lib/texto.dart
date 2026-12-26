/// Normalización de texto. Lo mínimo, y en un solo sitio.
///
/// En el motor viejo cada módulo doblaba acentos a su manera —`foldLatin`,
/// `foldMatchText`, `normalizeSegment`, y varias más—, así que dos módulos
/// podían ver la misma palabra de forma distinta. Aquí hay una función y se
/// usa siempre esa.
///
/// **El texto original NUNCA se pierde.** Se dobla solo para comparar. Un
/// mensaje dictado («di: la puerta está abierta») tiene que llegar al altavoz
/// tal cual lo escribió el usuario, con sus tildes y sus mayúsculas.
library;

import 'vocabulario.dart';

const _conAcento = 'áàäâãéèëêíìïîóòöôõúùüûñçÁÀÄÂÃÉÈËÊÍÌÏÎÓÒÖÔÕÚÙÜÛÑÇ';
const _sinAcento = 'aaaaaeeeeiiiiooooouuuuncAAAAAEEEEIIIIOOOOOUUUUNC';

/// Minúsculas y sin acentos, para comparar. Nunca para mostrar.
String doblar(String texto) {
  final b = StringBuffer();
  for (final c in texto.toLowerCase().runes) {
    final ch = String.fromCharCode(c);
    final i = _conAcento.indexOf(ch);
    b.write(i == -1 ? ch : _sinAcento[i]);
  }
  return b.toString();
}

/// Doblado + signos fuera + espacios colapsados. Para partir en palabras.
String doblarDuro(String texto) => doblar(texto)
    .replaceAll(RegExp(r'[^a-z0-9%°:\s]+'), ' ')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

/// Palabras con contenido: fuera artículos, preposiciones y muletillas.
///
/// La lista es corta a propósito. Cuanto más se filtra, más fácil es que dos
/// frases distintas parezcan iguales — que es justo el fallo por el que
/// «humedad menos de 50, apaga aire» acababa activando una automatización
/// llamada «Apaga aire 7:30 menos carga SBU».
/// OJO con lo que se mete aquí. «para» y «por» estaban en esta lista y
/// resultó que el usuario tiene `switch.cortina_salon_para` —«cortina
/// salón **para**», del verbo parar—. Al tratarlas como vacías, ese
/// interruptor pasaba a llamarse «cortina salón» y empataba con la persiana
/// de verdad. Una preposición en una frase puede ser un verbo en el nombre de
/// un aparato: ante la duda, fuera de la lista.
/// Se leen del diccionario del idioma. Estaban escritas aqui, en español: en
/// aleman «der/die/das» no se filtraban y cualquier frase arrastraba articulos
/// al buscar el aparato.
///
/// OJO: «boton» NO puede ir en esta lista. El mando de esta casa se llama
/// literalmente «boton», y tratarlo como palabra vacia lo hacia invisible.
Set<String> get palabrasVacias => Vocabulario.cargar().vacias.keys.toSet();

/// Cantidad, no nombre. «las **cuatro** persianas», «**todas** las cortinas».
///
/// No aparecen en el nombre de ningún aparato, así que exigirlas dejaba los
/// grupos sin encontrar. Pero tampoco se pueden tirar sin más: son la señal de
/// que se habla de VARIOS y no de uno.
/// Cantidad, no nombre. «las **cuatro** persianas», «**todas** las cortinas».
///
/// No aparecen en el nombre de ningun aparato, asi que exigirlas dejaba los
/// grupos sin encontrar. Pero tampoco se pueden tirar sin mas: son la senal de
/// que se habla de VARIOS y no de uno.
Set<String> get cuantificadores =>
    Vocabulario.cargar().cuantificadores.keys.toSet();

/// Las palabras que de verdad nombran algo, ya dobladas.
List<String> palabras(String texto) {
  final sin = Vocabulario.cargar().sinonimos;
  return doblarDuro(texto)
      .split(' ')
      .where((p) =>
          p.isNotEmpty &&
          !palabrasVacias.contains(p) &&
          !cuantificadores.contains(p))
      .map((p) => sin[p] ?? p)
      .toList();
}

/// ¿La frase habla de VARIOS aparatos? Por cantidad o por plural.
bool pideVarios(String texto) {
  final crudas = doblarDuro(texto).split(' ');
  if (crudas.any(cuantificadores.contains)) return true;
  return palabras(texto).any((p) => p.length > 3 && p.endsWith('s'));
}

/// Un patron de expresion regular montado con las frases del diccionario, de
/// la mas larga a la mas corta —«mas do que» tiene que ganar a «mas que»—.
/// Devuelve algo que no casa nunca si el idioma no trae ninguna.
String patronDe(Iterable<String> frases) {
  final ordenadas = frases.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  if (ordenadas.isEmpty) return '(?!)';
  return ordenadas
      .map((f) => RegExp.escape(f).replaceAll(r'\ ', r'\s+'))
      .join('|');
}

/// Quita del texto ORIGINAL lo que casa un patron construido con el
/// diccionario, cortando por posicion.
///
/// El diccionario va sin acentos, asi que los patrones buscan sobre
/// `doblar(texto)`. Quitandolos con `replaceAll` del texto tal cual lo escribio
/// el usuario, «mas de» no encuentra «mas de» y se queda dentro. `doblar` no
/// cambia la longitud: el indice vale en los dos.
String quitarPorPosicion(String texto, RegExp patron) {
  var salida = texto;
  for (final m in patron.allMatches(doblar(texto)).toList().reversed) {
    if (m.end > salida.length) continue;
    salida = '${salida.substring(0, m.start)} ${salida.substring(m.end)}';
  }
  return salida.replaceAll(RegExp(r'\s+'), ' ').trim();
}
