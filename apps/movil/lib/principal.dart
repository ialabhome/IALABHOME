// La app de verdad: barra de abajo (Inicio, Luces, Persianas, Clima, Solar) y baldosas que se tocan.
// Los aparatos que salen son los que tú pusiste en el panel de IALABHOME: si quitas uno allí, aquí también.
import 'dart:async';

import 'package:flutter/material.dart';

import 'hogar.dart';
import 'pantallas.dart';
import 'grabar.dart';
import 'itv.dart';
import 'neuronas.dart';
import 'orden.dart';
import 'salir.dart';
import 'tarjetas.dart';
import 'textos.dart';
import 'idioma.dart';

/// Todos los aparatos del panel, en el orden en que salen, sin repetir.
List<String> aparatosDelPanel(Hogar h) {
  final ids = <String>[];
  void ver(Object? o) {
    if (o is Map) {
      o.forEach((k, v) {
        if (k == 'entity' && v is String) {
          ids.add(v);
        } else if (k == 'entities' && v is List) {
          for (final x in v) {
            if (x is String) ids.add(x);
            if (x is Map && x['entity'] is String) ids.add(x['entity'] as String);
          }
          ver(v);
        } else {
          ver(v);
        }
      });
    } else if (o is List) {
      for (final v in o) {
        ver(v);
      }
    }
  }

  ver(h.vistas);
  return ids.toSet().where((i) => h.e(i) != null).toList();
}

Map<String, dynamic>? buscarTarjeta(Object? o, String tipo) {
  if (o is Map) {
    if (o['type'] == tipo) return Map<String, dynamic>.from(o);
    for (final v in o.values) {
      final r = buscarTarjeta(v, tipo);
      if (r != null) return r;
    }
  } else if (o is List) {
    for (final v in o) {
      final r = buscarTarjeta(v, tipo);
      if (r != null) return r;
    }
  }
  return null;
}

String nombreDe(Hogar h, String id) => '${h.e(id)?['nombre'] ?? id}'.trim();

bool _esTemp(Hogar h, String id) {
  final a = attrsDe(h.e(id));
  return dominio(id) == 'sensor' && (a['device_class'] == 'temperature' || '${a['unit_of_measurement']}'.contains('°'));
}

bool _esHum(Hogar h, String id) {
  final a = attrsDe(h.e(id));
  return dominio(id) == 'sensor' && a['device_class'] == 'humidity';
}

/// «temperatura cocina» y «humedad cocina» → «cocina».
String _sitio(String nombre) => nombre
    .replaceAll(RegExp(r'temperatura|humedad', caseSensitive: false), '')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

/// La humedad de cada sitio («nevera» → sensor.nevera_humidity). Se busca en toda la casa, porque en el
/// panel puede estar solo la temperatura; si hay varias del mismo sitio, manda la del panel.
Map<String, String> humedadesPorSitio(Hogar h, List<String> panel) => {
      for (final i in h.estados.keys)
        if (_esHum(h, i) && h.e(i)?['oculta'] != true && double.tryParse('${h.e(i)?['estado']}') != null)
          _sitio(nombreDe(h, i)).toLowerCase(): i,
      for (final i in panel)
        if (_esHum(h, i)) _sitio(nombreDe(h, i)).toLowerCase(): i,
    };

String _mayus(String s) => s.isEmpty ? s : s[0].toUpperCase() + s.substring(1);

// --------------------------------------------------------------------------------------------

class Principal extends StatefulWidget {
  final Hogar h;
  const Principal({super.key, required this.h});
  @override
  State<Principal> createState() => _PrincipalState();
}

class _PrincipalState extends State<Principal> {
  int _i = 0;

  @override
  Widget build(BuildContext context) {
    final h = widget.h;
    final paginas = [
      Inicio(h: h, ir: (i) => setState(() => _i = i)),
      Luces(h: h),
      Persianas(h: h),
      Clima(h: h),
      Solar(h: h),
    ];
    return Column(children: [
      Expanded(child: IndexedStack(index: _i, children: paginas)),
      NavigationBar(
        selectedIndex: _i,
        onDestinationSelected: (i) => setState(() => _i = i),
        labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        destinations: [
          NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: tr('Inicio')),
          NavigationDestination(icon: Icon(Icons.lightbulb_outline), selectedIcon: Icon(Icons.lightbulb), label: tr('Luces')),
          NavigationDestination(icon: Icon(Icons.blinds_outlined), selectedIcon: Icon(Icons.blinds), label: tr('Persianas')),
          NavigationDestination(icon: Icon(Icons.ac_unit_outlined), selectedIcon: Icon(Icons.ac_unit), label: tr('Clima')),
          NavigationDestination(icon: Icon(Icons.solar_power_outlined), selectedIcon: Icon(Icons.solar_power), label: tr('Solar')),
        ],
      ),
    ]);
  }
}

// --- Inicio ------------------------------------------------------------------------------------

class Inicio extends StatefulWidget {
  final Hogar h;
  final void Function(int) ir;
  const Inicio({super.key, required this.h, required this.ir});
  @override
  State<Inicio> createState() => _InicioState();
}

class _InicioState extends State<Inicio> {
  Map<String, dynamic>? solar;
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _leerSolar();
    _t = Timer.periodic(const Duration(seconds: 30), (_) => _leerSolar());
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  Future<void> _leerSolar() async {
    try {
      final d = await widget.h.api.get('/api/solar');
      if (mounted && d is Map) setState(() => solar = Map<String, dynamic>.from(d));
    } catch (_) {}
  }

  void _abrir(String titulo, Widget w) => Navigator.of(context).push(MaterialPageRoute(
      builder: (_) => Scaffold(appBar: AppBar(title: Text(titulo)), body: w)));

  @override
  Widget build(BuildContext context) {
    final h = widget.h;
    return ListenableBuilder(
      listenable: h,
      builder: (_, __) {
        final ids = aparatosDelPanel(h);
        final luces = lucesDelPanel(h);
        final lucesOn = luces.where((i) => h.e(i)?['estado'] == 'on').toList();
        final abiertas = ids.where((i) => dominio(i) == 'cover' && h.e(i)?['estado'] == 'open').toList();
        final aires = ids.where((i) => dominio(i) == 'climate' && !{'off', 'unavailable'}.contains(h.e(i)?['estado'])).toList();
        final gente = ids.where((i) {
          final a = attrsDe(h.e(i));
          return dominio(i) == 'binary_sensor' && {'occupancy', 'motion', 'presence'}.contains(a['device_class']) && h.e(i)?['estado'] == 'on';
        }).toList();
        final alertas = ids.where((i) {
          final a = attrsDe(h.e(i));
          return dominio(i) == 'binary_sensor' && {'moisture', 'smoke', tr('gas')}.contains(a['device_class']) && h.e(i)?['estado'] == 'on';
        }).toList();
        final puertas = ids.where((i) {
          final a = attrsDe(h.e(i));
          return dominio(i) == 'binary_sensor' && {'door', 'window', 'opening', 'garage_door'}.contains(a['device_class']) && h.e(i)?['estado'] == 'on';
        }).toList();
        final plano = buscarTarjeta(h.vistas, 'picture-elements');

        return RefreshIndicator(
          onRefresh: () async {
            await h.cargar();
            await _leerSolar();
          },
          child: ListView(padding: const EdgeInsets.fromLTRB(12, 8, 12, 24), children: [
            for (final a in alertas)
              Card(
                color: Colors.red.shade900,
                child: ListTile(
                    leading: const Icon(Icons.warning_amber_rounded, color: Colors.white),
                    title: Text('${_mayus(nombreDe(h, a))}: ${textoEstado(a, h.e(a))}', style: const TextStyle(fontWeight: FontWeight.bold))),
              ),
            _tiempo(h, ids),
            const SizedBox(height: 10),
            DimeQueHago(h: h),
            const SizedBox(height: 10),
            FilledButton.icon(
              style: FilledButton.styleFrom(
                  minimumSize: const Size.fromHeight(56),
                  backgroundColor: colorAcento,
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18))),
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => MeVoy(h: h))),
              icon: const Icon(Icons.directions_walk_rounded, size: 26),
              label: Text(tr('Me voy de casa'), style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            ),
            const SizedBox(height: 10),
            if (solar?['configurado'] == true) _solar(),
            const SizedBox(height: 10),
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 10,
              crossAxisSpacing: 10,
              childAspectRatio: 1.6,
              children: [
                _resumen(Icons.lightbulb, tr('Luces'), lucesOn.isEmpty ? 'Todas apagadas' : '${lucesOn.length} encendidas',
                    lucesOn.isNotEmpty, () => widget.ir(1)),
                _resumen(Icons.blinds, tr('Persianas'), abiertas.isEmpty ? 'Todas cerradas' : '${abiertas.length} abiertas',
                    abiertas.isNotEmpty, () => widget.ir(2)),
                _resumen(Icons.ac_unit, tr('Aires'), aires.isEmpty ? 'Apagados' : aires.map((i) => nombreDe(h, i)).join(', '),
                    aires.isNotEmpty, () => widget.ir(3)),
                _resumen(Icons.directions_run, tr('Movimiento'), gente.isEmpty ? 'Nadie' : gente.map((i) => _sitio(nombreDe(h, i).replaceAll('pir ', ''))).join(', '),
                    gente.isNotEmpty, () => _abrir(tr('Sensores'), Sensores(h: h))),
                _resumen(Icons.sensor_door, tr('Ventanas'),
                    puertas.isEmpty ? 'Todo cerrado' : puertas.map((i) => nombreDe(h, i).replaceAll(' contacto', '')).join(', '),
                    puertas.isNotEmpty, () => _abrir(tr('Sensores'), Sensores(h: h))),
                _resumen(Icons.thermostat, tr('Clima'), tr('Temperaturas'), false, () => widget.ir(3)),
              ],
            ),
            const SizedBox(height: 16),
            Padding(
                padding: EdgeInsets.only(left: 4, bottom: 8),
                child: Text(tr('MÁS'), style: TextStyle(fontWeight: FontWeight.w800, letterSpacing: .8, color: Color(0xFF9FB3CF)))),
            GridView.count(
              crossAxisCount: 4,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              children: [
                _acceso(Icons.fiber_manual_record_rounded, tr('Grabar'), () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => Grabar(h: h)))),
                _acceso(Icons.hub_rounded, tr('Neuronas'), () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => Neuronas(h: h)))),
                _acceso(Icons.build_circle_rounded, 'ITV', () => Navigator.of(context).push(MaterialPageRoute(builder: (_) => Itv(h: h)))),
                _acceso(Icons.videocam_rounded, tr('Cámaras'), () => _abrir(tr('Cámaras'), Camaras(h: h))),
                _acceso(Icons.auto_mode_rounded, tr('Autos'), () => _abrir(tr('Autos y scripts'), Autos(h: h))),
                if (plano != null)
                  _acceso(Icons.map_rounded, tr('Plano'), () => _abrir(tr('Plano'), plano3D(plano) != null ? Plano3D(ruta: plano3D(plano)!, h: h) : ListenableBuilder(listenable: h, builder: (_, __) => ListView(children: [Plano(c: plano, h: h)])))),
                _acceso(Icons.sensors_rounded, tr('Sensores'), () => _abrir(tr('Sensores'), Sensores(h: h))),
                _acceso(Icons.speaker_rounded, tr('Altavoces'), () => _abrir(tr('Altavoces'), Altavoces(h: h))),
              ],
            ),
          ]),
        );
      },
    );
  }

  Widget _tiempo(Hogar h, List<String> ids) {
    final w = ids.firstWhere((i) => dominio(i) == 'weather', orElse: () => '');
    final a = attrsDe(h.e(w));
    final s = '${h.e(w)?['estado'] ?? ''}';
    final tFuera = ids.firstWhere((i) => _esTemp(h, i) && nombreDe(h, i).toLowerCase().contains('fuera'), orElse: () => '');
    final hFuera = ids.firstWhere((i) => _esHum(h, i) && nombreDe(h, i).toLowerCase().contains('fuera'), orElse: () => '');
    final temp = tFuera.isNotEmpty ? double.tryParse('${h.e(tFuera)?['estado']}') : (a['temperature'] as num?)?.toDouble();
    final hum = hFuera.isNotEmpty ? double.tryParse('${h.e(hFuera)?['estado']}') : (a['humidity'] as num?)?.toDouble();
    final ahora = DateTime.now();
    final dias = ['lunes', 'martes', tr('miércoles'), 'jueves', 'viernes', tr('sábado'), 'domingo'];
    const meses = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(22),
        gradient: const LinearGradient(colors: [Color(0xFF1E4E8C), Color(0xFF13213B)], begin: Alignment.topLeft, end: Alignment.bottomRight),
      ),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${_mayus(dias[ahora.weekday - 1])}, ${ahora.day} de ${meses[ahora.month - 1]}',
                style: const TextStyle(color: Colors.white70)),
            const SizedBox(height: 4),
            Text(temp == null ? '—' : '${numero(temp)}°', style: const TextStyle(fontSize: 52, fontWeight: FontWeight.w300, height: 1.1)),
            Text([if (s.isNotEmpty) tTiempo[s] ?? s, if (hum != null) 'humedad ${numero(hum)} %'].join(' · '),
                style: const TextStyle(color: Colors.white70)),
          ]),
        ),
        Icon(iTiempo[s] ?? Icons.wb_cloudy_rounded, size: 64, color: colorOn),
      ]),
    );
  }

  Widget _solar() {
    final a = Map<String, dynamic>.from((solar?['ahora'] ?? const {}) as Map);
    num n(String k) => (a[k] as num?) ?? 0;
    final red = n('red_w');
    Widget dato(IconData i, String v, String t) => Expanded(
          child: Column(children: [
            Icon(i, color: colorOn, size: 22),
            const SizedBox(height: 4),
            Text(v, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
            Text(t, style: const TextStyle(fontSize: 12, color: Colors.white54)),
          ]),
        );
    return InkWell(
      borderRadius: BorderRadius.circular(18),
      onTap: () => widget.ir(4),
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 6),
        decoration: BoxDecoration(color: colorTarjeta, borderRadius: BorderRadius.circular(18)),
        child: Column(children: [
          Row(children: [
            dato(Icons.solar_power, '${n('placas_w').round()} W', tr('placas')),
            dato(Icons.home_rounded, '${n('casa_w').round()} W', tr('casa')),
            dato(Icons.electrical_services, '${red.abs().round()} W', red > 0 ? 'comprando' : (red < 0 ? 'vendiendo' : tr('red'))),
            dato(Icons.battery_charging_full, a['bateria_pct'] == null ? '—' : '${(a['bateria_pct'] as num).round()} %', tr('batería')),
          ]),
        ]),
      ),
    );
  }

  Widget _resumen(IconData i, String t, String sub, bool on, VoidCallback alTocar) => Material(
        color: on ? const Color(0xFF3A3215) : colorTarjeta,
        borderRadius: BorderRadius.circular(18),
        child: InkWell(
          borderRadius: BorderRadius.circular(18),
          onTap: alTocar,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Row(children: [
              Icon(i, size: 30, color: on ? colorOn : const Color(0xFF9FB3CF)),
              const SizedBox(width: 10),
              Expanded(
                child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(t, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                  Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12, color: Colors.white70)),
                ]),
              ),
            ]),
          ),
        ),
      );

  Widget _acceso(IconData i, String t, VoidCallback alTocar) => Material(
        color: colorTarjeta,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: alTocar,
          child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
            Icon(i, size: 28, color: colorAcento),
            const SizedBox(height: 6),
            Text(t, style: const TextStyle(fontSize: 12)),
          ]),
        ),
      );
}

IconData _iconoLuz(Hogar h, String id) {
  final n = nombreDe(h, id).toLowerCase();
  if (n.startsWith('luz') || n.contains('lampara') || n.contains('lámpara') || dominio(id) == 'light' && !n.contains('ventilador')) {
    return Icons.lightbulb_rounded;
  }
  if (n.contains('ventilador') || dominio(id) == 'fan') return Icons.mode_fan_off_rounded;
  if (n.contains('sai')) return Icons.battery_charging_full_rounded;
  if (n.contains('aire')) return Icons.air_rounded;
  return Icons.power_rounded;
}

List<String> lucesDelPanel(Hogar h) {
  final vistos = <String>{};
  return [
    for (final i in aparatosDelPanel(h))
      if (_esLuz(i) && vistos.add(nombreDe(h, i).toLowerCase())) i
  ];
}

bool _esLuz(String id) => {'switch', 'light', 'fan', 'input_boolean'}.contains(dominio(id));

// --- Luces y enchufes ---------------------------------------------------------------------------

class Luces extends StatelessWidget {
  final Hogar h;
  const Luces({super.key, required this.h});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: h,
        builder: (_, __) {
          final ids = lucesDelPanel(h);
          if (ids.isEmpty) return _Vacio(tr('No hay luces ni enchufes en el panel.'));
          final on = ids.where((i) => h.e(i)?['estado'] == 'on').length;
          return RefreshIndicator(
            onRefresh: h.cargar,
            child: CustomScrollView(slivers: [
              SliverToBoxAdapter(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(16, 14, 8, 4),
                  child: Row(children: [
                    Expanded(child: Text(on == 0 ? 'Todo apagado' : '$on encendidas', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600))),
                    if (on > 0)
                      TextButton.icon(
                          onPressed: () async {
                            for (final i in ids.where((i) => h.e(i)?['estado'] == 'on' && nombreDe(h, i).toLowerCase().startsWith('luz'))) {
                              avisar(context, await h.mandar(i, 'turn_off'));
                            }
                          },
                          icon: const Icon(Icons.power_settings_new),
                          label: Text(tr('Apagar luces'))),
                  ]),
                ),
              ),
              SliverPadding(
                padding: const EdgeInsets.fromLTRB(12, 6, 12, 24),
                sliver: SliverGrid.count(
                  crossAxisCount: 2,
                  mainAxisSpacing: 10,
                  crossAxisSpacing: 10,
                  childAspectRatio: 1.35,
                  children: [for (final i in ids) Baldosa(id: i, h: h)],
                ),
              ),
            ]),
          );
        },
      );
}

/// Una baldosa grande: se toca y se enciende o se apaga.
class Baldosa extends StatefulWidget {
  final String id;
  final Hogar h;
  const Baldosa({super.key, required this.id, required this.h});
  @override
  State<Baldosa> createState() => _BaldosaState();
}

class _BaldosaState extends State<Baldosa> {
  bool _mandando = false;

  @override
  Widget build(BuildContext context) {
    final e = widget.h.e(widget.id);
    final s = '${e?['estado']}';
    final on = s == 'on';
    final noDisp = s == 'unavailable' || s == 'unknown';
    return Material(
      color: on ? const Color(0xFF4A3B10) : colorTarjeta,
      borderRadius: BorderRadius.circular(20),
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: noDisp || _mandando
            ? null
            : () async {
                setState(() => _mandando = true);
                final err = await widget.h.mandar(widget.id, on ? 'turn_off' : 'turn_on');
                if (!context.mounted) return;
                setState(() => _mandando = false);
                avisar(context, err);
              },
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              CircleAvatar(
                radius: 22,
                backgroundColor: on ? colorOn : const Color(0xFF1D2C4A),
                child: Icon(_iconoLuz(widget.h, widget.id), size: 26, color: on ? Colors.black87 : const Color(0xFF9FB3CF)),
              ),
              const Spacer(),
              if (_mandando) const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
            ]),
            const Spacer(),
            Text(_mayus(nombreDe(widget.h, widget.id)),
                maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
            Text(noDisp ? 'No responde' : (on ? 'Encendida' : tr('Apagada')),
                style: TextStyle(fontSize: 13, color: on ? colorOn : Colors.white54)),
          ]),
        ),
      ),
    );
  }
}

// --- Persianas ----------------------------------------------------------------------------------

class Persianas extends StatelessWidget {
  final Hogar h;
  const Persianas({super.key, required this.h});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: h,
        builder: (_, __) {
          final ids = aparatosDelPanel(h).where((i) => dominio(i) == 'cover').toList();
          if (ids.isEmpty) return _Vacio(tr('No hay persianas en el panel.'));
          return RefreshIndicator(
            onRefresh: h.cargar,
            child: ListView(padding: const EdgeInsets.fromLTRB(12, 10, 12, 24), children: [
              Row(children: [
                Expanded(
                    child: FilledButton.tonalIcon(
                        onPressed: () async {
                          for (final i in ids) {
                            avisar(context, await h.mandar(i, 'open_cover'));
                          }
                        },
                        icon: const Icon(Icons.arrow_upward_rounded),
                        label: Text(tr('Subir todas')))),
                const SizedBox(width: 10),
                Expanded(
                    child: FilledButton.tonalIcon(
                        onPressed: () async {
                          for (final i in ids) {
                            avisar(context, await h.mandar(i, 'close_cover'));
                          }
                        },
                        icon: const Icon(Icons.arrow_downward_rounded),
                        label: Text(tr('Bajar todas')))),
              ]),
              const SizedBox(height: 10),
              for (final i in ids) _persiana(context, i),
            ]),
          );
        },
      );

  Widget _persiana(BuildContext context, String id) {
    final e = h.e(id);
    final s = '${e?['estado']}';
    final pos = attrsDe(e)['current_position'] as num?;
    final abierta = s == 'open' || s == 'opening';
    Widget boton(IconData i, String accion) => IconButton.filledTonal(
        iconSize: 26, visualDensity: VisualDensity.compact, onPressed: () async => avisar(context, await h.mandar(id, accion)), icon: Icon(i));
    return Card(
      color: colorTarjeta,
      margin: const EdgeInsets.only(bottom: 10),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 12, 12),
        child: Row(children: [
          Icon(abierta ? Icons.blinds_rounded : Icons.blinds_closed_rounded, size: 30, color: abierta ? colorOn : const Color(0xFF9FB3CF)),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(_mayus(nombreDe(h, id)), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
              Text(textoEstado(id, e).contains('%') || pos == null ? textoEstado(id, e) : '${textoEstado(id, e)} · ${pos.round()} %',
                  style: TextStyle(fontSize: 13, color: abierta ? colorOn : Colors.white54)),
            ]),
          ),
          boton(Icons.keyboard_arrow_up_rounded, 'open_cover'),
          const SizedBox(width: 4),
          boton(Icons.stop_rounded, 'stop_cover'),
          const SizedBox(width: 4),
          boton(Icons.keyboard_arrow_down_rounded, 'close_cover'),
        ]),
      ),
    );
  }
}

// --- Clima: aires y temperaturas por habitación -------------------------------------------------

class Clima extends StatelessWidget {
  final Hogar h;
  const Clima({super.key, required this.h});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: h,
        builder: (_, __) {
          final ids = aparatosDelPanel(h);
          final aires = ids.where((i) => dominio(i) == 'climate').toList();
          final temps = ids.where((i) => _esTemp(h, i)).toList();
          final hums = humedadesPorSitio(h, ids);
          return RefreshIndicator(
            onRefresh: h.cargar,
            child: ListView(padding: const EdgeInsets.only(top: 6, bottom: 24), children: [
              if (temps.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.fromLTRB(12, 6, 12, 6),
                  child: GridView.count(
                    crossAxisCount: 3,
                    shrinkWrap: true,
                    physics: const NeverScrollableScrollPhysics(),
                    mainAxisSpacing: 8,
                    crossAxisSpacing: 8,
                    childAspectRatio: 1.05,
                    children: [
                      for (final t in temps)
                        _habitacion(_sitio(nombreDe(h, t)), h.e(t)?['estado'], h.e(hums[_sitio(nombreDe(h, t)).toLowerCase()])?['estado']),
                    ],
                  ),
                ),
              for (final a in aires) Termostato(id: a, h: h),
              if (aires.isEmpty && temps.isEmpty) _Vacio(tr('No hay aires ni temperaturas en el panel.')),
            ]),
          );
        },
      );

  Widget _habitacion(String sitio, Object? t, Object? hum) {
    final v = double.tryParse('$t');
    final hv = double.tryParse('$hum');
    return Container(
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(color: colorTarjeta, borderRadius: BorderRadius.circular(16)),
      child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
        Text(_mayus(sitio), maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 13, color: Colors.white70)),
        const SizedBox(height: 4),
        Text(v == null ? '—' : '${numero(v)}°', style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w400)),
        if (hv != null) Text('${numero(hv)} %', style: const TextStyle(fontSize: 12, color: Color(0xFF7CC4F0))),
      ]),
    );
  }
}

// --- Sensores y altavoces (desde Inicio) --------------------------------------------------------

class Sensores extends StatelessWidget {
  final Hogar h;
  const Sensores({super.key, required this.h});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: h,
        builder: (_, __) {
          final ids = aparatosDelPanel(h);
          final bin = ids.where((i) => dominio(i) == 'binary_sensor').toList();
          final otros = ids.where((i) => dominio(i) == 'sensor' && !_esTemp(h, i) && !_esHum(h, i)).toList();
          return ListView(padding: const EdgeInsets.only(top: 6, bottom: 24), children: [
            if (bin.isNotEmpty) Marco(titulo: tr('Puertas, ventanas y movimiento'), hijos: [for (final i in bin) Fila(cfg: i, h: h)]),
            if (otros.isNotEmpty) Marco(titulo: tr('Medidas'), hijos: [for (final i in otros) Fila(cfg: i, h: h)]),
          ]);
        },
      );
}

class Altavoces extends StatelessWidget {
  final Hogar h;
  const Altavoces({super.key, required this.h});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: h,
        builder: (_, __) {
          final ids = aparatosDelPanel(h).where((i) => dominio(i) == 'media_player').toList();
          if (ids.isEmpty) return _Vacio(tr('No hay altavoces en el panel.'));
          return ListView(padding: const EdgeInsets.only(top: 6, bottom: 24), children: [
            for (final i in ids) tarjeta({'type': 'media-control', 'entity': i}, h),
          ]);
        },
      );
}

class _Vacio extends StatelessWidget {
  final String texto;
  const _Vacio(this.texto);
  @override
  Widget build(BuildContext context) =>
      Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(texto, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white54))));
}
