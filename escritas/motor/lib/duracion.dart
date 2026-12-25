/// Duraciones: «20s», «2 minutos», «media hora», «durante 10 segundos».
///
/// Van aparte de `valor.dart` a propósito. Un número con unidad de tiempo
/// NUNCA es una magnitud que comparar, y confundirlos fue un fallo real del
/// motor viejo: «PIR por 10s» generaba un umbral `> 10` sobre un sensor de
/// movimiento, que no publica ningún número y por tanto no se cumplía nunca.
///
/// La distinción es la unidad, y es absoluta: `s`, `min`, `h` son tiempo;
/// `%`, `W`, `A`, `°` son magnitud. Por eso el tiempo se saca ANTES, y lo que
/// queda ya no puede confundirse.
library;

import 'texto.dart';
import 'vocabulario.dart';

class Duracion {
  const Duracion(this.segundos, this.textoOriginal);

  final int segundos;
  final String textoOriginal;

  /// El formato que espera Home Assistant en `for:`.
  String get ha {
    final h = segundos ~/ 3600;
    final m = (segundos % 3600) ~/ 60;
    final s = segundos % 60;
    String dd(int n) => n.toString().padLeft(2, '0');
    return '${dd(h)}:${dd(m)}:${dd(s)}';
  }

  String get castellano {
    if (segundos < 60) return '$segundos s';
    if (segundos % 3600 == 0) return '${segundos ~/ 3600} h';
    if (segundos < 3600) return '${segundos ~/ 60} min';
    return '${segundos ~/ 3600} h ${(segundos % 3600) ~/ 60} min';
  }

  @override
  String toString() => castellano;
}

// El comparador delante de un tiempo se traga con él. «puerta abierta MÁS DE
// 5 minutos» y «puerta abierta 5 minutos» piden lo mismo: `for: 00:05:00`.
// Home Assistant no sabe esperar «menos de» cinco minutos — el `for:` ya es
// «al menos». Si no se absorbe, queda un «más de» suelto y se acaba buscando
// un aparato llamado «mas puerta».
// LAS UNIDADES DE TIEMPO SON DEL IDIOMA. Estaban aqui, en español y algo de
// ingles. Un usuario aleman que escriba «20 sekunden» perdia la duracion, y sin
// duracion no hay `for:`: la automatizacion salta al instante en vez de esperar.
// Ahora salen de `vocabulario/*.json`, los seis idiomas de la app.
String _aPatron(Iterable<String> frases) {
  final ordenadas = frases.toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  return ordenadas
      .map((f) => RegExp.escape(f).replaceAll(r'\ ', r'\s+'))
      .join('|');
}

Vocabulario? _vocDelRx;
RegExp? _rxCache;
RegExp? _rxPalabrasCache;

void _montar() {
  final voc = Vocabulario.cargar();
  if (_rxCache != null && identical(_vocDelRx, voc)) return;

  final antes = _aPatron(voc.antesDeTiempo.keys);
  final unidades = _aPatron(voc.tiempo.keys);
  final frases = _aPatron(voc.tiempoFrase.keys);

  _vocDelRx = voc;
  _rxCache = RegExp(
    '(?:$antes)?'
    r'\s*(\d+(?:[.,]\d+)?)\s*'
    '($unidades)\\b',
    caseSensitive: false,
  );
  // «media hora», «half an hour»: se dicen mucho y no llevan digito. Si el
  // idioma no trae ninguna, la expresion no puede casar nada.
  _rxPalabrasCache = RegExp(
    frases.isEmpty ? r'(?!)' : '\\b($frases)\\b',
    caseSensitive: false,
  );
}

RegExp get _rx {
  _montar();
  return _rxCache!;
}

RegExp get _rxPalabras {
  _montar();
  return _rxPalabrasCache!;
}

/// La duración de un texto, o `null`.
Duracion? duracionDe(String texto) {
  final h = doblar(texto);

  final voc = Vocabulario.cargar();

  final p = _rxPalabras.firstMatch(h);
  if (p != null) {
    final frase = p.group(1)!.replaceAll(RegExp(r'\s+'), ' ');
    final s = int.tryParse(voc.tiempoFrase[frase] ?? '');
    if (s != null) return Duracion(s, p.group(0)!.trim());
  }

  final m = _rx.firstMatch(h);
  if (m == null) return null;
  final n = double.tryParse(m.group(1)!.replaceAll(',', '.'));
  if (n == null) return null;

  // Cuantos segundos vale la unidad lo dice el diccionario. Antes se adivinaba
  // mirando la letra inicial —«m» es minutos, «h» horas—, y eso solo funciona
  // en español: en aleman «std» son horas y en neerlandes «u» tambien.
  final factor = int.tryParse(voc.tiempo[m.group(2)!.toLowerCase()] ?? '');
  if (factor == null) return null;
  return Duracion((n * factor).round(), m.group(0)!.trim());
}

/// El texto sin su duración. Lo que queda ya no puede confundirse con una
/// magnitud: «puerta abierta 20s» deja «puerta abierta», sin ningún número.
String sinDuracion(String texto) {
  // SE BUSCA EN EL DOBLADO Y SE CORTA EN EL ORIGINAL, POR POSICIÓN.
  //
  // Antes se buscaba con `doblar` —sin acentos— y se quitaba del texto tal cual
  // lo escribió el usuario. Con «más de 20s» el patrón dice «mas de» y no
  // encuentra «más de»: la duración no se quitaba, se quedaba dentro y la frase
  // entera se venía abajo. Sin acento funcionaba y con acento no, que es el
  // peor tipo de fallo porque parece cosa de magia.
  //
  // `doblar` cambia cada letra por otra y NUNCA la longitud, así que un índice
  // vale igual en los dos textos.
  final h = doblar(texto);
  final fuera = <({int inicio, int fin})>[
    for (final rx in [_rxPalabras, _rx])
      for (final m in rx.allMatches(h)) (inicio: m.start, fin: m.end),
  ]..sort((a, b) => b.inicio.compareTo(a.inicio));

  var salida = texto;
  for (final t in fuera) {
    if (t.inicio < 0 || t.fin > salida.length) continue;
    salida = '${salida.substring(0, t.inicio)} ${salida.substring(t.fin)}';
  }
  return salida.replaceAll(RegExp(r'\s+'), ' ').trim();
}
