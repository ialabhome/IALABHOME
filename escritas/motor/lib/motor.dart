/// La puerta de entrada. **Esto es lo único que la app necesita conocer.**
///
/// Todo lo demás son piezas internas. Aquí se entra con una frase y se sale con
/// una automatización, su YAML y sus motivos:
///
/// ```dart
/// final motor = Motor(
///   estados: estadosDeHa,          // lo que devuelve /api/states
///   servicios: serviciosDeHa,      // /api/services            (opcional)
///   dispositivos: registroDeHa,    // websocket                (opcional)
///   diccionario: jsonDelIdioma,    // asset vocabulario/es.json
/// );
/// final r = motor.analizar('puerta abierta 20s, apaga aire salón');
/// print(r.yaml);
/// ```
///
/// NADA DE FICHEROS. Las herramientas de línea de comandos leen JSON del disco
/// porque es cómodo para probar, pero la app ya tiene esos datos en memoria y
/// no debe escribir nada para usarlos.
///
/// **El motor nunca ejecuta nada.** Devuelve lo que haría; quien decide si se
/// aplica es la app, y quien confirma es el usuario.
library;

import 'automatizacion.dart';
import 'dispositivos.dart';
import 'entidades.dart';
import 'servicios.dart';
import 'traza.dart';
import 'uso.dart';
import 'vocabulario.dart';
import 'yaml.dart';

export 'automatizacion.dart' show Automatizacion, Accion, Requisito, TipoAccion;
export 'entidades.dart' show Entidad, Instalacion, Coincidencia;
export 'traza.dart' show Traza, Fuente;
export 'yaml.dart' show Llamada;

/// Lo que sale de analizar una frase.
class Resultado {
  Resultado(this.automatizacion, this.yaml);

  final Automatizacion automatizacion;

  /// El YAML listo para pegar en Home Assistant, o los comentarios que
  /// explican por qué no se ha generado nada.
  final String yaml;

  /// ¿Hay algo que enseñar como automatización?
  bool get hayAlgo => automatizacion.avisos.isEmpty && !yaml.startsWith('#');

  /// Lo que no se ha entendido, en el idioma activo. Se enseña siempre: es la
  /// diferencia entre un motor que dice «no lo tienes» y uno que se inventa
  /// una entidad.
  List<String> get avisos => automatizacion.avisos;

  /// Lo que se ha entendido pero no se ha usado. NO tumba la automatizacion
  /// —para eso estan los avisos— pero tiene que verse: presentar como correcta
  /// una automatizacion a la que le falta algo que el usuario escribio es peor
  /// que preguntar. Ya sale en el resumen; esto es para quien quiera tratarlo
  /// aparte en la pantalla.
  List<String> get noUsados => automatizacion.noUsados;

  /// Avisos que NO tumban la automatizacion: se entiende y se genera, pero hay
  /// algo que el usuario tiene que saber —por ejemplo que el aparato no
  /// responde ahora mismo—. Ver [Automatizacion.notas].
  List<String> get notas => automatizacion.notas;

  /// Las llamadas a servicio de una ORDEN DIRECTA, listas para ejecutar.
  ///
  /// Vacio si la frase es una automatizacion: eso se guarda, no se ejecuta.
  List<Llamada> get llamadas =>
      esOrdenDirecta ? llamadasDe(automatizacion) : const [];

  /// Lo entendido en palabras, para preguntar «¿es correcto?» ANTES del YAML.
  String get resumen => resumenDe(automatizacion);

  /// Una orden que se ejecuta ya, no una automatización que se guarda.
  bool get esOrdenDirecta => automatizacion.esOrdenDirecta;

  @override
  String toString() => '$automatizacion\n\n$yaml';
}

class Motor {
  /// [estados] es lo que devuelve `/api/states`, tal cual.
  ///
  /// Los demás son opcionales y cada uno solo añade precisión:
  /// - [servicios] (`/api/services`): sin ellos no se pueden mandar avisos,
  ///   porque no se sabe si existe Telegram o cuál es el servicio de cada Echo.
  /// - [dispositivos] (websocket): sin ellos no hay mandos ni botones.
  /// - [usoEnAutomatizaciones] y [usoEnPaneles]: solo desempatan.
  /// - [diccionario]: el JSON del idioma. Sin él no se entiende nada, así que
  ///   si no se pasa se intenta leer del disco (modo herramienta).
  Motor({
    required List<Map<String, dynamic>> estados,
    List<Map<String, dynamic>>? servicios,
    Map<String, dynamic>? dispositivos,
    Map<String, int> usoEnAutomatizaciones = const {},
    Map<String, int> usoEnPaneles = const {},
    Map<String, List<String>> dashboardsDeEntidad = const {},
    Map<String, dynamic>? diccionario,
    String idioma = 'es',
  })  : _casa = Instalacion.desdeEstados(
          estados,
          uso: Uso.desdeMapas(usoEnAutomatizaciones, usoEnPaneles),
          dashboardsDeEntidad: dashboardsDeEntidad,
        ),
        _servicios =
            servicios == null ? Servicios(const {}) : Servicios.desdeLista(servicios),
        _aparatos = dispositivos == null
            ? Dispositivos.vacio()
            : Dispositivos.desdeJson(dispositivos) {
    if (diccionario != null) {
      Vocabulario.usar(Vocabulario.desdeJson(diccionario), idioma: idioma);
    } else {
      Vocabulario.idiomaActivo = idioma;
    }
  }

  final Instalacion _casa;
  final Servicios _servicios;
  final Dispositivos _aparatos;

  /// Cuántas entidades ve. Para que la app pueda decir «no hay entidades» en
  /// vez de fallar por dentro.
  int get entidades => _casa.entidades.length;

  /// Analiza la frase. Con [conTraza] deja preparado el informe de por qué
  /// eligió lo que eligió, que se recoge en [Motor.traza].
  ///
  /// La traza va APARTE del resultado a proposito: el usuario nunca la ve
  /// pegada a su respuesta —ese fue un fallo del motor viejo— y quien la pide
  /// es el panel de Debug, detras de su PIN.
  Resultado analizar(String frase, {bool conTraza = false}) {
    if (conTraza) {
      Traza.empezar(frase).idioma = Vocabulario.idiomaActivo;
    }
    final a = analizarFrase(frase, _casa, _servicios, _aparatos);
    final yaml = generarYaml(a);
    final t = Traza.activa;
    if (t != null) {
      t
        ..avisos = a.avisos
        ..yaml = yaml;
      // Lo que se dejo fuera va al informe: si el usuario manda el debug
      // porque «falta una condicion», ahi esta dicho cual y con sus palabras.
      for (final x in a.noUsados) {
        Traza.paso('NO USADO · «$x»');
      }
    }
    return Resultado(a, yaml);
  }

  /// El informe del ultimo [analizar] con `conTraza: true`, o `null`.
  static Traza? get traza => Traza.activa;

  /// Se apaga sola: mientras no haya traza, los enganches no cuestan nada.
  static void olvidarTraza() => Traza.apagar();

  /// ¿Es un «si»? ¿Y un «no»? Del diccionario del motor, no de otro sitio.
  bool esSi(String frase) => Vocabulario.cargar().esSi(frase);
  bool esNo(String frase) => Vocabulario.cargar().esNo(frase);

  /// Lo que hay de un tipo: «mis luces», «mis aires», «mis autos».
  ///
  /// Devuelve vacio si la frase no pide un listado. Es la tercera cosa que hace
  /// el motor, junto a la automatizacion y la orden directa.
  List<Entidad> listar(String frase) => _casa.listado(frase);

  /// Para la pantalla de depuración: por qué eligió esa entidad y no otra.
  List<Coincidencia> porQue(String texto) => _casa.buscar(texto);

  /// Como [porQue] pero buscando entre sensores y medidas, no entre aparatos
  /// accionables. Útil para mostrar los candidatos cuando el usuario pregunta
  /// por un valor («radiación solar») y el buscador no puede elegir uno.
  List<Coincidencia> porQueSituacion(String texto) =>
      _casa.buscar(texto, paraSituacion: true);
}
