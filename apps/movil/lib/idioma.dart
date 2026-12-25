// Idioma de la app: el del teléfono (español, inglés o portugués de Brasil).
// Usa los mismos diccionarios que la página de IALABHOME (assets/idiomas/*.json, copiados de
// web/idiomas/) y traduce igual: exacta, sin mayúsculas, plantillas con huecos {}, número + texto
// y textos hechos de trozos. Lo que no está en el diccionario se queda como está.
import 'dart:convert';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';

String idioma = 'es';

/// Para el reconocimiento de voz y las fechas.
String get idiomaLocale => const {'en': 'en_GB', 'pt-BR': 'pt_BR'}[idioma] ?? 'es_ES';

final Map<String, String> _exactas = {};
final Map<String, String> _minus = {};
final List<(String, int, RegExp, String, List<bool>)> _plantillas = [];
final Map<String, String?> _cache = {};

String _limpio(String s) => s.replaceAll(RegExp(r'\s+'), ' ').trim();

bool _cargado = false;

Future<void> cargarIdioma([String? forzado]) async {
  if (_cargado && forzado == null) return;
  _cargado = true;
  _exactas.clear();
  _minus.clear();
  _plantillas.clear();
  _cache.clear();
  final l = forzado ?? ui.PlatformDispatcher.instance.locale.languageCode;
  idioma = l == 'pt' ? 'pt-BR' : (l == 'en' ? 'en' : 'es');
  if (idioma == 'es') return;
  try {
    final d = jsonDecode(await rootBundle.loadString('assets/idiomas/$idioma.json')) as Map<String, dynamic>;
    d.forEach((k, v) {
      if (v is! String || v.isEmpty || k.startsWith('_')) return;
      final kk = _limpio(k);
      if (!kk.contains('{}')) {
        _exactas[kk] = v;
        _minus.putIfAbsent(kk.toLowerCase(), () => v);
        return;
      }
      final trozos = kk.split('{}');
      final ancla = trozos.map((x) => x.trim()).reduce((a, b) => b.length > a.length ? b : a);
      if (ancla.length < 2) return;
      var patron = trozos.map((x) => RegExp.escape(x).replaceAll(' ', r'\s+')).join('(.*?)');
      patron = patron.replaceAll(RegExp(r'(\\s\+)+$'), r'\s*');
      final nombres = [for (var i = 0; i < trozos.length - 1; i++) RegExp(r'[«“]\s*$').hasMatch(trozos[i])];
      _plantillas.add((ancla, trozos.join().trim().length, RegExp('^$patron\$', dotAll: true), v, nombres));
    });
    _plantillas.sort((a, b) => b.$2.compareTo(a.$2));
  } catch (_) {
    idioma = 'es';
  }
}

String? _una(String s, [int hondo = 0]) {
  final k = _limpio(s);
  if (k.isEmpty || !RegExp(r'[A-Za-zÀ-ÿ]').hasMatch(k)) return null;
  var r = _exactas[k];
  if (r == null && RegExp(r'[A-Za-zÀ-ÿ]{2}').hasMatch(k)) {
    final m = _minus[k.toLowerCase()];
    if (m != null) {
      r = k == k.toUpperCase() ? m.toUpperCase() : (k[0] == k[0].toUpperCase() ? m[0].toUpperCase() + m.substring(1) : m);
    }
  }
  if (r != null || hondo > 3) return r;
  if (k.contains('; ')) {
    final partes = k.split('; ').map((x) => _una(x, hondo + 1)).toList();
    if (partes.every((x) => x != null)) return partes.join('; ');
  }
  for (final p in _plantillas) {
    if (!k.contains(p.$1) || p.$2 < 0.15 * k.length) continue;
    final m = p.$3.firstMatch(k);
    if (m == null) continue;
    var n = 0;
    return p.$4.replaceAllMapped(RegExp(r'\{\}'), (_) {
      final g = (n < m.groupCount ? m.group(n + 1) ?? '' : '').trim();
      final esNombre = n < p.$5.length && p.$5[n];
      n++;
      return esNombre ? g : (_una(g, hondo + 1) ?? g);
    });
  }
  final num = RegExp(r'^([-+]?\d+(?:[.,]\d+)?)\s+(.+)$').firstMatch(k);
  if (num != null) {
    final y = _exactas[num.group(2)!] ?? _minus[num.group(2)!.toLowerCase()];
    if (y != null) return '${num.group(1)} $y';
  }
  final pre = RegExp(r'^([-•·*]\s+|[^\w\s«“(¿¡]{1,3}\s*)(.+)$').firstMatch(k);
  if (pre != null) {
    final y = _una(pre.group(2)!, hondo + 1);
    if (y != null) return '${pre.group(1)}$y';
  }
  final cab = RegExp(r'^([^:]{1,40}): (.+)$').firstMatch(k);
  if (cab != null) {
    final y = _una(cab.group(2)!, hondo + 1);
    if (y != null) return '${_exactas[cab.group(1)!] ?? cab.group(1)}: $y';
  }
  for (final sep in [' · ', ' — ']) {
    if (!k.contains(sep)) continue;
    final partes = k.split(sep);
    final hechas = partes.map((x) => _una(x, hondo + 1)).toList();
    var vale = true;
    for (var i = 0; i < partes.length; i++) {
      if (hechas[i] == null && RegExp(r'[A-Za-zÀ-ÿ]{3}').hasMatch(partes[i])) vale = false;
    }
    if (vale) return [for (var i = 0; i < partes.length; i++) hechas[i] ?? partes[i]].join(sep);
  }
  return null;
}

/// El texto en el idioma del teléfono (o tal cual si no está en el diccionario).
String tr(String s) {
  if (idioma == 'es' || s.isEmpty) return s;
  if (_cache.containsKey(s)) return _cache[s] ?? s;
  String? r = _una(s);
  if (r == null && s.contains('\n')) {
    final lineas = s.split('\n').map((x) => _una(x) ?? x).toList();
    r = lineas.join('\n');
  }
  if (_cache.length > 3000) _cache.clear();
  _cache[s] = r;
  return r ?? s;
}
