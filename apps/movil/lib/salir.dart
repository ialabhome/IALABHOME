// «Me voy de casa»: IALABHOME repasa ventanas, persianas, luces, aires y altavoces del panel y dice
// qué está abierto o encendido; aquí se arregla con un toque. Lo que marques «no revisar» (p. ej. el SAI)
// no vuelve a salir, ni aquí ni en la web.
import 'dart:async';

import 'package:flutter/material.dart';

import 'hogar.dart';
import 'tarjetas.dart';
import 'idioma.dart';

class MeVoy extends StatefulWidget {
  final Hogar h;
  const MeVoy({super.key, required this.h});
  @override
  State<MeVoy> createState() => _MeVoyState();
}

class _MeVoyState extends State<MeVoy> {
  Map<String, dynamic>? _r;
  String _error = '';
  final Set<String> _mandando = {};
  bool _todo = false;
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _leer();
    // cuando cambia algo en la casa (luz apagada, ventana cerrada), se vuelve a mirar
    widget.h.addListener(_cambio);
  }

  @override
  void dispose() {
    widget.h.removeListener(_cambio);
    _t?.cancel();
    super.dispose();
  }

  void _cambio() {
    _t?.cancel();
    _t = Timer(const Duration(milliseconds: 600), _leer);
  }

  Future<void> _leer() async {
    try {
      final r = await widget.h.api.get('/api/mevoy');
      if (mounted) setState(() {
        _r = Map<String, dynamic>.from(r as Map);
        _error = '';
      });
    } catch (ex) {
      if (mounted) setState(() => _error = ex.toString().replaceFirst('Exception: ', ''));
    }
  }

  /// Antes de mandar nada: qué se va a hacer, y Sí o No.
  Future<bool> _confirmar(List<String>? ids) async {
    final puntos = [for (final p in ((_r?['puntos'] as List?) ?? const [])) Map<String, dynamic>.from(p as Map)];
    final van = ids == null ? puntos.where((p) => p['todo'] == true).toList() : puntos.where((p) => ids.contains('${p['id']}')).toList();
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(tr('¿Lo hago?')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            for (final p in van)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 3),
                child: Text('• ${p['boton'] ?? 'Arreglar'}: ${tr('${p['texto'] ?? p['id']}')}'),
              ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('No')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(tr('Sí'))),
        ],
      ),
    );
    return ok == true;
  }

  Future<void> _arreglar(List<String>? ids) async {
    if (!await _confirmar(ids) || !mounted) return;
    setState(() {
      if (ids == null) {
        _todo = true;
      } else {
        _mandando.addAll(ids);
      }
    });
    String? err;
    try {
      final r = await widget.h.api.post('/api/mevoy/arreglar', {if (ids != null) 'ids': ids}, espera: const Duration(seconds: 30));
      if (r['ok'] != true) err = tr('Algo no se pudo arreglar: mira la lista.');
    } catch (ex) {
      err = ex.toString().replaceFirst('Exception: ', '');
    }
    if (!mounted) return;
    setState(() {
      _todo = false;
      if (ids != null) _mandando.removeAll(ids);
    });
    avisar(context, err);
    await Future.delayed(const Duration(milliseconds: 800));
    _leer();
  }

  Future<void> _ignorar(String id, bool si) async {
    try {
      await widget.h.api.post('/api/mevoy/ignorar', {'id': id, 'ignorar': si});
    } catch (ex) {
      if (mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
    }
    _leer();
  }

  @override
  Widget build(BuildContext context) {
    final r = _r;
    return Scaffold(
      appBar: AppBar(title: Text(tr('Me voy de casa'))),
      body: r == null
          ? Center(child: _error.isEmpty ? const CircularProgressIndicator() : Text(_error, textAlign: TextAlign.center))
          : RefreshIndicator(onRefresh: _leer, child: _lista(r)),
    );
  }

  Widget _lista(Map<String, dynamic> r) {
    final puntos = [for (final p in (r['puntos'] as List? ?? const [])) Map<String, dynamic>.from(p as Map)];
    final arreglables = puntos.where((p) => p['todo'] == true).toList();
    final ign = (r['nombres_ignorados'] as List? ?? const []).map((e) => '$e').toList();
    final ignIds = (r['ignorados'] as List? ?? const []).map((e) => '$e').toList();
    String? grupo;
    return ListView(padding: const EdgeInsets.fromLTRB(12, 12, 12, 32), children: [
      _cabecera(puntos),
      if (arreglables.length > 1) ...[
        const SizedBox(height: 10),
        FilledButton.icon(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
          onPressed: _todo || _mandando.isNotEmpty ? null : () => _arreglar(null),
          icon: _todo
              ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.done_all_rounded),
          label: Text(tr('Arreglarlo todo (${arreglables.length})'), style: const TextStyle(fontSize: 16)),
        ),
      ],
      for (final p in puntos) ...[
        if (p['grupo'] != grupo) ...[
          Builder(builder: (_) {
            grupo = '${p['grupo']}';
            return Padding(
              padding: const EdgeInsets.fromLTRB(4, 18, 4, 6),
              child: Text(grupo!.toUpperCase(), style: const TextStyle(fontWeight: FontWeight.w800, letterSpacing: .8, color: Color(0xFF9FB3CF))),
            );
          }),
        ],
        _fila(p),
      ],
      if (ign.isNotEmpty) ...[
        const SizedBox(height: 20),
        Text(tr('No se revisan: ${ign.join(', ')}'), style: const TextStyle(color: Colors.white54)),
        Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            onPressed: () async {
              for (final i in ignIds) {
                await _ignorar(i, false);
              }
            },
            icon: const Icon(Icons.visibility_rounded),
            label: Text(tr('Volver a revisarlos')),
          ),
        ),
      ],
    ]);
  }

  Widget _cabecera(List<Map<String, dynamic>> puntos) {
    final bien = puntos.isEmpty;
    final aMano = puntos.where((p) => p['a_mano'] == true).length;
    return Container(
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(color: bien ? const Color(0xFF14532D) : const Color(0xFF4A3B10), borderRadius: BorderRadius.circular(20)),
      child: Row(children: [
        Icon(bien ? Icons.check_circle_rounded : Icons.error_outline_rounded, size: 44, color: bien ? const Color(0xFF34D399) : colorOn),
        const SizedBox(width: 14),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(bien ? 'Todo en orden' : (puntos.length == 1 ? 'Hay 1 cosa por mirar' : tr('Hay ${puntos.length} cosas por mirar')),
                style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
            Text(
                bien
                    ? tr('Luces, aires, persianas, puertas y ventanas están bien. Puedes salir.')
                    : aMano > 0
                        ? (aMano == 1 ? '1 hay que hacerla a mano; lo demás, desde aquí.' : tr('$aMano hay que hacerlas a mano; lo demás, desde aquí.'))
                        : tr('Se arregla todo desde aquí.'),
                style: const TextStyle(color: Colors.white70)),
          ]),
        ),
      ]),
    );
  }

  Widget _fila(Map<String, dynamic> p) {
    final id = '${p['id']}';
    final mandando = _mandando.contains(id) || (_todo && p['a_mano'] != true);
    final alarma = p['grupo'] == 'Alarmas';
    final icono = switch ('${p['grupo']}') {
      'Alarmas' => Icons.warning_amber_rounded,
      'Puertas y ventanas' => Icons.sensor_door_rounded,
      'Persianas' => Icons.blinds_rounded,
      'Aires' => Icons.ac_unit_rounded,
      _ => Icons.lightbulb_rounded,
    };
    final texto = tr('${p['texto']}');
    return Card(
      color: alarma ? Colors.red.shade900 : colorTarjeta,
      margin: const EdgeInsets.only(bottom: 8),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: ListTile(
        contentPadding: const EdgeInsets.fromLTRB(14, 4, 4, 4),
        leading: Icon(icono, color: alarma ? Colors.white : colorOn, size: 28),
        title: Text(texto.isEmpty ? texto : texto[0].toUpperCase() + texto.substring(1)),
        subtitle: p['a_mano'] == true ? Text(tr('Hay que hacerlo a mano'), style: TextStyle(color: Colors.white54)) : null,
        trailing: Row(mainAxisSize: MainAxisSize.min, children: [
          if (p['a_mano'] != true)
            mandando
                ? const Padding(padding: EdgeInsets.all(12), child: SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2)))
                : FilledButton.tonal(onPressed: () => _arreglar([id]), child: Text('${p['boton'] ?? 'Arreglar'}')),
          PopupMenuButton<String>(
            onSelected: (_) => _ignorar(id, true),
            itemBuilder: (_) => [PopupMenuItem(value: 'no', child: Text(tr('No revisar esto nunca')))],
          ),
        ]),
      ),
    );
  }
}
