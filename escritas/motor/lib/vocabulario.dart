/// El diccionario del idioma, cargado de `vocabulario/<idioma>.json`.
///
/// TRES CAPAS, Y NO SE MEZCLAN:
///
///   1. **Diccionario del idioma** — «persiana», «estufa», «enciende». Está
///      escrito, y **varía por país**: estufa en España, calentador en
///      Argentina, calefactor en México. Vive en este JSON, se amplía con una
///      línea y sin recompilar.
///
///   2. **Nombres reales de los aparatos** — «Cortina Dormitorio», «aire
///      salón». Salen de Home Assistant.
///
///   3. **Nombres inventados por el usuario** — llamarle «manolo» a una
///      persiana. También salen de Home Assistant.
///
/// Las capas 2 y 3 NO se escriben nunca en el código. Si aparece el nombre de
/// un aparato concreto en un `.dart`, es un error.
///
/// Se aceptan variantes de todos los países a la vez. Que un español pueda
/// decir «prende la estufa» no rompe nada; lo único caro sería una palabra con
/// significados distintos según el país, y de esas hay muy pocas.
library;

import 'dart:convert';
import 'dart:io';

/// Minusculas y sin acentos, aqui mismo para no importar `texto.dart` y crear
/// un circulo: `texto.dart` ya usa este fichero.
String doblarDuroLocal(String t) {
  const con = 'áàäâãéèëêíìïîóòöôõúùüûñçÁÀÄÂÃÉÈËÊÍÌÏÎÓÒÖÔÕÚÙÜÛÑÇ';
  const sin = 'aaaaaeeeeiiiiooooouuuuncAAAAAEEEEIIIIOOOOOUUUUNC';
  final b = StringBuffer();
  for (final c in t.toLowerCase().runes) {
    final ch = String.fromCharCode(c);
    final i = con.indexOf(ch);
    b.write(i == -1 ? ch : sin[i]);
  }
  return b.toString().replaceAll(RegExp(r'[^a-z0-9\s]+'), ' ').trim();
}

class Vocabulario {
  Vocabulario._(
    this.comparadores,
    this.tiempo,
    this.tiempoFrase,
    this.antesDeTiempo,
    this.diasSemana,
    this.diasGrupo,
    this.sol,
    this.horaDesde,
    this.horaHasta,
    this.horaMarca,
    this.antesDespues,
    this.vaciasCalendario,
    this.retardo,
    this.cualquiera,
    this.exclusion,
    this.conectorFuerte,
    this.conectorY,
    this.mensajeTras,
    this.canales,
    this.casa,
    this.clics,
    this.disparador,
    this.encliticos,
    this.opuestos,
    this.sinonimos,
    this.vacias,
    this.cuantificadores,
    this.etiquetas,
    this.unidades,
    this.particulas,
    this.ajustes,
    this.transicion,
    this.porcentaje,
    this.confirmacion,
    this.rechazo,
    this.conceptos,
    this.verbos,
    this.estados,
    this.modosClima,
    this.velocidades,
    this.mensajes,
    this.clases,
    this.presencia,
    this.unidadesClase,
    this.numeros,
    this.negacion,
  );

  /// número escrito → su cifra: «quinientos» → `500`, «mil» → `1000`.
  ///
  /// Va en el diccionario y no en Dart porque cambia con el idioma. Si un
  /// idioma no lo trae, el motor sigue funcionando: solo entenderá las cifras.
  final Map<String, String> numeros;

  /// palabra del aparato → dominio de Home Assistant.
  final Map<String, String> conceptos;

  /// verbo → qué hace: `encender`, `apagar`, `abrir`, `cerrar`, `posicion`.
  final Map<String, String> verbos;

  /// palabra de estado → estado genérico: `open`, `closed`, `on`, `off`.
  final Map<String, String> estados;

  final Map<String, String> modosClima;
  final Map<String, String> velocidades;

  /// palabra -> `device_class` de Home Assistant. Es lo que permite entender
  /// «movimiento oficina» cuando ninguna entidad se llama «movimiento»: el PIR
  /// se llama «pir oficina» y su clase es `occupancy`.
  final Map<String, String> clases;

  /// «llegue a casa» -> `llegar`, «se vaya» -> `irse`.
  final Map<String, String> presencia;

  /// Lo que da la vuelta a una situación: «NO hay movimiento», «SIN
  /// movimiento». Si un idioma no lo trae, no se invierte nada.
  final Map<String, String> negacion;

  /// unidad -> `device_class`. «25 grados» dice que se habla de temperatura,
  /// y eso desempata entre «TEMPERATURA HIBERNADERO» y «humedad hibernadero».
  final Map<String, String> unidadesClase;

  /// Frase -> papel: «mas de» -> `mayor`, «ueber» -> `mayor`, «bis` -> `menor`.
  ///
  /// Estaba escrito en Dart y solo en español. Un umbral que no se reconoce no
  /// da error: se queda en igualdad exacta y la automatizacion no salta nunca.
  final Map<String, String> comparadores;

  /// unidad de tiempo -> segundos que vale: «minutos» -> `60`.
  ///
  /// Sin esto no se genera el `for:` y la automatizacion salta al instante en
  /// vez de esperar. Estaba escrito en Dart, solo en español y algo de ingles.
  final Map<String, String> tiempo;

  /// Tiempos que no llevan digito: «media hora» -> `1800`.
  final Map<String, String> tiempoFrase;

  /// Lo que puede ir DELANTE de un tiempo y se traga con el: «durante»,
  /// «mas de». Si no se absorbe, queda un «mas» suelto y se acaba buscando un
  /// aparato que se llame asi.
  final Map<String, String> antesDeTiempo;

  /// dia -> como lo escribe Home Assistant: «lunes» -> `mon`.
  final Map<String, String> diasSemana;

  /// Grupos de dias que NO pueden ser el nombre de un aparato: «fin de semana»
  /// -> `sat,sun`. Un dia suelto si puede serlo («luz domingo»), y por eso los
  /// grupos van aparte.
  final Map<String, String> diasGrupo;

  /// palabra del sol -> `sunrise` o `sunset`. El sol no es una hora: cambia
  /// cada dia, y Home Assistant trae disparador propio.
  final Map<String, String> sol;

  /// Lo que abre una franja: «de», «desde», «entre».
  final Map<String, String> horaDesde;

  /// Lo que la cierra: «a», «hasta», «y».
  final Map<String, String> horaHasta;

  /// Lo que marca una hora suelta: «a las». Sin esto, el 9 de «humedad 9%»
  /// pasaria por una hora.
  final Map<String, String> horaMarca;

  /// «antes»/«despues» del sol -> `antes` o `despues`.
  final Map<String, String> antesDespues;

  /// Palabras que sobran al comprobar si un segmento es SOLO calendario.
  final Map<String, String> vaciasCalendario;

  /// Conectores que ponen un retardo: «dentro de 10 minutos».
  final Map<String, String> retardo;

  /// «cualquiera», «alguna»: basta con uno. Por defecto se exigen TODOS.
  final Map<String, String> cualquiera;

  /// «menos», «excepto»: quita del grupo lo que venga detras.
  final Map<String, String> exclusion;

  /// «entonces», «asi que»: corta de verdad y lo de detras es accion.
  final Map<String, String> conectorFuerte;

  /// «y», «e»: corta, pero es el corte que mas veces sobra.
  final Map<String, String> conectorY;

  /// Lo que introduce el texto de un aviso: «diciendo», «con el mensaje».
  final Map<String, String> mensajeTras;

  /// palabra -> canal generico: `telegram`, `whatsapp`, `movil`, `alexa`.
  /// Que servicio existe de verdad lo dice Home Assistant, no esto.
  final Map<String, String> canales;

  /// La palabra «casa», para la presencia.
  final Map<String, String> casa;

  /// Como se dice un clic -> subtipo del disparador: «dos clicks» -> `double`.
  /// Un mando no sabe de clics: sabe de `single` y `double`.
  final Map<String, String> clics;

  /// LAS PALABRAS QUE ABREN UN DISPARADOR: «cuando», «si», «when», «wenn».
  ///
  /// Home Assistant llama a las tres secciones de su editor WHEN / AND IF /
  /// THEN DO, asi que el mundo entero escribe con esas palabras. El usuario no
  /// —sus 103 automatizaciones no llevan ni un «cuando»— pero **el que compre
  /// la app si**: «enciende el aire cuando la temperatura pase de 32».
  ///
  /// Su valor dice si la palabra es SEGURA o AMBIGUA:
  ///   seguro   «cuando», «when», «wenn»: solo pueden abrir un disparador.
  ///   ambiguo  «si», «se», «als»: tambien son reflexivo o condicional de otra
  ///            cosa, asi que ademas hay que ver que lo de detras describa una
  ///            situacion de verdad.
  ///
  /// Es la misma idea que `diasSeguros` en el calendario: una marca fiable
  /// corta sola, una dudosa necesita que la respalde algo mas.
  final Map<String, String> disparador;

  /// EL PRONOMBRE PEGADO AL IMPERATIVO: «enciendeLO», «apagaLA», «abreLAS».
  ///
  /// En español, catalan y portugues el pronombre se pega al verbo, y entonces
  /// «enciendelo» ya no es «enciende» y el motor contestaba «no conozco
  /// enciendelo». Vacio en ingles, aleman y neerlandes, que no lo tienen.
  ///
  /// Se quita SOLO si lo que queda es un verbo de verdad. Si no, «circula» se
  /// convertiria en «circu» por acabar en «la», y el usuario tiene un
  /// `switch.circula_aire`.
  final Map<String, String> encliticos;

  /// PALABRAS QUE DICEN LO CONTRARIO: fuera/dentro, outdoor/indoor.
  ///
  /// No es que encajen poco: encajan al reves. «the outdoor humidity» acababa
  /// en «GW1000_Pro INDOOR Humidity» porque la unica palabra que casaba era
  /// «humidity» y nadie mas competia.
  final Map<String, String> opuestos;

  /// MISMA COSA, OTRA PALABRA: «exterior», «afuera», «outdoor» = «fuera».
  ///
  /// Se aplica al partir en palabras, a la frase y a los nombres de los
  /// aparatos por igual: «temperatura exterior» encuentra «Temperatura fuera».
  /// Sin esto el motor decia «no conozco exterior» teniendo el sensor delante.
  final Map<String, String> sinonimos;

  /// Articulos, preposiciones y conectores: no nombran ningun aparato.
  ///
  /// La lista es corta a proposito. Cuanto mas se filtra, mas facil es que dos
  /// frases distintas parezcan iguales. «boton» NO va aqui: el mando de esta
  /// casa se llama literalmente asi.
  final Map<String, String> vacias;

  /// Cantidad, no nombre: «las cuatro persianas», «todas las cortinas».
  final Map<String, String> cuantificadores;

  /// Los textos que el motor ESCRIBE en el YAML: el `alias:`, la descripcion.
  /// Salen en el idioma de la app, no siempre en español.
  final Map<String, String> etiquetas;

  /// Unidades de magnitud: «vatios», «grados», `%`, `kw`. Van aparte de las
  /// de tiempo a proposito: un numero con unidad de tiempo NUNCA es una
  /// magnitud que comparar, y confundirlos fue un fallo real del motor viejo.
  final Map<String, String> unidades;

  /// Particulas separables: «turn OFF», «schalte AUS», «zet UIT».
  ///
  /// Son verbos que van sueltos y **mandan sobre el verbo base**: «turn» es
  /// encender y «off» apagar; juntos apagan. En español no hay ninguna, por eso
  /// esta lista esta vacia ahi.
  final Map<String, String> particulas;

  /// Palabras de ajuste -> que ajustan: «grados» -> `temperatura`,
  /// «velocidad» -> `ventilador`. Un ajuste suelto no es una accion: pertenece
  /// a la accion anterior.
  final Map<String, String> ajustes;

  /// Verbos de cambio de estado: «pase de cerrada a abierta». Dan el `from:`.
  /// Sin ellos, «pase de cerrada a abierta» y «este abierta» generan lo mismo,
  /// y no son lo mismo.
  final Map<String, String> transicion;

  /// Las formas de decir «por ciento»: `%`, «porcentaje», «prozent». Un 70 en
  /// una persiana significa lo mismo se escriba como se escriba.
  final Map<String, String> porcentaje;

  /// «si», «vale», «correcto». El motor pregunta antes de generar el YAML, y
  /// la respuesta tiene que entenderla el, no otro.
  final Map<String, String> confirmacion;

  /// «no», «mal», «cancela».
  final Map<String, String> rechazo;

  /// ¿Es un «si»? Una palabra suelta, no una frase entera: «si, guarda» vale,
  /// pero «si la puerta se abre» NO es una confirmacion.
  bool esSi(String texto) => _cortoY(texto, confirmacion);
  bool esNo(String texto) => _cortoY(texto, rechazo);

  bool _cortoY(String texto, Map<String, String> cuales) {
    final ps = doblarDuroLocal(texto).split(' ').where((p) => p.isNotEmpty);
    if (ps.isEmpty || ps.length > 3) return false;
    return ps.any(cuales.containsKey);
  }

  /// Una etiqueta con sus huecos rellenos.
  String etq(String clave, [Map<String, String> huecos = const {}]) {
    var texto = etiquetas[clave] ?? clave;
    huecos.forEach((k, v) => texto = texto.replaceAll('{$k}', v));
    return texto;
  }

  /// Lo que el motor le dice al usuario. Tambien por idioma: si la app va en
  /// catalan, el «no conozco manolo» tiene que salir en catalan.
  final Map<String, String> mensajes;

  /// Un mensaje con sus huecos rellenos: `msg('no_conozco', {'palabras': ...})`
  String msg(String clave, [Map<String, String> huecos = const {}]) {
    var texto = mensajes[clave] ?? clave;
    huecos.forEach((k, v) => texto = texto.replaceAll('{$k}', v));
    return texto;
  }

  static Vocabulario? _cargado;

  /// Busca el fichero subiendo desde el directorio actual: así funciona igual
  /// lanzado desde `motor/` que desde la raíz del proyecto.
  static String? _rutaDe(String idioma) {
    var dir = Directory.current;
    for (var i = 0; i < 4; i++) {
      final f = File('${dir.path}/vocabulario/$idioma.json');
      if (f.existsSync()) return f.path;
      final padre = dir.parent;
      if (padre.path == dir.path) break;
      dir = padre;
    }
    return null;
  }

  static Map<String, String> _mapa(Map<String, dynamic> j, String clave) {
    final bruto = j[clave];
    if (bruto is! Map) return const {};
    final salida = <String, String>{};
    bruto.forEach((k, v) {
      // Las claves que empiezan por `_` son comentarios del fichero.
      if (k is String && !k.startsWith('_') && v is String) salida[k] = v;
    });
    return salida;
  }

  /// El idioma activo. La app lo fija segun su configuracion.
  static String idiomaActivo = 'es';

  /// Construye desde el JSON ya leido. **Es la puerta para la app**: alli el
  /// diccionario es un asset y no hay fichero que abrir. `cargar()` sigue
  /// existiendo para las herramientas de linea de comandos.
  static Vocabulario desdeJson(Map<String, dynamic> j) => Vocabulario._(
        _mapa(j, 'comparadores'),
        _mapa(j, 'tiempo'),
        _mapa(j, 'tiempo_frase'),
        _mapa(j, 'antes_de_tiempo'),
        _mapa(j, 'dias_semana'),
        _mapa(j, 'dias_grupo'),
        _mapa(j, 'sol'),
        _mapa(j, 'hora_desde'),
        _mapa(j, 'hora_hasta'),
        _mapa(j, 'hora_marca'),
        _mapa(j, 'antes_despues'),
        _mapa(j, 'vacias_calendario'),
        _mapa(j, 'retardo'),
        _mapa(j, 'cualquiera'),
        _mapa(j, 'exclusion'),
        _mapa(j, 'conector_fuerte'),
        _mapa(j, 'conector_y'),
        _mapa(j, 'mensaje_tras'),
        _mapa(j, 'canales'),
        _mapa(j, 'casa'),
        _mapa(j, 'clics'),
        _mapa(j, 'disparador'),
        _mapa(j, 'encliticos'),
        _mapa(j, 'opuestos'),
        _mapa(j, 'sinonimos'),
        _mapa(j, 'vacias'),
        _mapa(j, 'cuantificadores'),
        _mapa(j, 'etiquetas'),
        _mapa(j, 'unidades'),
        _mapa(j, 'particulas'),
        _mapa(j, 'ajustes'),
        _mapa(j, 'transicion'),
        _mapa(j, 'porcentaje'),
        _mapa(j, 'confirmacion'),
        _mapa(j, 'rechazo'),
        _mapa(j, 'conceptos'),
        _mapa(j, 'verbos'),
        _mapa(j, 'estados'),
        _mapa(j, 'modos_clima'),
        _mapa(j, 'velocidades'),
        _mapa(j, 'mensajes'),
        _mapa(j, 'clases'),
        _mapa(j, 'presencia'),
        _mapa(j, 'unidades_clase'),
        _mapa(j, 'numeros'),
      _mapa(j, 'negacion'),
      );

  /// Fija el diccionario a mano, sin tocar el disco.
  static void usar(Vocabulario v, {String idioma = 'es'}) {
    _cargado = v;
    _idiomaCargado = idioma;
    idiomaActivo = idioma;
  }

  static Vocabulario cargar({String? idioma}) {
    final cual = idioma ?? idiomaActivo;
    if (_cargado != null && _idiomaCargado == cual) return _cargado!;
    _idiomaCargado = cual;
    return _leer(cual);
  }

  static String? _idiomaCargado;

  static Vocabulario _leer(String idioma) {
    final ruta = _rutaDe(idioma);
    if (ruta == null) {
      throw StateError(
        'No encuentro vocabulario/$idioma.json. Sin diccionario el motor no '
        'puede entender nada: no se inventa palabras.',
      );
    }
    final j = jsonDecode(File(ruta).readAsStringSync()) as Map<String, dynamic>;
    return _cargado = Vocabulario._(
      _mapa(j, 'comparadores'),
      _mapa(j, 'tiempo'),
      _mapa(j, 'tiempo_frase'),
      _mapa(j, 'antes_de_tiempo'),
      _mapa(j, 'dias_semana'),
      _mapa(j, 'dias_grupo'),
      _mapa(j, 'sol'),
      _mapa(j, 'hora_desde'),
      _mapa(j, 'hora_hasta'),
      _mapa(j, 'hora_marca'),
      _mapa(j, 'antes_despues'),
      _mapa(j, 'vacias_calendario'),
      _mapa(j, 'retardo'),
      _mapa(j, 'cualquiera'),
      _mapa(j, 'exclusion'),
      _mapa(j, 'conector_fuerte'),
      _mapa(j, 'conector_y'),
      _mapa(j, 'mensaje_tras'),
      _mapa(j, 'canales'),
      _mapa(j, 'casa'),
      _mapa(j, 'clics'),
      _mapa(j, 'disparador'),
      _mapa(j, 'encliticos'),
      _mapa(j, 'opuestos'),
      _mapa(j, 'sinonimos'),
      _mapa(j, 'vacias'),
      _mapa(j, 'cuantificadores'),
      _mapa(j, 'etiquetas'),
      _mapa(j, 'unidades'),
      _mapa(j, 'particulas'),
      _mapa(j, 'ajustes'),
      _mapa(j, 'transicion'),
      _mapa(j, 'porcentaje'),
      _mapa(j, 'confirmacion'),
      _mapa(j, 'rechazo'),
      _mapa(j, 'conceptos'),
      _mapa(j, 'verbos'),
      _mapa(j, 'estados'),
      _mapa(j, 'modos_clima'),
      _mapa(j, 'velocidades'),
      _mapa(j, 'mensajes'),
      _mapa(j, 'clases'),
      _mapa(j, 'presencia'),
      _mapa(j, 'unidades_clase'),
      _mapa(j, 'numeros'),
      _mapa(j, 'negacion'),
    );
  }

  /// Para las pruebas: obliga a releer el fichero.
  static void olvidar() => _cargado = null;

  @override
  String toString() => 'vocabulario: ${conceptos.length} conceptos, '
      '${verbos.length} verbos, ${estados.length} estados, '
      '${modosClima.length} modos, ${velocidades.length} velocidades';
}
