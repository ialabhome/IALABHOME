/// Quién puede abrir el Debug. **Una palabra, y no está escrita aquí.**
///
/// Para qué es: la app se vende. Un usuario tiene un fallo, se le pasa el PIN,
/// entra al Debug, comparte el informe y ya está — sin pedirle capturas ni
/// hacerle explicar por WhatsApp lo que hizo. Y mientras nadie se lo pase, el
/// menú no enseña las tripas de su casa a quien pase por delante.
///
/// Por qué va el HASH y no la palabra: en el APK, un `grep` de textos saca
/// todas las cadenas del programa. Guardando la palabra tal cual, el PIN sale
/// en la primera pasada. Guardando el SHA-256 no hay nada que leer.
///
/// SIN ENGAÑARSE: esto es una PUERTA DE SOPORTE, no seguridad. Quien tenga el
/// APK y ganas puede probar palabras contra el hash hasta dar con ella; el
/// Debug tampoco esconde secretos —enseña la casa del propio usuario, que ya es
/// suya— y no ejecuta nada. Lo que evita es que se abra sin querer y que ande
/// suelto por ahí.
///
/// Cambiarlo es una línea: `dart run bin/pin.dart palabra-nueva` escupe el hash
/// y se pega en [_hash].
///
/// SHA-256 escrito a mano porque el motor es Dart puro y no tiene dependencias.
/// Sale igual que `crypto`: se comprueba contra los vectores conocidos en
/// [pinAutocomprobacion].
library;

/// SHA-256 de la palabra de entrada, en minúsculas y sin espacios.
const String _hash =
    'aa145d36c1c0a789e71732f3da7bdf8f790accedcba71478dbb1966bdce502a0';

/// ¿Es esta la palabra? Se compara el hash, nunca el texto.
///
/// Da igual cómo la escriba: `Hola`, ` HOLA `, `hola` son la misma. Un
/// usuario al que se le dicta un PIN por teléfono no tiene por qué acertar con
/// las mayúsculas.
bool pinCorrecto(String escrito) =>
    sha256Hex(escrito.trim().toLowerCase()) == _hash;

/// El hash de una palabra, para poder cambiar el PIN sin tocar nada más.
String hashDePin(String palabra) => sha256Hex(palabra.trim().toLowerCase());

/// ¿Este SHA-256 está bien? Dos vectores de prueba conocidos.
///
/// Una función de hash escrita a mano que falla no da error: da otro número, y
/// entonces el PIN correcto no abre y nadie sabe por qué. Se comprueba sola.
bool get pinAutocomprobacion =>
    sha256Hex('') ==
        'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855' &&
    sha256Hex('abc') ==
        'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad';

const List<int> _k = <int>[
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, //
  0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
  0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
  0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
  0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5,
  0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

int _rotr(int x, int n) => ((x >> n) | (x << (32 - n))) & 0xffffffff;

/// SHA-256 de un texto UTF-8, en hexadecimal.
String sha256Hex(String texto) {
  final bytes = _utf8(texto);
  final h = <int>[
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, //
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ];

  // Relleno: un 1, ceros, y la longitud en bits al final en 8 bytes.
  final largo = bytes.length;
  final msg = <int>[...bytes, 0x80];
  while (msg.length % 64 != 56) {
    msg.add(0);
  }
  final bits = largo * 8;
  for (var i = 7; i >= 0; i--) {
    msg.add((bits >> (i * 8)) & 0xff);
  }

  final w = List<int>.filled(64, 0);
  for (var pos = 0; pos < msg.length; pos += 64) {
    for (var i = 0; i < 16; i++) {
      final j = pos + i * 4;
      w[i] = (msg[j] << 24) | (msg[j + 1] << 16) | (msg[j + 2] << 8) | msg[j + 3];
    }
    for (var i = 16; i < 64; i++) {
      final s0 = _rotr(w[i - 15], 7) ^ _rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      final s1 = _rotr(w[i - 2], 17) ^ _rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xffffffff;
    }

    var a = h[0], b = h[1], c = h[2], d = h[3];
    var e = h[4], f = h[5], g = h[6], hh = h[7];

    for (var i = 0; i < 64; i++) {
      final s1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25);
      final ch = (e & f) ^ ((~e & 0xffffffff) & g);
      final t1 = (hh + s1 + ch + _k[i] + w[i]) & 0xffffffff;
      final s0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22);
      final maj = (a & b) ^ (a & c) ^ (b & c);
      final t2 = (s0 + maj) & 0xffffffff;
      hh = g;
      g = f;
      f = e;
      e = (d + t1) & 0xffffffff;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) & 0xffffffff;
    }

    h[0] = (h[0] + a) & 0xffffffff;
    h[1] = (h[1] + b) & 0xffffffff;
    h[2] = (h[2] + c) & 0xffffffff;
    h[3] = (h[3] + d) & 0xffffffff;
    h[4] = (h[4] + e) & 0xffffffff;
    h[5] = (h[5] + f) & 0xffffffff;
    h[6] = (h[6] + g) & 0xffffffff;
    h[7] = (h[7] + hh) & 0xffffffff;
  }

  return h.map((x) => x.toRadixString(16).padLeft(8, '0')).join();
}

/// UTF-8 a mano: `dart:convert` entraria solo por esto y el motor no importa
/// nada que no necesite.
List<int> _utf8(String texto) {
  final out = <int>[];
  for (final r in texto.runes) {
    if (r < 0x80) {
      out.add(r);
    } else if (r < 0x800) {
      out
        ..add(0xc0 | (r >> 6))
        ..add(0x80 | (r & 0x3f));
    } else if (r < 0x10000) {
      out
        ..add(0xe0 | (r >> 12))
        ..add(0x80 | ((r >> 6) & 0x3f))
        ..add(0x80 | (r & 0x3f));
    } else {
      out
        ..add(0xf0 | (r >> 18))
        ..add(0x80 | ((r >> 12) & 0x3f))
        ..add(0x80 | ((r >> 6) & 0x3f))
        ..add(0x80 | (r & 0x3f));
    }
  }
  return out;
}
