// Las pantallas propias de la app: cada pestaña del panel, Solar, Autos y Cámaras.
import 'dart:async';

import 'package:flutter/material.dart';

import 'hogar.dart';
import 'tarjetas.dart';
import 'idioma.dart';

bool esCamaras(Map<String, dynamic> v) =>
    RegExp(r'^c[aá]maras?$', caseSensitive: false).hasMatch('${v['title'] ?? v['path'] ?? ''}'.trim());

/// Una pestaña del panel, con sus tarjetas una debajo de otra.
class Vista extends StatelessWidget {
  final Map<String, dynamic> v;
  final Hogar h;
  const Vista({super.key, required this.v, required this.h});

  @override
  Widget build(BuildContext context) {
    if (esCamaras(v)) return Camaras(h: h);
    final tarjetas = <Map<String, dynamic>>[
      for (final c in (v['cards'] as List? ?? const [])) Map<String, dynamic>.from(c as Map),
      for (final s in (v['sections'] as List? ?? const []))
        for (final c in ((s as Map)['cards'] as List? ?? const [])) Map<String, dynamic>.from(c as Map),
    ];
    if (tarjetas.isEmpty) return Center(child: Text(tr('Pestaña vacía'), style: TextStyle(color: Colors.white54)));
    return ListenableBuilder(
      listenable: h,
      builder: (_, __) => RefreshIndicator(
        onRefresh: h.cargar,
        child: ListView(
          padding: const EdgeInsets.only(top: 6, bottom: 24),
          children: [for (final c in tarjetas) tarjeta(c, h)],
        ),
      ),
    );
  }
}

// --- Solar -------------------------------------------------------------------------------------

class Solar extends StatefulWidget {
  final Hogar h;
  const Solar({super.key, required this.h});
  @override
  State<Solar> createState() => _SolarState();
}

class _SolarState extends State<Solar> {
  Map<String, dynamic>? d;
  String error = '';
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _leer();
    _t = Timer.periodic(const Duration(seconds: 20), (_) => _leer());
  }

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  Map<String, dynamic>? apagon;

  Future<void> _leer() async {
    try {
      final r = await widget.h.api.get('/api/solar');
      if (mounted) setState(() {
        d = Map<String, dynamic>.from(r as Map);
        error = '';
      });
      final a = await widget.h.api.get('/api/apagon').catchError((_) => null);
      if (mounted && a is Map) setState(() => apagon = Map<String, dynamic>.from(a));
    } catch (ex) {
      if (mounted) setState(() => error = ex.toString().replaceFirst('Exception: ', ''));
    }
  }

  String w(Object? v) {
    final n = (v is num) ? v.toDouble() : double.tryParse('$v');
    if (n == null) return '—';
    return n.abs() >= 1000 ? '${(n / 1000).toStringAsFixed(2).replaceAll('.', ',')} kW' : '${n.round()} W';
  }

  String kwh(Object? v) => v is num ? '${v.toStringAsFixed(1).replaceAll('.', ',')} kWh' : '—';

  @override
  Widget build(BuildContext context) {
    final d = this.d;
    if (d == null) {
      return Center(child: error.isEmpty ? const CircularProgressIndicator() : Text(error));
    }
    if (d['configurado'] != true) {
      return Center(child: Padding(padding: EdgeInsets.all(24), child: Text(tr('Las placas no están puestas en Ajustes → Placas solares.'))));
    }
    final ahora = Map<String, dynamic>.from((d['ahora'] ?? const {}) as Map);
    final sem = Map<String, dynamic>.from((d['semaforo'] ?? const {}) as Map);
    final sol = Map<String, dynamic>.from((d['sol'] ?? const {}) as Map);
    final hoy = Map<String, dynamic>.from((d['hoy'] ?? const {}) as Map);
    final red = (ahora['red_w'] as num?)?.toDouble();
    final bat = (ahora['bateria_w'] as num?)?.toDouble();
    final colorSem = switch ('${sem['color']}') {
      'verde' => const Color(0xFF34D399),
      'amarillo' => const Color(0xFFFBBF24),
      'rojo' => const Color(0xFFF87171),
      _ => Colors.white54,
    };

    Widget cifra(IconData ico, String nombre, String valor, {String? sub, Color color = Colors.white}) => Expanded(
          child: Column(children: [
            Icon(ico, color: color, size: 30),
            const SizedBox(height: 4),
            Text(valor, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: color)),
            Text(nombre, style: const TextStyle(color: Colors.white60)),
            if (sub != null) Text(sub, style: const TextStyle(color: Colors.white38, fontSize: 12)),
          ]),
        );

    return RefreshIndicator(
      onRefresh: _leer,
      child: ListView(padding: const EdgeInsets.only(top: 6, bottom: 24), children: [
        Marco(titulo: tr('Ahora'), hijos: [
          Row(children: [
            cifra(Icons.solar_power_rounded, tr('Placas'), w(ahora['placas_w']), color: colorOn),
            cifra(Icons.home_rounded, tr('Casa'), w(ahora['casa_w'])),
          ]),
          const SizedBox(height: 14),
          Row(children: [
            cifra(Icons.electrical_services_rounded, tr('Red'), w(red?.abs()),
                sub: red == null ? null : (red > 20 ? 'comprando' : red < -20 ? 'vendiendo' : 'casi nada'),
                color: red != null && red > 20 ? const Color(0xFFF87171) : const Color(0xFF34D399)),
            cifra(Icons.battery_charging_full_rounded, tr('Batería'),
                ahora['bateria_pct'] != null ? '${(ahora['bateria_pct'] as num).round()} %' : '—',
                sub: bat == null ? null : '${w(bat.abs())}', color: const Color(0xFF38BDF8)),
          ]),
        ]),
        if ('${sem['texto'] ?? ''}'.isNotEmpty)
          Marco(titulo: tr('¿Enciendo un aire?'), hijos: [
            Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(Icons.circle, color: colorSem, size: 22),
              const SizedBox(width: 10),
              Expanded(child: Text(tr('${sem['texto']}'), style: const TextStyle(fontSize: 16))),
            ]),
          ]),
        if (apagon?['activo'] == true) _apagon(apagon!),
        if (d['manana'] is Map) _manana(Map<String, dynamic>.from(d['manana'] as Map)),
        if (sol.isNotEmpty)
          Marco(titulo: tr('Sol ahora'), hijos: [
            Row(children: [
              cifra(Icons.wb_sunny_rounded, tr('Radiación'), '${sol['radiacion'] ?? '—'} W/m²', sub: 'sol ${sol['estado'] ?? '—'}', color: colorOn),
              cifra(Icons.trending_up_rounded, tr('Máximo hoy'), '${sol['max_hoy'] ?? '—'} W/m²'),
              if (sol['voltios'] != null)
                cifra(Icons.battery_full_rounded, tr('Batería'), '${sol['voltios']} V', sub: 'riesgo ${sol['riesgo'] ?? '—'}'),
            ]),
          ]),
        Marco(titulo: tr('Hoy'), hijos: [
          Row(children: [
            cifra(Icons.solar_power_rounded, tr('Producido'), kwh(hoy['prod_kwh']), color: colorOn),
            cifra(Icons.home_rounded, tr('Gastado'), kwh(hoy['cons_kwh'])),
            cifra(Icons.wb_sunny_outlined, tr('Con cielo despejado'), kwh(hoy['despejado_kwh'])),
          ]),
        ]),
        for (final (t, k) in [(tr('Esta semana'), 'semana'), (tr('Este mes'), 'mes')])
          if (d[k] is Map)
            Marco(titulo: t, hijos: [
              Row(children: [
                cifra(Icons.solar_power_rounded, tr('Producido'), kwh((d[k] as Map)['prod_kwh']), color: colorOn),
                cifra(Icons.electrical_services_rounded, tr('Comprado'), kwh((d[k] as Map)['compra_kwh'])),
                cifra(Icons.home_rounded, tr('Gastado'), kwh((d[k] as Map)['cons_kwh'])),
              ]),
            ]),
      ]),
    );
  }
}

Widget _manana(Map<String, dynamic> m) {
  if (m['ok'] != true) {
    return Marco(titulo: tr('El sol de mañana'), hijos: [Text('${m['error'] ?? 'Aún no hay previsión.'}', style: const TextStyle(color: Colors.white60))]);
  }
  final horas = <(int, num)>[
    for (final e in Map<String, dynamic>.from((m['horas_w'] ?? const {}) as Map).entries)
      if ((e.value as num) > 0) (int.parse(e.key), e.value as num)
  ];
  final pico = horas.fold<num>(1, (a, x) => x.$2 > a ? x.$2 : a);
  final mej = (m['mejores'] as List?)?.cast<num>();
  return Marco(titulo: (m['es_hoy'] == true || m['dia'] == m['hoy']) ? 'El sol de hoy' : tr('El sol de mañana'), hijos: [
    Text(tr('${m['texto']}'), style: const TextStyle(fontSize: 15)),
    if (horas.isNotEmpty) ...[
      const SizedBox(height: 12),
      SizedBox(
        height: 90,
        child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
          for (final (h, w) in horas)
            Expanded(
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 1.5),
                child: Column(mainAxisAlignment: MainAxisAlignment.end, children: [
                  Container(
                    height: 70 * (w / pico).toDouble().clamp(0.04, 1.0),
                    decoration: BoxDecoration(
                        color: mej != null && h >= mej[0] && h < mej[1] ? colorOn : const Color(0xFF3B5B86),
                        borderRadius: const BorderRadius.vertical(top: Radius.circular(4))),
                  ),
                  const SizedBox(height: 3),
                  Text('$h', style: const TextStyle(fontSize: 10, color: Colors.white54)),
                ]),
              ),
            ),
        ]),
      ),
    ],
  ]);
}

Widget _apagon(Map<String, dynamic> a) {
  final hay = a['apagon'] == true;
  final v = a['tension'] is num ? '${(a['tension'] as num).round()} V' : tr('sin dato');
  return Card(
    color: hay ? Colors.red.shade900 : colorTarjeta,
    margin: const EdgeInsets.fromLTRB(10, 6, 10, 6),
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
    child: Padding(
      padding: const EdgeInsets.fromLTRB(14, 12, 14, 12),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(hay ? Icons.power_off_rounded : Icons.battery_charging_full_rounded, size: 32, color: hay ? Colors.white : colorOn),
        const SizedBox(width: 12),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(hay ? 'Apagón: la casa va con la batería' : tr('Si se va la luz'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
            if (!hay) Text('Red: $v', style: const TextStyle(color: Colors.white60, fontSize: 13)),
            const SizedBox(height: 4),
            Text(tr('${a['texto'] ?? ''}')),
          ]),
        ),
      ]),
    ),
  );
}

// --- Autos y scripts ---------------------------------------------------------------------------

class Autos extends StatefulWidget {
  final Hogar h;
  const Autos({super.key, required this.h});
  @override
  State<Autos> createState() => _AutosState();
}

class _AutosState extends State<Autos> {
  List<Map<String, dynamic>> autos = [], scripts = [];
  String error = '', filtro = '';
  bool cargando = true;

  @override
  void initState() {
    super.initState();
    _leer();
  }

  Future<void> _leer() async {
    try {
      final r = Map<String, dynamic>.from(await widget.h.api.get('/api/autos') as Map);
      final s = Map<String, dynamic>.from(await widget.h.api.get('/api/scripts') as Map);
      if (mounted) {
        setState(() {
          autos = [for (final a in (r['autos'] as List? ?? const [])) Map<String, dynamic>.from(a as Map)];
          scripts = [for (final a in (s['scripts'] as List? ?? const [])) Map<String, dynamic>.from(a as Map)];
          error = '';
          cargando = false;
        });
      }
    } catch (ex) {
      if (mounted) setState(() {
        error = ex.toString().replaceFirst('Exception: ', '');
        cargando = false;
      });
    }
  }

  bool _pasa(Map<String, dynamic> a) =>
      filtro.isEmpty || '${a['nombre']} ${a['resumen'] ?? ''}'.toLowerCase().contains(filtro.toLowerCase());

  @override
  Widget build(BuildContext context) {
    if (cargando) return const Center(child: CircularProgressIndicator());
    if (error.isNotEmpty) return Center(child: Text(error));
    return DefaultTabController(
      length: 2,
      child: Column(children: [
        TabBar(tabs: [Tab(text: 'Autos (${autos.length})'), Tab(text: 'Scripts (${scripts.length})')]),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 12, 0),
          child: TextField(
            decoration: InputDecoration(prefixIcon: Icon(Icons.search), hintText: tr('Buscar'), isDense: true, border: OutlineInputBorder()),
            onChanged: (t) => setState(() => filtro = t),
          ),
        ),
        Expanded(
          child: TabBarView(children: [
            RefreshIndicator(
              onRefresh: _leer,
              child: ListView(children: [
                for (final a in autos.where(_pasa))
                  SwitchListTile(
                    value: a['activa'] == true,
                    title: Text('${a['nombre']}'),
                    subtitle: '${a['resumen'] ?? ''}'.isEmpty
                        ? null
                        : Text('${a['resumen']}', maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: Colors.white54)),
                    onChanged: (si) async {
                      setState(() => a['activa'] = si);
                      try {
                        await widget.h.api.post('/api/autos/activar', {'id': a['id'], 'activa': si});
                      } catch (ex) {
                        setState(() => a['activa'] = !si);
                        if (context.mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
                      }
                    },
                  ),
              ]),
            ),
            RefreshIndicator(
              onRefresh: _leer,
              child: ListView(children: [
                for (final s in scripts.where(_pasa))
                  ListTile(
                    leading: const Icon(Icons.play_circle_outline_rounded),
                    title: Text('${s['nombre']}'),
                    trailing: FilledButton.tonal(
                        onPressed: () async => avisar(context, await widget.h.mandar('${s['id']}', 'turn_on')),
                        child: Text(tr('Ejecutar'))),
                  ),
              ]),
            ),
          ]),
        ),
      ]),
    );
  }
}

// --- Cámaras -----------------------------------------------------------------------------------

class Camaras extends StatefulWidget {
  final Hogar h;
  const Camaras({super.key, required this.h});
  @override
  State<Camaras> createState() => _CamarasState();
}

class _CamarasState extends State<Camaras> {
  List<Map<String, dynamic>> puestas = [], halladas = [];
  bool activo = true, buscando = false, cargando = true;
  String nota = '';

  @override
  void initState() {
    super.initState();
    _leer();
  }

  Future<void> _leer() async {
    try {
      final r = Map<String, dynamic>.from(await widget.h.api.get('/api/camaras') as Map);
      if (mounted) setState(() {
        activo = r['activo'] == true;
        puestas = [for (final c in (r['camaras'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)];
        cargando = false;
      });
    } catch (ex) {
      if (mounted) setState(() {
        nota = ex.toString().replaceFirst('Exception: ', '');
        cargando = false;
      });
    }
  }

  Future<void> _buscar() async {
    setState(() {
      buscando = true;
      halladas = [];
      nota = tr('Buscando cámaras y grabadores en la red… unos 10 segundos');
    });
    try {
      final j = await widget.h.api.post('/api/camaras/buscar', {}, espera: const Duration(seconds: 90));
      final l = [for (final c in (j['camaras'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)];
      setState(() {
        halladas = l;
        nota = l.isEmpty ? 'No hay cámaras nuevas en la red.' : '';
      });
    } catch (ex) {
      setState(() => nota = ex.toString().replaceFirst('Exception: ', ''));
    }
    setState(() => buscando = false);
  }

  Future<void> _borrar(Map<String, dynamic> c) async {
    final si = await showDialog<bool>(
        context: context,
        builder: (d) => AlertDialog(
              title: Text(tr('¿Borrar la cámara «${c['nombre']}»?')),
              actions: [
                TextButton(onPressed: () => Navigator.pop(d, false), child: const Text('No')),
                FilledButton(onPressed: () => Navigator.pop(d, true), child: Text(tr('Borrar'))),
              ],
            ));
    if (si != true) return;
    try {
      await widget.h.api.post('/api/camaras/borrar', {'id': c['id']});
      await _leer();
    } catch (ex) {
      if (mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
    }
  }

  Future<void> _anadir(Map<String, dynamic> c) async {
    final nom = TextEditingController(), usu = TextEditingController(), cla = TextEditingController();
    final quien = [c['marca'], c['modelo']].where((x) => x != null && '$x'.isNotEmpty).join(' ');
    final ok = await showDialog<bool>(
        context: context,
        builder: (d) => AlertDialog(
              title: Text(tr('Añadir ${c['ip']}${quien.isEmpty ? '' : ' · $quien'}')),
              content: Column(mainAxisSize: MainAxisSize.min, children: [
                TextField(controller: nom, decoration: InputDecoration(labelText: tr('Nombre (p. ej. Patio)'))),
                if (c['pide_clave'] == true) ...[
                  TextField(controller: usu, decoration: InputDecoration(labelText: tr('Usuario de la cámara'))),
                  TextField(controller: cla, obscureText: true, decoration: InputDecoration(labelText: tr('Clave'))),
                ],
              ]),
              actions: [
                TextButton(onPressed: () => Navigator.pop(d, false), child: Text(tr('Cancelar'))),
                FilledButton(onPressed: () => Navigator.pop(d, true), child: Text(tr('Añadir'))),
              ],
            ));
    if (ok != true) return;
    if (nom.text.trim().isEmpty) {
      if (mounted) avisar(context, tr('Ponle un nombre'));
      return;
    }
    try {
      await widget.h.api.post('/api/camaras/onvif',
          {'onvif': c['onvif'], 'usuario': usu.text.trim(), 'clave': cla.text, 'nombre': nom.text.trim(), 'guardar': true},
          espera: const Duration(seconds: 60));
      setState(() => halladas.remove(c));
      await _leer();
    } catch (ex) {
      if (mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
    }
  }

  @override
  Widget build(BuildContext context) {
    if (cargando) return const Center(child: CircularProgressIndicator());
    if (!activo) return Center(child: Text(tr('Las cámaras no están activadas en Ajustes → Cámaras.')));
    return RefreshIndicator(
      onRefresh: _leer,
      child: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
          child: FilledButton.icon(
              onPressed: buscando ? null : _buscar, icon: const Icon(Icons.search_rounded), label: Text(tr('Buscar cámaras en la red'))),
        ),
        if (nota.isNotEmpty) Padding(padding: const EdgeInsets.all(12), child: Text(nota, style: const TextStyle(color: Colors.white60))),
        for (final c in halladas)
          Marco(titulo: '${c['ip']}', hijos: [
            Text([c['marca'], c['modelo']].where((x) => x != null && '$x'.isNotEmpty).join(' '), style: const TextStyle(color: Colors.white70)),
            if (c['pide_clave'] == true) Text(tr('Pide el usuario y la clave de la cámara'), style: TextStyle(color: Colors.white54)),
            Align(alignment: Alignment.centerRight, child: FilledButton.tonal(onPressed: () => _anadir(c), child: Text(tr('Añadir')))),
          ]),
        if (puestas.isEmpty && halladas.isEmpty)
          Padding(padding: EdgeInsets.all(24), child: Text(tr('Todavía no hay cámaras.'), textAlign: TextAlign.center)),
        for (final c in puestas)
          Marco(titulo: '${c['nombre']}', hijos: [
            FotoCamara(id: '${c['id']}', h: widget.h),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(onPressed: () => _borrar(c), icon: const Icon(Icons.delete_outline_rounded), label: Text(tr('Borrar'))),
            ),
          ]),
      ]),
    );
  }
}
