// Grabadora de rutinas: pulsas grabar, manejas la casa como siempre y guardas: sale un script (sin ejecutarse).
import 'dart:async';

import 'package:flutter/material.dart';

import 'hogar.dart';
import 'tarjetas.dart';
import 'idioma.dart';

class Grabar extends StatefulWidget {
  final Hogar h;
  const Grabar({super.key, required this.h});
  @override
  State<Grabar> createState() => _GrabarState();
}

class _GrabarState extends State<Grabar> {
  bool _grabando = false, _esperas = false, _ocupado = false;
  List<String> _pasos = [];
  int _segundos = 0;
  Timer? _t;
  final _nombre = TextEditingController();

  @override
  void initState() {
    super.initState();
    _leer();
    _t = Timer.periodic(const Duration(milliseconds: 1500), (_) => _leer());
  }

  @override
  void dispose() {
    _t?.cancel();
    _nombre.dispose();
    super.dispose();
  }

  Future<void> _leer() async {
    try {
      final r = Map<String, dynamic>.from(await widget.h.api.get('/api/grabadora') as Map);
      if (!mounted) return;
      setState(() {
        _grabando = r['grabando'] == true;
        _segundos = (r['segundos'] as num?)?.toInt() ?? 0;
        _pasos = [for (final p in (r['pasos'] as List? ?? const [])) tr('${(p as Map)['texto']}')];
      });
    } catch (_) {/* sin conexión: se reintenta */}
  }

  Future<void> _hacer(String que, [Map<String, dynamic>? datos]) async {
    setState(() => _ocupado = true);
    try {
      await widget.h.api.post('/api/grabadora/$que', datos ?? {});
      if (que == 'guardar' && mounted) {
        avisar(context, tr('Rutina guardada en Scripts. No se ha ejecutado.'));
        Navigator.of(context).pop();
        return;
      }
    } catch (ex) {
      if (mounted) avisar(context, ex.toString().replaceFirst('Exception: ', ''));
    }
    if (mounted) setState(() => _ocupado = false);
    _leer();
  }

  String get _tiempo => '${_segundos ~/ 60}:${(_segundos % 60).toString().padLeft(2, '0')}';

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text(tr('Grabar una rutina'))),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        if (!_grabando) ...[
          Text(tr('Pulsa «Grabar» y maneja la casa como siempre: luces, persianas, aires… desde la app, los interruptores o la voz. ') + ' ' + tr('Cuando acabes, ponle nombre y guárdala. Sale un script que lanzas con un toque.'),
              style: TextStyle(fontSize: 15, color: Colors.white70)),
          const SizedBox(height: 24),
          SizedBox(
            height: 64,
            child: FilledButton.icon(
              style: FilledButton.styleFrom(backgroundColor: Colors.red.shade700, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18))),
              onPressed: _ocupado ? null : () => _hacer(tr('empezar')),
              icon: const Icon(Icons.fiber_manual_record_rounded, size: 30),
              label: Text(tr('Grabar'), style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700)),
            ),
          ),
        ] else ...[
          Row(children: [
            const Icon(Icons.fiber_manual_record_rounded, color: Colors.red, size: 22),
            const SizedBox(width: 8),
            Text('Grabando · $_tiempo', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          ]),
          const SizedBox(height: 14),
          Marco(titulo: tr('Lo que vas haciendo'), hijos: [
            if (_pasos.isEmpty) Text(tr('Aún no has cambiado nada.'), style: TextStyle(color: Colors.white54)),
            for (final p in _pasos)
              Padding(padding: const EdgeInsets.symmetric(vertical: 3), child: Text('• $p', style: const TextStyle(fontSize: 15))),
          ]),
          const SizedBox(height: 10),
          TextField(controller: _nombre, decoration: InputDecoration(labelText: tr('Nombre de la rutina'), hintText: 'p. ej. Cine')),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: _esperas,
            onChanged: (v) => setState(() => _esperas = v),
            title: Text(tr('Con las esperas de verdad entre un paso y otro')),
          ),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: _ocupado || _pasos.isEmpty ? null : () => _hacer(tr('guardar'), {'nombre': _nombre.text.trim(), 'esperas': _esperas}),
                icon: const Icon(Icons.save_rounded),
                label: Text(tr('Guardar')),
              ),
            ),
            const SizedBox(width: 10),
            OutlinedButton(onPressed: _ocupado ? null : () => _hacer(tr('cancelar')), child: Text(tr('Cancelar'))),
          ]),
        ],
      ]),
    );
  }
}
