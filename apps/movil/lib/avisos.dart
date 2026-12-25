// Los avisos de la casa como notificaciones del móvil.
// Con la app abierta se miran cada 30 s; con la app cerrada, cada 15 min (lo mínimo que deja Android).
import 'dart:convert';

import 'package:flutter/widgets.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:workmanager/workmanager.dart';

import 'casa.dart';
import 'idioma.dart';

const _tarea = 'ialabhome-avisos';
final _notis = FlutterLocalNotificationsPlugin();
bool _listas = false;

Future<void> _prepararNotis() async {
  if (_listas) return;
  await _notis.initialize(
      settings: const InitializationSettings(android: AndroidInitializationSettings('@mipmap/ic_launcher')));
  _listas = true;
}

Future<void> pedirPermiso() async {
  await _prepararNotis();
  await _notis
      .resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>()
      ?.requestNotificationsPermission();
}

/// Trae los avisos nuevos y los enseña. Devuelve cuántos había.
Future<int> mirarAvisos() async {
  final casa = await Casa.guardada();
  if (casa == null) return 0;
  final dir = await casa.direccionAhora();
  if (dir == null) return 0;
  final p = await SharedPreferences.getInstance();
  final ultimo = p.getInt('ultimo_aviso');
  final r = await http
      .get(Uri.parse('$dir/api/movil/avisos?desde=${ultimo ?? 0}'), headers: casa.cabeceras)
      .timeout(const Duration(seconds: 15));
  if (r.statusCode != 200) return 0;
  final j = jsonDecode(utf8.decode(r.bodyBytes)) as Map;
  final lista = (j['avisos'] as List).cast<Map>();
  await p.setInt('ultimo_aviso', (j['ultimo'] as num).toInt());
  if (ultimo == null) return 0; // la primera vez solo se apunta por dónde va: no se enseña lo viejo
  await _prepararNotis();
  await cargarIdioma();       // en segundo plano la app no ha arrancado: el idioma, aquí
  // Al volver tras estar sin conexión llegan de golpe todos los atrasados: uno a uno solo los
  // recientes (como mucho 5) y todo lo demás junto en un solo aviso.
  final ahora = DateTime.now().millisecondsSinceEpoch / 1000;
  final recientes = [for (final a in lista) if (ahora - ((a['ts'] as num?)?.toDouble() ?? ahora) <= 1800) a];
  final uno = recientes.length > 5 ? recientes.sublist(recientes.length - 5) : recientes;
  final juntos = lista.length - uno.length;
  if (juntos > 0) {
    await _notis.show(
      id: 999999,
      title: casa.nombre,
      body: tr('Mientras no estabas: {} avisos. Ábrela para verlos.').replaceFirst('{}', '$juntos'),
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails('avisos', tr('Avisos de la casa'),
            channelDescription: tr('Lo que IALABHOME avisa: fugas, pilas, sol, aparatos caídos…'),
            importance: Importance.defaultImportance,
            priority: Priority.defaultPriority),
      ),
    );
  }
  for (final a in uno) {
    final titulo = tr((a['titulo'] ?? '').toString());
    await _notis.show(
      id: (a['id'] as num).toInt(),
      title: titulo.isEmpty ? casa.nombre : '$titulo · ${casa.nombre}',
      body: tr((a['texto'] ?? '').toString()),
      notificationDetails: NotificationDetails(
        android: AndroidNotificationDetails('avisos', tr('Avisos de la casa'),
            channelDescription: tr('Lo que IALABHOME avisa: fugas, pilas, sol, aparatos caídos…'),
            importance: Importance.high,
            priority: Priority.high,
            styleInformation: BigTextStyleInformation(tr((a['texto'] ?? '').toString()))),
      ),
    );
  }
  return lista.length;
}

@pragma('vm:entry-point')
void despachador() {
  Workmanager().executeTask((tarea, datos) async {
    WidgetsFlutterBinding.ensureInitialized();
    try {
      await mirarAvisos();
    } catch (_) {
      // sin red ahora: ya mirará la próxima vez
    }
    return true;
  });
}

Future<void> avisosEnSegundoPlano() async {
  await Workmanager().initialize(despachador);
  await Workmanager().registerPeriodicTask(_tarea, _tarea,
      frequency: const Duration(minutes: 15),
      constraints: Constraints(networkType: NetworkType.connected),
      existingWorkPolicy: ExistingPeriodicWorkPolicy.keep);
}
