// «Las neuronas de la casa»: cada aviso de IALABHOME entra por su canal, enciende una neurona
// y la señal salta de neurona en neurona. Debajo, lo último que ha pasado.
import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';

import 'hogar.dart';
import 'idioma.dart';

class _Canal {
  final String nombre;
  final IconData icono;
  final Color color;
  final double x, y; // sitio en el dibujo, de 0 a 1
  const _Canal(this.nombre, this.icono, this.color, this.x, this.y);
}

final _canales = {
  'movimiento': _Canal(tr('Movimiento'), Icons.directions_walk_rounded, Color(0xFF52E3BD), .14, .16),
  'comunicaciones': _Canal(tr('Comunicaciones'), Icons.wifi_tethering_rounded, Color(0xFF58C9FF), .86, .14),
  'energia': _Canal(tr('Consumo'), Icons.bolt_rounded, Color(0xFFFFCB79), .88, .80),
  'dispositivos': _Canal(tr('Dispositivos'), Icons.power_rounded, Color(0xFFAE9DFF), .12, .82),
  'autos': _Canal(tr('Autos'), Icons.smart_toy_rounded, Color(0xFFFF93BD), .50, .91),
};

final _movimiento = RegExp(r'^(motion|occupancy|presence|door|window|opening|garage_door|vibration)$');
const _aparatos = {'light', 'switch', 'fan', 'cover', 'climate', 'lock', 'media_player', 'siren', 'humidifier', 'vacuum'};

Map _attrs(Map? m) => (m?['attrs'] ?? m?['atributos'] ?? m?['attributes'] ?? const {}) as Map;

/// Qué es el aviso: canal, nombre y detalle. null = no se enseña.
(String, String, String)? _clasificar(Map<String, dynamic> m, Map<String, dynamic>? antes) {
  if (m['tipo'] == 'traza') {
    final linea = '${m['linea'] ?? ''}';
    final auto = RegExp(r'^\d\d:\d\d:\d\d AUTOS · «(.+?)» salta: (.+)$').firstMatch(linea);
    if (auto != null) return ('autos', auto.group(1)!, auto.group(2)!);
    if (RegExp(r'\b(conectad[oa]|desconectad[oa]|sin conexión|reintento)\b', caseSensitive: false).hasMatch(linea)) {
      return (tr('comunicaciones'), tr('Conexión'), linea.length > 9 ? linea.substring(9) : linea);
    }
    return null;
  }
  if (m['tipo'] != 'estado' || m['id'] is! String || ['copia', tr('nada'), 'zigbee-espera'].contains(m['fuente'])) return null;
  final id = m['id'] as String;
  final dominio = id.split('.').first;
  final a = _attrs(m);
  final clase = '${a['device_class'] ?? ''}';
  final estado = '${m['estado'] ?? ''}';
  final cambio = '${antes?['estado']}' != estado;
  final texto = {'on': tr('Activado'), 'off': tr('Desactivado'), 'unavailable': tr('No disponible'), 'unknown': tr('Desconocido')}[estado] ?? estado;
  final nombre = '${m['nombre'] ?? id}';
  if (dominio == 'automation' && antes != null && a['last_triggered'] != null && a['last_triggered'] != _attrs(antes)['last_triggered']) {
    return ('autos', nombre, tr('Automatización ejecutada'));
  }
  if (dominio == 'binary_sensor' && _movimiento.hasMatch(clase) && cambio) {
    final abierto = RegExp('door|window|opening').hasMatch(clase);
    final d = estado == 'on'
        ? (abierto ? 'Apertura detectada' : tr('Actividad detectada'))
        : estado == 'off'
            ? (abierto ? 'Cierre detectado' : tr('Sensor en reposo'))
            : texto;
    return (tr('movimiento'), nombre, d);
  }
  final unidad = '${a['unit_of_measurement'] ?? ''}';
  if (dominio == 'sensor' && (clase == 'power' || RegExp(r'^(w|kw)$', caseSensitive: false).hasMatch(unidad)) && cambio) {
    return (tr('energia'), nombre, '$texto $unidad'.trim());
  }
  if (_aparatos.contains(dominio) && cambio) return (tr('dispositivos'), nombre, texto);
  return (tr('comunicaciones'), nombre, m['fuente'] == 'zigbee' ? 'Datos recibidos por Zigbee' : tr('Datos recibidos'));
}

// --- la red ----------------------------------------------------------------------------------

class _Neurona {
  final double x, y, base;
  _Neurona(this.x, this.y, this.base);
}

class _Disparo {
  final double t;
  final Color color;
  final bool suave;
  _Disparo(this.t, this.color, {this.suave = false});
}

class _Senal {
  final int de, a, saltos;
  final double ox, oy, t0, dur;
  final Color color;
  _Senal({required this.de, required this.a, required this.t0, required this.dur, required this.color, required this.saltos, this.ox = 0, this.oy = 0});
}

class _Red {
  final al = math.Random(20261213);
  final neuronas = <_Neurona>[];
  final sinapsis = <(int, int)>[];
  late final List<List<int>> vecinos;
  final disparos = <int, _Disparo>{};
  final senales = <_Senal>[];
  final destellos = <String, double>{};
  final _ultima = <String, double>{};

  _Red() {
    final g = math.Random(20261213);
    neuronas.add(_Neurona(0, 0, 1.6)); // la del centro: la casa
    var intentos = 0;
    while (neuronas.length < 70 && intentos++ < 5000) {
      final ang = g.nextDouble() * math.pi * 2, d = math.sqrt(g.nextDouble()) * 1.18;
      final x = math.cos(ang) * d, y = math.sin(ang) * d * 1.35;
      if (neuronas.every((n) => math.sqrt(math.pow(n.x - x, 2) + math.pow(n.y - y, 2)) > .19)) {
        neuronas.add(_Neurona(x, y, .7 + g.nextDouble() * .6));
      }
    }
    vecinos = [for (final _ in neuronas) <int>[]];
    for (var i = 0; i < neuronas.length; i++) {
      final dist = [
        for (var k = 0; k < neuronas.length; k++)
          if (k != i) (k, math.pow(neuronas[i].x - neuronas[k].x, 2) + math.pow(neuronas[i].y - neuronas[k].y, 2))
      ]..sort((a, b) => a.$2.compareTo(b.$2));
      for (final (k, _) in dist.take(3)) {
        if (!vecinos[i].contains(k)) {
          vecinos[i].add(k);
          vecinos[k].add(i);
          sinapsis.add((i, k));
        }
      }
    }
  }

  /// Un aviso entra por su canal hacia la neurona más cercana.
  void entrada(String clave, double t, Size s) {
    destellos[clave] = t;
    if (t - (_ultima[clave] ?? -1e9) < 260 || senales.length > 90) return;
    _ultima[clave] = t;
    final c = _canales[clave]!;
    final o = Offset(s.width * c.x, s.height * c.y);
    var mejor = 1;
    var dist = 1e18;
    for (var i = 0; i < neuronas.length; i++) {
      final d = (punto(i, s) - o).distanceSquared;
      if (d < dist) {
        dist = d;
        mejor = i;
      }
    }
    senales.add(_Senal(de: -1, ox: c.x, oy: c.y, a: mejor, t0: t, dur: 650, color: c.color, saltos: 4));
  }

  Offset punto(int i, Size s) {
    final r = math.min(s.width, s.height) * .40;
    final n = neuronas[i];
    return Offset(s.width / 2 + n.x * r, s.height * .50 + n.y * r);
  }

  /// Avanza el tiempo: las señales llegan, encienden su neurona y saltan a las vecinas.
  void avanzar(double t) {
    if (al.nextDouble() < .025) disparos[al.nextInt(neuronas.length)] = _Disparo(t, const Color(0xFF7FDCFF), suave: true);
    for (var n = senales.length - 1; n >= 0; n--) {
      final s = senales[n];
      if ((t - s.t0) / s.dur < 1) continue;
      senales.removeAt(n);
      disparos[s.a] = _Disparo(t, s.color);
      if (s.saltos > 0) {
        final v = vecinos[s.a].where((k) => k != s.de).toList();
        if (v.isEmpty) continue;
        for (var m = 0; m < math.min(v.length, s.saltos > 2 ? 2 : 1); m++) {
          senales.add(_Senal(
              de: s.a,
              a: v[al.nextInt(v.length)],
              t0: t + al.nextDouble() * 80,
              dur: 260 + al.nextDouble() * 220,
              color: s.color,
              saltos: s.saltos - 1));
        }
      }
    }
  }
}

class _Pintor extends CustomPainter {
  final _Red red;
  final double t;
  _Pintor(this.red, this.t);

  @override
  void paint(Canvas canvas, Size s) {
    final centro = red.punto(0, s);
    // los canales, unidos a la red con un hilo
    for (final e in _canales.entries) {
      final c = e.value;
      final o = Offset(s.width * c.x, s.height * c.y);
      final edad = (t - (red.destellos[e.key] ?? -1e9)) / 2300;
      final brillo = edad >= 0 && edad < 1 ? 1 - edad : 0.0;
      canvas.drawLine(o, Offset.lerp(centro, o, .45)!,
          Paint()
            ..color = c.color.withValues(alpha: .14 + brillo * .45)
            ..strokeWidth = 1);
    }
    // sinapsis
    for (final (i, k) in red.sinapsis) {
      final fi = red.disparos[i], fk = red.disparos[k];
      final vivo = math.max(math.max(fi != null ? 1 - (t - fi.t) / 900 : 0.0, fk != null ? 1 - (t - fk.t) / 900 : 0.0), 0.0);
      final color = vivo > 0 ? (fi?.color ?? fk!.color) : const Color(0xFF5F86B4);
      canvas.drawLine(red.punto(i, s), red.punto(k, s),
          Paint()
            ..color = color.withValues(alpha: .2 + vivo * .55)
            ..strokeWidth = 1);
    }
    // señales que viajan
    for (final g in red.senales) {
      final p = (t - g.t0) / g.dur;
      if (p < 0 || p >= 1) continue;
      final a = red.punto(g.a, s);
      final o = g.de < 0 ? Offset(s.width * g.ox, s.height * g.oy) : red.punto(g.de, s);
      final x = Offset.lerp(o, a, p)!;
      canvas.drawCircle(x, 7, Paint()..color = g.color.withValues(alpha: .25)..maskFilter = const MaskFilter.blur(BlurStyle.normal, 6));
      canvas.drawCircle(x, 2.8, Paint()..color = g.color);
    }
    // neuronas
    for (var i = 0; i < red.neuronas.length; i++) {
      final n = red.neuronas[i];
      final x = red.punto(i, s);
      final f = red.disparos[i];
      var vivo = f != null ? 1 - (t - f.t) / (f.suave ? 1400 : 1100) : 0.0;
      if (vivo <= 0) {
        vivo = 0;
        if (f != null) red.disparos.remove(i);
      }
      if (f?.suave == true) vivo *= .45;
      final radio = (i == 0 ? 8 : 2.5 * n.base) + vivo * 4;
      final color = vivo > 0 ? f!.color : (i == 0 ? const Color(0xFF9AFFEA) : const Color(0xFF8FB4DD));
      if (vivo > 0 || i == 0) {
        canvas.drawCircle(x, radio * 2.4,
            Paint()..color = color.withValues(alpha: .18 + vivo * .3)..maskFilter = MaskFilter.blur(BlurStyle.normal, 6 + vivo * 10));
      }
      canvas.drawCircle(x, radio, Paint()..color = color.withValues(alpha: .6 + vivo * .4));
    }
  }

  @override
  bool shouldRepaint(_Pintor old) => true;
}

// --- la pantalla -----------------------------------------------------------------------------

class Neuronas extends StatefulWidget {
  final Hogar h;
  const Neuronas({super.key, required this.h});
  @override
  State<Neuronas> createState() => _NeuronasState();
}

class _Evento {
  final String canal, nombre, detalle;
  final DateTime hora;
  _Evento(this.canal, this.nombre, this.detalle, this.hora);
}

class _NeuronasState extends State<Neuronas> with SingleTickerProviderStateMixin {
  final _red = _Red();
  final _historial = <_Evento>[];
  final _porMinuto = <DateTime>[];
  late final Ticker _ticker;
  StreamSubscription? _sub;
  double _t = 0;
  Size _tam = Size.zero;
  String _filtro = '';

  @override
  void initState() {
    super.initState();
    _ticker = createTicker((d) {
      _t = d.inMicroseconds / 1000;
      _red.avanzar(_t);
      setState(() {});
    })
      ..start();
    _sub = widget.h.latidos.stream.listen((r) {
      final datos = _clasificar(r.$1, r.$2);
      if (datos == null) return;
      final (canal, nombre, detalle) = datos;
      final ahora = DateTime.now();
      _historial.insert(0, _Evento(canal, nombre, detalle, ahora));
      if (_historial.length > 60) _historial.removeLast();
      _porMinuto.add(ahora);
      _porMinuto.removeWhere((x) => ahora.difference(x).inSeconds > 60);
      if (_tam != Size.zero) _red.entrada(canal, _t, _tam);
    });
  }

  @override
  void dispose() {
    _ticker.dispose();
    _sub?.cancel();
    super.dispose();
  }

  String _hora(DateTime d) => '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}:${d.second.toString().padLeft(2, '0')}';

  @override
  Widget build(BuildContext context) {
    final lista = _historial.where((e) => _filtro.isEmpty || e.canal == _filtro).take(12).toList();
    _porMinuto.removeWhere((x) => DateTime.now().difference(x).inSeconds > 60);
    return Scaffold(
      backgroundColor: const Color(0xFF07111F),
      appBar: AppBar(
        backgroundColor: const Color(0xFF07111F),
        title: Text(tr('Neuronas'), style: TextStyle(fontWeight: FontWeight.w800)),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 14),
            child: Row(children: [
              Icon(Icons.circle, size: 10, color: widget.h.conectado ? const Color(0xFF52E3BD) : const Color(0xFFFF6B6B)),
              const SizedBox(width: 6),
              Text(widget.h.conectado ? 'En directo' : tr('Sin conexión'), style: const TextStyle(fontSize: 12, color: Color(0xFF9FB3CF))),
            ]),
          ),
        ],
      ),
      body: Column(children: [
        Expanded(
          flex: 64,
          child: LayoutBuilder(builder: (_, c) {
            _tam = Size(c.maxWidth, c.maxHeight);
            return Stack(children: [
              Positioned.fill(child: CustomPaint(painter: _Pintor(_red, _t))),
              for (final e in _canales.entries) _boton(e.key, e.value, c),
              Positioned(
                left: 0,
                right: 0,
                top: c.maxHeight * .50 + 16,
                child: Center(
                  child: Text('${_porMinuto.length} avisos/min',
                      style: const TextStyle(fontSize: 12, color: Color(0xFF9AFFEA), fontWeight: FontWeight.w700)),
                ),
              ),
            ]);
          }),
        ),
        Expanded(
          flex: 36,
          child: Container(
            margin: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
            decoration: BoxDecoration(color: const Color(0xFF0E1B2E), borderRadius: BorderRadius.circular(16)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Text(_filtro.isEmpty ? 'Actividad reciente' : 'Actividad: ${_canales[_filtro]!.nombre}',
                    style: const TextStyle(fontWeight: FontWeight.w800, color: Color(0xFFDCE8F7))),
                const Spacer(),
                if (_filtro.isNotEmpty) TextButton(onPressed: () => setState(() => _filtro = ''), child: Text(tr('Todas'))),
              ]),
              Expanded(
                child: lista.isEmpty
                    ? Center(
                        child: Text(tr('Esperando avisos de la casa…'), style: TextStyle(color: Color(0xFF9FB3CF))))
                    : ListView(padding: EdgeInsets.zero, children: [
                        for (final e in lista)
                          Padding(
                            padding: const EdgeInsets.symmetric(vertical: 5),
                            child: Row(children: [
                              Icon(_canales[e.canal]!.icono, size: 18, color: _canales[e.canal]!.color),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                                  Text(e.nombre, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700, color: Color(0xFFDCE8F7))),
                                  Text(e.detalle, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12, color: Color(0xFF9FB3CF))),
                                ]),
                              ),
                              Text(_hora(e.hora), style: const TextStyle(fontSize: 12, color: Color(0xFF7D93B2))),
                            ]),
                          ),
                      ]),
              ),
            ]),
          ),
        ),
      ]),
    );
  }

  Widget _boton(String clave, _Canal c, BoxConstraints caja) {
    final activo = _filtro == clave;
    const ancho = 92.0;
    final left = (caja.maxWidth * c.x - ancho / 2).clamp(4.0, caja.maxWidth - ancho - 4);
    final top = (caja.maxHeight * c.y - 22).clamp(2.0, caja.maxHeight - 64);
    return Positioned(
      left: left,
      top: top,
      width: ancho,
      child: GestureDetector(
        onTap: () => setState(() => _filtro = activo ? '' : clave),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 5, horizontal: 6),
          decoration: BoxDecoration(
            color: const Color(0xFF0E1B2E).withValues(alpha: .85),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: c.color.withValues(alpha: activo ? 1 : .45), width: activo ? 2 : 1),
          ),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Icon(c.icono, size: 18, color: c.color),
            Text(c.nombre, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11, color: Color(0xFFDCE8F7))),
          ]),
        ),
      ),
    );
  }
}
