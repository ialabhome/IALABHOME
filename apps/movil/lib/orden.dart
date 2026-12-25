// «Dime qué hago»: una orden escrita o dicha («enciende la luz del salón», «baja las persianas»,
// «pon el aire a 22») que IALABHOME hace al momento. Si no queda claro cuál, pregunta; no adivina.
import 'package:flutter/material.dart';
import 'package:speech_to_text/speech_to_text.dart';

import 'hogar.dart';
import 'tarjetas.dart';
import 'idioma.dart';

class DimeQueHago extends StatefulWidget {
  final Hogar h;
  const DimeQueHago({super.key, required this.h});
  @override
  State<DimeQueHago> createState() => _DimeQueHagoState();
}

class _DimeQueHagoState extends State<DimeQueHago> {
  final _texto = TextEditingController();
  final _voz = SpeechToText();
  bool _vozLista = false;
  bool _escuchando = false;
  bool _haciendo = false;
  String? _respuesta;
  bool _bien = true;

  @override
  void dispose() {
    _texto.dispose();
    _voz.stop();
    super.dispose();
  }

  Future<void> _escuchar() async {
    if (_escuchando) {
      await _voz.stop();
      setState(() => _escuchando = false);
      return;
    }
    if (!_vozLista) {
      _vozLista = await _voz.initialize(
        onStatus: (s) {
          if (s == 'done' || s == 'notListening') {
            if (mounted) setState(() => _escuchando = false);
          }
        },
        onError: (_) {
          if (mounted) setState(() => _escuchando = false);
        },
      );
    }
    if (!_vozLista) {
      setState(() {
        _bien = false;
        _respuesta = tr('No puedo usar el micrófono. Dale permiso a IALABHOME o escríbelo.');
      });
      return;
    }
    setState(() {
      _escuchando = true;
      _respuesta = null;
    });
    await _voz.listen(
      listenOptions: SpeechListenOptions(partialResults: true, localeId: idiomaLocale),
      onResult: (r) {
        _texto.text = r.recognizedWords;
        if (r.finalResult && r.recognizedWords.trim().isNotEmpty) {
          setState(() => _escuchando = false);
          _hacer();
        }
      },
    );
  }

  Future<void> _hacer([String elegido = '']) async {
    final frase = _texto.text.trim();
    if (frase.isEmpty || _haciendo) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _haciendo = true;
      _respuesta = null;
    });
    try {
      final r = await widget.h.api.post('/api/orden', {'frase': frase, if (elegido.isNotEmpty) 'elegido': elegido});
      if (!mounted) return;
      final opciones = (r['opciones'] as List?) ?? const [];
      if (r['pregunta'] != null && opciones.isNotEmpty) {
        setState(() => _haciendo = false);
        final id = await showModalBottomSheet<String>(
          context: context,
          builder: (ctx) => SafeArea(
            child: ListView(shrinkWrap: true, children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(20, 18, 20, 8),
                child: Text('${r['pregunta']}', style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
              ),
              for (final o in opciones)
                ListTile(
                  leading: const Icon(Icons.touch_app_rounded),
                  title: Text('${(o as Map)['nombre']}'),
                  onTap: () => Navigator.pop(ctx, '${o['id']}'),
                ),
            ]),
          ),
        );
        if (id != null) await _hacer(id);
        return;
      }
      final hecho = ((r['hecho'] as List?) ?? const []).join('\n');
      final aparatos = (r['aparatos'] as List?) ?? const [];
      final estado = aparatos.map((a) => '${(a as Map)['nombre']}: ${_estado('${a['estado']}')}').join('\n');
      setState(() {
        _bien = true;
        _respuesta = 'Hecho: $hecho${estado.isEmpty ? '' : '\n$estado'}';
        _texto.clear();
      });
    } catch (e) {
      if (mounted) {
        setState(() {
          _bien = false;
          _respuesta = '$e'.replaceFirst('Exception: ', '');
        });
      }
    } finally {
      if (mounted) setState(() => _haciendo = false);
    }
  }

  static String _estado(String e) => {
        'on': tr('encendido'),
        'off': tr('apagado'),
        'open': tr('abierta'),
        'closed': tr('cerrada'),
        'opening': tr('abriéndose'),
        'closing': tr('cerrándose'),
        'unavailable': tr('no responde'),
        'heat': 'calor',
        'cool': tr('frío'),
      }[e] ??
      e;

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(12, 10, 8, 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(
              child: TextField(
                controller: _texto,
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => _hacer(),
                textCapitalization: TextCapitalization.sentences,
                decoration: InputDecoration(
                  hintText: _escuchando ? 'Te escucho…' : tr('Dime qué hago: «enciende la luz del salón»'),
                  border: InputBorder.none,
                  isDense: true,
                ),
              ),
            ),
            if (_haciendo)
              const Padding(
                padding: EdgeInsets.all(12),
                child: SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5)),
              )
            else ...[
              IconButton(
                tooltip: _escuchando ? 'Parar' : tr('Hablar'),
                onPressed: _escuchar,
                icon: Icon(_escuchando ? Icons.stop_circle_rounded : Icons.mic_rounded,
                    color: _escuchando ? Colors.redAccent : colorAcento, size: 28),
              ),
              IconButton(
                tooltip: tr('Hacerlo'),
                onPressed: _hacer,
                icon: const Icon(Icons.send_rounded, color: colorAcento),
              ),
            ],
          ]),
          if (_respuesta != null)
            Padding(
              padding: const EdgeInsets.only(top: 6, right: 4),
              child: Text(_respuesta!,
                  style: TextStyle(color: _bien ? const Color(0xFF8FE3A1) : Colors.orangeAccent, fontSize: 14)),
            ),
        ]),
      ),
    );
  }
}
