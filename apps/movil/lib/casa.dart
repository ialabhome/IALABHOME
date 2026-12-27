// La casa que usa este móvil: buscarla en la red, emparejarse y elegir por dónde entrar.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:multicast_dns/multicast_dns.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'idioma.dart';

/// Puertos en los que suele estar IALABHOME en la red de casa (8123 el de siempre, 8124 el del instalador).
const puertos = [8123, 8124];

class Encontrada {
  final String direccion; // http://192.168.1.20:8123 o https://micasa.midominio.es
  final String nombre;
  Encontrada(this.direccion, this.nombre);
}

class Casa {
  final String nombre;
  final String dentro; // dirección en la red de casa
  final String fuera; // dirección desde fuera ('' si no hay)
  final String cookie; // nombre de la cookie de sesión
  final String testigo; // la sesión de este móvil

  Casa(this.nombre, this.dentro, this.fuera, this.cookie, this.testigo);

  Map<String, String> get cabeceras => {'Cookie': '$cookie=$testigo'};

  static Future<Casa?> guardada() async {
    final p = await SharedPreferences.getInstance();
    final t = p.getString('testigo');
    if (t == null || t.isEmpty) return null;
    return Casa(p.getString('nombre') ?? 'IALABHOME', p.getString('dentro') ?? '',
        p.getString('fuera') ?? '', p.getString('cookie') ?? 'ialabhome_sesion', t);
  }

  Future<void> guardar() async {
    final p = await SharedPreferences.getInstance();
    await p.setString('nombre', nombre);
    await p.setString('dentro', dentro);
    await p.setString('fuera', fuera);
    await p.setString('cookie', cookie);
    await p.setString('testigo', testigo);
  }

  static Future<void> olvidar() async {
    final p = await SharedPreferences.getInstance();
    for (final k in ['nombre', tr('dentro'), tr('fuera'), 'cookie', 'testigo', 'ultimo_aviso']) {
      await p.remove(k);
    }
  }

  /// La dirección por la que se llega ahora: la de casa si contesta, si no la de fuera.
  Future<String?> direccionAhora() async {
    if (dentro.isNotEmpty && await hola(dentro, espera: const Duration(milliseconds: 1500)) != null) {
      return dentro;
    }
    if (fuera.isNotEmpty) return fuera;
    return null;
  }
}

/// ¿Hay una IALABHOME en esta dirección? Devuelve su nombre.
Future<String?> hola(String direccion, {Duration espera = const Duration(seconds: 2)}) async {
  try {
    final r = await http.get(Uri.parse('$direccion/api/hola')).timeout(espera);
    if (r.statusCode != 200) return null;
    final j = jsonDecode(utf8.decode(r.bodyBytes));
    return j is Map && j['ialabhome'] == 1 ? (j['nombre'] ?? 'IALABHOME').toString() : null;
  } catch (_) {
    return null;
  }
}

/// Busca IALABHOME en la red de casa: primero por su nombre (ialabhome.local), luego mirando
/// una a una las direcciones de la red del móvil.
Stream<Encontrada> buscar() async* {
  final vistas = <String>{};

  final porNombre = await _porNombre();
  if (porNombre != null) {
    for (final p in puertos) {
      final dir = 'http://$porNombre:$p';
      final n = await hola(dir);
      if (n != null && vistas.add(dir)) yield Encontrada(dir, n);
    }
  }

  for (final red in await _redes()) {
    final candidatas = [
      for (var i = 1; i < 255; i++)
        for (final p in puertos) 'http://$red.$i:$p'
    ];
    for (var i = 0; i < candidatas.length; i += 32) {
      final tanda = candidatas.sublist(i, (i + 32).clamp(0, candidatas.length));
      final res = await Future.wait(tanda.map((d) async {
        final n = await hola(d, espera: const Duration(milliseconds: 900));
        return n == null ? null : Encontrada(d, n);
      }));
      for (final e in res) {
        if (e != null && vistas.add(e.direccion)) yield e;
      }
    }
  }
}

Future<String?> _porNombre() async {
  final cliente = MDnsClient();
  try {
    await cliente.start();
    await for (final r in cliente
        .lookup<IPAddressResourceRecord>(ResourceRecordQuery.addressIPv4('ialabhome.local'))
        .timeout(const Duration(seconds: 3), onTimeout: (s) => s.close())) {
      return r.address.address;
    }
  } catch (_) {
    // sin multicast en esta red: se busca dirección a dirección
  } finally {
    cliente.stop();
  }
  return null;
}

/// Las redes privadas del móvil (192.168.0, 10.0.0…), para mirar sus 254 direcciones.
Future<List<String>> _redes() async {
  final redes = <String>[];
  for (final i in await NetworkInterface.list(type: InternetAddressType.IPv4)) {
    for (final a in i.addresses) {
      final p = a.address.split('.');
      final privada = p[0] == '10' ||
          (p[0] == '192' && p[1] == '168') ||
          (p[0] == '172' && (int.tryParse(p[1]) ?? 0) >= 16 && (int.tryParse(p[1]) ?? 0) <= 31);
      final red = '${p[0]}.${p[1]}.${p[2]}';
      if (privada && !redes.contains(red)) redes.add(red);
    }
  }
  return redes;
}

/// Lo que escribe a mano, tal cual: si pone https://micasa.midominio.es se usa eso, sin puertos.
/// Solo si escribe una IP de casa sin puerto se prueba también en los puertos de siempre.
List<String> direccionesDe(String escrito) {
  var d = escrito.trim();
  while (d.endsWith('/')) {
    d = d.substring(0, d.length - 1);
  }
  if (d.isEmpty) return const [];
  final esIp = RegExp(r'^(https?://)?\d{1,3}(\.\d{1,3}){3}(:\d+)?$').hasMatch(d);
  if (!d.startsWith('http')) d = esIp ? 'http://$d' : 'https://$d';
  final u = Uri.parse(d);
  if (u.hasPort && u.port != 80 && u.port != 443 || !esIp) return [d];
  return [d, for (final p in puertos) '${u.scheme}://${u.host}:$p'];
}

/// Entrar con el usuario y la contraseña de IALABHOME (desde fuera de casa). Devuelve la sesión.
Future<String> entrar(String direccion, String usuario, String clave) async {
  final r = await http
      .post(Uri.parse('$direccion/api/entrar'),
          headers: {'Content-Type': 'application/json'}, body: jsonEncode({'usuario': usuario, 'clave': clave}))
      .timeout(const Duration(seconds: 15));
  if (r.statusCode == 401) throw Exception(tr('Usuario o contraseña mal.'));
  if (r.statusCode == 429) throw Exception(tr('Demasiados intentos: espera un poco.'));
  if (r.statusCode != 200) throw Exception(tr('IALABHOME no deja entrar (error ${r.statusCode}).'));
  final m = RegExp(r'ialabhome_sesion=([^;]+)').firstMatch(r.headers['set-cookie'] ?? '');
  if (m == null) throw Exception(tr('IALABHOME no ha dado la sesión.'));
  return m.group(1)!;
}

/// Hace falta usuario y contraseña: está fuera de casa y aún no ha entrado.
class FaltaClave implements Exception {}

/// El token que ha puesto no lo acepta la casa.
class TokenMalo implements Exception {}

/// Emparejar este móvil con la casa. En casa sin contraseña va solo; si la casa la pide, vale la
/// sesión de [entrar] o un token de IALABHOME (Ajustes → Tokens de acceso).
Future<Casa> emparejar(String direccion, String nombreMovil, {String? sesion, String token = ''}) async {
  final r = await http
      .post(Uri.parse('$direccion/api/movil/emparejar'),
          headers: {
            'Content-Type': 'application/json',
            if (sesion != null) 'Cookie': 'ialabhome_sesion=$sesion',
            if (token.isNotEmpty) 'Authorization': 'Bearer $token',
          },
          body: jsonEncode({'nombre': nombreMovil}))
      .timeout(const Duration(seconds: 15));
  if (r.statusCode == 401 && token.isNotEmpty && sesion == null) throw TokenMalo();
  if (r.statusCode == 401) throw FaltaClave();
  if (r.statusCode != 200) {
    throw Exception(tr('IALABHOME no ha querido emparejarlo (error ${r.statusCode}).'));
  }
  final j = jsonDecode(utf8.decode(r.bodyBytes)) as Map;
  final casa = Casa((j['nombre'] ?? 'IALABHOME').toString(), direccion, (j['fuera'] ?? '').toString(),
      (j['cookie'] ?? 'ialabhome_sesion').toString(), j['testigo'].toString());
  await casa.guardar();
  return casa;
}
