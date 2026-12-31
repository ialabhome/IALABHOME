// Las tarjetas del panel de la casa, pintadas como pantallas del móvil (no una página web).
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

import 'hogar.dart';
import 'textos.dart';
import 'idioma.dart';

const colorTarjeta = Color(0xFF13213B);
const colorAcento = Color(0xFF2E9BD6);
const colorOn = Color(0xFFFBBF24);

Color colorModo(String s) => switch (s) {
      'heat' => const Color(0xFFF97316),
      'cool' => const Color(0xFF38BDF8),
      'dry' => const Color(0xFFA78BFA),
      'fan_only' => const Color(0xFF94A3B8),
      'heat_cool' || 'auto' => const Color(0xFF34D399),
      _ => const Color(0xFF475569),
    };

void avisar(BuildContext context, String? error) {
  if (error == null || !context.mounted) return;
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(error)));
}

/// Una tarjeta del panel → su widget. Lo que no sabe pintar no sale (en vez de salir roto).
Widget tarjeta(Map<String, dynamic> c, Hogar h) {
  final tipo = '${c['type'] ?? ''}';
  switch (tipo) {
    case 'entities':
      return Marco(titulo: c['title'] as String?, hijos: [for (final f in (c['entities'] as List? ?? const [])) Fila(cfg: f, h: h)]);
    case 'entity':
      return Marco(titulo: c['title'] as String?, hijos: [Fila(cfg: {'entity': c['entity'], 'name': c['name']}, h: h)]);
    case 'thermostat':
      return Termostato(id: '${c['entity']}', nombre: c['name'] as String?, h: h);
    case 'gauge':
      return Medidor(c: c, h: h);
    case 'custom:mini-graph-card':
      return Marco(titulo: c['name'] as String?, hijos: [
        for (final x in (c['entities'] as List? ?? const []))
          Serie(id: x is String ? x : '${(x as Map)['entity']}', nombre: x is Map ? x['name'] as String? : null,
              horas: (c['hours_to_show'] as num?)?.toDouble() ?? 24, h: h)
      ]);
    case 'weather-forecast':
      return Tiempo(id: '${c['entity']}', nombre: c['name'] as String?, h: h);
    case 'media-control':
      return Altavoz(id: '${c['entity']}', nombre: c['name'] as String?, h: h);
    case 'picture-entity':
      final id = '${c['entity']}';
      return dominio(id) == 'camera'
          ? Marco(titulo: (c['name'] ?? h.e(id)?['nombre'] ?? id) as String?, hijos: [FotoCamara(id: id, h: h)])
          : Marco(titulo: c['name'] as String?, hijos: [Fila(cfg: id, h: h)]);
    case 'picture-elements':
      return Plano(c: c, h: h);
    case 'markdown':
      return Marco(hijos: [Text('${c['content'] ?? ''}')]);
    case 'service-button':
      return BotonServicio(c: c, h: h);
    case 'vertical-stack':
    case 'grid':
      return Column(children: [for (final k in (c['cards'] as List? ?? const [])) tarjeta(Map<String, dynamic>.from(k as Map), h)]);
    case 'horizontal-stack':
      return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (final k in (c['cards'] as List? ?? const [])) Expanded(child: tarjeta(Map<String, dynamic>.from(k as Map), h))
      ]);
  }
  if (c['entity'] is String) return Marco(hijos: [Fila(cfg: c['entity'], h: h)]);
  if (c['entities'] is List) {
    return Marco(titulo: c['title'] as String?, hijos: [for (final f in c['entities'] as List) Fila(cfg: f, h: h)]);
  }
  return const SizedBox.shrink();
}

class Marco extends StatelessWidget {
  final String? titulo;
  final List<Widget> hijos;
  final EdgeInsets relleno;
  const Marco({super.key, this.titulo, required this.hijos, this.relleno = const EdgeInsets.fromLTRB(14, 12, 14, 12)});

  @override
  Widget build(BuildContext context) => Card(
        color: colorTarjeta,
        margin: const EdgeInsets.fromLTRB(10, 6, 10, 6),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
        child: Padding(
          padding: relleno,
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (titulo != null && titulo!.trim().isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Text(titulo!.toUpperCase(),
                    style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: .8, color: Color(0xFF9FB3CF), fontSize: 13)),
              ),
            ...hijos,
          ]),
        ),
      );
}

String horaDe(num? ts) {
  if (ts == null || ts == 0) return '';
  final d = DateTime.fromMillisecondsSinceEpoch((ts * 1000).round());
  final hoy = DateTime.now();
  String dos(int n) => n.toString().padLeft(2, '0');
  final hm = '${dos(d.hour)}:${dos(d.minute)}';
  final dias = DateTime(hoy.year, hoy.month, hoy.day).difference(DateTime(d.year, d.month, d.day)).inDays;
  if (dias == 0) return hm;
  if (dias == 1) return 'ayer $hm';
  return '${dos(d.day)}/${dos(d.month)} $hm';
}

/// Una fila: icono, nombre, y el mando que toca según el aparato.
class Fila extends StatelessWidget {
  final Object? cfg;
  final Hogar h;
  const Fila({super.key, required this.cfg, required this.h});

  @override
  Widget build(BuildContext context) {
    final c = cfg is String ? {'entity': cfg} : Map<String, dynamic>.from((cfg ?? const {}) as Map);
    if (c['type'] == 'section' || c['type'] == 'divider') {
      return Padding(padding: const EdgeInsets.only(top: 8, bottom: 4), child: Text('${c['label'] ?? ''}', style: const TextStyle(fontWeight: FontWeight.bold)));
    }
    final id = c['entity'] as String?;
    if (id == null) return const SizedBox.shrink();
    final e = h.e(id);
    final d = dominio(id);
    final nombre = '${(e?['renombrado'] == true ? e!['nombre'] : c['name']) ?? e?['nombre'] ?? id}';
    final s = '${e?['estado']}';
    final a = attrsDe(e);
    final on = encendidos.contains(s);
    final alerta = d == 'binary_sensor' && on && {'moisture', 'smoke', tr('gas'), 'tamper', 'problem'}.contains(a['device_class']);
    final noDisp = e == null || s == 'unavailable';

    Widget? derecha;
    VoidCallback? alTocar;
    if (e == null) {
      derecha = Text(tr('No existe'), style: TextStyle(color: Colors.white38));
    } else if (conmutables.contains(d)) {
      derecha = Switch(value: s == 'on', onChanged: noDisp ? null : (_) async => avisar(context, await h.mandar(id, 'toggle')));
    } else if (d == 'cover') {
      derecha = Row(mainAxisSize: MainAxisSize.min, children: [
        for (final (ico, acc) in [(Icons.keyboard_arrow_up_rounded, 'open_cover'), (Icons.stop_rounded, 'stop_cover'), (Icons.keyboard_arrow_down_rounded, 'close_cover')])
          IconButton.filledTonal(
              visualDensity: VisualDensity.compact,
              onPressed: noDisp ? null : () async => avisar(context, await h.mandar(id, acc)),
              icon: Icon(ico)),
      ]);
      if (a['current_position'] != null) alTocar = () => _posicion(context, id, nombre);
    } else if (d == 'script' || d == 'button' || d == 'scene' || d == 'input_button') {
      derecha = FilledButton.tonal(
          onPressed: noDisp ? null : () async => avisar(context, await h.mandar(id, d == 'script' || d == 'scene' ? 'turn_on' : 'press')),
          child: Text(d == 'script' || d == 'scene' ? 'Ejecutar' : tr('Pulsar')));
    } else if (d == 'climate') {
      derecha = Text(textoEstado(id, e), style: TextStyle(color: colorModo(s), fontWeight: FontWeight.w700));
      alTocar = () => showModalBottomSheet(
          context: context, backgroundColor: const Color(0xFF0F1A2E), isScrollControlled: true,
          builder: (_) => ListenableBuilder(listenable: h, builder: (_, __) => Termostato(id: id, nombre: nombre, h: h)));
    } else if ((d == 'number' || d == 'input_number') && a['min'] != null && a['max'] != null) {
      derecha = Text(textoEstado(id, e), style: const TextStyle(fontWeight: FontWeight.w700));
      alTocar = () => _numero(context, id, nombre, a);
    } else if ((d == 'select' || d == 'input_select') && a['options'] is List) {
      derecha = DropdownButton<String>(
        value: (a['options'] as List).contains(s) ? s : null,
        underline: const SizedBox.shrink(),
        items: [for (final o in a['options'] as List) DropdownMenuItem(value: '$o', child: Text('$o'))],
        onChanged: noDisp ? null : (v) async => avisar(context, await h.mandar(id, 'select_option', v)),
      );
    } else {
      derecha = Text(textoEstado(id, e),
          style: TextStyle(
              fontWeight: FontWeight.w700,
              color: alerta ? Colors.redAccent : (s == 'off' || s == 'closed' ? Colors.white54 : Colors.white)));
    }

    final hora = horaDe(e?['ts'] as num?);
    final sub = d == 'cover' ? textoEstado(id, e) : hora;
    return InkWell(
      onTap: alTocar,
      borderRadius: BorderRadius.circular(10),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          CircleAvatar(
            radius: 17,
            backgroundColor: alerta ? Colors.red.withValues(alpha: .25) : (on ? colorOn.withValues(alpha: .18) : const Color(0xFF1D2C4A)),
            child: Icon(iconoDe(id, e), size: 20, color: alerta ? Colors.redAccent : (on ? colorOn : const Color(0xFF9FB3CF))),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(nombre, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 15)),
              if (sub.isNotEmpty) Text(sub, style: const TextStyle(fontSize: 12, color: Colors.white54)),
            ]),
          ),
          const SizedBox(width: 6),
          derecha,
        ]),
      ),
    );
  }

  void _posicion(BuildContext context, String id, String nombre) {
    var v = ((attrsDe(h.e(id))['current_position'] as num?) ?? 0).toDouble();
    showModalBottomSheet(
        context: context,
        backgroundColor: const Color(0xFF0F1A2E),
        builder: (c) => StatefulBuilder(
            builder: (c, poner) => Padding(
                  padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    Text(nombre, style: Theme.of(c).textTheme.titleLarge),
                    const SizedBox(height: 8),
                    Text('${v.round()} % abierta', style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w300)),
                    Slider(value: v, min: 0, max: 100, divisions: 20, label: '${v.round()} %', onChanged: (x) => poner(() => v = x)),
                    FilledButton(
                        onPressed: () async {
                          Navigator.pop(c);
                          avisar(context, await h.mandar(id, 'set_cover_position', v.round()));
                        },
                        child: Text(tr('Poner'))),
                  ]),
                )));
  }

  void _numero(BuildContext context, String id, String nombre, Map<String, dynamic> a) {
    final min = (a['min'] as num).toDouble(), max = (a['max'] as num).toDouble();
    final paso = ((a['step'] as num?) ?? 1).toDouble();
    var v = (double.tryParse('${h.e(id)?['estado']}') ?? min).clamp(min, max);
    showModalBottomSheet(
        context: context,
        backgroundColor: const Color(0xFF0F1A2E),
        builder: (c) => StatefulBuilder(
            builder: (c, poner) => Padding(
                  padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    Text(nombre, style: Theme.of(c).textTheme.titleLarge),
                    Text('${numero(v)} ${a['unit_of_measurement'] ?? ''}', style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w300)),
                    Slider(
                        value: v, min: min, max: max,
                        divisions: paso > 0 ? math.max(1, ((max - min) / paso).round()) : null,
                        onChanged: (x) => poner(() => v = x)),
                    FilledButton(
                        onPressed: () async {
                          Navigator.pop(c);
                          avisar(context, await h.mandar(id, 'set_value', v));
                        },
                        child: Text(tr('Poner'))),
                  ]),
                )));
  }
}

/// Aire acondicionado: temperatura grande con − y +, modos y ventilador.
class Termostato extends StatelessWidget {
  final String id;
  final String? nombre;
  final Hogar h;
  const Termostato({super.key, required this.id, this.nombre, required this.h});

  @override
  Widget build(BuildContext context) {
    final e = h.e(id);
    if (e == null) return Marco(titulo: nombre ?? id, hijos: [Text(tr('No existe'))]);
    final a = attrsDe(e);
    final s = '${e['estado']}';
    final obj = (a['temperature'] as num?)?.toDouble();
    final min = ((a['min_temp'] as num?) ?? 16).toDouble(), max = ((a['max_temp'] as num?) ?? 30).toDouble();
    final paso = ((a['target_temp_step'] as num?) ?? 1).toDouble();
    final color = colorModo(s);
    final frac = obj == null ? 0.0 : ((obj - min) / (max - min)).clamp(0.0, 1.0);
    Future<void> poner(double t) async => avisar(context, await h.mandar(id, 'set_temperature', t));

    return Marco(titulo: nombre ?? '${e['nombre'] ?? id}', hijos: [
      Center(
        child: SizedBox(
          width: 190,
          height: 190,
          child: CustomPaint(
            painter: _Aro(frac, color),
            child: Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text(obj == null ? '—' : '${numero(obj)}°', style: const TextStyle(fontSize: 48, fontWeight: FontWeight.w300)),
                Text('${tEstado[s] ?? s}${a['current_temperature'] is num ? ' · ahora ${numero(a['current_temperature'] as num)}°' : ''}',
                    style: const TextStyle(color: Colors.white70)),
              ]),
            ),
          ),
        ),
      ),
      Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        IconButton.filledTonal(
            iconSize: 30, onPressed: obj == null ? null : () => poner(math.max(min, obj - paso)), icon: const Icon(Icons.remove_rounded)),
        const SizedBox(width: 40),
        IconButton.filledTonal(
            iconSize: 30, onPressed: obj == null ? null : () => poner(math.min(max, obj + paso)), icon: const Icon(Icons.add_rounded)),
      ]),
      const SizedBox(height: 10),
      Wrap(spacing: 6, runSpacing: 6, alignment: WrapAlignment.center, children: [
        for (final m in (a['hvac_modes'] as List? ?? const []))
          ChoiceChip(
              label: Text(tEstado['$m'] ?? '$m'),
              selected: s == m,
              selectedColor: colorModo('$m').withValues(alpha: .35),
              onSelected: (_) async => avisar(context, await h.mandar(id, 'set_hvac_mode', m))),
      ]),
      if ((a['fan_modes'] as List?)?.isNotEmpty ?? false) ...[
        Padding(padding: EdgeInsets.only(top: 10, bottom: 4), child: Text(tr('Ventilador'), textAlign: TextAlign.center, style: TextStyle(color: Colors.white60))),
        Wrap(spacing: 6, runSpacing: 6, alignment: WrapAlignment.center, children: [
          for (final m in a['fan_modes'] as List)
            ChoiceChip(
                label: Text(tEstado['$m'] ?? '$m'),
                selected: a['fan_mode'] == m,
                onSelected: (_) async => avisar(context, await h.mandar(id, 'set_fan_mode', m))),
        ]),
      ],
    ]);
  }
}

class _Aro extends CustomPainter {
  final double frac;
  final Color color;
  _Aro(this.frac, this.color);
  @override
  void paint(Canvas c, Size s) {
    final r = Rect.fromCircle(center: s.center(Offset.zero), radius: s.width / 2 - 10);
    final fondo = Paint()..color = const Color(0xFF26334F)..style = PaintingStyle.stroke..strokeWidth = 14..strokeCap = StrokeCap.round;
    final p = Paint()..color = color..style = PaintingStyle.stroke..strokeWidth = 14..strokeCap = StrokeCap.round;
    const ini = math.pi * .75, total = math.pi * 1.5;
    c.drawArc(r, ini, total, false, fondo);
    if (frac > 0) c.drawArc(r, ini, total * frac, false, p);
  }

  @override
  bool shouldRepaint(_Aro o) => o.frac != frac || o.color != color;
}

/// Reloj de medida (consumo, potencia…).
class Medidor extends StatelessWidget {
  final Map<String, dynamic> c;
  final Hogar h;
  const Medidor({super.key, required this.c, required this.h});

  @override
  Widget build(BuildContext context) {
    final id = '${c['entity']}';
    final e = h.e(id);
    final v = double.tryParse('${e?['estado']}');
    final min = ((c['min'] as num?) ?? 0).toDouble(), max = ((c['max'] as num?) ?? 100).toDouble();
    final frac = v == null ? 0.0 : ((v - min) / (max - min)).clamp(0.0, 1.0);
    var color = const Color(0xFF38BDF8);
    final sev = c['severity'];
    if (sev is Map && v != null) {
      color = const Color(0xFF34D399);
      if (sev['yellow'] is num && v >= (sev['yellow'] as num)) color = const Color(0xFFFBBF24);
      if (sev['red'] is num && v >= (sev['red'] as num)) color = const Color(0xFFF87171);
    }
    return Marco(titulo: (c['name'] ?? e?['nombre'] ?? id) as String?, hijos: [
      Center(
        child: SizedBox(
          width: 200,
          height: 120,
          child: CustomPaint(
            painter: _Arco(frac, color),
            child: Align(
              alignment: const Alignment(0, .9),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                Text(v == null ? '—' : numero(v), style: const TextStyle(fontSize: 32, fontWeight: FontWeight.w700)),
                Text('${attrsDe(e)['unit_of_measurement'] ?? ''}', style: const TextStyle(color: Colors.white60)),
              ]),
            ),
          ),
        ),
      ),
    ]);
  }
}

class _Arco extends CustomPainter {
  final double frac;
  final Color color;
  _Arco(this.frac, this.color);
  @override
  void paint(Canvas c, Size s) {
    final r = Rect.fromCircle(center: Offset(s.width / 2, s.height - 8), radius: math.min(s.width / 2, s.height) - 14);
    final fondo = Paint()..color = const Color(0xFF26334F)..style = PaintingStyle.stroke..strokeWidth = 14..strokeCap = StrokeCap.round;
    final p = Paint()..color = color..style = PaintingStyle.stroke..strokeWidth = 14..strokeCap = StrokeCap.round;
    c.drawArc(r, math.pi, math.pi, false, fondo);
    if (frac > 0) c.drawArc(r, math.pi, math.pi * frac, false, p);
  }

  @override
  bool shouldRepaint(_Arco o) => o.frac != frac || o.color != color;
}

/// Un sensor con su valor y la gráfica de las últimas horas.
class Serie extends StatefulWidget {
  final String id;
  final String? nombre;
  final double horas;
  final Hogar h;
  const Serie({super.key, required this.id, this.nombre, required this.horas, required this.h});
  @override
  State<Serie> createState() => _SerieState();
}

class _SerieState extends State<Serie> {
  List<double> puntos = const [];

  @override
  void initState() {
    super.initState();
    _leer();
  }

  Future<void> _leer() async {
    try {
      final r = await widget.h.api.get('/api/serie?id=${Uri.encodeComponent(widget.id)}&horas=${widget.horas}');
      final l = r is List ? r : (r is Map ? (r['puntos'] ?? r['serie'] ?? const []) as List : const []);
      final v = [for (final p in l) if (p is List && p.length > 1 && p[1] is num) (p[1] as num).toDouble()];
      if (mounted) setState(() => puntos = v);
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    final e = widget.h.e(widget.id);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(children: [
        Expanded(flex: 4, child: Text((widget.nombre ?? e?['nombre'] ?? widget.id).toString(), style: const TextStyle(color: Colors.white70))),
        Expanded(flex: 3, child: SizedBox(height: 30, child: CustomPaint(painter: _Linea(puntos)))),
        const SizedBox(width: 10),
        Text(textoEstado(widget.id, e), style: const TextStyle(fontWeight: FontWeight.w700)),
      ]),
    );
  }
}

class _Linea extends CustomPainter {
  final List<double> v;
  _Linea(this.v);
  @override
  void paint(Canvas c, Size s) {
    if (v.length < 2) return;
    final lo = v.reduce(math.min), hi = v.reduce(math.max);
    final rango = hi - lo == 0 ? 1 : hi - lo;
    final path = Path();
    for (var i = 0; i < v.length; i++) {
      final x = s.width * i / (v.length - 1), y = s.height - (v[i] - lo) / rango * (s.height - 4) - 2;
      i == 0 ? path.moveTo(x, y) : path.lineTo(x, y);
    }
    c.drawPath(path, Paint()..color = colorAcento..style = PaintingStyle.stroke..strokeWidth = 2);
  }

  @override
  bool shouldRepaint(_Linea o) => o.v != v;
}

class Tiempo extends StatelessWidget {
  final String id;
  final String? nombre;
  final Hogar h;
  const Tiempo({super.key, required this.id, this.nombre, required this.h});
  @override
  Widget build(BuildContext context) {
    final e = h.e(id);
    if (e == null) return Marco(titulo: nombre ?? tr('Tiempo'), hijos: [Text(tr('No existe'))]);
    final a = attrsDe(e);
    final s = '${e['estado']}';
    return Marco(titulo: nombre ?? tr('Tiempo'), hijos: [
      Row(children: [
        Icon(iTiempo[s] ?? Icons.wb_cloudy_rounded, size: 56, color: colorOn),
        const SizedBox(width: 16),
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${a['temperature'] ?? '—'}${a['temperature_unit'] ?? '°'}', style: const TextStyle(fontSize: 34, fontWeight: FontWeight.w300)),
          Text(tTiempo[s] ?? s),
          Text(tr('Humedad ${a['humidity'] ?? '—'}% · viento ${a['wind_speed'] ?? '—'} ${a['wind_speed_unit'] ?? ''}'),
              style: const TextStyle(color: Colors.white54, fontSize: 12)),
        ]),
      ]),
    ]);
  }
}

class Altavoz extends StatelessWidget {
  final String id;
  final String? nombre;
  final Hogar h;
  const Altavoz({super.key, required this.id, this.nombre, required this.h});
  @override
  Widget build(BuildContext context) {
    final e = h.e(id);
    if (e == null) return Marco(titulo: nombre ?? id, hijos: [Text(tr('No existe'))]);
    final a = attrsDe(e);
    final s = '${e['estado']}';
    final titulo = a['media_title'] != null ? '${a['media_title']}${a['media_artist'] != null ? ' · ${a['media_artist']}' : ''}' : textoEstado(id, e);
    return Marco(titulo: nombre ?? '${e['nombre']}', hijos: [
      Text(titulo, style: const TextStyle(fontWeight: FontWeight.w700)),
      Row(mainAxisAlignment: MainAxisAlignment.center, children: [
        IconButton(onPressed: () async => avisar(context, await h.mandar(id, 'media_previous_track')), icon: const Icon(Icons.skip_previous_rounded)),
        IconButton.filledTonal(
            iconSize: 32,
            onPressed: () async => avisar(context, await h.mandar(id, 'media_play_pause')),
            icon: Icon(s == 'playing' ? Icons.pause_rounded : Icons.play_arrow_rounded)),
        IconButton(onPressed: () async => avisar(context, await h.mandar(id, 'media_next_track')), icon: const Icon(Icons.skip_next_rounded)),
      ]),
      if (a['volume_level'] is num) _Volumen(id: id, h: h, valor: (a['volume_level'] as num).toDouble()),
    ]);
  }
}

class _Volumen extends StatefulWidget {
  final String id;
  final Hogar h;
  final double valor;
  const _Volumen({required this.id, required this.h, required this.valor});
  @override
  State<_Volumen> createState() => _VolumenState();
}

class _VolumenState extends State<_Volumen> {
  double? moviendo;
  @override
  Widget build(BuildContext context) => Row(children: [
        const Icon(Icons.volume_down_rounded, color: Colors.white54),
        Expanded(
          child: Slider(
            value: moviendo ?? widget.valor,
            onChanged: (v) => setState(() => moviendo = v),
            onChangeEnd: (v) async {
              final err = await widget.h.mandar(widget.id, 'volume_set', v);
              if (mounted) setState(() => moviendo = null);
              if (context.mounted) avisar(context, err);
            },
          ),
        ),
      ]);
}

class BotonServicio extends StatelessWidget {
  final Map<String, dynamic> c;
  final Hogar h;
  const BotonServicio({super.key, required this.c, required this.h});
  @override
  Widget build(BuildContext context) {
    final partes = '${c['service'] ?? ''}'.split('.');
    return Marco(hijos: [
      FilledButton(
          onPressed: partes.length != 2
              ? null
              : () async {
                  try {
                    await h.api.post('/api/servicio',
                        {'dominio': partes[0], 'servicio': partes[1], 'datos': c['service_data'] ?? c['data'] ?? {}});
                  } catch (ex) {
                    if (context.mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
                  }
                },
          child: Text('${c['title'] ?? c['name'] ?? c['service']}')),
    ]);
  }
}

/// La foto de una cámara, que se refresca sola cada 10 s.
class FotoCamara extends StatefulWidget {
  final String id;
  final Hogar h;
  const FotoCamara({super.key, required this.id, required this.h});
  @override
  State<FotoCamara> createState() => _FotoCamaraState();
}

class _FotoCamaraState extends State<FotoCamara> {
  Timer? _t;
  int _n = 0;
  @override
  void initState() {
    super.initState();
    _t = Timer.periodic(const Duration(seconds: 10), (_) => setState(() => _n++));
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: AspectRatio(
          aspectRatio: 16 / 9,
          child: Image.network(
            widget.h.api.u('/api/camara?id=${Uri.encodeComponent(widget.id)}&t=$_n').toString(),
            headers: widget.h.api.cabeceras,
            fit: BoxFit.cover,
            gaplessPlayback: true,
            errorBuilder: (_, __, ___) => Container(
                color: Colors.black,
                alignment: Alignment.center,
                child: Text(tr('Sin imagen'), style: TextStyle(color: Colors.white54))),
          ),
        ),
      );
}

double? _proporcion(String t) {
  final p = t.split(RegExp(r'[:x/]'));
  if (p.length == 2) {
    final a = double.tryParse(p[0]), b = double.tryParse(p[1]);
    if (a != null && b != null && b > 0) return a / b;
  }
  final pc = double.tryParse(t.replaceAll('%', ''));
  return pc != null && pc > 0 ? 100 / pc : null;
}

double? _pct(Object? v) => v == null ? null : double.tryParse('$v'.replaceAll('%', '').trim());

/// La página del plano en 3D, si la casa lo tiene puesto (la misma que se ve en la web); si no, null.
String? plano3D(Map<String, dynamic> c) {
  final v = c['ver3d'];
  return v is String && v.startsWith('/') && !v.startsWith('//') ? v : null;
}

/// El plano en 3D. Un dedo lo gira; dos dedos lo amplían y lo mueven; tocar una luz la enciende o apaga.
class Plano3D extends StatefulWidget {
  final String ruta;
  final Hogar h;
  Plano3D({required this.ruta, required this.h}) : super(key: ValueKey(ruta));
  @override
  State<Plano3D> createState() => _Plano3DState();
}

class _Plano3DState extends State<Plano3D> {
  final _web = WebViewController();
  bool _cargando = true, _fallo = false;

  @override
  void initState() {
    super.initState();
    _web
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(const Color(0xFF10151B))
      ..enableZoom(false)
      ..setNavigationDelegate(NavigationDelegate(
        onPageFinished: (_) => mounted ? setState(() => _cargando = false) : null,
        onWebResourceError: (e) => mounted && (e.isForMainFrame ?? false) ? setState(() => _fallo = true) : null,
      ));
    _abrir();
  }

  Future<void> _abrir() async {
    final url = widget.h.api.u(widget.ruta), galleta = widget.h.api.cabeceras['Cookie'] ?? '', i = galleta.indexOf('=');
    if (i > 0) {
      await WebViewCookieManager()
          .setCookie(WebViewCookie(name: galleta.substring(0, i), value: galleta.substring(i + 1), domain: url.host, path: '/'));
    }
    if (mounted) await _web.loadRequest(url);
  }

  @override
  Widget build(BuildContext context) => _fallo
      ? Center(
          child: TextButton.icon(
              onPressed: () {
                setState(() {
                  _fallo = false;
                  _cargando = true;
                });
                _abrir();
              },
              icon: const Icon(Icons.refresh_rounded),
              label: Text(tr('Volver a intentarlo'))))
      : Stack(children: [
          WebViewWidget(
              controller: _web,
              gestureRecognizers: {Factory<OneSequenceGestureRecognizer>(() => EagerGestureRecognizer())}),
          if (_cargando) const LinearProgressIndicator(minHeight: 2),
        ]);
}

/// El plano de la casa: el dibujo con las luces y los textos encima, en su sitio. Tocar una luz la enciende o apaga.
class Plano extends StatelessWidget {
  final Map<String, dynamic> c;
  final Hogar h;
  const Plano({super.key, required this.c, required this.h});

  Widget _img(String ruta, {BoxFit fit = BoxFit.contain}) {
    // los dibujos SVG los convierte la casa a imagen (?png=ancho): con fotos dentro pesan demasiado para el móvil
    var url = ruta.startsWith('http') ? ruta : h.api.u(ruta).toString();
    if (ruta.toLowerCase().endsWith('.svg')) url = '$url?png=1600';
    return Image.network(url, headers: h.api.cabeceras, fit: fit, gaplessPlayback: true, errorBuilder: (_, __, ___) => const SizedBox.shrink());
  }

  @override
  Widget build(BuildContext context) {
    final en3d = plano3D(c);
    if (en3d != null) {
      return Marco(titulo: c['title'] as String?, relleno: const EdgeInsets.all(6), hijos: [
        SizedBox(height: MediaQuery.sizeOf(context).height * .6, child: Plano3D(ruta: en3d, h: h)),
      ]);
    }
    final elementos = [for (final x in (c['elements'] as List? ?? const [])) Map<String, dynamic>.from(x as Map)];
    final prop = ((c['aspect_ratio'] is String) ? _proporcion(c['aspect_ratio'] as String) : null) ?? 16 / 9;
    // en el móvil el plano se ve grande: se arrastra de lado a lado y se amplía con dos dedos
    return Marco(titulo: c['title'] as String?, relleno: const EdgeInsets.all(6), hijos: [
      LayoutBuilder(builder: (context, caja) {
        // el dibujo se ve 1,35 veces más grande y centrado (los bordes suelen ser fondo); se mueve y amplía con los dedos
        final ancho = caja.maxWidth * 1.35, alto = ancho / prop;
        final visto = math.min(alto, caja.maxWidth / prop * 1.1);
        return SizedBox(
          height: visto,
          child: InteractiveViewer(
            constrained: false,
            minScale: caja.maxWidth / ancho,
            maxScale: 4,
            transformationController: TransformationController(
                Matrix4.translationValues(-(ancho - caja.maxWidth) / 2, -(alto - visto) / 2, 0)),
            child: SizedBox(
              width: ancho,
              height: ancho / prop,
              child: Stack(children: [
          if (c['image'] is String) Positioned.fill(child: _img(c['image'] as String, fit: BoxFit.fill)),
          for (final x in elementos)
            ...() {
              final st = Map<String, dynamic>.from((x['style'] ?? const {}) as Map);
              final izq = _pct(st['left']), arr = _pct(st['top']);
              if (izq == null || arr == null) return const <Widget>[];
              final id = x['entity'] as String?;
              final e = h.e(id);
              if (x['type'] == 'image' && id != null && x['state_image'] is Map) {
                final src = (x['state_image'] as Map)['${e?['estado']}'] ?? x['image'];
                if (src == null) return const <Widget>[];
                final w = (_pct(st['width']) ?? 100) / 100;
                return [
                  Positioned.fill(
                    child: FractionallySizedBox(
                      alignment: Alignment((izq / 100) * 2 - 1, (arr / 100) * 2 - 1),
                      widthFactor: w,
                      child: IgnorePointer(child: _img('$src', fit: BoxFit.fitWidth)),
                    ),
                  ),
                ];
              }
              if (id != null && {'state-label', 'state-icon', 'state-badge'}.contains(x['type'])) {
                return [
                  Positioned.fill(
                    child: Align(
                      alignment: Alignment((izq / 100) * 2 - 1, (arr / 100) * 2 - 1),
                      child: GestureDetector(
                        onTap: () async {
                          if (conmutables.contains(dominio(id))) {
                            avisar(context, await h.mandar(id, 'toggle'));
                          } else {
                            avisar(context, '${e?['nombre'] ?? id}: ${textoEstado(id, e)}');
                          }
                        },
                        child: double.tryParse('${e?['estado']}') != null
                            ? Container(
                                padding: const EdgeInsets.symmetric(horizontal: 3),
                                decoration: BoxDecoration(color: Colors.black54, borderRadius: BorderRadius.circular(5)),
                                child: Text(textoEstado(id, e).replaceAll(' °C', '°'),
                                    style: const TextStyle(fontSize: 9, fontWeight: FontWeight.w700)),
                              )
                            : Container(
                                width: 17,
                                height: 17,
                                decoration: BoxDecoration(
                                    color: encendidos.contains('${e?['estado']}') ? colorOn : Colors.black54, shape: BoxShape.circle),
                                child: Icon(iconoDe(id, e), size: 11,
                                    color: encendidos.contains('${e?['estado']}') ? Colors.black : Colors.white70),
                              ),
                      ),
                    ),
                  ),
                ];
              }
              return const <Widget>[];
            }(),
              ]),
            ),
          ),
        );
      }),
    ]);
  }
}
