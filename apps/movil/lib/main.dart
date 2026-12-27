// IALABHOME en el móvil: encuentra la casa sola, la enseña y trae sus avisos.
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:webview_flutter/webview_flutter.dart';

import 'api.dart';
import 'avisos.dart';
import 'casa.dart';
import 'hogar.dart';
import 'principal.dart';
import 'idioma.dart';

const _acento = Color(0xFF2E9BD6);

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await cargarIdioma();
  runApp(const App());
}

class App extends StatelessWidget {
  const App({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'IALABHOME',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(colorSchemeSeed: _acento, brightness: Brightness.dark, useMaterial3: true),
        home: const Inicio(),
      );
}

/// Si el móvil ya está emparejado, a la casa; si no, a buscarla.
class Inicio extends StatefulWidget {
  const Inicio({super.key});

  @override
  State<Inicio> createState() => _InicioState();
}

class _InicioState extends State<Inicio> {
  @override
  void initState() {
    super.initState();
    _arrancar();
  }

  Future<void> _arrancar() async {
    final espera = Future<void>.delayed(const Duration(milliseconds: 1600)); // que se vea la pantalla de inicio
    final casa = await Casa.guardada();
    await espera;
    if (!mounted) return;
    Navigator.of(context).pushReplacement(MaterialPageRoute(
        builder: (_) => casa == null ? const Buscar() : LaCasa(casa: casa)));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        backgroundColor: const Color(0xFF001E44),
        body: Center(child: FractionallySizedBox(widthFactor: .55, child: ClipRRect(borderRadius: BorderRadius.circular(24), child: Image.asset('assets/splash.jpg', fit: BoxFit.contain)))),
      );
}

// --- buscar y emparejar --------------------------------------------------------------------------

class Buscar extends StatefulWidget {
  const Buscar({super.key});

  @override
  State<Buscar> createState() => _BuscarState();
}

class _BuscarState extends State<Buscar> {
  final _encontradas = <Encontrada>[];
  final _nombreMovil = TextEditingController(text: tr('Mi móvil'));
  final _manual = TextEditingController();
  final _token = TextEditingController();
  StreamSubscription<Encontrada>? _busqueda;
  bool _buscando = false;
  String _error = '';

  @override
  void initState() {
    super.initState();
    _buscar();
  }

  @override
  void dispose() {
    _busqueda?.cancel();
    super.dispose();
  }

  void _buscar() {
    _busqueda?.cancel();
    setState(() {
      _encontradas.clear();
      _buscando = true;
      _error = '';
    });
    _busqueda = buscar().listen((e) => setState(() => _encontradas.add(e)),
        onDone: () => setState(() => _buscando = false),
        onError: (_) => setState(() => _buscando = false));
  }

  Future<void> _emparejar(String direccion, {String? sesion}) async {
    setState(() => _error = '');
    try {
      final casa = await emparejar(direccion, _nombreMovil.text.trim(), sesion: sesion, token: _token.text.trim());
      await pedirPermiso();
      await avisosEnSegundoPlano();
      await mirarAvisos(); // apunta por dónde van los avisos
      if (!mounted) return;
      Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => LaCasa(casa: casa)));
    } on TokenMalo {
      setState(() => _error = tr('Ese token no vale: míralo en IALABHOME, Ajustes → Tokens de acceso.'));
    } on FaltaClave {
      if (sesion != null) {
        setState(() => _error = tr('IALABHOME no ha aceptado la sesión.'));
        return;
      }
      final s = await _pedirClave(direccion);     // fuera de casa: con su usuario y contraseña
      if (s != null) await _emparejar(direccion, sesion: s);
    } catch (e) {
      setState(() => _error = e.toString().replaceFirst('Exception: ', ''));
    }
  }

  Future<String?> _pedirClave(String direccion) async {
    final usu = TextEditingController(), cla = TextEditingController();
    String error = '';
    return showDialog<String>(
        context: context,
        builder: (c) => StatefulBuilder(
            builder: (c, poner) => AlertDialog(
                  title: Text(tr('Entrar en IALABHOME')),
                  content: Column(mainAxisSize: MainAxisSize.min, children: [
                    Text(tr('Esta casa pide contraseña: pon el usuario y la contraseña de IALABHOME ($direccion).')),
                    TextField(controller: usu, decoration: InputDecoration(labelText: tr('Usuario')), autocorrect: false),
                    TextField(controller: cla, decoration: InputDecoration(labelText: tr('Contraseña')), obscureText: true),
                    if (error.isNotEmpty)
                      Padding(padding: const EdgeInsets.only(top: 12), child: Text(error, style: const TextStyle(color: Colors.redAccent))),
                  ]),
                  actions: [
                    TextButton(onPressed: () => Navigator.pop(c), child: Text(tr('Cancelar'))),
                    FilledButton(
                        onPressed: () async {
                          try {
                            final s = await entrar(direccion, usu.text.trim(), cla.text);
                            if (c.mounted) Navigator.pop(c, s);
                          } catch (e) {
                            poner(() => error = e.toString().replaceFirst('Exception: ', ''));
                          }
                        },
                        child: Text(tr('Entrar'))),
                  ],
                )));
  }

  Future<void> _aMano() async {
    final dirs = direccionesDe(_manual.text);
    if (dirs.isEmpty) return;
    setState(() => _error = tr('Buscando IALABHOME en ${dirs.first}…'));
    for (final d in dirs) {
      if (await hola(d, espera: const Duration(seconds: 6)) != null) {
        await _emparejar(d);
        return;
      }
    }
    setState(() => _error = tr('En ${dirs.first} no contesta ninguna IALABHOME. Mira que la dirección esté bien escrita.'));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('IALABHOME')),
      body: ListView(padding: const EdgeInsets.all(20), children: [
        Text(_buscando ? 'Buscando tu casa en la wifi…' : tr('Casas encontradas en esta wifi'),
            style: Theme.of(context).textTheme.titleLarge),
        const SizedBox(height: 8),
        Text(tr('Conecta el móvil a la wifi de casa. Solo hace falta la primera vez.')),
        if (_buscando) const Padding(padding: EdgeInsets.all(16), child: LinearProgressIndicator()),
        for (final e in _encontradas)
          Card(
              child: ListTile(
                  leading: const Icon(Icons.home_rounded, size: 36),
                  title: Text(e.nombre),
                  subtitle: Text(e.direccion),
                  trailing: FilledButton(onPressed: () => _emparejar(e.direccion), child: Text(tr('Usar'))))),
        if (!_buscando && _encontradas.isEmpty)
          Padding(
              padding: EdgeInsets.symmetric(vertical: 12),
              child: Text(tr('No la he encontrado. ¿Está el móvil en la wifi de casa? Puedes escribir su dirección abajo.'))),
        if (!_buscando) TextButton.icon(onPressed: _buscar, icon: const Icon(Icons.refresh), label: Text(tr('Buscar otra vez'))),
        const Divider(height: 32),
        TextField(controller: _nombreMovil, decoration: InputDecoration(labelText: tr('Nombre de este móvil'))),
        const SizedBox(height: 12),
        Row(children: [
          Expanded(
              child: TextField(
                  controller: _manual,
                  keyboardType: TextInputType.url,
                  decoration: InputDecoration(
                      labelText: tr('O escribe su dirección'), hintText: 'https://micasa.midominio.es o 192.168.1.50'))),
          const SizedBox(width: 8),
          OutlinedButton(onPressed: _aMano, child: Text(tr('Usar'))),
        ]),
        const SizedBox(height: 12),
        TextField(
            controller: _token,
            autocorrect: false,
            enableSuggestions: false,
            decoration: InputDecoration(
                labelText: tr('Token (si la casa pide contraseña)'),
                helperText: tr('Se crea en IALABHOME: Ajustes → Tokens de acceso. Con él no hace falta usuario ni contraseña.'))),
        if (_error.isNotEmpty)
          Padding(
              padding: const EdgeInsets.only(top: 16),
              child: Text(_error, style: TextStyle(color: Theme.of(context).colorScheme.error))),
      ]),
    );
  }
}

// --- la casa: pantallas propias de la app ------------------------------------------------------

class LaCasa extends StatefulWidget {
  final Casa casa;
  const LaCasa({super.key, required this.casa});

  @override
  State<LaCasa> createState() => _LaCasaState();
}

class _LaCasaState extends State<LaCasa> with WidgetsBindingObserver {
  Hogar? _hogar;
  String? _direccion;
  bool _buscando = true;
  Timer? _reloj;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _abrir();
    avisosEnSegundoPlano();
    _reloj = Timer.periodic(const Duration(seconds: 30), (_) => mirarAvisos().catchError((_) => 0));
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _reloj?.cancel();
    _hogar?.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState estado) {
    // al volver a la app (p. ej. al salir o entrar de casa) se mira otra vez por dónde se llega
    if (estado == AppLifecycleState.resumed) _abrir(soloSiCambia: true);
  }

  Future<void> _abrir({bool soloSiCambia = false}) async {
    final dir = await widget.casa.direccionAhora();
    if (!mounted) return;
    if (soloSiCambia && dir == _direccion && _hogar != null) {
      _hogar!.cargar();
      return;
    }
    _hogar?.dispose();
    setState(() {
      _direccion = dir;
      _hogar = dir == null ? null : Hogar(Api(dir, widget.casa.cabeceras));
      _buscando = false;
    });
    await _hogar?.cargar();
  }

  Future<void> _olvidar() async {
    final ok = await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
              title: Text(tr('¿Olvidar esta casa?')),
              content: Text(tr('Para volver a usarla habrá que emparejar el móvil otra vez.')),
              actions: [
                TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('No')),
                FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(tr('Olvidar'))),
              ],
            ));
    if (ok != true) return;
    await Casa.olvidar();
    if (!mounted) return;
    Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => const Buscar()));
  }

  void _ajustes() {
    final dir = _direccion;
    if (dir == null) return;
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => AjustesWeb(casa: widget.casa, direccion: dir)));
  }

  @override
  Widget build(BuildContext context) {
    final h = _hogar;
    final fuera = _direccion != null && _direccion == widget.casa.fuera && widget.casa.fuera != widget.casa.dentro;
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 12,
        title: Row(children: [
          ClipRRect(borderRadius: BorderRadius.circular(8), child: Image.asset('assets/icono.png', width: 30, height: 30)),
          const SizedBox(width: 10),
          Flexible(child: Text(widget.casa.nombre, overflow: TextOverflow.ellipsis)),
        ]),
        actions: [
          if (h != null)
            ListenableBuilder(
                listenable: h,
                builder: (_, __) => Tooltip(
                      message: h.conectado ? 'En directo' : tr('Sin conexión en directo'),
                      child: Icon(Icons.circle, size: 12, color: h.conectado ? const Color(0xFF34D399) : Colors.redAccent),
                    )),
          if (fuera) const Padding(padding: EdgeInsets.only(left: 8), child: Icon(Icons.public, size: 18)),
          PopupMenuButton<String>(
            onSelected: (v) => v == 'ajustes' ? _ajustes() : _olvidar(),
            itemBuilder: (_) => [
              PopupMenuItem(value: 'ajustes', child: Text(tr('Ajustes'))),
              PopupMenuItem(value: 'olvidar', child: Text(tr('Olvidar esta casa'))),
            ],
          ),
        ],
      ),
      body: _buscando
          ? const Center(child: CircularProgressIndicator())
          : h == null
              ? _sinCasa()
              : ListenableBuilder(listenable: h, builder: (_, __) => _cuerpo(h)),
    );
  }

  Widget _sinCasa() => Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Icon(Icons.wifi_off_rounded, size: 56),
            const SizedBox(height: 12),
            Text(tr('No llego a ${widget.casa.nombre}'), style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 8),
            Text(
                widget.casa.fuera.isEmpty
                    ? tr('Fuera de casa solo funciona si en Ajustes de IALABHOME está puesta la «Dirección de fuera».')
                    : tr('Mira que el móvil tenga internet.'),
                textAlign: TextAlign.center),
            const SizedBox(height: 16),
            FilledButton.icon(onPressed: _abrir, icon: const Icon(Icons.refresh), label: Text(tr('Reintentar'))),
            TextButton(onPressed: _olvidar, child: Text(tr('Olvidar esta casa'))),
          ]),
        ),
      );

  Widget _cuerpo(Hogar h) {
    if (!h.cargado) {
      return Center(
          child: h.error.isEmpty
              ? const CircularProgressIndicator()
              : Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(mainAxisSize: MainAxisSize.min, children: [
                    Text(h.error, textAlign: TextAlign.center),
                    const SizedBox(height: 12),
                    FilledButton(onPressed: h.cargar, child: Text(tr('Reintentar'))),
                  ])));
    }
    return Principal(h: h);
  }
}

/// Ajustes de IALABHOME (integraciones, usuarios…): la pantalla de Ajustes de la casa.
class AjustesWeb extends StatefulWidget {
  final Casa casa;
  final String direccion;
  const AjustesWeb({super.key, required this.casa, required this.direccion});
  @override
  State<AjustesWeb> createState() => _AjustesWebState();
}

class _AjustesWebState extends State<AjustesWeb> {
  final _web = WebViewController();
  bool _cargando = true;

  @override
  void initState() {
    super.initState();
    _web
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setBackgroundColor(const Color(0xFF111418))
      ..setNavigationDelegate(NavigationDelegate(onPageFinished: (_) => setState(() => _cargando = false)));
    () async {
      await WebViewCookieManager().setCookie(WebViewCookie(
          name: widget.casa.cookie, value: widget.casa.testigo, domain: Uri.parse(widget.direccion).host, path: '/'));
      await _web.loadRequest(Uri.parse('${widget.direccion}/ajustes?app=1'));
    }();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: Text(tr('Ajustes'))),
        body: Stack(children: [
          WebViewWidget(controller: _web),
          if (_cargando) const LinearProgressIndicator(minHeight: 2),
        ]),
      );
}
