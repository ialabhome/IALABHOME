/// Las entidades de Home Assistant y cómo encontrarlas por su nombre.
///
/// Lo que decide el diseño son casas reales, no la teoría. Por ejemplo:
///
///   cover.persiana_salon        «persiana salón»
///   cover.cortina_salon         «Cortina Salón»
///   climate.aire_salon        «aire salón»
///   binary_sensor.puerta_contact          «puerta»
///   binary_sensor.golpe_puerta_contact    «golpe Puerta»
///   binary_sensor.puerta_garaje_contact   «puerta garaje»
///
/// Tres cosas se caen solas de esa lista:
///
/// 1. «persiana» y «cortina» comparten habitación.
///    Buscar `cover.*` con la habitación no basta: hay que mirar el tipo.
///
/// 2. Cuatro entidades contienen «puerta». Decir «la puerta» tiene que dar la
///    que se llama EXACTAMENTE «puerta», no «golpe Puerta». Por eso las
///    palabras que sobran en el nombre RESTAN: un nombre con dos palabras de
///    más no es lo que el usuario ha nombrado.
///
/// 3. «el aire del salón» tiene que dar UNO. Si se pierde «salón» por el
///    camino, «aire» encaja igual de bien con dos climatizadores y el motor
///    viejo encendía los dos.
library;

import 'dart:convert';
import 'dart:io';

import 'texto.dart';
import 'traza.dart';
import 'uso.dart';
import 'vocabulario.dart';

class Entidad {
  Entidad(this.id, this.nombre, this.estado, this.atributos)
      : dominio = id.contains('.') ? id.split('.').first : '',
        _nombreDoblado = doblarDuro(nombre),
        _idDoblado = doblarDuro(id.replaceAll('.', ' ').replaceAll('_', ' '));

  final String id;
  final String nombre;
  final String estado;
  final Map<String, dynamic> atributos;
  final String dominio;

  final String _nombreDoblado;
  final String _idDoblado;

  /// Palabras del nombre visible, sin artículos.
  late final List<String> palabrasNombre = palabras(nombre);

  /// `motion`, `occupancy`, `humidity`… Lo dice Home Assistant, no el nombre.
  String get clase => (atributos['device_class'] ?? '').toString();

  bool get disponible => estado != 'unavailable' && estado != 'unknown';

  @override
  String toString() => '$id «$nombre»';
}

/// Una coincidencia con sus motivos. Los motivos se enseñan: si el motor elige
/// mal, se ve POR QUÉ eligió mal, en vez de adivinarlo leyendo código.
class Coincidencia {
  Coincidencia(this.entidad, this.puntos, this.razones,
      {this.comunes = 0, this.cubre = 0, this.cubreNombre = 0});

  final Entidad entidad;
  final int puntos;
  final List<String> razones;

  /// De los [puntos], cuantos se los lleva IGUAL cualquier candidata que haya
  /// llegado hasta aqui. No distinguen a nadie: solo levantan a todo el mundo
  /// a la vez. [Instalacion.mejor] los descuenta antes de comparar.
  final int comunes;

  /// Cuantas de las palabras que dijo el usuario lleva esta entidad.
  final int cubre;

  /// De esas, cuantas estan en el NOMBRE VISIBLE, que es lo que el usuario ve
  /// escrito y por eso pesa distinto que lo que solo sale en el `entity_id`.
  final int cubreNombre;

  @override
  String toString() =>
      '${puntos.toString().padLeft(4)}  ${entidad.id.padRight(40)} '
      '«${entidad.nombre}»  [${razones.join(', ')}]';
}

/// Qué palabra es qué tipo de aparato.
///
/// Ya no vive aquí: está en `vocabulario/es.json`, porque **varía por país**
/// —estufa en España, calentador en Argentina— y tiene que poder ampliarse sin
/// tocar Dart. Aquí solo se consulta.
///
/// Sin esto no hay forma de acertar en una casa real: «las cuatro persianas»
/// encaja con las 4 `cover.persiana_*`, pero tambien con 12 `switch` de
/// calibracion y retroiluminacion. Contar cual sale mas veces da los
/// accesorios, porque los accesorios siempre son mas.
Map<String, String> get conceptoDominio => Vocabulario.cargar().conceptos;

/// ¿El usuario ha nombrado un tipo de aparato, o solo el sitio?
bool _diceAparato(Iterable<String> palabrasTexto) =>
    dominioDeConcepto(palabrasTexto) != null;

/// ¿El nombre de la entidad dice que es una luz?
bool _nombreDeLuz(Iterable<String> palabrasNombre) {
  final conceptos = Vocabulario.cargar().conceptos;
  for (final p in palabrasNombre) {
    if (_singulares(p).any((f) => conceptos[f] == 'light')) return true;
  }
  return false;
}

/// La `device_class` que sugieren las palabras de un texto.
String? _clasePedida(Iterable<String> palabrasTexto) {
  final clases = Vocabulario.cargar().clases;
  for (final p in palabrasTexto) {
    for (final f in _singulares(p)) {
      final c = clases[f];
      if (c != null) return c;
    }
  }
  return null;
}

/// El dominio que sugieren las palabras de un texto, si alguna lo sugiere.
String? dominioDeConcepto(Iterable<String> palabrasTexto) {
  for (final p in palabrasTexto) {
    for (final f in _singulares(p)) {
      final d = conceptoDominio[f];
      if (d != null) return d;
    }
  }
  return null;
}

class Instalacion {
  Instalacion(this.entidades, [Uso? uso, Map<String, List<String>>? enDashboards])
      : uso = uso ?? Uso.vacio(),
        dashboardsDeEntidad = enDashboards ?? const {};

  final List<Entidad> entidades;

  /// LO QUE LLEVA μS/cm MIDE TIERRA O AGUA, NO LA CASA.
  ///
  /// Regla suya (21-08-2026): «todo lo que lleva μS/cm es planta». El
  /// microsiemens por centimetro es conductividad electrica, y eso solo se
  /// mide metiendo la sonda EN algo: la tierra de una maceta, el agua de una
  /// piscina, la de un pozo. Nunca el aire de una habitacion.
  ///
  /// Por eso no se llama aqui «planta» a secas —el tiene piscina y pozo, y el
  /// dia que ponga una sonda de agua no es una maceta— pero la consecuencia es
  /// la misma: sus temperaturas, humedades e iluminancias son del medio en el
  /// que esta clavada, no de la casa, y no pueden competir cuando se pregunta
  /// por la casa. «Temperatura exterior» le sacaba «Geranio fuera
  /// Temperatura», que es la tierra de una maceta.
  ///
  /// La familia es el aparato entero: si un `sensor.plant_sensor_42e5_*` mide
  /// en μS/cm, sus hermanos con el mismo prefijo son la misma sonda.
  late final Set<String> _familiasDePlanta = () {
    final salida = <String>{};
    for (final e in entidades) {
      final unidad =
          (e.atributos['unit_of_measurement'] ?? '').toString().toLowerCase();
      // «μS/cm» y «uS/cm»: el micro se escribe de las dos formas segun quien
      // publique el sensor.
      if (!unidad.contains('s/cm')) continue;
      final i = e.id.lastIndexOf('_');
      if (i > 0) salida.add(e.id.substring(0, i + 1));
    }
    return salida;
  }();

  /// ¿Este aparato mide dentro de tierra o agua?
  bool esDeSonda(Entidad e) =>
      _familiasDePlanta.any((prefijo) => e.id.startsWith(prefijo));

  /// `entity_id` -> titulos de los dashboards donde sale.
  ///
  /// EL TITULO DE UN DASHBOARD ES UNA PALABRA DE SITIO QUE HA ESCRITO EL
  /// USUARIO. Idea suya: casa de dos plantas, un dashboard «planta abajo» y
  /// otro «planta arriba». Si dice «enciende aire planta arriba», el aire que
  /// sale en ese dashboard es el suyo, y no hace falta que nadie haya puesto
  /// areas en Home Assistant.
  ///
  /// Es la unica fuente donde el usuario AGRUPA sus aparatos con sus propias
  /// palabras. Las areas se quedan vacias en media instalacion; los dashboards
  /// los hace todo el mundo.
  final Map<String, List<String>> dashboardsDeEntidad;

  /// Lo que el usuario usa de verdad. Solo desempata.
  final Uso uso;

  /// Desde la lista de estados TAL COMO LA DEVUELVE `/api/states`.
  ///
  /// Es la puerta para la app: alli los estados ya estan en memoria y no hay
  /// ningun fichero que abrir.
  static Instalacion desdeEstados(List<Map<String, dynamic>> estados,
          {Uso? uso, Map<String, List<String>> dashboardsDeEntidad = const {}}) =>
      Instalacion([
        for (final e in estados)
          Entidad(
            (e['entity_id'] ?? '').toString(),
            ((e['attributes'] as Map?)?['friendly_name'] ?? e['entity_id'] ?? '')
                .toString(),
            (e['state'] ?? '').toString(),
            (e['attributes'] as Map?)?.cast<String, dynamic>() ?? const {},
          ),
      ], uso, dashboardsDeEntidad);

  static Instalacion desdeFichero(String ruta,
      {String? rutaUso, String? rutaPaneles}) {
    final crudo = jsonDecode(File(ruta).readAsStringSync()) as List<dynamic>;
    return Instalacion([
      for (final e in crudo.cast<Map<String, dynamic>>())
        Entidad(
          (e['entity_id'] ?? '').toString(),
          ((e['attributes'] as Map?)?['friendly_name'] ?? e['entity_id'] ?? '')
              .toString(),
          (e['state'] ?? '').toString(),
          (e['attributes'] as Map?)?.cast<String, dynamic>() ?? const {},
        ),
    ],
        rutaUso == null
            ? null
            : Uso.desdeFichero(rutaUso, rutaPaneles: rutaPaneles));
  }

  /// Busca las entidades que encajan con [texto], de mejor a peor.
  ///
  /// [dominios] limita la búsqueda cuando ya se sabe el tipo (un disparador de
  /// estado no puede ser un `script`). Vacío = todas.
  /// Los dominios que puede tocar cada verbo. Un sensor no se enciende y un
  /// mando a distancia no es «la luz del recibidor», aunque se llame «recibidor».
  ///
  /// Sale de las automatizaciones del propio usuario: «enciende recibidor»,
  /// «apaga salón», «enciende cocina». Dice la habitacion y espera que el
  /// motor sepa que se enciende ahi. Sin esto, «recibidor» ganaba `remote.recibidor`
  /// por llamarse exactamente asi.
  static const dominiosPorVerbo = <String, Set<String>>{
    'encender': {'light', 'switch', 'climate', 'fan', 'media_player',
                 'humidifier', 'siren', 'vacuum', 'input_boolean',
                 'water_heater', 'valve', 'lawn_mower',
                 'button', 'input_button', 'script', 'scene'},
    'apagar': {'light', 'switch', 'climate', 'fan', 'media_player',
               'humidifier', 'siren', 'vacuum', 'input_boolean',
               'water_heater', 'valve', 'lawn_mower'},
    // Los SCRIPTS valen para abrir y cerrar igual que para encender. El
    // usuario tiene «cortina salón abrir», «cortina salón bajar»,
    // «cierra ventanas por del sol»: para muchas cosas, lo que hay que llamar
    // es su script, no el aparato. Dejandolos fuera, «cierra ventanas por del
    // sol» no encontraba nada teniendo el script con ese nombre exacto.
    //
    // No hay riesgo de que le roben el sitio al aparato de verdad: un `cover`
    // llamado «Cortina Salón» encaja EXACTO y eso vale 100 puntos, mientras
    // que el script «cortina salón abrir» trae una palabra de mas.
    'abrir': {'cover', 'lock', 'valve', 'script', 'scene'},
    'cerrar': {'cover', 'lock', 'valve', 'script', 'scene'},
    'posicion': {'cover', 'climate', 'light', 'fan', 'number', 'input_number',
                 'select', 'input_select', 'script', 'scene'},
    // Pulsar: un boton no se enciende, se aprieta. Y un script se lanza.
    'pulsar': {'button', 'input_button', 'script', 'scene'},
  };

  /// Nunca son el objetivo de una orden, por mucho que el nombre encaje.
  static const dominiosNoAccionables = <String>{
    'sensor', 'binary_sensor', 'device_tracker', 'person', 'sun', 'zone',
    'update', 'weather', 'event',
  };

  List<Coincidencia> buscar(
    String texto, {
    Set<String> dominios = const {},
    String? verbo,
    bool paraSituacion = false,
    String? unidad,
  }) {
    final pedidas = palabras(texto);
    if (pedidas.isEmpty) return const [];

    final salida = <Coincidencia>[];
    // Segunda oportunidad: las que solo encajan por el `entity_id`. Se usan
    // SOLO si ninguna encaja por el nombre visible.
    //
    // Abajo el nombre es la verdad y el ID es historia (renombro tras cambiar
    // un rele). Arriba es al reves: nombra sus automatizaciones con las
    // palabras del ID —«extractor on», «led fuera pir on»— mientras el nombre
    // visible es «EXTRACTOR GARAJE». Las dos cosas pasan en casas
    // reales, asi que el ID no puede descartarse: solo ceder el paso.
    // La clase pedida no depende de la entidad: se calcula una vez. Antes se
    // hacia dentro del bucle, y ademas hacia falta aqui fuera para poder
    // aceptar candidatas que SOLO encajan por su clase.
    final claseQuerida = _clasePedida(pedidas) ??
        (unidad == null || unidad.isEmpty
            ? null
            : Vocabulario.cargar().unidadesClase[doblarDuro(unidad)]);
    final familiaQuerida = claseQuerida?.split('|') ?? const <String>[];

    // LO QUE SE PIDE, ¿LO SABE HACER ESE APARATO?
    //
    // REGLA: «el motor tiene que saber que un aire
    // lleva temperatura, velocidad de ventilador y modos frio, calor,
    // ventilador; un purificador, no».
    //
    // Con «enciende el aire salón en modo frio a 24 grados con ventilador
    // medio» la accion acababa en `switch.purificador_energia`: un interruptor
    // que no sabe de modos ni de grados. Los puntos solo miraban el NOMBRE, y
    // «aire» aparece en unos cuantos sitios.
    //
    // No hay que suponer nada: Home Assistant lo publica. Un climatizador trae
    // `hvac_modes`, `fan_modes`, `min_temp`/`max_temp`; el purificador trae
    // `friendly_name` y se acabo. Si la frase pide un modo o una velocidad, el
    // que no los tenga no puede ser.
    final voc = Vocabulario.cargar();
    final pideModo = pedidas.any(voc.modosClima.containsKey);
    final pideVelocidad = pedidas.any(voc.velocidades.containsKey);

    final porId = <Coincidencia>[];
    // Las que solo encajan por su `device_class`. Ver mas abajo.
    final porClase = <Coincidencia>[];
    for (final e in entidades) {
      if (dominios.isNotEmpty && !dominios.contains(e.dominio)) continue;
      // Una automatización no es un aparato: excluida siempre, o «...la puerta
      // esté cerrada...» acabaria en la automatizacion llamada «puerta
      // cerrada». Los SCRIPTS y las ESCENAS si son objetivo valido de una
      // accion —«lanza el script de la alarma»— pero nunca de un disparador.
      if (e.dominio == 'automation') continue;
      if ((e.dominio == 'script' || e.dominio == 'scene') &&
          (paraSituacion ||
              // SIN VERBO, SOLO SI SE LLAMA EXACTAMENTE ASI.
              //
              // «lavadora acabada» no hacia nada: es un script suyo con ese
              // nombre entero, pero la frase no lleva verbo y los scripts
              // estaban fuera. Y decirlo asi es lo normal: quien se monta un
              // script le pone de nombre lo que hace, y luego lo pide por su
              // nombre.
              //
              // Exigiendo el nombre COMPLETO no le puede robar el sitio a
              // ningun aparato: para que salga, el usuario tiene que haber
              // dicho todas y cada una de sus palabras.
              (verbo == null && !_mismasPalabras(pedidas, e.palabrasNombre)))) {
        continue;
      }

      final razones = <String>[];
      var puntos = 0;
      // Ver [Coincidencia.comunes].
      var comunes = 0;

      // Nombre exacto, pero comparando PALABRAS DE CONTENIDO, no el texto tal
      // cual. Comparando cadenas, «puerta» acertaba y «la puerta» se quedaba
      // ambigua; «aire salón» acertaba y «el aire del salón» —la forma en
      // que se habla de verdad— fallaba. El artículo y la preposición no
      // cambian de qué aparato se habla.
      if (_mismasPalabras(pedidas, e.palabrasNombre)) {
        puntos += 100;
        razones.add('nombre exacto');
      }

      // EL NOMBRE PESA MAS QUE EL ID. El usuario dice lo que VE.
      //
      // En una instalacion real acaba habiendo entidades con el nombre y el
      // `entity_id` cruzados: se cambia un rele, se renombra el aparato y el ID
      // se queda con el nombre de otro. Puntuando igual el nombre y el ID, una
      // palabra empataba con las dos y no habia forma de elegir.
      final enNombre = <String>[];
      final soloEnId = <String>[];
      // EL NOMBRE DEL DOMINIO NO ES UN NOMBRE.
      //
      // «sensor» sale en el `entity_id` de TODOS los `binary_sensor`, así que
      // contaba como prueba —floja, pero prueba— para cada uno de ellos. Con
      // eso, «cuando sensor movimientos on» dejaba de poder entrar por su
      // `device_class` —que es lo único que identifica un PIR llamado «pir
      // recibidor»— y acababa en «no encuentro ningún aparato» teniendo cinco
      // delante.
      final delDominio = e.dominio.split('_');
      for (final p in pedidas) {
        if (_contienePalabra(e._nombreDoblado, p)) {
          enNombre.add(p);
        } else if (!delDominio.contains(p) &&
            _contienePalabra(e._idDoblado, p)) {
          soloEnId.add(p);
        }
      }
      // SOLO POR CLASE, SIN NOMBRE.
      //
      // «si llueve, cierra las persianas» no nombra ningun aparato: nombra una
      // MEDIDA. Quien sabe que sensor la mide es Home Assistant, con su
      // `device_class`. Exigiendo que alguna palabra encajara con el nombre, la
      // frase se quedaba en «se lo que es llueve, pero no tienes ninguno»
      // teniendo ocho sensores de precipitacion delante.
      //
      // Puntua poco a proposito: cualquier aparato nombrado con todas las
      // letras tiene que ganarle.
      // SOLO AL BUSCAR UNA SITUACIÓN. Una `device_class` dice qué MIDE un
      // aparato, no qué se le puede mandar. Dejándola valer también para el
      // objetivo de una orden, «cuando sensor movimientos recibidor on, enciende
      // luz recibidor» encendía la luz DOS VECES: el disparador entraba además
      // como acción.
      final soloPorClase = paraSituacion &&
          enNombre.isEmpty &&
          soloEnId.isEmpty &&
          e.clase.isNotEmpty &&
          familiaQuerida.contains(e.clase);
      if (enNombre.isEmpty && soloEnId.isEmpty && !soloPorClase) continue;

      // UN VERBO SOLO NO IDENTIFICA UN APARATO.
      //
      // Aqui hay un script llamado literalmente «enciende tv». Con «enciende
      // manolo», «manolo» no encaja con nada y «enciende» encaja con ese
      // nombre: el motor devolvia `script.1700000000000` como si «manolo»
      // existiera. Es lo peor que puede hacer —inventarse un aparato— y ademas
      // silencioso, porque el YAML sale perfecto.
      //
      // Solo se descarta cuando la UNICA prueba es un verbo. «lanza enciende
      // tv» sigue funcionando: ahi tambien encaja «tv», que no es del idioma.
      final pruebas = [...enNombre, ...soloEnId];
      if (!soloPorClase && pruebas.every(_esPalabraDelIdioma)) continue;

      puntos += enNombre.length * 10 + soloEnId.length * 3;

      // La sonda de tierra o agua pierde salvo que se la nombre. Ver
      // [_familiasDePlanta]: el castigo es pequeno a proposito —doce puntos—
      // porque nombrarla vale mucho mas. «geranio terraza temperatura» sigue
      // ganando con sus dos palabras de nombre (20 puntos); «temperatura
      // exterior» ya no se la lleva por delante.
      if (esDeSonda(e)) {
        puntos -= 12;
        razones.add('mide en tierra o agua, no en la casa');
      }
      if (enNombre.isNotEmpty) {
        razones.add('${enNombre.length} de ${pedidas.length}: '
            '${enNombre.join('+')}');
      }
      if (soloEnId.isNotEmpty) {
        razones.add('solo en el id: ${soloEnId.join('+')}');
      }
      // Si el NOMBRE VISIBLE no dice ni una de las palabras, es una
      // coincidencia floja: el `entity_id` es interno y suele quedarse con un
      // nombre viejo tras un renombrado. Cuando los dos discrepan, el ID miente
      // y el nombre no: el usuario dice lo que VE.
      if (enNombre.isEmpty) {
        puntos -= 15;
        razones.add('el nombre visible no lo dice');
      }

      // Las palabras del NOMBRE que el usuario no ha dicho restan. Es lo que
      // separa «puerta» de «golpe Puerta»: las dos contienen «puerta»,
      // pero la segunda trae dos palabras que nadie pidió.
      // Solo cuenta lo que sobra si el usuario esta hablando por el NOMBRE. Si
      // encaja por el `entity_id`, las palabras del nombre visible son de otra
      // conversacion y no pueden restar: `fan.extractor` se llama «EXTRACTOR
      // GARAJE», y esas dos palabras no dicen nada sobre si «extractor»
      // es o no lo que se ha pedido.
      final sobranEnNombre = enNombre.isEmpty
          ? 0
          : e.palabrasNombre
              .where((p) => !pedidas.any((q) => _mismaPalabra(p, q)))
              .length;
      if (sobranEnNombre > 0) {
        puntos -= sobranEnNombre * 9;
        razones.add('-$sobranEnNombre sobra en el nombre');
      }

      // La CLASE que pide la frase. «movimiento oficina» no encaja con ningun
      // nombre —el PIR se llama «pir oficina»— pero si con su `device_class`.
      // Una palabra puede apuntar a VARIAS clases: para el usuario
      // «movimiento» y «presencia» son lo mismo, aunque Home Assistant
      // distinga `motion` de `occupancy`. Sus PIR son `occupancy`.
      // La UNIDAD del valor dice de que se habla. «25 grados» es temperatura
      // aunque la palabra «temperatura» no aparezca en la frase.
      if (claseQuerida != null) {
        final familia = familiaQuerida;
        if (familia.contains(e.clase)) {
          // SOLO SI LA CLASE ES LA UNICA PRUEBA. UN PUNTO QUE SE LES DA A
          // TODOS NO DESEMPATA: TAPA LO QUE SI DESEMPATABA.
          //
          // «viento mas de 90km» no se resolvia. `km` es clase `wind_speed` y
          // sus DOS sensores de viento la tienen, asi que los dos se llevaban
          // +40: «velocidad viento» 9 y «Max velocidad viento» 6 —una
          // diferencia clara— pasaban a 49 y 46, y [mejor] se quedaba sin
          // decidir. Escrito «mas de 90%» funcionaba, porque `%` no es de
          // ninguna clase y nadie cobraba.
          //
          // Quien encaja por su nombre no necesita el empujon; quien NO encaja
          // por el nombre si, porque sin puntos no llega a la lista. Y las de
          // clase equivocada siguen penalizadas abajo, que es donde la clase de
          // verdad sirve: descartar.
          if (enNombre.isEmpty && soloEnId.isEmpty) puntos += 40;
          razones.add('clase ${e.clase}');
        } else if (e.clase.isNotEmpty) {
          // Tiene clase y es OTRA: la bateria del PIR no es el PIR.
          puntos -= 20;
          razones.add('clase ${e.clase} != ${claseQuerida.split('|').first}');
        }
      }

      // Una actualizacion de firmware nunca es el aparato, aunque se llame
      // igual: el usuario tiene `update.pir_oficina` con el mismo nombre
      // visible que `binary_sensor.pir_oficina_occupancy`.
      if (e.dominio == 'update') {
        puntos -= 60;
        razones.add('es una actualizacion');
      }

      // El verbo dice de que tipo tiene que ser el aparato, y es una
      // condicion, no una preferencia: si el usuario dice «enciende», lo que
      // se encienda tiene que ser encendible.
      //
      // Sin esto, «enciende recibidor» daba `remote.recibidor` —un mando
      // Broadlink que se llama exactamente «recibidor»— en vez de la luz. La
      // coincidencia exacta de nombre valia 100 y ninguna penalizacion podia
      // con ella.
      if (verbo != null) {
        final buenos = dominiosPorVerbo[verbo] ?? const <String>{};
        if (buenos.isNotEmpty && !buenos.contains(e.dominio)) continue;
        // NO DISTINGUE A NADIE: quien no puede con el verbo ya se ha ido en la
        // linea de arriba. Se apunta aparte para no aplastar el margen.
        //
        // «pon el aire recibidor frio» no salia: «aire recibidor» valia 33 y «aire
        // salón» 25 —claro—, pero con +30 a los dos quedaba 63 contra 55 y
        // [mejor] ya no veia diferencia. Con «salón» si salia, porque ese lo
        // usa en 7 automatizaciones y le sacaba mas ventaja.
        puntos += 30;
        comunes += 30;
        razones.add('se puede $verbo');
      }

      // Con solo la habitacion —«enciende el salón»— se quiere la LUZ.
      //
      // No basta con preferir el dominio `light`: el usuario tiene sus luces
      // como `switch.luz_salón`, compitiendo con `switch.cortina_salón_
      // sube`, `_baja`, `_para` y tres `switch` de calibracion de la persiana.
      // Todos son `switch` y todos llevan «salón». Lo que los separa es que
      // uno se llama «luz».
      // OJO: solo cuando el usuario NO ha dicho de que aparato habla. Si dice
      // «apaga el aire», preferir un `switch` porque si hacia ganar a
      // `switch.circula_aire` sobre el climatizador. La preferencia por la luz
      // es para «apaga el salón», donde no se ha nombrado ningun aparato.
      // Hay aparatos que NO son la respuesta por defecto de una habitacion,
      // por mucho que se llamen como ella. En la casa de arriba, «garaje» es
      // el nombre de una sirena, de una camara y hasta de la zona: «enciende
      // el garaje» daba la SIRENA. Encender una sirena sin querer no es un
      // fallo cualquiera.
      if (verbo != null &&
          !_diceAparato(pedidas) &&
          const {'siren', 'lock', 'vacuum', 'lawn_mower'}.contains(e.dominio)) {
        puntos -= 60;
        razones.add('no se enciende ${e.dominio} sin nombrarlo');
      }

      if (verbo != null &&
          (verbo == 'encender' || verbo == 'apagar') &&
          !_diceAparato(pedidas)) {
        if (e.dominio == 'light') puntos += 25;
        if (e.dominio == 'switch') puntos += 15;
        if (_nombreDeLuz(e.palabrasNombre)) {
          puntos += 25;
          razones.add('es la luz del sitio');
        }
      }

      // LO CONTRARIO DE LO QUE HAS PEDIDO NO ES UN PARECIDO: ES OTRA COSA.
      //
      // «the outdoor humidity» se llevaba `sensor.indoor_humidity` con TRES
      // puntos, sin nadie compitiendo, porque la unica palabra que casaba era
      // «humidity» —el sensor de fuera de esta casa se llama «Humedad fuera»,
      // en español—. Elegir el de dentro cuando has dicho «fuera» no es
      // quedarse corto, es acertar al reves.
      for (final pedida in pedidas) {
        final contrario = voc.opuestos[pedida];
        if (contrario == null) continue;
        if (e.palabrasNombre.contains(contrario) ||
            palabras(e.id.replaceAll(RegExp(r'[._]'), ' ')).contains(contrario)) {
          puntos -= 80;
          razones.add('dice $pedida y esto es $contrario');
        }
      }

      // Ver la nota de arriba: lo que se pide tiene que saber hacerlo.
      if (pideModo || pideVelocidad) {
        final sabeModos = (e.atributos['hvac_modes'] as List?)?.isNotEmpty ?? false;
        final sabeVelocidades =
            (e.atributos['fan_modes'] as List?)?.isNotEmpty ??
                ((e.atributos['preset_modes'] as List?)?.isNotEmpty ??
                    e.atributos.containsKey('percentage'));
        final sabe = (pideModo && sabeModos) || (pideVelocidad && sabeVelocidades);
        final noSabe = (pideModo && !sabeModos) && (pideVelocidad && !sabeVelocidades) ||
            (pideModo && !pideVelocidad && !sabeModos) ||
            (pideVelocidad && !pideModo && !sabeVelocidades);
        if (sabe) {
          puntos += 40;
          razones.add('acepta lo que se le pide');
        } else if (noSabe && verbo != null) {
          puntos -= 60;
          razones.add('no sabe de ${pideModo ? 'modos' : 'velocidades'}');
        }
      }

      // No disponible: actuar sobre ella falla siempre. Pesa mas que un
      // parecido de nombre — si hay una hermana viva, es esa.
      if (!e.disponible) {
        puntos -= 30;
        razones.add('no disponible');
      }

      // Un DISPARADOR o una CONDICION se leen de algo que mide; una accion se
      // hace sobre algo que se controla. «solar radiation mas de 600» empataba
      // entre `sensor.solar_radiation_mqtt` —la medida— e
      // `input_number.solar_radiation_max` —el ajuste donde el usuario escribe
      // el limite—. Comparar contra la perilla en vez de contra la medida da
      // una automatizacion que se compara consigo misma.
      if (paraSituacion) {
        if (e.dominio == 'sensor' || e.dominio == 'binary_sensor') {
          puntos += 20;
          razones.add('mide');
        } else if (const {'input_number', 'number', 'input_select', 'select',
            'input_boolean', 'input_text'}.contains(e.dominio)) {
          puntos -= 20;
          razones.add('es un ajuste, no una medida');
        } else if (const {'camera', 'remote', 'button', 'input_button',
            'script', 'scene', 'update', 'notify'}.contains(e.dominio)) {
          // NO PUBLICAN UN ESTADO QUE SE PUEDA ESPERAR.
          //
          // El usuario tiene una camara llamada «invitados» y un mando llamado
          // «salón». Con «invitados 8s» y «salón 8s» ganaban por nombre
          // exacto, y una camara que pone `recording` no es algo que lleve
          // ocho segundos encendido: sus automatizaciones usan el contacto de
          // la puerta. Un mando emite eventos, no estados.
          puntos -= 45;
          razones.add('no publica un estado que esperar');
        }
      }

      // EL DASHBOARD COMO SITIO. Si la frase dice palabras del titulo de un
      // dashboard —«planta arriba»— las entidades que salen ahi ganan, y las
      // que salen SOLO en otro pierden. Es lo mismo que decir la habitacion,
      // pero con las palabras que el usuario escribio al montar sus paneles.
      final suyos = dashboardsDeEntidad[e.id] ?? const <String>[];
      if (dashboardsDeEntidad.isNotEmpty && pedidas.isNotEmpty) {
        var encaja = false;
        var otroEncaja = false;
        for (final titulo in suyos) {
          if (palabras(titulo).any((t) => pedidas.any((q) => _mismaPalabra(t, q)))) {
            encaja = true;
          }
        }
        if (!encaja) {
          for (final lista in dashboardsDeEntidad.values) {
            for (final titulo in lista) {
              if (palabras(titulo)
                  .any((t) => pedidas.any((q) => _mismaPalabra(t, q)))) {
                otroEncaja = true;
                break;
              }
            }
            if (otroEncaja) break;
          }
        }
        if (encaja) {
          puntos += 35;
          razones.add('sale en tu dashboard');
        } else if (otroEncaja && suyos.isNotEmpty) {
          puntos -= 25;
          razones.add('sale en otro dashboard');
        }
      }

      // Desempate por uso real. Va el ultimo y suma poco: nunca puede ganarle
      // a una entidad que el usuario haya nombrado con todas las letras.
      final porUso = uso.puntosDe(e.id);
      if (porUso > 0) {
        puntos += porUso;
        razones.add(uso.motivoDe(e.id) ?? 'la usas');
      }

      final c = Coincidencia(e, puntos, razones,
          comunes: comunes,
          cubre: enNombre.length + soloEnId.length,
          cubreNombre: enNombre.length);
      // LA CLASE NO ES UNA PISTA DÉBIL: LA DICE HOME ASSISTANT. PERO SI EL
      // NOMBRE HABLA, MANDA EL NOMBRE.
      //
      // Van a un monton aparte, que se mira cuando NADIE encaja por nombre.
      // Antes entraban en el mismo monton, y con «viento mas de 90km» el +40
      // de la clase se llevaba `sensor.wind_gust` —que ni se llama «viento»,
      // solo es `wind_speed`— por delante de «velocidad viento», que se llama
      // exactamente asi.
      //
      // No es el reparto de reserva del `entity_id`: aquel resta 15 y este no
      // resta nada, porque una clase que dice Home Assistant vale mas que unas
      // letras sueltas en un ID. Con «cuando sensores movimientos on» los nueve
      // PIR siguen saliendo: ninguna otra encaja por nombre.
      if (soloPorClase) {
        if (puntos > 0) porClase.add(c);
      } else if (enNombre.isEmpty) {
        // +15 para deshacer la penalizacion: en el reparto de reserva todas
        // parten de lo mismo.
        if (puntos + 15 > 0) {
          porId.add(Coincidencia(e, puntos + 15, razones,
              comunes: comunes,
              cubre: enNombre.length + soloEnId.length,
              cubreNombre: enNombre.length));
        }
      } else if (puntos > 0) {
        salida.add(c);
      }
    }

    if (salida.isEmpty) {
      if (porClase.isNotEmpty) {
        porClase.sort((a, b) => b.puntos.compareTo(a.puntos));
        Traza.buscada(texto, porClase);
        return porClase;
      }
      porId.sort((a, b) => b.puntos.compareTo(a.puntos));
      Traza.buscada(texto, porId);
      return porId;
    }
    salida.sort((a, b) => b.puntos.compareTo(a.puntos));
    // Las razones ya estaban calculadas y no las veia nadie. Apagada la traza,
    // esto es comparar un puntero contra null.
    Traza.buscada(texto, salida);
    return salida;
  }

  /// «todas las persianas MENOS la del salón».
  ///
  /// La exclusion es una resta sobre el grupo, y solo se aplica si de verdad
  /// quita algo: si «menos» no señala a ninguna de las encontradas, es que no
  /// era una exclusion —«Apaga aire 7:30 MENOS carga SBU» lleva «menos» dentro
  /// de un nombre— y el grupo se deja intacto.
  static RegExp get _exclusion => RegExp(
        r'\b(?:' +
            patronDe(Vocabulario.cargar().exclusion.keys) +
            r')\s+(.+)$',
        caseSensitive: false,
      );

  /// «MENOS UN MINUTO» NO ES «TODAS MENOS».
  ///
  /// CASO REAL: «la puerta está abierta menos un minuto» —dictado por
  /// voz— cogía las cuatro persianas: «menos» se leía como «todas menos…» y la
  /// puerta salía del grupo. Si detrás de «menos» viene un número, una
  /// cantidad o una unidad (tiempo, grados), es una comparación, no una resta.
  static bool _esExclusion(RegExpMatch m) {
    final resto = m.group(1)!.trim().split(RegExp(r'\s+'));
    final voc = Vocabulario.cargar();
    bool esCantidad(String w) =>
        RegExp(r'^\d').hasMatch(w) ||
        voc.numeros.containsKey(w) ||
        voc.unidades.containsKey(w) ||
        voc.tiempo.containsKey(w);
    final primeras = resto.take(3).toList();
    if (primeras.isEmpty) return false;
    // «menos de 10», «menos un minuto», «menos 5 grados», «menos una hora».
    return !primeras.any(esCantidad);
  }

  static String _sinExclusion(String texto) {
    final m = _exclusion.firstMatch(doblarDuro(texto));
    if (m == null || !_esExclusion(m)) return texto;
    return texto.replaceAll(_exclusion, ' ');
  }

  List<Entidad> _quitarExcluidas(String texto, List<Entidad> grupo) {
    final m = _exclusion.firstMatch(doblarDuro(texto));
    if (m != null && !_esExclusion(m)) return grupo;
    if (m == null || grupo.length < 2) return grupo;
    final fuera = palabras(m.group(1)!);
    if (fuera.isEmpty) return grupo;
    final quedan = grupo
        .where((e) => !fuera
            .every((f) => _contienePalabra(doblarDuro('${e.nombre} ${e.id}'), f)))
        .toList();
    // Si no quita nada, o lo quita todo, no era una exclusion.
    if (quedan.length == grupo.length || quedan.isEmpty) return grupo;
    return quedan;
  }

  /// Todas las de un grupo: «persianas» → las cuatro persianas.
  ///
  /// El plural es una categoría, no un aparato. «Cuando las cuatro persianas
  /// estén cerradas» no habla de ninguna en concreto: habla de las que hay.
  /// Se busca por el singular y se devuelven todas las del mismo dominio.
  /// Lo que hay de un tipo, para ENSEÑARLO: «mis luces», «mis aires».
  ///
  /// No es una automatizacion ni una orden: es una pregunta. Se devuelve el
  /// grupo entero, y si no hay grupo, lo que encaje por nombre. Las
  /// automatizaciones SI cuentan aqui —«mis autos»—, al reves que en todo lo
  /// demas: preguntar por ellas es legitimo, dispararlas por error no.
  /// El script o la escena que se llama EXACTAMENTE asi, si lo hay.
  ///
  /// Pedirlo por su nombre entero es una orden de lanzarlo: «lavadora
  /// acabada», «cortinas sube». No vale el parecido —con una palabra suelta se
  /// le quitaria el sitio a un aparato de verdad—, solo el nombre completo.
  Entidad? guionLlamado(String texto) {
    final pedidas = palabras(texto);
    if (pedidas.isEmpty) return null;
    for (final e in entidades) {
      if (e.dominio != 'script' && e.dominio != 'scene') continue;
      if (_mismasPalabras(pedidas, e.palabrasNombre)) return e;
    }
    return null;
  }

  /// ¿Esta entidad sale en alguna tarjeta de algun dashboard suyo?
  ///
  /// Ver el porque en [grupo]. Las automatizaciones quedan exentas —no van en
  /// tarjetas— y sin paneles leidos no se filtra nada.
  bool enTarjeta(Entidad e) =>
      uso.paneles.isEmpty ||
      e.dominio == 'automation' ||
      (uso.paneles[e.id] ?? 0) > 0;

  List<Entidad> listado(String texto) {
    final g = grupo(texto, conAutomatizaciones: true);
    if (g.isNotEmpty) return g;

    // POR TIPO, CUANDO LA PALABRA NO ESTA EN NINGUN NOMBRE.
    //
    // «mis autos» no encuentra nada por nombre: sus automatizaciones se llaman
    // «puerta cerrada», «fuga agua cocina»… Ninguna lleva la palabra «auto».
    // Ahi la palabra dice el TIPO, y el tipo lo sabe el diccionario.
    final pedidas = palabras(texto);
    final tipo = dominioDeConcepto(pedidas);
    if (tipo != null && pideVarios(texto)) {
      final delTipo =
          entidades.where((e) => e.dominio == tipo && enTarjeta(e)).toList();
      if (delTipo.length > 1) return delTipo;
    }
    // UN APARATO CONCRETO NO ES UN LISTADO.
    //
    // «luz salón» devolvia 15 entidades (aire, temperatura…). Y era esto: lo de abajo devuelve TODO lo que se
    // parece, que para «mis luces» esta bien y para «luz salón» es una
    // barbaridad. Si no se piden varios, esto no es un listado: que lo
    // resuelva [mejor], que sabe elegir uno.
    if (!pideVarios(texto)) return const [];

    final sueltas = buscar(texto)
        .where((c) => c.puntos > 0 && enTarjeta(c.entidad))
        .toList();
    if (sueltas.isEmpty) return const [];
    // Solo las que estan cerca de la mejor: el resto es ruido.
    final tope = sueltas.first.puntos;
    return sueltas
        .where((c) => c.puntos >= tope - 10)
        .map((c) => c.entidad)
        .toList();
  }

  List<Entidad> grupo(String texto,
      {Set<String> dominios = const {}, bool conAutomatizaciones = false}) {
    // La parte de la exclusion se quita ANTES de formar el grupo. Si no,
    // «todas las persianas menos la del salón» exigiria que el nombre
    // llevara «salón» y devolveria justo la que hay que quitar.
    final base = _sinExclusion(texto);
    final pedidas = palabras(base);
    if (pedidas.isEmpty) return const [];
    if (!pideVarios(base)) return const [];

    // UN GRUPO SALE DE TUS TARJETAS. NADA MAS.
    //
    // La regla entera: solo cuenta lo que esta en las tarjetas del panel.
    //
    // «Mis aires» sacaba tres porque `climate.aire_garaje` sigue en el
    // registro —marcado `restored`, sin integracion que lo de— y por nombre
    // encaja igual de bien que los otros dos. Y no es un caso suelto: abajo
    // 764 entidades y 130 en tarjetas; arriba, 62 restos con nombre repetido
    // acabado en `_2`. Preguntar «mis luces» sobre las 764 es preguntar por
    // el inventario de Home Assistant; preguntarlo sobre las 130 es preguntar
    // por SU casa, que es lo que ha preguntado.
    //
    // Las AUTOMATIZACIONES no van en tarjetas —solo 35 de sus 73 salen en
    // alguna— y «mis autos» tiene que darlas todas: quedan exentas.
    //
    // Y si no hay paneles leidos, no se filtra nada: sin el dato es mejor de
    // mas que de menos.


    // Las palabras tal cual. No hay que singularizarlas aqui: tanto
    // `_contienePalabra` como `_mismaPalabra` ya prueban singular y plural por
    // los dos lados. Metiendo aqui todas las formas, el `every` de abajo exigia
    // que el nombre llevara «aires» Y «aire» Y «air» a la vez, y no habia grupo.
    final raices = pedidas;

    // ¿Alguna entidad lleva TODAS las palabras en su nombre? Si la hay, el
    // grupo se forma por nombre y la clase no pinta nada.
    final hayPorNombre = entidades.any((e) =>
        raices.every((r) => _contienePalabra(e._nombreDoblado, r)));

    final encontradas = <Entidad>[];
    for (final e in entidades) {
      if (!enTarjeta(e)) continue;
      if (dominios.isNotEmpty && !dominios.contains(e.dominio)) continue;
      if (!conAutomatizaciones &&
          (e.dominio == 'automation' ||
              e.dominio == 'script' ||
              e.dominio == 'scene')) {
        continue;
      }
      // TAMBIÉN POR CLASE, QUE ES LO QUE HACE UN GRUPO DE VERDAD.
      //
      // «mis sensores de movimiento» o «sensores movimientos on» son cinco PIR
      // que se llaman «pir recibidor», «pir cocina»… Ninguno lleva la palabra
      // «movimiento» en el nombre: quien sabe que lo son es Home Assistant, con
      // su `device_class`. Exigiendo el nombre, el motor preguntaba «¿cuál?»
      // ante un plural que ya decía CUÁLES: todos.
      // …PERO SOLO SI NADIE ENCAJA POR NOMBRE.
      //
      // «cierra ventanas por del sol» es un script suyo que se llama
      // exactamente asi. El grupo por clase se llevaba los cuatro contactos
      // —son `window`— y le robaba el sitio al script con el nombre entero.
      //
      // Un grupo por clase es prueba de que HA sabe que esos aparatos miden
      // eso; un nombre que encaja es el usuario diciendo cual quiere. Gana el
      // usuario.
      final claseGrupo = hayPorNombre ? null : _clasePedida(pedidas);
      if (claseGrupo != null &&
          e.clase.isNotEmpty &&
          claseGrupo.split('|').contains(e.clase)) {
        encontradas.add(e);
        continue;
      }
      if (raices.every((r) => _contienePalabra(e._nombreDoblado, r))) {
        encontradas.add(e);
      }
    }

    // SI EL NOMBRE NO DA GRUPO, EL `entity_id` TAMBIEN CUENTA.
    //
    // «enciende las luces del salón» no encendia nada: sus dos luces de ahi
    // se llaman «luz mesa» y «luz sofa», y la palabra «salón» solo esta en
    // `switch.salon_l1` y `switch.salon_l2`. Buscando solo por el nombre
    // visible no hay grupo, y de uno en uno «salón» son diez aparatos.
    //
    // Cede el paso, como en [buscar]: solo se mira cuando por el nombre no ha
    // salido NADA. El nombre es lo que el usuario ve; el ID, lo que dejo
    // escrito cuando lo instalo.
    //
    // Con «no han salido dos» rompia arriba: «enciende las luces del garaje»
    // encuentra por nombre su «luz garaje» —una sola, asi que no es grupo— y
    // el repaso por ID le añadia los accesorios `select.luz_garaje_power_
    // outage_memory`. Una es una: que lo resuelva quien resuelve una.
    if (encontradas.isEmpty) {
      for (final e in entidades) {
        if (!enTarjeta(e)) continue;
        if (dominios.isNotEmpty && !dominios.contains(e.dominio)) continue;
        if (!conAutomatizaciones &&
            (e.dominio == 'automation' ||
                e.dominio == 'script' ||
                e.dominio == 'scene')) {
          continue;
        }
        if (raices.every((r) =>
            _contienePalabra(e._nombreDoblado, r) ||
            _contienePalabra(e._idDoblado, r))) {
          encontradas.add(e);
        }
      }
    }
    // LAS SONDAS DE TIERRA O AGUA NO SON «MIS TEMPERATURAS».
    //
    // Ver [_familiasDePlanta]. «Mis temperaturas» le sacaba las macetas
    // mezcladas con la casa. Una maceta solo entra en el grupo si la nombra:
    // basta con que diga alguna palabra suya que no sea la de la medida
    // —«geranio», «rosal», «maceta»—, y entonces se respeta.
    if (encontradas.length > 1) {
      final nombradas = encontradas.where((e) {
        if (!esDeSonda(e)) return true;
        final suyas = palabras(e._nombreDoblado)
            .where((p) => _clasePedida([p]) == null)
            .toSet();
        return suyas.any((p) => raices.any((r) => _mismaPalabra(p, r)));
      }).toList();
      // Si al quitarlas no queda nada, es que la pregunta era de las macetas:
      // se deja el grupo como estaba.
      if (nombradas.length >= 2) {
        encontradas
          ..clear()
          ..addAll(nombradas);
      }
    }

    if (encontradas.length < 2) return const [];

    // LOS APARATOS DEL MISMO TIPO SE LLAMAN IGUAL.
    //
    // Un grupo formado por CLASE puede juntar cosas que no van juntas: aquí
    // «sensores movimientos» daba 9, cinco PIR de la casa —«pir invitados», «pir
    // cocina»…— y cuatro de una tablet con AppDaemon que el usuario no
    // considera suyos.
    //
    // En una casa, los de un mismo tipo comparten la primera palabra del
    // nombre. Se toma la familia más numerosa; si no hay familias claras, se
    // deja el grupo como estaba.
    if (_clasePedida(pedidas) != null && encontradas.length > 2) {
      final familias = <String, List<Entidad>>{};
      for (final e in encontradas) {
        final primera = e.nombre.trim().split(RegExp(r'\s+')).first.toLowerCase();
        familias.putIfAbsent(primera, () => []).add(e);
      }
      if (familias.length > 1) {
        final mayor = familias.values.reduce((a, b) => b.length > a.length ? b : a);
        if (mayor.length >= 2) {
          encontradas
            ..clear()
            ..addAll(mayor);
        }
      }
    }

    // Y DE UNA SOLA TARJETA, CUANDO LAS TARJETAS LOS SEPARAN.
    //
    // Ejemplo: cinco sensores estan en la tarjeta de temperaturas y
    // «Temperatura fuera» en la del tiempo. Por nombre son los seis igual de
    // validos; lo que los separa es en que tarjeta estan.
    //
    // Se queda el sitio donde vive la mayoria, igual que arriba con las
    // familias. Solo si de verdad separa: si todos estan en el mismo sitio, o
    // si no hay paneles leidos, no toca nada.
    if (encontradas.length > 2 && dashboardsDeEntidad.isNotEmpty) {
      final porSitio = <String, List<Entidad>>{};
      for (final e in encontradas) {
        for (final sitio in dashboardsDeEntidad[e.id] ?? const <String>[]) {
          porSitio.putIfAbsent(sitio, () => []).add(e);
        }
      }
      if (porSitio.length > 1) {
        final mayor =
            porSitio.values.reduce((a, b) => b.length > a.length ? b : a);
        // LA TARJETA DECIDE. SIN PORCENTAJES.
        //
        // El motor debe saber leer las tarjetas. Aqui habia un umbral —«solo si se cae una minoria»— y eso
        // era yo dudando del dato en vez de leerlo. El usuario ya ha separado
        // sus aparatos en tarjetas (cinco temperaturas en una y «Temperatura
        // fuera» en la del tiempo). La tarjeta donde
        // vive la mayoria es la que ha pedido.
        if (mayor.length >= 2 && mayor.length < encontradas.length) {
          encontradas
            ..clear()
            ..addAll(mayor);
        }
      }
    }

    // Un grupo tiene que ser de un solo tipo. «persianas» no puede mezclar el
    // `cover` que se mueve con el `switch` que lo calibra.
    final porDominio = <String, List<Entidad>>{};
    for (final e in encontradas) {
      porDominio.putIfAbsent(e.dominio, () => []).add(e);
    }

    // Si la palabra dice de qué tipo es —persiana es `cover`—, manda eso.
    final sugerido = dominioDeConcepto(pedidas);
    if (sugerido != null && (porDominio[sugerido]?.length ?? 0) >= 2) {
      return _quitarExcluidas(texto, porDominio[sugerido]!);
    }

    // SI DICES DE QUE TIPO ES, EL GRUPO TIENE QUE SER DE ESE TIPO.
    //
    // Es la misma regla que ya cumple [mejor] para una sola entidad, y faltaba
    // aqui. Arriba, «enciende las luces del garaje» acababa en dos
    // `select.luz_garaje_power_outage_memory`: su luz de verdad es UNA
    // —`switch.luz_garaje`— y un grupo necesita dos, asi que los accesorios,
    // que van de a pares, se quedaban el sitio. Encender un ajuste de memoria
    // de apagon en vez de la luz no se parece en nada a lo que se pidio.
    //
    // Con tipo dicho y sin dos de ese tipo, no hay grupo: que lo resuelva
    // [mejor], que sabe elegir una.
    final compatibles = sugerido == null
        ? null
        : porDominio.keys.where((d) => _compatible(d, sugerido)).toSet();
    if (compatibles != null &&
        !compatibles.any((d) => (porDominio[d]?.length ?? 0) >= 2)) {
      return const [];
    }

    // Sin concepto conocido, gana el que menos palabras de más traiga: el
    // aparato se llama «persiana invitados»; sus accesorios, «persiana invitados
    // Calibration». Contar cuál sale más veces daría los accesorios.
    var mejorDominio = <Entidad>[];
    var mejorSobra = 1 << 30;
    for (final lista in porDominio.values) {
      if (lista.length < 2) continue;
      if (compatibles != null && !compatibles.contains(lista.first.dominio)) {
        continue;
      }
      final sobra = lista
              .map((e) => e.palabrasNombre
                  .where((p) => !raices.any((r) => _mismaPalabra(p, r)))
                  .length)
              .reduce((a, b) => a + b) ~/
          lista.length;
      if (sobra < mejorSobra) {
        mejorSobra = sobra;
        mejorDominio = lista;
      }
    }
    return _quitarExcluidas(texto, mejorDominio);
  }

  /// La mejor, pero solo si gana con holgura.
  ///
  /// Si la segunda va pegada, no hay ganadora: eso es una ambigüedad de verdad
  /// y hay que preguntar, no elegir a cara o cruz. Elegir a ciegas es como
  /// «sonos cocina» acababa en un Echo.
  Coincidencia? mejor(String texto,
      {Set<String> dominios = const {},
      String? verbo,
      bool paraSituacion = false,
      String? unidad}) {
    final c = buscar(texto,
        dominios: dominios,
        verbo: verbo,
        paraSituacion: paraSituacion,
        unidad: unidad);
    if (c.isEmpty) return null;
    if (c.length == 1) return c.first;
    // Margen ABSOLUTO o RELATIVO. Solo el absoluto no vale: «viento» daba 9 a
    // «velocidad viento» y 6 a «Max velocidad viento» —el primero es
    // claramente mejor— y se quedaba sin decidir por tres puntos. Con
    // puntuaciones bajas lo que cuenta es la proporcion.
    // Fuera lo que se han llevado los dos por igual: no dice nada de cual es.
    final suelo = c[0].comunes < c[1].comunes ? c[0].comunes : c[1].comunes;
    final primera = c[0].puntos - suelo;
    final segunda = c[1].puntos - suelo;
    // LA QUE RECOGE MAS DE LO QUE HAS DICHO NO ESTA EMPATADA CON NADIE.
    //
    // «la temperatura de la nevera de arriba»: la suya
    // —`sensor.nevera_arriba_temperature`— recoge las tres palabras, la otra
    // nevera solo dos. Pero «arriba» no esta en su nombre visible, que es
    // «TEMPERATURA NEVERA», sino en el `entity_id`, y eso vale 3 puntos en vez
    // de 10: quedaba 31 contra 25 y dentro de una CONDICION, con el +20 de
    // «mide» encima de las dos, 51 contra 45. El margen relativo ya no veia
    // diferencia y preguntaba «di cual: TEMPERATURA NEVERA, nevera
    // Temperatura» —dos nombres entre los que no se puede elegir—, mientras
    // que la humedad de esa misma nevera si salia, solo porque su nombre
    // visible SI dice «Nevera arriba».
    //
    // Cubrir mas palabras no se puede diluir: o recoge lo que has dicho o no.
    // Cuando empatan en cobertura —«radiacion solar» contra cuatro sensores
    // que llevan «solar»— esto no opina y se sigue preguntando.
    final gana = c[0].cubre > c[1].cubre ||
        primera >= segunda + 10 ||
        primera >= (segunda * 1.25).round();
    if (!gana) return null;

    // LA QUE SE LLAMA COMO LO QUE HAS PEDIDO, AUNQUE ESTE APAGADA.
    //
    // «pon el aire garaje frio» encendia el aire del SALÓN: el del
    // garaje esta `unavailable` y el castigo por eso —30— se lo llevaba por
    // delante, dejando ganar a otro que solo comparte la palabra «aire».
    //
    // El castigo esta bien cuando las dos se llaman igual: entre dos gemelas,
    // la viva. No cuando la otra se llama distinto. Encender el aparato
    // equivocado es peor que no hacer nada: de esto se entera cuando ya esta
    // hecho.
    if (c.any((x) => x.cubre > c.first.cubre && !x.entidad.disponible)) {
      return null;
    }

    // SI DICES DE QUE TIPO ES, TIENE QUE SER DE ESE TIPO.
    //
    // «radiador invitados» daba `camera.security_camera_2`, que se llama
    // «invitados»: encajaba por la habitacion e ignoraba por completo el aparato.
    // «radiador» es un `climate` en el diccionario, y una camara no lo es.
    //
    // Antes probe a exigir que el ganador cubriera dos palabras. Funcionaba
    // para este caso pero convertia siete frases de cada casa en «no
    // reconozco» cuando antes decian «entiendo el disparador»: demasiado bruto.
    // Esto mira lo que de verdad estaba mal.
    // …SALVO QUE EL NOMBRE LO DIGA ENTERO.
    //
    // La frase: «enciende el extractor del garaje». «Aire» esta en
    // el diccionario como `climate`, asi que esta regla daba por hecho que
    // pedia un climatizador y descartaba `fan.extractor` —que es un `fan`—
    // aunque se llama literalmente «EXTRACTOR GARAJE» y ganaba 130 a
    // 33. El caso para el que se escribio la regla es otro: «radiador invitados»
    // daba una camara llamada «invitados», que solo coincidia en la habitacion.
    //
    // La diferencia es esa: si el nombre visible lleva TODAS las palabras que
    // has dicho —la del tipo incluida—, el nombre sabe mas que lo que supone
    // el diccionario. Si solo lleva algunas, manda el tipo.
    final tipoPedido = dominioDeConcepto(palabras(texto));
    final loDiceElNombre = c.first.cubreNombre >= palabras(texto).length;
    if (tipoPedido != null &&
        !loDiceElNombre &&
        c.first.entidad.dominio != tipoPedido &&
        !_compatible(c.first.entidad.dominio, tipoPedido)) {
      return null;
    }
    return c.first;
  }
}

/// Dominios que valen por otro: un `switch` puede ser la luz —el usuario tiene
/// sus luces como `switch.luz_*`— y un `binary_sensor` puede informar del
/// estado de una persiana.
bool _compatible(String dominio, String pedido) {
  const equivalentes = <String, Set<String>>{
    'light': {'switch', 'light'},
    'switch': {'switch', 'light', 'input_boolean'},
    'cover': {'cover', 'binary_sensor', 'switch'},
    'climate': {'climate', 'switch'},
    'fan': {'fan', 'switch'},
    'media_player': {'media_player'},
    'lock': {'lock', 'switch'},
    'camera': {'camera'},
    'siren': {'siren', 'switch'},
    'vacuum': {'vacuum'},
    'humidifier': {'humidifier', 'switch'},
  };
  return equivalentes[pedido]?.contains(dominio) ?? true;
}

/// Singular tosco del español. No hace falta más: solo sirve para reconocer
/// que «persianas» habla de las «persiana».
/// Las formas singulares posibles de una palabra, ella incluida.
///
/// DESDE EL PLURAL NO SE PUEDE SABER CUAL ES. En español la palabra acabada en
/// vocal hace el plural con `s` —«aire» → «aires»— y la acabada en consonante
/// con `es` —«sensor» → «sensores»—. Vistas solo en plural, «aires» y
/// «sensores» son indistinguibles: quitar siempre `es` daba «air», y con eso
/// «radiation mas de 600 aires on» contestaba que no conoce «aires».
///
/// Asi que se prueban las dos y vale cualquiera. Equivocarse aqui no inventa
/// nada: una forma de mas simplemente no encuentra nada.
Set<String> _singulares(String p) {
    if (p.length <= 3 || !p.endsWith('s')) return {p};
  final sinS = p.substring(0, p.length - 1);
  if (!p.endsWith('es') || p.length <= 4) return {p, sinS};
  final sinEs = p.substring(0, p.length - 2);
  return {
    p,
    sinS,
    sinEs,
    // «luces» → «luz», «voces» → «voz».
    if (sinEs.endsWith('c')) '${sinEs.substring(0, sinEs.length - 1)}z',
  };
}

/// Publica para el resto del motor: el aviso «no conozco X» tiene que mirar el
/// diccionario con las mismas formas con las que se busca en la casa, o dice
/// que no conoce «aires» teniendo un «aire salón» delante.
Set<String> formasSingulares(String p) => _singulares(p);

/// ¿Son la misma palabra, contando singular y plural como una?
bool _mismaPalabra(String a, String b) =>
    a == b || _singulares(a).intersection(_singulares(b)).isNotEmpty;

bool _mismasPalabras(List<String> a, List<String> b) {
  if (a.length != b.length) return false;
  final restantes = [...b];
  for (final p in a) {
    final i = restantes.indexWhere((q) => _mismaPalabra(p, q));
    if (i == -1) return false;
    restantes.removeAt(i);
  }
  return true;
}

/// La palabra aparece entera dentro del texto (no como trozo de otra).
///
/// `contains` a secas daba coincidencias falsas: «aire» dentro de
/// «airesalon_menu», o «sol» dentro de «consola».
bool _contienePalabra(String texto, String palabra) {
  final raices = _singulares(palabra);
  for (final t in texto.split(' ')) {
    if (t == palabra || _singulares(t).any(raices.contains)) return true;
  }
  return false;
}


/// ¿Es una palabra del idioma —un verbo, un estado, una forma de presencia—
/// en vez del nombre de un aparato? Se usa para no confundir la gramatica de
/// la frase con la identidad de lo que se pide.
bool _esPalabraDelIdioma(String palabra) {
  final voc = Vocabulario.cargar();
  return voc.verbos.containsKey(palabra) ||
      voc.estados.containsKey(palabra) ||
      voc.presencia.containsKey(palabra);
}
