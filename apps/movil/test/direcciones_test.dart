import 'package:flutter_test/flutter_test.dart';
import 'package:ialabhome/casa.dart';

void main() {
  test('la dirección se usa tal cual', () {
    expect(direccionesDe('https://micasa.midominio.es'), ['https://micasa.midominio.es']);
    expect(direccionesDe('micasa.midominio.es/'), ['https://micasa.midominio.es']);
    expect(direccionesDe('http://192.168.1.20:8123'), ['http://192.168.1.20:8123']);
    expect(direccionesDe('192.168.1.20'),
        ['http://192.168.1.20', 'http://192.168.1.20:8123', 'http://192.168.1.20:8124']);
    expect(direccionesDe('  '), <String>[]);
  });
}
