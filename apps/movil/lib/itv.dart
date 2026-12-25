// ITV de la casa: lo que puede estar fallando sin que nadie lo vea (aparatos callados o desconectados,
// pilas, aparatos que no hacen caso, autos rotas, servicios sin datos), con cómo arreglarlo.
import 'package:flutter/material.dart';

import 'hogar.dart';
import 'tarjetas.dart';
import 'idioma.dart';

class Itv extends StatefulWidget {
  final Hogar h;
  const Itv({super.key, required this.h});
  @override
  State<Itv> createState() => _ItvState();
}

class _ItvState extends State<Itv> {
  Map<String, dynamic>? _r;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _leer();
  }

  Future<void> _leer() async {
    try {
      final r = await widget.h.api.get('/api/itv');
      if (mounted) setState(() {
        _r = Map<String, dynamic>.from(r as Map);
        _error = '';
      });
    } catch (ex) {
      if (mounted) setState(() => _error = ex.toString().replaceFirst('Exception: ', ''));
    }
  }

  Future<void> _post(String ruta, Map<String, dynamic> datos) async {
    try {
      await widget.h.api.post(ruta, datos);
    } catch (ex) {
      if (mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
    }
    _leer();
  }

  @override
  Widget build(BuildContext context) {
    final r = _r;
    return Scaffold(
      appBar: AppBar(title: Text(tr('ITV de la casa')), actions: [IconButton(onPressed: _leer, icon: const Icon(Icons.refresh))]),
      body: r == null
          ? Center(child: _error.isEmpty ? const CircularProgressIndicator() : Text(_error, textAlign: TextAlign.center))
          : RefreshIndicator(onRefresh: _leer, child: _lista(r)),
    );
  }

  Widget _lista(Map<String, dynamic> r) {
    final puntos = [for (final p in (r['puntos'] as List? ?? const [])) Map<String, dynamic>.from(p as Map)];
    final malos = puntos.where((p) => p['nivel'] != 'info').length;
    String? grupo;
    return ListView(padding: const EdgeInsets.fromLTRB(12, 12, 12, 32), children: [
      Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(color: malos == 0 ? const Color(0xFF14532D) : const Color(0xFF4A3B10), borderRadius: BorderRadius.circular(20)),
        child: Row(children: [
          Icon(malos == 0 ? Icons.verified_rounded : Icons.build_circle_rounded, size: 44, color: malos == 0 ? const Color(0xFF34D399) : colorOn),
          const SizedBox(width: 14),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(malos == 0 ? 'Todo en orden' : (malos == 1 ? '1 cosa por mirar' : tr('$malos cosas por mirar')),
                  style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
              Text(r['aviso_diario'] == true ? 'Cada día te avisa por Telegram.' : tr('El aviso diario por Telegram se activa en Ajustes → ITV de la casa.'),
                  style: const TextStyle(color: Colors.white70)),
            ]),
          ),
        ]),
      ),
      if ('${r['nota'] ?? ''}'.isNotEmpty)
        Padding(padding: const EdgeInsets.fromLTRB(4, 10, 4, 0), child: Text('${r['nota']}', style: const TextStyle(color: Colors.white54))),
      for (final p in puntos) ...[
        if (p['grupo'] != grupo)
          Builder(builder: (_) {
            grupo = '${p['grupo']}';
            return Padding(
              padding: const EdgeInsets.fromLTRB(4, 18, 4, 6),
              child: Text(grupo!.toUpperCase(), style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: .8, color: Color(0xFF9FB3CF))),
            );
          }),
        _punto(p),
      ],
      if ((r['ignorados'] as num? ?? 0) > 0)
        Padding(
          padding: const EdgeInsets.only(top: 16),
          child: Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: () => _post('/api/itv/ignorar_nada', {}),
              icon: const Icon(Icons.visibility_rounded),
              label: Text(tr('Volver a revisar lo marcado «No revisar» (${r['ignorados']})')),
            ),
          ),
        ),
    ]);
  }

  Widget _punto(Map<String, dynamic> p) {
    final nivel = '${p['nivel']}';
    final color = switch (nivel) { 'mal' => const Color(0xFFF87171), 'aviso' => colorOn, _ => const Color(0xFF9FB3CF) };
    final icono = switch (nivel) { 'mal' => Icons.error_rounded, 'aviso' => Icons.warning_amber_rounded, _ => Icons.info_outline_rounded };
    return Card(
      color: colorTarjeta,
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: Padding(
        padding: const EdgeInsets.fromLTRB(14, 10, 4, 10),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Padding(padding: const EdgeInsets.only(top: 2), child: Icon(icono, color: color, size: 26)),
          const SizedBox(width: 12),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(tr('${p['texto']}'), style: const TextStyle(fontSize: 15)),
              if ('${p['como'] ?? ''}'.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text('${p['como']}', style: const TextStyle(fontSize: 13, color: Colors.white60)),
              ],
            ]),
          ),
          PopupMenuButton<String>(
            onSelected: (_) => _post('/api/itv/ignorar', {'clave': p['clave']}),
            itemBuilder: (_) => [PopupMenuItem(value: 'no', child: Text(tr('No revisar esto')))],
          ),
        ]),
      ),
    );
  }
}
