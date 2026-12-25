// Capturas de la app con los datos reales de la casa (guardados en un fichero), para verla sin móvil.
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ialabhome/api.dart';
import 'package:ialabhome/hogar.dart';
import 'package:ialabhome/pantallas.dart';

final datos = Platform.environment['DATOS_APP'] ?? '';

class ApiFalsa extends Api {
  ApiFalsa() : super('http://casa', const {});
  @override
  Future<dynamic> get(String ruta, {Duration espera = const Duration(seconds: 20)}) async {
    final n = ruta.startsWith('/api/serie') ? 'serie' : ruta.substring(5).split('?').first;
    return jsonDecode(File('$datos/$n.json').readAsStringSync());
  }

  @override
  Stream<Map<String, dynamic>> eventos() => const Stream.empty();
}

Future<void> fuentes() async {
  Future<void> cargar(String familia, List<String> ficheros) async {
    final l = FontLoader(familia);
    for (final f in ficheros) {
      l.addFont(Future.value(ByteData.view(File(f).readAsBytesSync().buffer)));
    }
    await l.load();
  }

  const m = 'C:/src/flutter/bin/cache/artifacts/material_fonts';
  await cargar('Roboto', ['$m/roboto-regular.ttf', '$m/roboto-bold.ttf', '$m/roboto-light.ttf', '$m/roboto-medium.ttf']);
  await cargar('MaterialIcons', ['$m/materialicons-regular.otf']);
}

void main() {
  testWidgets('pantallas', skip: datos.isEmpty, (t) async {
    await fuentes();
    t.view.physicalSize = const Size(1080, 2340);
    t.view.devicePixelRatio = 2.625;
    final h = Hogar(ApiFalsa());
    await t.runAsync(h.cargar);
    final pestanas = <(String, Widget)>[
      for (final v in h.vistas) ('${v['title']}', Vista(v: v, h: h)),
      ('Autos', Autos(h: h)),
      ('Solar', Solar(h: h)),
    ];
    for (var i = 0; i < pestanas.length; i++) {
      await t.pumpWidget(MaterialApp(
        debugShowCheckedModeBanner: false,
        theme: ThemeData(colorSchemeSeed: const Color(0xFF2E9BD6), brightness: Brightness.dark, useMaterial3: true, fontFamily: 'Roboto'),
        home: DefaultTabController(
          key: ValueKey(i),
          length: pestanas.length,
          initialIndex: i,
          child: Scaffold(
            appBar: AppBar(title: const Text('Casa')),
            body: Column(children: [
              TabBar(isScrollable: true, tabAlignment: TabAlignment.start, tabs: [for (final p in pestanas) Tab(text: p.$1)]),
              Expanded(child: TabBarView(children: [for (final p in pestanas) p.$2])),
            ]),
          ),
        ),
      ));
      await t.runAsync(() => Future.delayed(const Duration(milliseconds: 300)));
      await t.pump(const Duration(milliseconds: 400));
      await expectLater(find.byType(MaterialApp), matchesGoldenFile('capturas/${i}_${pestanas[i].$1.toLowerCase()}.png'));
    }
    h.dispose();
    await t.pump(const Duration(seconds: 5));
  });
}
