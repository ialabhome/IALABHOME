/// Qué se dice en un aviso, y **tal cual lo escribió el usuario**.
///
/// CASO REAL: «puerta abierta, echo salón habla puerta
/// abierta» acababa mandando un mensaje reescrito por el motor. Un aviso es
/// literal: si dice «la puerta está abierta», eso es lo que tiene que sonar en
/// el altavoz, con sus tildes y sus mayúsculas. Por eso aquí se trabaja
/// SIEMPRE sobre el texto original, nunca sobre el doblado.
///
/// Dos formas de decirlo, y en este orden:
///   1. Entre comillas: «di "la puerta está abierta"» — manda lo entrecomillado.
///   2. Detrás de «que»: «avisa por telegram que la puerta está abierta».
library;

import 'servicios.dart' show sinCanal;
import 'texto.dart';
import 'vocabulario.dart';

/// Comillas de todo tipo, que la gente usa las que le pilla el teclado.
final _entrecomillado = RegExp(r'''["“”«»']([^"“”«»']{2,200})["“”«»']''');

/// Lo que introduce el texto del aviso. Del diccionario: en ingles es
/// «saying», en aleman «mit der nachricht». Los dos puntos valen en todos.
RegExp get _tras => RegExp(
      r'\b(?:' +
          patronDe(Vocabulario.cargar().mensajeTras.keys) +
          r'|:)\s+(.{2,200})$',
      caseSensitive: false,
    );

/// El mensaje de un aviso, o `null` si la frase no dice ninguno.
///
/// [verbo] es el verbo de aviso tal como aparece en la frase. Hace falta
/// porque el usuario lo dice **sin conector**: «echo salón habla puerta
/// abierta». Ahí no hay comillas ni «que»; el mensaje es sencillamente todo lo
/// que va detrás del verbo («echo salón …», «echo dormitorio …»).
String? mensajeDe(String textoOriginal, [String? verbo]) {
  final comillas = _entrecomillado.firstMatch(textoOriginal);
  if (comillas != null) {
    final m = comillas.group(1)!.trim();
    if (m.isNotEmpty) return m;
  }

  final tras = _tras.firstMatch(textoOriginal);
  if (tras != null) {
    final m = tras.group(1)!.trim().replaceAll(RegExp(r'[.,;]+$'), '');
    // «avisa que si» no es un mensaje: hace falta algo con contenido.
    if (palabras(m).isNotEmpty && m.length >= 3) return m;
  }

  if (verbo != null && verbo.isNotEmpty) {
    final rx = RegExp('\\b${RegExp.escape(verbo)}\\b\\s+(.+)\$',
        caseSensitive: false);
    final m = rx.firstMatch(doblar(textoOriginal));
    if (m != null) {
      // Se recorta del texto ORIGINAL, no del doblado: el mensaje conserva sus
      // tildes y sus mayusculas.
      final resto = textoOriginal.substring(
          textoOriginal.length - m.group(1)!.length);
      var limpio = resto.trim().replaceAll(RegExp(r'[.,;]+$'), '');
      // «avisa POR TELEGRAM» no dice ningun mensaje: dice por donde. Sin esto,
      // el aviso se mandaba con el texto «por telegram», que no significa nada
      // para quien lo recibe.
      if (_soloCanal(limpio)) return null;
      // EL CANAL NO ES EL MENSAJE, AUNQUE VAYAN PEGADOS.
      //
      // CASO REAL: «avisa por telegram mucho calor»
      // mandaba el texto «por telegram mucho calor». La frase dice POR DONDE
      // y QUE decir en la misma frase, sin «que» ni comillas, que es como se
      // escribe de verdad. Lo de decir por donde ya esta entendido —esta el
      // canal resuelto— asi que repetirlo dentro del mensaje solo ensucia lo
      // que le llega al que lo recibe.
      //
      // Se corta por posicion sobre el texto ORIGINAL: el mensaje conserva sus
      // tildes y sus mayusculas, que es la regla de todo este fichero.
      final sinDonde = _sinLaPreposicion(sinCanal(limpio).trim(), limpio);
      if (palabras(sinDonde).isNotEmpty) limpio = sinDonde;
      if (palabras(limpio).isNotEmpty && limpio.length >= 3) return limpio;
    }
  }
  return null;
}

/// El texto sin el mensaje, para poder buscar el canal sin que estorbe.
///
/// Sin esto, «avisa por telegram que la puerta está abierta» buscaría un canal
/// llamado «telegram puerta abierta».
String sinMensaje(String textoOriginal) {
  final sinComillas = textoOriginal.replaceAll(_entrecomillado, ' ');
  return quitarPorPosicion(sinComillas, _tras);
}

/// La preposición que quedó colgando al quitar el canal.
///
/// «avisa POR telegram mucho calor»: fuera «telegram», queda «por mucho calor»
/// y eso es lo que le llegaba al que recibe el aviso. El «por» era del canal,
/// no del mensaje.
///
/// SOLO SI SE QUITÓ EL CANAL, y solo por delante. Un aviso es literal —«di: la
/// puerta está abierta» tiene que sonar con su «la»— así que aquí no se recorta
/// nada por gusto: únicamente la palabra vacía que se quedó suelta donde antes
/// estaba el canal. Si el canal no iba dentro del mensaje, esto no toca nada.
String _sinLaPreposicion(String recortado, String original) {
  if (recortado == original.trim()) return recortado;
  final vacias = Vocabulario.cargar().vacias;
  var partes = recortado.split(RegExp(r'\s+'));
  while (partes.isNotEmpty && vacias.containsKey(doblarDuro(partes.first))) {
    partes = partes.sublist(1);
  }
  return partes.join(' ').trim();
}

/// ¿Lo que queda es solo el canal? «por telegram», «by telegram», «per
/// telegram». Entonces no hay mensaje: el usuario ha dicho POR DONDE avisar,
/// no QUE decir.
bool _soloCanal(String texto) {
  final canales = Vocabulario.cargar().canales;
  final ps = palabras(texto);
  if (ps.isEmpty) return false;
  return ps.every(canales.containsKey);
}
