// Clima: la humedad sale aunque en el panel solo esté la temperatura (la nevera, 30-12).
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:ialabhome/api.dart';
import 'package:ialabhome/hogar.dart';
import 'package:ialabhome/principal.dart';

Map<String, dynamic> sensor(String nombre, String clase, String estado, {bool oculta = false}) => {
      'nombre': nombre,
      'estado': estado,
      'oculta': oculta,
      'attrs': {'device_class': clase, 'unit_of_measurement': clase == 'humidity' ? '%' : '°C'},
    };

Hogar casa(List<String> panel, Map<String, Map<String, dynamic>> estados) => Hogar(Api('http://casa', const {}))
  ..vistas = [
    {'cards': [{'type': 'entities', 'entities': panel}]}
  ]
  ..estados = estados;

void main() {
  testWidgets('la humedad de la nevera sale sin estar en el panel', (t) async {
    final h = casa(['sensor.nevera_temperature'], {
      'sensor.nevera_temperature': sensor('nevera Temperatura', 'temperature', '8.67'),
      'sensor.nevera_humidity': sensor('nevera Humedad', 'humidity', '58.01'),
    });
    await t.pumpWidget(MaterialApp(home: Scaffold(body: Clima(h: h))));
    expect(find.text('Nevera'), findsOneWidget);
    expect(find.textContaining(RegExp(r'^58.*%')), findsOneWidget);
  });

  test('manda la del panel; ni ocultas ni sin dato', () {
    final h = casa(['sensor.a'], {
      'sensor.a': sensor('humedad cocina', 'humidity', '61'),
      'sensor.b': sensor('Cocina humedad', 'humidity', '10'),
      'sensor.c': sensor('humedad visita', 'humidity', '50', oculta: true),
      'sensor.d': sensor('humedad comedor', 'humidity', 'unavailable'),
    });
    expect(humedadesPorSitio(h, ['sensor.a']), {'cocina': 'sensor.a'});
  });
}
