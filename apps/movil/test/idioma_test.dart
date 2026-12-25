import 'package:flutter_test/flutter_test.dart';
import 'package:ialabhome/idioma.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('español: todo igual', () async {
    await cargarIdioma('es');
    expect(tr('Todas apagadas'), 'Todas apagadas');
  });

  test('inglés: textos, plantillas y avisos de la casa', () async {
    await cargarIdioma('en');
    expect(tr('Todas apagadas'), 'All off');
    expect(tr('Buscando IALABHOME en 192.168.1.5…'), 'Looking for IALABHOME at 192.168.1.5…');
    expect(tr('Hay 3 cosas por mirar'), 'There are 3 things to look at');
    expect(tr('Encendido'), 'On');
    expect(tr('Algo mío que no está'), 'Algo mío que no está');
    expect(idiomaLocale, 'en_GB');
  });

  test('portugués de Brasil', () async {
    await cargarIdioma('pt');
    expect(tr('Todas apagadas'), 'Todas desligadas');
    expect(tr('Reintentar'), 'Tentar de novo');
    expect(idiomaLocale, 'pt_BR');
  });
}
