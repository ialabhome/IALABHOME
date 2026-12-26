/// De los segmentos a la automatización: quién dispara, quién condiciona y
/// qué se hace.
///
/// La regla de reparto es simple y se puede explicar en una frase: **el verbo
/// manda**. Un segmento con verbo imperativo —«enciende», «apaga», «cierra»—
/// es una acción. Todo lo que va antes describe la situación. Y un segmento
/// que solo trae un ajuste —«modo frío», «ventilador alto», «23 grados»— no es
/// nada por sí mismo: pertenece a la acción anterior.
///
/// Ese último punto es el que el motor viejo no tenía, y por eso «enciende el
/// aire del salón en modo frío, ventilador alto, temperatura 23 grados»
/// acababa siendo tres acciones: una inventada sobre los dos climatizadores,
/// otra correcta y otra con los ajustes sueltos.
library;

import 'calendario.dart';
import 'dispositivos.dart';
import 'duracion.dart';
import 'entidades.dart';
import 'frase.dart';
import 'mensaje.dart';
import 'opciones.dart';
import 'servicios.dart';
import 'texto.dart';
import 'traza.dart';
import 'valor.dart';
import 'vocabulario.dart';

enum Papel { situacion, accion, ajuste, desconocido }

enum TipoAccion {
  encender,
  apagar,
  abrir,
  cerrar,
  posicion,
  pulsar,
  opcion,
  notificar,
  desconocida,
}

/// Del diccionario («encender», «abrir»…) al tipo de acción.
TipoAccion? _tipoDeVerbo(String? nombre) => switch (nombre) {
      'encender' => TipoAccion.encender,
      'apagar' => TipoAccion.apagar,
      'abrir' => TipoAccion.abrir,
      'cerrar' => TipoAccion.cerrar,
      'posicion' => TipoAccion.posicion,
      'pulsar' => TipoAccion.pulsar,
      'notificar' => TipoAccion.notificar,
      _ => null,
    };

Map<String, String> get _verbosAccion => Vocabulario.cargar().verbos;

/// ¿Esa unidad significa «por ciento»? `%`, «porcentaje», «por ciento»,
/// «prozent». Se pregunta al diccionario: escrito en Dart solo valdria para
/// el simbolo, y el usuario escribe las tres formas.
bool _esPorcentaje(String unidad) => unidad.isNotEmpty &&
    Vocabulario.cargar().porcentaje.containsKey(doblarDuro(unidad));

/// Las palabras que NOMBRAN al aparato: ni el verbo ni los numeros.
///
/// «pon la persiana del salón al 70» dejaba el «70» dentro del nombre
/// buscado, y entonces «persiana salón» ya no encajaba exacto con nada:
/// empataba con el contacto que se llama igual y acababa en «no encuentro
/// ningun aparato». El numero es el VALOR de la accion, no parte del nombre.
///
/// Va en una sola funcion a proposito: habia dos sitios calculando esto y solo
/// se arreglo uno, asi que con «%» seguia fallando y sin «%» no.
///
/// Se quita el VALOR ENTERO, con su unidad, no solo el numero. Filtrando por
/// «empieza por digito» quedaba el «%» suelto de «al 70 %», y el «ciento» de
/// «al 70 por ciento». Es la misma frase dicha de tres maneras y tiene que dar
/// lo mismo las tres veces.
List<String> _nombreDelAparato(String texto) {
  final limpio = sinValores(sinDuracion(texto));
  return palabras(limpio)
      .where((p) => !_verbosAccion.containsKey(p))
      .where((p) => !RegExp(r'^\d').hasMatch(p))
      .toList();
}

/// EL VERBO SIN EL PRONOMBRE PEGADO: «enciendelo» -> «enciende».
///
/// CASO REAL: «…y ENCIENDELO en frio a 23 grados»
/// acababa en «No conozco enciendelo: no esta en tu Home Assistant ni es una
/// palabra de aparato». En español, catalan y portugues el imperativo se lleva
/// el pronombre pegado y eso es lo normal al hablar: «apagala», «abrelas»,
/// «cierralo».
///
/// EL CANDADO: solo se quita si lo que queda ES un verbo. Si no, «circula» se
/// convertiria en «circu» por acabar en «la», y el usuario tiene un
/// `switch.circula_aire`. Los sufijos salen del diccionario de cada idioma
/// —vacio en ingles, aleman y neerlandes, que no tienen esto—.
String _sinPronombre(String palabra) {
  final enc = Vocabulario.cargar().encliticos;
  if (enc.isEmpty || palabra.length < 5) return palabra;
  for (final sufijo in enc.keys) {
    if (!palabra.endsWith(sufijo)) continue;
    final raiz = palabra.substring(0, palabra.length - sufijo.length);
    if (raiz.length >= 3 && _verbosAccion.containsKey(raiz)) return raiz;
  }
  return palabra;
}

/// Estados tal como los dice la gente, y su valor en Home Assistant.
///
/// «cerrada» no es `off`: un `cover` publica `closed`. Confundirlos generaba
/// automatizaciones que no saltaban nunca.
Map<String, String> get _estados => Vocabulario.cargar().estados;

Map<String, String> get _modosHvac => Vocabulario.cargar().modosClima;

Map<String, String> get _velocidades => Vocabulario.cargar().velocidades;

/// Un requisito de la situación: qué entidad(es), en qué estado o valor.
class Requisito {
  Requisito({
    required this.entidades,
    required this.textoOriginal,
    this.estado,
    this.valor,
    this.atributo,
    this.duracion,
    this.cualquiera = false,
    this.estadoDesde,
  });

  final List<Entidad> entidades;
  final String textoOriginal;

  /// Estado de HA esperado: `closed`, `open`, `on`, `off`.
  final String? estado;

  /// Comparación numérica, si la hay.
  final Valor? valor;

  /// Atributo sobre el que comparar. `current_position` en una persiana.
  final String? atributo;

  /// Cuanto tiene que aguantar asi. Es el `for:` de Home Assistant.
  final Duracion? duracion;

  /// «pase DE CERRADA a abierta». Es el `from:` de Home Assistant.
  ///
  /// Sin el, «cuando la puerta pase de cerrada a abierta» y «cuando la puerta
  /// este abierta» generan lo mismo, y no son lo mismo: el primero exige que
  /// venga de cerrada, el segundo salta desde cualquier estado.
  final String? estadoDesde;

  /// «CUALQUIERA de las persianas cerrada» en vez de «TODAS cerradas». Cambia
  /// el `and` por un `or` dentro de este requisito, y solo dentro de el: los
  /// demas requisitos siguen exigiendose todos.
  final bool cualquiera;

  bool get esGrupo => entidades.length > 1;

  @override
  String toString() {
    final quien = esGrupo
        ? '${entidades.length}× ${entidades.first.dominio}'
        : entidades.first.id;
    final que = valor?.toString() ?? estado ?? '?';
    final cuanto = duracion == null ? '' : ' durante $duracion';
    return '$quien $que$cuanto';
  }
}

class Ajustes {
  String? hvac;
  String? ventilador;
  double? temperatura;
  int? posicion;

  bool get vacio =>
      hvac == null &&
      ventilador == null &&
      temperatura == null &&
      posicion == null;

  @override
  String toString() => [
        if (hvac != null) 'modo=$hvac',
        if (ventilador != null) 'ventilador=$ventilador',
        if (temperatura != null) 'temp=$temperatura',
        if (posicion != null) 'posicion=$posicion',
      ].join(' ');
}

class Accion {
  Accion({
    required this.entidades,
    required this.tipo,
    required this.textoOriginal,
  });

  final List<Entidad> entidades;
  TipoAccion tipo;
  final String textoOriginal;
  final Ajustes ajustes = Ajustes();

  /// Solo en avisos: por donde se manda, ya resuelto contra los servicios que
  /// existen de verdad.
  Canal? canal;

  /// Solo en avisos: lo que se dice, TAL CUAL lo escribio el usuario.
  String? mensaje;

  /// Solo al elegir una opcion de un `select`: cual, con su texto exacto.
  OpcionElegida? opcion;

  /// «apaga el aire DENTRO DE 10 minutos». Es un `delay:` antes de la llamada,
  /// no un `for:` del disparador. Los dos llevan tiempo y no son lo mismo:
  ///   for:    espera a que la situacion AGUANTE ese rato, y entonces dispara
  ///   delay:  dispara ya, y espera ese rato antes de actuar
  /// Confundirlos da automatizaciones que actuan cuando no deben.
  Duracion? retardo;

  @override
  String toString() {
    if (tipo == TipoAccion.notificar) {
      return 'notificar por $canal: «${mensaje ?? ''}»';
    }
    final quien = entidades.map((e) => e.id).join(', ');
    return '${tipo.name} $quien${ajustes.vacio ? '' : ' [$ajustes]'}';
  }
}

class Automatizacion {
  Automatizacion(this.frase, this.situacion, this.acciones, this.avisos,
      this.calendario, this.disparadorDispositivo);

  final Frase frase;
  final List<Requisito> situacion;
  final List<Accion> acciones;

  /// Lo que no se ha podido resolver. Se enseña, no se esconde: preferimos
  /// decir «no encuentro X» antes que inventarnos una entidad.
  final List<String> avisos;

  /// LO QUE SE HA DEJADO FUERA, habiendo entendido el resto.
  ///
  /// No es lo mismo que [avisos] y por eso va aparte: un aviso significa «no he
  /// entendido» y tumba la propuesta entera; esto significa «la automatizacion
  /// sale, pero este trozo de tu frase no lo he usado».
  ///
  /// CASO REAL, y es su regla de siempre: «ahora mismo
  /// presenta el resultado como correcto, y eso es peor que pedir una
  /// aclaracion». Una automatizacion a la que le falta una condicion que el
  /// usuario escribio no es correcta, aunque el YAML sea valido.
  final List<String> noUsados = <String>[];

  /// AVISOS QUE NO TUMBAN LA AUTOMATIZACION.
  ///
  /// `avisos` significa «no he entendido esto» y por eso deja `hayAlgo` en
  /// falso: sin entender, no hay YAML que dar. Pero «el aparato existe, lo he
  /// entendido, y ahora mismo no responde» no es lo mismo: la automatizacion
  /// es correcta y hay que darsela, avisando.
  ///
  /// Mezclarlo con `avisos` era decirle «no te he entendido» a una frase que
  /// se entiende perfectamente.
  final List<String> notas = <String>[];

  /// Franja horaria, hora suelta y dias de la semana, si la frase los dice.
  final Calendario calendario;

  /// Un mando: «boton dos clicks». No es un estado, es un evento.
  final DisparadorDispositivo? disparadorDispositivo;

  bool get completa =>
      acciones.isNotEmpty &&
      (situacion.isNotEmpty ||
          !calendario.vacio ||
          disparadorDispositivo != null);

  /// Una ORDEN DIRECTA: hay que hacer algo, y hay que hacerlo ya.
  ///
  /// «enciende recibidor», «apaga el aire». No le falta el disparador: es que no
  /// lleva ninguno porque no es una automatizacion. Tratarlo como
  /// automatizacion incompleta era decirle al usuario que le falta algo cuando
  /// ha dicho exactamente lo que queria.
  ///
  /// Sale de sus propias automatizaciones: doce de las suyas se llaman asi
  /// —«enciende cocina», «apaga salón»— porque son atajos que ejecuta.
  bool get esOrdenDirecta => acciones.isNotEmpty &&
      situacion.isEmpty &&
      calendario.vacio &&
      disparadorDispositivo == null;

  @override
  String toString() {
    final b = StringBuffer();
    if (!calendario.vacio) b.writeln('CALENDARIO: $calendario');
    b.writeln('SITUACION:');
    for (final r in situacion) {
      b.writeln('  $r   ← «${r.textoOriginal}»');
    }
    b.writeln('ACCIONES:');
    for (final a in acciones) {
      b.writeln('  $a   ← «${a.textoOriginal}»');
    }
    if (avisos.isNotEmpty) {
      b.writeln('AVISOS:');
      for (final v in avisos) {
        b.writeln('  ! $v');
      }
    }
    return b.toString().trimRight();
  }
}

/// Analiza la frase completa contra la instalación.
Automatizacion analizarFrase(String texto, Instalacion casa,
    [Servicios? servicios, Dispositivos? aparatos]) {
  final frase = Frase.analizar(texto);
  final situacion = <Requisito>[];
  final acciones = <Accion>[];
  /// Con que verbo y desde que segmento se creo la ultima accion. Lo usa la
  /// regla de «enciende A y B» para buscar B igual que se busco A.
  String? verboDeLaUltimaAccion;
  int posicionDeLaUltimaAccion = -2;
  final avisos = <String>[];
  final noUsados = <String>[];
  final notas = <String>[];
  var calendario = Calendario();
  // Un mando se busca en la frase ENTERA: «boton dos clicks abre ventana»
  // lleva el disparador y la accion sin coma que los separe.
  final mando = aparatos?.buscar(texto);
  Traza.paso('CORTE · ${frase.segmentos.length} segmento(s)');
  if (mando != null) {
    Traza.paso('MANDO · ${mando.nombre} · ${mando.tipo}'
        '${mando.subtipo == null ? '' : ' ${mando.subtipo}'} · '
        'SOURCE=${Fuente.registro.etiqueta}');
  }

  for (final s in frase.segmentos) {
    Traza.paso('SEGMENTO «${s.texto}»'
        '${s.valores.isEmpty ? '' : ' · valor ${s.valores.map((v) => '${v.simbolo} ${v.numero}${v.unidad.isEmpty ? '' : ' ${v.unidad}'}').join(' y ')}'}'
        '${s.duracion == null ? '' : ' · durante ${s.duracion}'}');
    // Calendario, pero SOLO si el segmento no dice nada mas. El usuario puede
    // tener una luz llamada «luz domingo»: si tras quitar el calendario queda
    // algo, ese algo puede ser un aparato y el segmento no es calendario.
    final cal = calendarioDe(s.texto);
    final soloCalendario =
        !cal.vacio && palabras(sinCalendario(s.texto)).isEmpty;

    // Las HORAS se absorben siempre: «a las 9:00» o «de 8 a 22» no pueden ser
    // el nombre de un aparato. Los DIAS solo si vienen de una forma inequivoca
    // —«de lunes a viernes», «fin de semana»— o si el segmento no dice nada
    // mas; un dia suelto puede estar dentro de un nombre, como «luz domingo».
    final absorbeDias = cal.dias.isNotEmpty && (cal.diasSeguros || soloCalendario);
    if (cal.desde != null ||
        cal.instante != null ||
        cal.evento != null ||
        absorbeDias) {
      calendario = Calendario(
        desde: cal.desde ?? calendario.desde,
        hasta: cal.hasta ?? calendario.hasta,
        instante: cal.instante ?? calendario.instante,
        dias: absorbeDias ? cal.dias : calendario.dias,
        diasSeguros: calendario.diasSeguros || cal.diasSeguros,
        evento: cal.evento ?? calendario.evento,
        desfaseSegundos:
            cal.evento != null ? cal.desfaseSegundos : calendario.desfaseSegundos,
      );
      if (soloCalendario) continue;
    }

    // El calendario ya esta guardado: se quita del texto para que no estorbe
    // al buscar el aparato.
    var limpio = (cal.desde != null ||
            cal.instante != null ||
            cal.evento != null ||
            absorbeDias)
        ? sinCalendario(s.texto)
        : s.texto;
    var ps = palabras(limpio);

    // Si el mando ya explica este segmento, no se busca aparato en el: «boton
    // dos clicks» no es ninguna entidad.
    if (mando != null && _hablaDelMando(limpio, mando)) continue;

    // ¿Presencia? «cuando llegue a casa», «cuando nadie este en casa».
    //
    // SIN COMA, LA PRESENCIA SE COMIA LA ORDEN. «si nadie en casa apaga las
    // luces» salia como situacion sola, sin apagar nada: no hay coma que
    // parta la frase, asi que el segmento entero era presencia y el «apaga
    // las luces» se perdia. Se corta por el verbo: lo de delante es quien
    // esta o no esta, lo de detras es lo que hay que hacer.
    // Y SOLO SI LA PRESENCIA VA DELANTE. Dicho al reves —«apaga las luces
    // cuando no haya nadie en casa»— la cabeza se queda vacia y la presencia
    // esta en la cola: ahi no hay nada que cortar, el segmento entero es lo
    // que era antes.
    final iVerbo = _principioDelVerbo(limpio);
    var pres =
        iVerbo == null ? null : _presenciaDe(limpio.substring(0, iVerbo), casa);
    final cortarPorElVerbo = pres != null;
    pres ??= _presenciaDe(limpio, casa);
    if (pres != null) {
      situacion.add(pres.requisito);
      if (pres.aviso != null) avisos.add(pres.aviso!);
      if (!cortarPorElVerbo) continue;
      limpio = limpio.substring(iVerbo!).trim();
      ps = palabras(limpio);
      if (ps.isEmpty) continue;
    }

    // ¿Verbo de acción? Entonces es una acción nueva.
    // LA PARTICULA MANDA SOBRE EL VERBO BASE.
    //
    // «turn OFF», «schalte AUS», «zet UIT»: el verbo base dice encender y la
    // particula dice apagar, y quien tiene razon es la particula. Cogiendo el
    // primer verbo que aparece, «turn off el aire» lo ENCENDIA. En español no
    // hay particulas separables, asi que alli esta lista esta vacia y no
    // cambia nada.
    // UNA PALABRA QUE YA ES UN UMBRAL NO VUELVE A SER UN VERBO.
    //
    // «si temperatura salón BAJA DE 18, enciende aire salón» salia como
    // `cover.close_cover` sobre la cortina del salón: «baja» es el verbo
    // cerrar y tambien la mitad de «baja de», que es un comparador. Ganaba el
    // verbo, la situacion desaparecia y la frase quedaba del reves. Igual con
    // «cae de», «caiga de», «baje de».
    //
    // No hay que decidir nada: el umbral ya esta reconocido, con sus palabras
    // y su numero. Lo que cae dentro de el esta cogido.
    final cogidasPorUnUmbral = <String>{
      for (final v in valoresDe(s.texto))
        if (!v.esIgualdad) ...palabras(v.textoOriginal),
    };
    TipoAccion? verbo;
    String? verboEscrito;
    final particulas = Vocabulario.cargar().particulas;
    // EL VERBO NO SE BUSCA DENTRO DEL MENSAJE.
    //
    // CASO REAL: «send a telegram message saying "air
    // turned OFF automatically"» no salia como aviso. El «off» del MENSAJE es
    // una particula —y la particula manda sobre el verbo— asi que el motor
    // creia que la orden era APAGAR algo, buscaba aparato, no lo encontraba y
    // se quejaba de «saying», «turned», «automatically»: las palabras del
    // texto que el usuario queria mandar.
    //
    // Lo que va entrecomillado o detras de «diciendo» es lo que se DICE, no lo
    // que se hace. `sinMensaje` ya sabe quitarlo.
    final paraVerbo = palabras(sinMensaje(limpio));
    for (final p in (paraVerbo.isEmpty ? ps : paraVerbo)) {
      if (cogidasPorUnUmbral.contains(p)) continue;
      final v = _tipoDeVerbo(_verbosAccion[p] ?? _verbosAccion[_sinPronombre(p)]);
      if (v == null) continue;
      if (verbo == null) {
        verbo = v;
        verboEscrito = p;
      }
      if (particulas.containsKey(p)) {
        verbo = v;
        verboEscrito = p;
        break;
      }
    }

    // EL NOMBRE ENTERO DE UN SCRIPT ES UNA ORDEN, AUNQUE NO LLEVE VERBO.
    //
    // Dentro de las autos hay scripts. Quien se monta un
    // script le pone de nombre lo que hace —«lavadora acabada», «cortinas
    // sube»— y luego lo pide asi, sin verbo. Sin esto, «lavadora acabada» se
    // trataba como una situacion, no encontraba nada y se quedaba callado
    // teniendo el script con ese nombre exacto delante.
    //
    // Solo con el nombre COMPLETO: si falta una palabra, no es esto.
    if (verbo == null) {
      final guion = casa.guionLlamado(limpio);
      if (guion != null) {
        acciones.add(Accion(
          entidades: [guion],
          tipo: TipoAccion.pulsar,
          textoOriginal: s.texto,
        ));
        continue;
      }
    }

    // LO QUE VA DETRAS DE UN AVISO ES LO QUE DICE EL AVISO.
    //
    // «puerta abierta 10s, echo salón habla, puerta abierta» salia con la
    // puerta DOS VECES en la situacion —una con los 10 s y otra suelta— y el
    // Echo sin nada que decir. El ultimo trozo no era una segunda condicion:
    // era el texto del aviso.
    //
    // Solo el ULTIMO trozo, solo si no trae verbo y solo si el aviso aun no
    // tiene mensaje. En medio de la frase, un trozo sin verbo sigue siendo
    // parte de la situacion, que es lo que era hasta ahora.
    //
    // Y NO SI ESE TROZO DICE «CUANDO». Desde que la orden puede ir delante
    // —«avisame por telegram cuando la puerta este abierta»— el ultimo trozo
    // tambien puede ser el disparador, y aqui se mandaba por Telegram el texto
    // «cuando la puerta este abierta» sin disparador ninguno: el aviso salia
    // en cuanto se guardaba la automatizacion. La palabra lo distingue.
    if (verbo == null &&
        acciones.isNotEmpty &&
        acciones.last.tipo == TipoAccion.notificar &&
        (acciones.last.mensaje ?? '').trim().isEmpty &&
        s.posicion == frase.segmentos.length - 1 &&
        !empiezaPorDisparador(s.texto) &&
        // «…al Echo del salón Y POR TELEGRAM»: ese trozo no es lo que dice
        // el Echo, es OTRO canal. Mandaba al Echo el texto «por Telegram» y
        // Telegram no recibia nada. Si el trozo solo nombra canales, sigue
        // abajo y sale como un segundo aviso.
        !_soloCanales(s.texto)) {
      acciones.last.mensaje = s.texto.trim();
      continue;
    }

    // Un aviso no tiene aparato: tiene canal y mensaje.
    // ¿Una OPCION de un `select`? «pv mas de 500 sbu»: «sbu» son las siglas
    // de «Solar/Battery/Utility», una de las opciones del inversor. Ese
    // vocabulario lo publica Home Assistant, no hay que escribirlo.
    // ORDEN: si hay verbo y su objetivo es un aparato de verdad, manda el
    // verbo. La opcion solo gana cuando no hay verbo —«pv mas de 500 sbu»— o
    // cuando lo que el verbo señala ES un `select` —«pon el axpert en utility
    // first»—.
    //
    // Sin esto, «enciende aire salón frio fuerte» acababa en el
    // `input_select.airesalon_menu` del usuario, que tiene una opcion
    // llamada «frio_fuerte», en vez de en las llamadas de clima. En una casa
    // funcionaria; en otra, no habria menu y se perderia la orden.
    final objetivoDelVerbo = verbo == null || verbo == TipoAccion.notificar
        ? const <Entidad>[]
        : _resolverDestino(
            _nombreDelAparato(limpio).join(' '),
            casa,
            _verbosAccion[verboEscrito]);
    final verboMandaSobreOpcion = objetivoDelVerbo.isNotEmpty &&
        objetivoDelVerbo.first.dominio != 'select' &&
        objetivoDelVerbo.first.dominio != 'input_select';

    final opc = verboMandaSobreOpcion ? null : opcionDe(limpio, casa);
    if (opc == null && !verboMandaSobreOpcion) {
      // Sin decidirse, pero con varias que la aceptan: se dice. No se sigue
      // buscando otra cosa que hacer con la frase.
      final aceptan = quienesAceptan(limpio, casa);
      if (aceptan.length > 1) {
        avisos.add(Vocabulario.cargar().msg('varias_opciones', {
          'opciones': aceptan.map((e) => '«${e.nombre}»').join(', '),
        }));
        continue;
      }
    }
    if (opc != null) {
      acciones.add(Accion(
        entidades: [opc.entidad],
        tipo: TipoAccion.opcion,
        textoOriginal: s.texto,
      )..opcion = opc);
      // Lo que quede delante puede ser el disparador: «pv mas de 500 sbu» es
      // una condicion y una opcion en un solo segmento, sin coma que las
      // separe.
      //
      // PERO NO SIEMPRE. CASO REAL. Con el select
      // llamado «Modo hibrido» y la frase «…, luz garaje apagada y excedente
      // solar mas de 500 W; entonces poner modo hibrido SBU», del segmento
      // solo se quitan las palabras de la opcion y su sigla. Sobraba «poner
      // modo hibrido» —el NOMBRE del propio select— y entraba de condicion:
      //
      //     and is_state('select.axpert_output_source_priority_2', 'on')
      //
      // Una linea que ademas no se cumple nunca, porque un select no publica
      // «on»: publica la opcion elegida. La automatizacion nacia muerta.
      //
      // Dos guardas, y ninguna lleva escrito el nombre de nada:
      //
      //   1. Detras de «entonces» no hay disparador que buscar. Lo dice
      //      [Corte.entonces] en frase.dart: «separa de verdad, y siempre
      //      accion». Lo que va detras es lo que hay que hacer, entero.
      //   2. La entidad que ya es el destino de la accion no puede ser ademas
      //      la condicion. Si el resto vuelve a señalarla es que el resto era
      //      su nombre, no otro aparato.
      if (s.corte != Corte.entonces) {
        final resto = palabras(limpio)
            .where((p) => !doblarDuro(opc.opcion).contains(p) && p != siglaDe(opc.opcion))
            .join(' ');
        if (palabras(resto).isNotEmpty) {
          final req = _requisito(
              Segmento(texto: resto, corte: s.corte, posicion: s.posicion), casa);
          if (req != null &&
              !req.entidades.any((e) => e.id == opc.entidad.id)) {
            situacion.add(req);
          }
        }
      }
      continue;
    }

    // ¿Un canal de avisos suelto, sin verbo? «ventana dormitorio telegram».
    // El canal es la accion; lo que queda delante, el disparador.
    if (verbo == null &&
        servicios != null &&
        canalSuelto.hasMatch(doblarDuro(limpio))) {
      final canal = resolverCanal(limpio, servicios, casa);
      if (canal != null) {
        final aviso = Accion(
          entidades: const [],
          tipo: TipoAccion.notificar,
          textoOriginal: s.texto,
        )
          ..canal = canal
          ..mensaje = _sinRepetirElCanal(mensajeDe(s.texto), canal);
        acciones.add(aviso);
        // Lo de delante del canal puede ser el disparador.
        final resto = sinCanal(doblarDuro(limpio));
        if (palabras(resto).isNotEmpty) {
          final req = _requisito(
              Segmento(texto: resto, corte: s.corte, posicion: s.posicion),
              casa);
          if (req != null) {
            situacion.add(req);
          } else if (aviso.mensaje == null) {
            // LO QUE SOBRA JUNTO AL CANAL, Y NO ES NINGUN APARATO, ES EL
            // MENSAJE.
            //
            // CASO REAL: «temperatura fuera mas de 32
            // grados, telegram mucho calor» mandaba «Temperatura fuera > 32
            // grados» —el texto que se inventa el motor para el alias— y
            // «mucho calor» se perdia por el camino.
            //
            // Aqui ya se sabia que no era un aparato: `_requisito` lo habia
            // devuelto vacio. Que un trozo de frase no nombre nada de su casa
            // no lo convierte en basura; en un aviso es justo lo contrario, es
            // lo unico que puede ser. «ventana dormitorio telegram» sigue
            // yendo por la rama de arriba, porque eso SI nombra un aparato.
            //
            // Del texto ORIGINAL, para que llegue con sus tildes.
            final dicho = _sinRepetirElCanal(sinCanal(limpio).trim(), canal);
            if (dicho != null && dicho.length >= 3) {
              aviso.mensaje = dicho;
            }
          }
        }
        continue;
      }
    }

    if (verbo == TipoAccion.notificar) {
      final texto = s.texto;
      final mensaje = mensajeDe(texto, verboEscrito);
      // El canal esta ANTES del verbo cuando se dice «echo salón habla X»,
      // y despues cuando se dice «avisa por el echo del salón». Se busca en
      // lo que queda al quitar el mensaje, que cubre las dos formas.
      final canal = servicios == null
          ? null
          : resolverCanal(
              sinMensaje(texto).replaceAll(
                  RegExp('\b\${RegExp.escape(verboEscrito ?? '')}\b',
                      caseSensitive: false),
                  ' '),
              servicios,
              casa);
      if (canal == null) {
        avisos.add(Vocabulario.cargar().msg('sin_canal'));
        continue;
      }
      final a = Accion(
        entidades: const [],
        tipo: TipoAccion.notificar,
        textoOriginal: texto,
      )
        ..canal = canal
        ..mensaje = _sinRepetirElCanal(mensaje, canal);
      acciones.add(a);
      continue;
    }

    // «…20s Y PIR RECIBIDOR ENCENDIDO»: eso no es una orden, es la segunda mitad
    // de la situacion. «encendido» es participio y verbo a la vez, y leyendolo
    // como verbo la frase encendia la luz del recibidor en vez de exigir que
    // estuviera encendida.
    //
    // Lo que lo distingue ya estaba guardado: el TIPO DE CORTE. Una «y» que
    // sigue a una situacion, y antes de que haya ninguna accion, une cosas del
    // mismo tipo. Una coma si separa situacion de accion, y por eso «radiation
    // mas de 600, aires on» sigue siendo una orden.
    // UN «ON» AL FINAL NO ES UNA ORDEN.
    //
    // «cuando sensor movimientos recibidor ON, enciende luz recibidor» encendia la
    // luz DOS VECES: «on» es verbo y estado a la vez, y el primer trozo se leia
    // como orden. En los seis idiomas el imperativo va DELANTE —«enciende la
    // luz»— y el estado detras —«la luz encendida»—. Si la palabra es de las
    // dos, va la ultima del trozo y despues hay mas frase, es un estado.
    //
    // «HAY MAS FRASE DETRAS» YA NO BASTA. Ese candado daba por hecho que lo de
    // detras es la accion, y desde que la orden puede ir delante puede ser el
    // disparador: en neerlandes «ZET aire salón AAN wanneer temperatura
    // fuera meer dan 32» es «enciende», con su particula «aan» —que ademas es
    // el estado «on»— al final. La frase acababa con DOS situaciones y ninguna
    // accion: no encendia nada.
    //
    // Si lo que viene detras empieza por «wanneer/cuando/when», esto de aqui es
    // la orden. La palabra lo dice.
    final siguienteEsDisparador = s.posicion + 1 < frase.segmentos.length &&
        empiezaPorDisparador(frase.segmentos[s.posicion + 1].texto);
    final ultima = ps.isNotEmpty ? ps.last : '';
    final esEstadoAlFinal = verboEscrito != null &&
        verboEscrito == ultima &&
        ps.length > 1 &&
        _estados.containsKey(verboEscrito) &&
        !siguienteEsDisparador &&
        s.posicion < frase.segmentos.length - 1;

    if (verbo != null && esEstadoAlFinal) {
      final req = _requisito(s, casa);
      if (req != null) {
        _avisar(avisos, req);
        situacion.add(req);
        continue;
      }
    }

    if (verbo != null &&
        verboEscrito != null &&
        _estados.containsKey(verboEscrito) &&
        s.corte == Corte.conjuncion &&
        situacion.isNotEmpty &&
        acciones.isEmpty) {
      final req = _requisito(s, casa);
      if (req != null) {
        _avisar(avisos, req);
        _avisar(avisos, req);
    situacion.add(req);
        continue;
      }
    }

    if (verbo != null) {
      final sinVerbo = _nombreDelAparato(limpio);

      // «ENCIENDE LA LUZ Y APAGALA DESPUES DE UN MINUTO»: LA «LA» ES LA LUZ.
      //
      // La frase entera: «enciende la luz del garaje y apagala despues de 1
      // minuto». El motor entendia el verbo y entendia el minuto, y despues se
      // ponia a buscar un aparato que se llamara «apagala». Con sus 751
      // entidades enganchaba una cualquiera —acabo apagando «luz led fuera»—;
      // con las 66 de sus tarjetas no encontraba ninguna y contestaba «no
      // conozco apagala». Las dos mal, y la primera peor: sale un YAML
      // perfecto que apaga el aparato equivocado.
      //
      // El pronombre pegado al verbo no nombra: senala a lo ultimo dicho, que
      // es la accion de delante. Por eso esto va ANTES de buscar —lo que hay
      // que hacer con «la» no es buscarlo mejor, es no buscarlo—.
      //
      // LOS CANDADOS:
      //   · el verbo tiene que venir CON el pronombre pegado («apagala»), no
      //     suelto, o «apaga» a secas heredaria destino sin que nadie lo pida;
      //   · en el trozo no puede quedar ninguna otra palabra que nombre algo:
      //     solo el verbo con su pronombre;
      //   · y tiene que haber una accion antes de la que copiar el aparato.
      //   · la espera tampoco nombra nada: en «apagala PASADOS 5 minutos»
      //     el «pasados» se quedaba y se buscaba un aparato con ese nombre;
      //     salia `sensor.aparato_sin_nombre`.
      final sinVerboNiEspera =
          _nombreDelAparato(doblar(limpio).replaceAll(_rxRetardo(), ' '));
      if (verboEscrito != null &&
          acciones.isNotEmpty &&
          _sinPronombre(verboEscrito) != verboEscrito &&
          sinVerboNiEspera.every((palabra) => palabra == verboEscrito)) {
        final heredado = acciones.last.entidades;
        Traza.resuelta('ACCION · pronombre', s.texto, heredado);
        final a = Accion(
          entidades: heredado,
          tipo: verbo,
          textoOriginal: s.texto,
        );
        _absorberAjustes(s, a.ajustes);
        _ajustarAlAparato(a);
        a.retardo = _retardoDe(s.texto) ?? s.duracion;
        acciones.add(a);
        continue;
      }

      var destino =
          _resolverDestino(sinVerbo.join(' '), casa, _verbosAccion[verboEscrito]);
      // El verbo puede ser parte del NOMBRE: `switch.alarma_on` se llama
      // «alarma on». Al quitarlo quedaba «alarma» y no encajaba con nada. Se
      // reintenta con la frase entera antes de rendirse.
      if (destino.isEmpty && verboEscrito != null) {
        destino = _resolverDestino(
            ps.join(' '), casa, _verbosAccion[verboEscrito]);
      }
      // UNA PALABRA PUEDE SER VERBO Y ESTADO A LA VEZ.
      //
      // En ingles y en neerlandes «open» es las dos cosas: «open the door» es
      // una orden y «the door is open» es una situacion. Leyendolo siempre
      // como verbo, «puerta open 20s, apaga aire» se quedaba en «no encuentro
      // ningun aparato», porque un `binary_sensor` no se puede abrir.
      //
      // Si como verbo no sale nada y la palabra tambien es un estado, se
      // reintenta como situacion. Solo entonces: mientras el verbo encuentre
      // aparato, el verbo manda.
      if (destino.isEmpty &&
          verboEscrito != null &&
          _estados.containsKey(verboEscrito)) {
        final req = _requisito(s, casa);
        if (req != null) {
          _avisar(avisos, req);
          situacion.add(req);
          continue;
        }
        // Y SI NO NOMBRA APARATO, ES DEL DE AL LADO. «apaga el aire salón,
        // SI ESTA ENCENDIDO»: «encendido» es verbo y estado a la vez, asi que
        // la frase entra por aqui y no por la rama de las situaciones. Mismos
        // candados: solo estados en el trozo, y un unico aparato nombrado
        // antes.
        final soloEstado = ps.isNotEmpty && ps.every(_estados.containsKey);
        if (soloEstado && acciones.isNotEmpty && acciones.last.entidades.length == 1) {
          situacion.add(Requisito(
            entidades: acciones.last.entidades,
            textoOriginal: s.texto,
            estado: _estados[verboEscrito],
            duracion: s.duracion,
          ));
          continue;
        }
      }
      if (destino.isEmpty) {
        avisos.add(_noConozco(_soloNombres(limpio), casa));
        continue;
      }
      Traza.resuelta('ACCION', s.texto, destino);
      _avisarSiNoResponde(notas, destino);
      final a = Accion(
        entidades: destino,
        tipo: verbo,
        textoOriginal: s.texto,
      );
      _absorberAjustes(s, a.ajustes);
      _ajustarAlAparato(a);
      a.retardo = _retardoDe(s.texto);
      acciones.add(a);
      verboDeLaUltimaAccion = _verbosAccion[verboEscrito];
      posicionDeLaUltimaAccion = s.posicion;

      // «ENCIENDE LA LUZ 5 MINUTOS»: ENCENDIDA ESE RATO, Y LUEGO SE APAGA.
      //
      // CASO REAL: «si hay movimiento en el recibidor
      // enciende la luz de la cocina 5 minutos». Los 5 minutos se tiraban sin
      // avisar y la luz se quedaba encendida para siempre. Con encender no hay
      // duda —nadie enciende algo «dentro de» sin decirlo—: es encender, esperar
      // y apagar lo mismo. Solo con encender y sin conector de espera («dentro
      // de», «pasados»): «apaga el aire 10 minutos» sigue sin adivinarse.
      final apagaSola = verbo == TipoAccion.encender &&
          a.retardo == null &&
          s.duracion != null &&
          a.entidades.every((e) => e.dominio != 'script' && e.dominio != 'scene');
      if (apagaSola) {
        acciones.add(Accion(
          entidades: a.entidades,
          tipo: TipoAccion.apagar,
          textoOriginal: s.texto,
        )..retardo = s.duracion);
      }

      // LO QUE SOBRA JUNTO A LA ORDEN TAMBIEN PUEDE SER UNA CONDICION.
      //
      // CASO REAL: «enciende aire salón CON LA PUERTA
      // CERRADA y la temperatura salón mayor que 28» se quedaba solo con la
      // temperatura. Con «cuando» o con «si» salian las dos; con «con», sin
      // marca ninguna o en gerundio, la puerta desaparecia: la
      // misma intencion producia una automatizacion distinta segun el orden de
      // las palabras.
      //
      // El porque: el motor decidia si un trozo es condicion
      // POR DONDE APARECE —hace falta una coma, una «y», un «cuando»— en vez de
      // por LO QUE ES. «la puerta cerrada» es un aparato suyo mas un estado:
      // eso es una condicion lleve marca o no.
      //
      // Esta regla ya estaba escrita dos veces —«lo que quede delante puede ser
      // el disparador» en las opciones y en los avisos—. Esta es la tercera, la
      // de las acciones, y no toca ni una palabra de ningun diccionario.
      //
      // EL CANDADO: solo cuenta si resuelve a una entidad DISTINTA de la que ya
      // se enciende y con estado o umbral propio. Perder una condicion es malo;
      // inventarse una es peor.
      // Y SOLO SI DICE ALGO QUE NO SEA UN AJUSTE DEL PROPIO APARATO.
      //
      // «…en modo frio a 24 grados con ventilador medio» dejaba de sobrante
      // «ventilador» y «24», y de ahi salia una condicion inventada:
      // «Ventilador habitación == 24 grados», sobre un `fan` que ni existe en
      // la frase —y encima `unavailable`—. Eso ya estaba entendido y absorbido
      // como `fan_mode` y `temperature` del climatizador.
      // La espera ya usada —«5 minutos», «pasados 5 minutos»— no sobra: si se
      // dejaba, salia «no he usado: la de la 5 minutos» sobre una espera que
      // estaba en el YAML.
      final usada = apagaSola || a.retardo != null
          ? sinDuracion(doblar(limpio).replaceAll(_rxRetardo(), ' '))
          : limpio;
      // LO YA ABSORBIDO COMO AJUSTE NO SOBRA.
      //
      // CASO REAL: «encender el aire acondicionado del salón en
      // modo frío a 20 grados». «modo frío» y «20 grados» ya eran el modo y la
      // temperatura del aire, pero como «acondicionado» no estaba en el nombre,
      // el resto entero se miraba como condición y salía «<un sensor con “modo” en el nombre> == 20
      // grados» (por la palabra «modo»). Se quitan del resto los ajustes que
      // la acción ya se quedó; lo que quede es lo de verdad sobrante.
      final restoCrudo = _sinAjustesAbsorbidos(_loQueSobra(usada, destino), a.ajustes);
      final sobra = _diceAlgoMas(restoCrudo) ? restoCrudo : '';
      if (sobra.isNotEmpty) {
        final req = _requisito(
          Segmento(texto: sobra, corte: s.corte, posicion: s.posicion),
          casa,
        );
        final yaEsta = req != null &&
            req.entidades.every((e) => destino.any((d) => d.id == e.id));
        if (req != null && !yaEsta && (req.estado != null || req.valor != null)) {
          _avisar(avisos, req);
          situacion.add(req);
        } else if (_diceAlgoMas(sobra)) {
          // NI SE USA NI SE CALLA. Presentar la automatizacion como correcta
          // habiendo dejado fuera algo que el usuario escribio es peor que
          // preguntar. Esto NO es un «no entiendo» —la
          // automatizacion sale igual— es un «esto me lo he dejado».
          noUsados.add(sobra.trim());
        }
      }
      continue;
    }

    // Sin verbo: ¿solo ajustes? Entonces es del anterior.
    //
    // SALVO QUE EMPIECE POR «CUANDO». «enciende el aire CUANDO la temperatura
    // pase de 32» se partia bien, pero el segundo trozo se comia como AJUSTE
    // del aire: «temperatura» esta en la tabla de ajustes de un climatizador y
    // «32» es un numero, asi que parecia «ponlo a 32 grados». Volvia a salir la
    // orden directa con `temp=32` que estabamos arreglando, por otra puerta.
    //
    // Un ajuste no dice «cuando». La palabra lo separa.
    if (acciones.isNotEmpty &&
        !empiezaPorDisparador(s.texto) &&
        _soloAjustes(ps, s)) {
      _absorberAjustes(s, acciones.last.ajustes);
      continue;
    }

    // «ENCIENDE A Y B»: LO DE DETRAS DE LA «Y» ES OTRO APARATO DE LA MISMA
    // ORDEN, NO UNA CONDICION.
    //
    // La frase: «enciende la luz del garaje y el extractor del
    // garaje». El motor encendia solo la luz y metia el extractor en el
    // `if`: «and is_state('fan.extractor', 'on')». Exigia que estuviera YA
    // encendido para encender la otra, justo lo contrario de lo pedido.
    //
    // Un trozo detras de una «y» que no trae verbo, ni estado, ni numero, no
    // describe ninguna situacion: solo nombra. Y lo unico que hay al lado que
    // pueda nombrar es la orden de delante.
    //
    // LOS CANDADOS: tiene que venir de una «y» y del segmento pegado al de la
    // orden; sin palabras de estado, valores ni duraciones; y con una accion
    // antes de la que copiar el aparato.
    if (verbo == null &&
        s.corte == Corte.conjuncion &&
        acciones.isNotEmpty &&
        posicionDeLaUltimaAccion == s.posicion - 1 &&
        s.valores.isEmpty &&
        s.duracion == null &&
        ps.isNotEmpty &&
        ps.every((p) => !_estados.containsKey(p))) {
      final tambien = _resolverDestino(
          _nombreDelAparato(limpio).join(' '), casa, verboDeLaUltimaAccion);
      final yaEstaban = acciones.last.entidades.map((e) => e.id).toSet();
      final nuevas = tambien.where((e) => !yaEstaban.contains(e.id)).toList();
      if (nuevas.isNotEmpty) {
        Traza.resuelta('ACCION · y tambien', s.texto, nuevas);
        acciones.last.entidades.addAll(nuevas);
        posicionDeLaUltimaAccion = s.posicion;
        continue;
      }
    }

    // Si no, describe la situación.
    var req = _requisito(s, casa);

    // UN ESTADO SUELTO ES DEL APARATO QUE SE ACABA DE NOMBRAR.
    //
    // CASO REAL: «apaga el aire salón, SI ESTA
    // ENCENDIDO, todas las persianas cerradas…» tumbaba la frase entera con un
    // «No encuentro ningun aparato con ese nombre». Y es que ese trozo no
    // nombra ninguno: habla del aire de la frase de al lado, como se habla.
    //
    // DOS CANDADOS, y hacen falta los dos:
    //   1. el trozo NO puede tener ni una palabra que no sea estado —si dice
    //      «la puerta abierta», la puerta manda—;
    //   2. tiene que haber UN solo aparato nombrado antes, y que pueda estar
    //      en ese estado. Con dos, no se adivina.
    if (req == null && acciones.isNotEmpty) {
      final soloEstado = ps.isNotEmpty && ps.every(_estados.containsKey);
      final antes = acciones.last.entidades;
      if (soloEstado && antes.length == 1) {
        req = Requisito(
          entidades: antes,
          textoOriginal: s.texto,
          estado: _estados[ps.firstWhere(_estados.containsKey)],
          duracion: s.duracion,
        );
      }
    }

    if (req == null) {
      if (s.palabrasContenido.isNotEmpty) {
        avisos.add(_noConozco(_soloNombres(limpio), casa));
      }
      continue;
    }
    _avisar(avisos, req);
    situacion.add(req);
  }

  calendario = _sinHoraQueEraAltura(texto, calendario, acciones);

  return Automatizacion(
      frase, situacion, acciones, avisos, calendario, mando)
    ..noUsados.addAll(noUsados)
    ..notas.addAll(notas);
}

/// «sube la persiana AL 20»: el 20 es la altura, no las ocho de la tarde.
///
/// CASO REAL. «al» es marca de hora en el diccionario
/// («al mediodia», «al 20:30»), y tambien la preposicion de la altura. Si la
/// UNICA hora de la frase sale de una marca de una palabra, sin minutos, y ese
/// mismo numero ya es la altura de una persiana, no es una hora: se quita.
Calendario _sinHoraQueEraAltura(
    String texto, Calendario cal, List<Accion> acciones) {
  final instante = cal.instante;
  if (instante == null || cal.desde != null) return cal;
  final h = int.tryParse(instante.split(':').first);
  if (h == null || !instante.endsWith(':00:00')) return cal;
  final esAltura = acciones.any((x) =>
      x.ajustes.posicion == h &&
      x.entidades.isNotEmpty &&
      x.entidades.every((e) => e.dominio == 'cover'));
  if (!esAltura) return cal;
  final marcas = Vocabulario.cargar().horaMarca.keys;
  final cortas = marcas.where((m) => !m.trim().contains(' ')).toList();
  final largas = marcas.where((m) => m.trim().contains(' ')).toList();
  final t = doblar(texto);
  final porCorta = cortas.isNotEmpty &&
      RegExp(r'\b(?:' + patronDe(cortas) + r')\s+' + '$h' + r'\b(?![:.h]\d)')
          .hasMatch(t);
  final porLarga = largas.isNotEmpty &&
      RegExp(r'\b(?:' + patronDe(largas) + r')\s+0?' + '$h' + r'\b').hasMatch(t);
  if (!porCorta || porLarga) return cal;
  return Calendario(
    desde: cal.desde,
    hasta: cal.hasta,
    instante: null,
    dias: cal.dias,
    diasSeguros: cal.diasSeguros,
    evento: cal.evento,
    desfaseSegundos: cal.desfaseSegundos,
  );
}

/// REGLA: un nombre que no esta en la casa ni en el diccionario no se usa.
///
/// Se dice QUE palabra no se conoce, no un «no entiendo» generico. Si el
/// usuario llama «manolo» a una persiana, la respuesta util es «no conozco
/// manolo», porque entonces sabe que tiene que renombrarla en Home Assistant
/// o decirla de otra forma. Un «no entiendo la frase» no le dice nada.
/// Las palabras que pretenden nombrar algo: fuera duraciones, numeros y
/// verbos. Sin esto, «manolo por 10s» se quejaba de «por» y de «10s», que si
/// estaban entendidos —son la duracion— y solo hacian ruido en el aviso.
List<String> _soloNombres(String texto) {
  final voc = Vocabulario.cargar();
  // Fuera tambien los valores con su comparador: «viento mas de 90km» se
  // quejaba de «mas», que si estaba entendido.
  // Por posicion, no por `replaceAll`: con acento —«más de 90km»— el texto
  // doblado del valor no se encuentra en el original y el aviso volvia a
  // quejarse de «mas».
  final limpio = sinValores(sinDuracion(texto));
  // Fuera tambien las palabras de GRAMATICA: «mas», «de», «menos», «durante».
  //
  // Si por lo que sea el umbral no se consume entero —una frase larga, un
  // espacio raro del teclado del movil—, quedaba un «mas» suelto y el motor
  // decia «no conozco mas: no esta en tu Home Assistant». Eso es mentira y
  // ademas desconcierta: «mas» no es el nombre de ningun aparato en ninguna
  // casa. Nunca puede salir en ese aviso.
  final gramatica = <String>{
    for (final f in voc.comparadores.keys) ...f.split(' '),
    for (final f in voc.antesDeTiempo.keys) ...f.split(' '),
    for (final f in voc.retardo.keys) ...f.split(' '),
    ...voc.unidades.keys,
    ...voc.tiempo.keys,
  };
  return palabras(limpio)
      .where((p) => !voc.verbos.containsKey(p))
      .where((p) => !gramatica.contains(p))
      .where((p) => !RegExp(r'^\d').hasMatch(p))
      .toList();
}

String _noConozco(List<String> palabrasTexto, Instalacion casa) {
  final voc = Vocabulario.cargar();
  final desconocidas = <String>[];
  // Palabras que SÍ están en el diccionario pero que no existen en la casa:
  // «radiador invitados» cuando no hay ningún radiador. No es lo mismo «no sé qué
  // es eso» que «sé lo que es y no lo tienes», y lo que hay que hacer después
  // es distinto: una se arregla diciéndolo de otra forma, la otra no.
  final conocidasSinAparato = <String>[];
  for (final p in palabrasTexto) {
    if (p.length < 3) continue;
    // Aqui tambien: una palabra puede no estar en ningun nombre y aun asi
    // señalar aparatos por su  —«llueve» son ocho sensores de
    // precipitacion—. Decir «no lo tienes» seria mentir.
    if (casa.buscar(p).isNotEmpty) continue;
    if (casa.buscar(p, paraSituacion: true).isNotEmpty) continue;
    // Y LOS SCRIPTS, QUE SIN VERBO NO SE MIRAN.
    //
    // «pon el aire recibidor frio» contestaba «se lo que es frio, pero no tienes
    // ninguno» teniendo OCHO scripts suyos que empiezan por «frio» —«frio full
    // aire recibidor», «frio mediano aire recibidor»…—. Tres encajaban igual de
    // bien y por eso no se elegia, que esta bien; lo que estaba mal era
    // decirle que no tiene nada. Viendolos, la respuesta pasa a ser la de
    // abajo: cuales son, para que diga con cual se queda.
    if (casa.buscar(p, verbo: 'encender').isNotEmpty) continue;
    // Las CLASES tambien cuentan. «ventana» no esta en `conceptos` pero si en
    // `clases` —es la `device_class` window— y decir «no conozco ventana»
    // teniendo tres scripts que la nombran es mentir sobre lo que sabe.
    final enDiccionario = formasSingulares(p).any((f) =>
        voc.conceptos.containsKey(f) ||
        voc.verbos.containsKey(f) ||
        voc.estados.containsKey(f) ||
        voc.modosClima.containsKey(f) ||
        voc.velocidades.containsKey(f) ||
        voc.clases.containsKey(f) ||
        voc.presencia.containsKey(f));
    if (enDiccionario) {
      conocidasSinAparato.add(p);
    } else {
      desconocidas.add(p);
    }
  }
  if (desconocidas.isEmpty && conocidasSinAparato.isNotEmpty) {
    return voc.msg('no_tienes', {
      'palabras': conocidasSinAparato.map((d) => '«$d»').join(', '),
    });
  }
  if (desconocidas.isEmpty) {
    // «No encuentro ningun aparato» es MENTIRA cuando lo que pasa es que hay
    // varias. Con «humedad salón», «humedad cocina» y «humedad fuera», decir
    // «humedad» a secas no señala a ninguna.
    //
    // Decirlo y ENSEÑAR CUALES convierte un callejon sin salida en una
    // pregunta que se contesta con una palabra. El motor viejo elegia uno a
    // ciegas y acertaba a veces; eso es lo que no queremos.
    final juntas = palabrasTexto.join(' ');
    // SE PREGUNTA COMO PREGUNTO LA ACCION, O LA EXPLICACION NO EXPLICA.
    //
    // Esto solo corre cuando no ha salido NADA. Preguntando sin verbo, «aire
    // recibidor frio» se resuelve tan ricamente al climatizador y este bloque se
    // saltaba entero, para acabar diciendo «no encuentro ningun aparato». Con
    // verbo entran sus tres scripts «frio … aire recibidor» y ahi es donde esta
    // el empate de verdad, que es lo que hay que contarle.
    final indeciso =
        casa.mejor(juntas) == null || casa.mejor(juntas, verbo: 'encender') == null;
    if (juntas.isNotEmpty && indeciso) {
      // TAMBIEN LAS QUE ENCAJAN SOLO POR SU CLASE.
      //
      // «llueve» no esta en el nombre de ningun sensor: quien sabe que ocho
      // sensores miden precipitacion es Home Assistant, con su `device_class`.
      // Sin mirar ahi, el aviso decia «se lo que es llueve, pero no tienes
      // ninguno» teniendo ocho delante, que es mentir.
      // Las que se han quedado a la par de la primera. Si no hay dos, esta
      // lista no explica nada y se prueba en otro sitio.
      List<String> empatadas(List<Coincidencia> cs) {
        if (cs.length < 2) return const [];
        final tope = cs.first.puntos;
        return cs
            .where((c) => c.puntos >= tope - 10)
            .take(5)
            .map((c) => '«${c.entidad.nombre}»')
            .toList();
      }

      // Por nombre, por lo que mide, y por ultimo con un verbo, que es la
      // unica forma de que se vean los SCRIPTS: sin verbo estan excluidos, y
      // los suyos son la respuesta a media frase —«pon el aire recibidor frio»
      // empata entre «frio full aire recibidor», «frio mediano aire recibidor» y
      // «frio flojo aire recibidor»—.
      // SOLO EXPLICA LA BUSQUEDA QUE NO SUPO DECIDIR. Las que si se deciden
      // no tienen ningun empate que contar: contaban el suyo —«aire recibidor»,
      // «aire salón», que estan a 8 puntos— y tapaban el empate de verdad.
      for (final cs in [
        if (casa.mejor(juntas) == null) casa.buscar(juntas),
        // El verbo antes que la medida: una frase con verbo es una orden, y
        // el empate que hay que contarle es entre lo que se puede HACER.
        if (casa.mejor(juntas, verbo: 'encender') == null)
          casa.buscar(juntas, verbo: 'encender'),
        if (casa.mejor(juntas, paraSituacion: true) == null)
          casa.buscar(juntas, paraSituacion: true),
      ]) {
        final cerca = empatadas(cs);
        if (cerca.length > 1) {
          return voc.msg('ambiguo', {'opciones': cerca.join(', ')});
        }
      }
    }
    return voc.msg('sin_aparato');
  }
  final lista = desconocidas.map((d) => '«$d»').join(', ');
  return voc.msg('no_conozco', {'palabras': lista});
}

/// El retardo de una accion: «dentro de 10 minutos», «despues de 5 minutos».
///
/// Solo cuenta con esos conectores. Un «apaga el aire 10 minutos» a secas es
/// ambiguo y no se adivina: mas vale no poner retardo que poner uno inventado.
/// Los conectores y las unidades salen del diccionario del idioma: en aleman
/// se dice «in 10 minuten» y en neerlandes «over 10 minuten».
RegExp _rxRetardo() {
  final voc = Vocabulario.cargar();
  return RegExp(
    r'\b(?:' +
        patronDe(voc.retardo.keys) +
        r')\s+(\d+\s*(?:' +
        patronDe(voc.tiempo.keys) +
        r'))\b',
    caseSensitive: false,
  );
}

/// «cualquiera de», «alguna», «al menos una». Por defecto se exigen TODAS.
bool _pideCualquiera(String texto) => RegExp(
      r'\b(?:' + patronDe(Vocabulario.cargar().cualquiera.keys) + r')\b',
      caseSensitive: false,
    ).hasMatch(doblar(texto));

/// Apunta el aviso si ese estado no puede darse nunca.
/// SI EL APARATO NO RESPONDE, SE DICE.
///
/// Su caso (21-08-2026): «enciende solar assistant» montaba la orden sobre
/// `switch.enchufe_ejemplo_1`, que lleva dias en `unavailable`. El YAML
/// salia perfecto, la llamada se mandaba, Home Assistant no hacia nada y el
/// usuario se quedaba creyendo que lo habia encendido. Su peticion, textual:
/// «si no esta disponible, el motor deberia avisar».
///
/// No se bloquea la orden: puede que el aparato vuelva en un minuto, y una
/// automatizacion se escribe para cuando el aparato este. Solo se avisa.
void _avisarSiNoResponde(List<String> notas, List<Entidad> destino) {
  final caidas = destino.where((e) => !e.disponible).toList();
  if (caidas.isEmpty) return;
  final voc = Vocabulario.cargar();
  final que = caidas.map((e) => '«${e.nombre}»').join(', ');
  final m = voc.msg('no_responde', {'que': que});
  if (m.isNotEmpty && !notas.contains(m)) notas.add(m);
}

void _avisar(List<String> avisos, Requisito r) {
  final m = _estadoImposible(r);
  if (m != null && !avisos.contains(m)) avisos.add(m);
}

/// ¿Ese aparato puede estar en ese estado ALGUNA VEZ?
///
/// El usuario tiene una camara llamada «invitados», asi que «invitados 8s» ganaba por
/// nombre exacto. Pero una camara publica `recording`, `streaming` o `idle`:
/// nunca `on`. La automatizacion saldria perfecta y **no saltaria jamas**, que
/// es el peor fallo posible porque no da ningun error.
///
/// Se mira lo que el aparato publica DE VERDAD ahora mismo, no una tabla
/// escrita a mano: si su estado actual no es ni el pedido ni `on`/`off`, y su
/// dominio no es de los que traducen —una persiana dice `open`, no `on`—,
/// entonces el estado pedido no existe para el.
String? _estadoImposible(Requisito r) {
  if (r.entidades.length != 1 || r.valor != null) return null;
  // Sin estado dicho, el motor escribe `to: "on"` por defecto. Ese defecto es
  // el que hay que comprobar: es exactamente lo que salia para la camara.
  final estado = r.estado ?? 'on';
  if (estado != 'on' && estado != 'off') return null;
  final e = r.entidades.single;
  // Estos traducen: «abierta» es `open` en un cover y `locked` en un lock.
  const traducen = {'cover', 'lock', 'climate', 'valve', 'water_heater'};
  if (traducen.contains(e.dominio)) return null;
  if (!e.disponible) return null;
  final ahora = e.estado.toLowerCase();
  if (ahora == 'on' || ahora == 'off') return null;
  return Vocabulario.cargar().msg('nunca_saltaria', {
    'que': '«${e.nombre}» (${e.id}) publica «${e.estado}», no «$estado»',
  });
}

/// «cuando llegue a casa», «cuando no haya nadie en casa».
///
/// AVISA SI NO PUEDE FUNCIONAR. Las tres `person` del usuario tienen
/// `device_trackers: []` y estado `unknown`: la automatizacion saldria
/// perfecta y no saltaria jamas. Es el mismo fallo silencioso que poner
/// `to: "open"` en un `binary_sensor`, y el peor de todos porque no da error:
/// simplemente no pasa nada.
/// Donde empieza el primer verbo de accion, o `null` si no hay ninguno.
///
/// Sobre el texto original: [doblar] cambia cada letra por otra pero nunca la
/// longitud, asi que el indice vale para los dos.
int? _principioDelVerbo(String texto) {
  final rx = RegExp(r'\b(?:' + patronDe(_verbosAccion.keys) + r')\b',
      caseSensitive: false);
  final m = rx.firstMatch(doblar(texto));
  return m?.start;
}

({Requisito requisito, String? aviso})? _presenciaDe(
    String texto, Instalacion casa) {
  final voc = Vocabulario.cargar();
  final h = doblar(texto);
  // «casa» tambien es del idioma: `home`, `zuhause`, `thuis`.
  if (!RegExp(r'\b(?:' + patronDe(voc.casa.keys) + r')\b').hasMatch(h)) {
    return null;
  }

  String? que;
  for (final p in palabras(texto)) {
    final v = voc.presencia[p];
    if (v != null) que = v;
  }
  final nadie = RegExp(r'\bnadie\b|\bnobody\b|\bno\s+hay\s+nadie\b').hasMatch(h);
  if (que == null && !nadie) return null;

  final personas =
      casa.entidades.where((e) => e.dominio == 'person').toList();
  if (personas.isEmpty) return null;

  final estado = nadie || que == 'irse' ? 'not_home' : 'home';
  final sinSeguimiento = personas.where((p) {
    final t = p.atributos['device_trackers'];
    return t == null || (t is List && t.isEmpty);
  }).toList();

  String? aviso;
  if (sinSeguimiento.length == personas.length) {
    aviso = voc.msg('nunca_saltaria', {
      'que': voc.msg('sin_dispositivo', {'nombre': personas.first.nombre}),
    });
  }

  return (
    requisito: Requisito(
      entidades: personas,
      textoOriginal: texto,
      estado: estado,
      cualquiera: !nadie,
    ),
    aviso: aviso,
  );
}

Duracion? _retardoDe(String texto) {
  final m = _rxRetardo().firstMatch(doblar(texto));
  return m == null ? null : duracionDe(m.group(1)!);
}

/// ¿Este trozo de frase es el del mando? Se compara con su nombre y con la
/// forma en que se dijo el clic, para no buscarle una entidad.
bool _hablaDelMando(String texto, DisparadorDispositivo m) {
  final ps = palabras(texto);
  if (ps.isEmpty) return false;
  final suyas = palabras(m.nombre);
  // Las palabras del clic salen del diccionario: son las mismas con las que se
  // reconocio el subtipo, asi que no hay dos listas que mantener.
  final delClic = <String>{
    for (final forma in Vocabulario.cargar().clics.keys) ...forma.split(' '),
  };
  return ps.every((p) =>
      suyas.contains(p) ||
      delClic.contains(p) ||
      RegExp(r'^\d+$').hasMatch(p));
}

List<Entidad> _resolverDestino(String texto, Instalacion casa,
    [String? verbo, bool paraSituacion = false, String? unidad]) {
  // OJO: aqui hubo un guardia que rechazaba la frase si ALGUNA palabra no
  // aparecia en ninguna entidad. Parecia razonable —«radiador invitados» resolvia
  // a una camara llamada «invitados»— pero rompio las dos casas a la vez: «fuga»,
  // «hay» o «acabada» no estan en ningun nombre y son perfectamente validas.
  // De 37 a 33 abajo y de 8 a 6 arriba. El filtro correcto va en el ganador,
  // no en la entrada: ver la cobertura minima en [Instalacion.mejor].
  final grupo = casa.grupo(texto);
  if (grupo.isNotEmpty) return grupo;
  final una = casa.mejor(texto,
      verbo: verbo, paraSituacion: paraSituacion, unidad: unidad);
  return una == null ? const [] : [una.entidad];
}

bool _soloAjustes(List<String> ps, Segmento s) {
  if (ps.isEmpty) return false;
  for (final p in ps) {
    if (_modosHvac.containsKey(p) ||
        _velocidades.containsKey(p) ||
        Vocabulario.cargar().ajustes.containsKey(p) ||
        RegExp(r'^\d+$').hasMatch(p)) {
      continue;
    }
    return false;
  }
  return true;
}

/// Encaja los ajustes con lo que el aparato ACEPTA de verdad.
///
/// Home Assistant publica `fan_modes`, `hvac_modes`, `preset_modes` y
/// `swing_modes` de cada climatizador. El aire del salón acepta
/// `['auto','high','med','low','quiet']`: no tiene «medium» —tiene «med»— y sí
/// tiene «quiet», que en mi tabla no existia.
///
/// Suponer los modos es inventar. Si el aparato dice cuales son, se usan esos;
/// y si el que se ha pedido no esta, se deja sin poner antes que mandar uno
/// que no existe.
void _ajustarAlAparato(Accion a) {
  if (a.entidades.isEmpty) return;

  // EN UNA PERSIANA, UN NUMERO PELADO ES UN PORCENTAJE.
  //
  // «pon la persiana del salón al 70» salia como `cover.set_cover_position`
  // SIN el `position: 70`, porque el 70 no llevaba el `%` escrito. Y «sube la
  // persiana al 70» salia como `cover.open_cover`, que la abre del todo: no es
  // lo que se pidio. Si se dice a que altura, la orden es ponerla ahi.
  if (a.entidades.every((x) => x.dominio == 'cover') &&
      a.ajustes.posicion == null) {
    for (final v in valoresDe(_sinHoras(sinDuracion(a.textoOriginal)))) {
      if (!v.esIgualdad) continue;
      if (v.unidad.isNotEmpty && !_esPorcentaje(v.unidad)) continue;
      if (v.numero < 0 || v.numero > 100) continue;
      a.ajustes.posicion = v.numero.round();
      break;
    }
  }
  // EN UN AIRE, UN NUMERO PELADO DE TEMPERATURA ES LA TEMPERATURA.
  //
  // CASO REAL: «enciende el aire del salón en frio A
  // 24» salia sin `temperature`; con «a 24 grados» si. Igual que la altura de
  // una persiana: sobre un climatizador, un numero sin unidad entre su minimo
  // y su maximo (`min_temp`/`max_temp`, que publica el aparato; si no los
  // publica, 7-35) es a cuanto ponerlo. Las horas y las duraciones se quitan
  // antes, para que «a las 8» o «10 minutos» no cuenten.
  if (a.entidades.isNotEmpty &&
      a.entidades.every((x) => x.dominio == 'climate') &&
      a.ajustes.temperatura == null &&
      a.tipo != TipoAccion.notificar) {
    final at = a.entidades.first.atributos;
    final minimo = (at['min_temp'] as num?)?.toDouble() ?? 7;
    final maximo = (at['max_temp'] as num?)?.toDouble() ?? 35;
    for (final v in valoresDe(_sinHoras(sinDuracion(a.textoOriginal)))) {
      if (!v.esIgualdad || v.unidad.isNotEmpty) continue;
      if (v.numero < minimo || v.numero > maximo) continue;
      a.ajustes.temperatura = v.numero;
      break;
    }
  }

  // Y si se dice la altura, la orden es PONERLA ahi, no abrirla del todo:
  // «sube la persiana al 70» no es `open_cover`, y «zet de persiana op 70%»
  // tampoco es `turn_on`. Diga lo que diga el verbo, con altura es posicion.
  if (a.ajustes.posicion != null &&
      a.tipo != TipoAccion.notificar &&
      a.tipo != TipoAccion.opcion &&
      a.entidades.isNotEmpty &&
      a.entidades.every((x) => x.dominio == 'cover')) {
    a.tipo = TipoAccion.posicion;
  }

  if (a.entidades.length != 1) return;
  final e = a.entidades.single;

  String? encaja(String? pedido, Object? soportados) {
    if (pedido == null || soportados is! List) return pedido;
    final lista = soportados.map((m) => m.toString()).toList();
    if (lista.contains(pedido)) return pedido;
    // Mismo comienzo: «medium» pedido, «med» soportado.
    for (final m in lista) {
      final a1 = doblarDuro(m);
      final b1 = doblarDuro(pedido);
      if (a1.startsWith(b1) || b1.startsWith(a1)) return m;
    }
    return null;
  }

  a.ajustes.ventilador =
      encaja(a.ajustes.ventilador, e.atributos['fan_modes']);
  a.ajustes.hvac = encaja(a.ajustes.hvac, e.atributos['hvac_modes']);
}

/// El texto sin las horas: «a las 8», «a la 1», «al 20:30».
///
/// CASO REAL: «a las 8 sube la persiana del salón»
/// salia con `position: 8`, y «pon la persiana al 50 a las 9» con
/// `position: 9`. En una persiana un numero pelado es su altura, pero el que va
/// detras de una marca de hora es la hora. Las marcas salen del diccionario
/// (`hora_marca`): las de varias palabras —«a las»— no dejan duda; las de una
/// sola —«al»— tambien sirven para la altura («al 70»), asi que con esas solo
/// se quita si la hora lleva minutos.
String _sinHoras(String texto) {
  final marcas = Vocabulario.cargar().horaMarca.keys.toList();
  if (marcas.isEmpty) return texto;
  final largas = marcas.where((m) => m.trim().contains(' ')).toList();
  var t = doblar(texto);
  if (largas.isNotEmpty) {
    t = t.replaceAll(
        RegExp(r'\b(?:' + patronDe(largas) + r')\s+\d{1,2}(?:[:.h]\d{2})?\b'),
        ' ');
  }
  t = t.replaceAll(
      RegExp(r'\b(?:' + patronDe(marcas) + r')\s+\d{1,2}[:.h]\d{2}\b'), ' ');
  return t;
}

void _absorberAjustes(Segmento s, Ajustes destino) {
  final ps = palabras(s.texto);
  final tieneModo = ps.contains('modo');
  for (var i = 0; i < ps.length; i++) {
    final p = ps[i];
    final hvac = _modosHvac[p];
    // «frío» es modo; «alto» es velocidad. «auto» solo es modo si va detrás de
    // «modo», porque suelto significa otra cosa en media frase.
    if (hvac != null && (p != 'auto' || tieneModo)) destino.hvac ??= hvac;
    final vel = _velocidades[p];
    if (vel != null) {
      final antes = i > 0 ? ps[i - 1] : '';
      // «silencio» o «fuerte» sueltos ya dicen velocidad: no hace falta que
      // vaya delante la palabra «ventilador». Es como se habla de un aire.
      final esInequivoca = !_modosHvac.containsKey(p) &&
          const {'quiet', 'high', 'low'}.contains(vel) &&
          p != 'auto';
      if (antes == 'ventilador' ||
          antes == 'velocidad' ||
          destino.hvac != null ||
          esInequivoca) {
        destino.ventilador ??= vel;
      }
    }
  }
  for (final v in s.valores) {
    final u = v.unidad;
    // «grados», «degrees», «grad»: lo dice el diccionario. El simbolo no.
    if (Vocabulario.cargar().ajustes[u] == 'temperatura' ||
        u.startsWith('°') ||
        u.startsWith('º')) {
      destino.temperatura ??= v.numero;
    } else if (_esPorcentaje(u)) {
      destino.posicion ??= v.numero.round();
    } else if (u.isEmpty &&
        ps.any((p) => Vocabulario.cargar().ajustes[p] == 'temperatura')) {
      destino.temperatura ??= v.numero;
    }
  }
}

/// «pase de cerrada a abierta», «cambie de apagado a encendido».
/// El verbo de cambio y los conectores salen del diccionario: en aleman es
/// «wechselt VON zu» y en ingles «goes FROM to».
RegExp _rxTransicion() {
  final voc = Vocabulario.cargar();
  return RegExp(
    r'\b(?:' +
        patronDe(voc.transicion.keys) +
        r')?\s*(?:' +
        patronDe(voc.horaDesde.keys) +
        r')\s+(\w+)\s+(?:' +
        patronDe(voc.horaHasta.keys) +
        r')\s+(\w+)\b',
    caseSensitive: false,
  );
}

({String? desde, String? hasta})? _transicionDe(String texto) {
  final m = _rxTransicion().firstMatch(doblar(texto));
  if (m == null) return null;
  final estados = Vocabulario.cargar().estados;
  final d = estados[m.group(1)!];
  final h = estados[m.group(2)!];
  if (d == null || h == null) return null;
  return (desde: d, hasta: h);
}

/// Lo que queda del segmento al quitar el verbo y el aparato ya resuelto.
///
/// Del texto ORIGINAL, para que conserve tildes y mayúsculas: lo que sobra
/// puede acabar siendo una condición, y esa se vuelve a analizar entera.
String _loQueSobra(String texto, List<Entidad> destino) {
  final voc = Vocabulario.cargar();
  final dominios = {for (final e in destino) e.dominio};
  final fuera = <String>{
    // «aire ACONDICIONADO»: la palabra dice el TIPO del aparato que ya se ha
    // elegido. Lo dice el diccionario (conceptos), no se clava aquí.
    for (final c in voc.conceptos.entries)
      if (dominios.contains(c.value)) c.key,
    for (final e in destino) ...[
      ...e.palabrasNombre,
      ...palabras(e.id.replaceAll(RegExp(r'[._]'), ' ')),
    ],
    ..._verbosAccion.keys,
  };
  final quedan = texto.split(RegExp(r'\s+')).where((w) {
    final d = doblarDuro(w);
    return d.isNotEmpty && !fuera.contains(d);
  });
  return quedan.join(' ').trim();
}

/// Quita del resto las palabras de los ajustes que la acción ya absorbió:
/// el modo, la velocidad, sus palabras («modo», «ventilador», «grados») y el
/// número de la temperatura o la posición que ya se usó.
String _sinAjustesAbsorbidos(String resto, Ajustes ajustes) {
  if (ajustes.vacio) return resto;
  final voc = Vocabulario.cargar();
  final usados = <double>{
    if (ajustes.temperatura != null) ajustes.temperatura!,
    if (ajustes.posicion != null) ajustes.posicion!.toDouble(),
  };
  return resto.split(RegExp(r'\s+')).where((w) {
    final d = doblarDuro(w);
    if (d.isEmpty) return false;
    if (ajustes.hvac != null && (_modosHvac.containsKey(d) || d == 'modo')) {
      return false;
    }
    if (ajustes.ventilador != null && _velocidades.containsKey(d)) return false;
    if (voc.ajustes.containsKey(d) || voc.unidades.containsKey(d)) {
      return false;
    }
    final n = double.tryParse(d.replaceAll(',', '.'));
    if (n != null && usados.contains(n)) return false;
    return true;
  }).join(' ').trim();
}

/// ¿Ese resto dice algo que no sea un ajuste del propio aparato?
///
/// «en modo frío, ventilador alto» sobra del nombre pero está perfectamente
/// entendido —son ajustes del climatizador—, así que avisar de eso sería ruido.
bool _diceAlgoMas(String texto) {
  final voc = Vocabulario.cargar();
  return palabras(texto).any((p) =>
      !_modosHvac.containsKey(p) &&
      !_velocidades.containsKey(p) &&
      !voc.ajustes.containsKey(p) &&
      !voc.unidades.containsKey(p) &&
      !RegExp(r'^\d').hasMatch(p));
}

/// DECIR POR DÓNDE NO ES DECIR QUÉ. El canal, con todas sus palabras.
///
/// CASO REAL: «avisa alexa salón cuando la temperatura
/// fuera sea mayor que 28» mandaba por el Echo del salón el mensaje
/// **«salón»**.
///
/// La regla anterior quitaba del mensaje la palabra GENÉRICA del canal —«alexa»,
/// «telegram»— y ahí se quedaba corta: «alexa salón» son dos palabras y las
/// dos son el canal, porque la segunda dice QUÉ Echo. Al quitar solo la primera,
/// la habitación se quedaba haciendo de mensaje. Antes del arreglo del día
/// anterior mandaba «alexa salón» entero, así que estaba mal por los dos
/// lados.
///
/// Aquí no hace falta ninguna lista: el canal ya está RESUELTO contra los
/// servicios que existen de verdad en la casa, y sus palabras están dentro
/// —`notify.alexa_media_echo_salon` son «alexa», «media», «echo» y
/// «salón»—. Si lo que queda son todas de ahí, el usuario ha dicho por dónde,
/// no qué. Vale para los seis idiomas y para cualquier Echo que tenga, sin
/// escribir un solo nombre en Dart.
String? _sinRepetirElCanal(String? mensaje, Canal canal) {
  if (mensaje == null) return null;
  final ps = palabras(mensaje);
  if (ps.isEmpty) return null;
  final suyas = <String>{
    ...palabras(canal.servicio.replaceAll(RegExp(r'[._]'), ' ')),
    ...palabras((canal.objetivo ?? '').replaceAll(RegExp(r'[._]'), ' ')),
    ...Vocabulario.cargar().canales.keys,
  };
  if (ps.every(suyas.contains)) return null;
  // «AVISO POR» NO ES UN MENSAJE.
  //
  // Sus dos casos (21-08-2026), frases distintas y el mismo resultado:
  //
  //   bateria nevera arriba menos de 20%, aviso por telegram
  //   puerta garaje abierta 3 minutos, aviso por telegram
  //     -> message: "aviso por"
  //
  // Al quitar «telegram» quedaba «aviso por», y eso se mandaba tal cual a
  // quien recibe la notificacion. Ya habia una regla para cuando solo queda el
  // canal, y otra que recorta la preposicion suelta POR DELANTE —«por mucho
  // calor»—, pero aqui la preposicion se queda al FINAL y delante va el propio
  // verbo de avisar.
  //
  // La prueba correcta no es de posicion: es si queda algo que DECIR. Un
  // mensaje son las palabras del usuario; el verbo con el que pide el aviso y
  // la preposicion del canal no lo son. Sin contenido, se devuelve null y el
  // generador de YAML pone el texto de la situacion, que es lo que quiere leer
  // quien recibe el aviso: «Nevera arriba Bateria < 20%».
  final verbos = Vocabulario.cargar().verbos;
  final vacias = Vocabulario.cargar().vacias;
  final sinContenido = ps.every((p) =>
      suyas.contains(p) ||
      vacias.containsKey(p) ||
      verbos.containsKey(p) ||
      verbos.containsKey(_sinPronombre(p)) ||
      _avisoSuelto.contains(doblarDuro(p)));
  return sinContenido ? null : mensaje;
}

/// Formas del sustantivo de avisar que no son verbo y por tanto no estan en
/// `verbos`: «aviso», «avisos», «notificacion»… Cortas y cerradas a proposito:
/// cualquier otra palabra es contenido del mensaje y no se toca.
const _avisoSuelto = <String>{
  'aviso', 'avisos', 'notificacion', 'notificaciones', 'alerta', 'alertas',
  'notice', 'notification', 'notifications', 'alert', 'alerts',
  'meldung', 'melding', 'aviso ', 'avis', 'avisos ',
};

/// UN `==` SOBRE ALGO QUE MIDE ES SIEMPRE UN FALLO.
///
/// La regla vieja era del propio usuario (2026-08-10): «humedad 80 % sale =
/// 80 %», un número sin comparador es igualdad. Y sobre un interruptor o una
/// posición está bien. Pero sobre un sensor que mide —temperatura, radiación,
/// consumo— una igualdad exacta solo es cierta en el instante en que el número
/// coincide clavado: es YAML válido, no da ningún error y **no salta jamás**.
///
/// Su corrección (2026-08-16): «lo de igual, pues sería siempre mejor igual o
/// mayor, o igual menor, así no hay dudas al disparador».
///
/// Poner `>` a todo no vale, porque la dirección no la dice la frase:
///
///     temperatura 32, enciende aire     va hacia ARRIBA   (ahora está a 30)
///     bateria 20, avisa                 va hacia ABAJO    (ahora está al 100)
///
/// Misma forma, dirección contraria. Y no hay que adivinarla: **la dice el
/// dato**. Home Assistant está publicando ahora mismo lo que marca ese sensor,
/// así que se compara el umbral con su valor de ahora. Eso no es inventar; es
/// mirar. Si el sensor no responde, o marca exactamente el umbral, no se toca
/// nada: se deja la igualdad y que se vea en el resumen.
///
/// Una igualdad DICHA con todas las letras —«igual a 80», «exactamente 80»— se
/// respeta siempre. El usuario la pidió.
Valor? _direccionDelUmbral(Valor? valor, List<Entidad> entidades) {
  if (valor == null || valor.comparador != Comparador.igual) return valor;
  if (entidades.isEmpty) return valor;
  final e = entidades.first;
  // Una persiana al 50 % es una posición, no un umbral que se cruza.
  if (e.dominio == 'cover') return valor;
  final ahora = double.tryParse(e.estado.replaceAll(',', '.'));
  if (ahora == null) return valor;
  if (ahora == valor.numero) return valor;

  final hacia = valor.numero > ahora ? Comparador.mayor : Comparador.menor;
  Traza.paso('UMBRAL · «${valor.textoOriginal}» sin comparador · '
      '${e.id} marca $ahora · se entiende ${hacia == Comparador.mayor ? 'sube a' : 'baja a'} '
      '${valor.numero} · SOURCE=${Fuente.estado.etiqueta}');
  return Valor(
    numero: valor.numero,
    comparador: hacia,
    unidad: valor.unidad,
    textoOriginal: valor.textoOriginal,
  );
}

Requisito? _requisito(Segmento s, Instalacion casa) {
  final ps = palabras(s.texto);

  // ¿Una transicion explicita? «pase de cerrada a abierta».
  final transicion = _transicionDe(s.texto);

  // El estado dicho: «cerradas», «abiertas», «encendido»…
  String? estado = transicion?.hasta;
  if (estado == null) {
    for (final p in ps) {
      final e = _estados[p];
      if (e != null) {
        estado = e;
        break;
      }
    }
  }

  // El aparato es lo que queda al quitar estado y magnitud.
  // Fuera tambien el valor con su comparador: «solar radiation MAS DE 600»
  // buscaba un aparato llamado «solar radiation mas». El numero ya se saco.
  //
  // SE CORTA POR POSICION, COMO LA DURACION. La frase: «temperatura fuera MÁS
  // de 32 grados, enciende aire salón». `Valor.textoOriginal` sale del texto
  // DOBLADO —«mas de 32 grados»—, asi que un `replaceAll` sobre el texto tal
  // cual lo escribio no encuentra «más de 32 grados» y el umbral se queda
  // dentro del nombre. El motor buscaba entonces «temperatura fuera mas
  // grados»: «fuera» dejaba de mandar y ganaba el grupo de las seis
  // «temperatura *», con un resumen en plural —«Temperaturas > 32»— que ademas
  // oculta lo que se ha elegido. Sin acento acertaba y con acento no.
  final textoAparato = sinValores(sinDuracion(s.texto));
  // «la puerta está abierta MENOS un minuto» (dictado): se quita «un minuto»
  // pero el «menos» suelto se quedaba en el nombre —«puerta menos»— y ganaban
  // las cuatro persianas. Si el trozo lleva tiempo o umbral, las palabras de
  // comparar y de tiempo son gramática, no nombre.
  final vocR = Vocabulario.cargar();
  final gramatica = (s.duracion != null || s.valores.isNotEmpty)
      ? <String>{
          for (final f in vocR.comparadores.keys) ...f.split(' '),
          for (final f in vocR.antesDeTiempo.keys) ...f.split(' '),
        }
      : const <String>{};
  final sinEstado = palabras(textoAparato)
      .where((p) => !_estados.containsKey(p) && !RegExp(r'^\d').hasMatch(p))
      .where((p) => !gramatica.contains(p))
      .toList();
  if (sinEstado.isEmpty) return null;

  final entidades = _resolverDestino(
      sinEstado.join(' '), casa, null, true, s.valores.isEmpty ? null : s.valores.first.unidad);
  if (entidades.isEmpty) return null;
  Traza.resuelta('SITUACION', s.texto, entidades);

  final valor = _direccionDelUmbral(
    s.valores.isEmpty ? null : s.valores.first,
    entidades,
  );

  // Un porcentaje sobre una persiana no es su estado, es su posición.
  String? atributo;
  if (valor != null &&
      entidades.first.dominio == 'cover' &&
      (valor.unidad == '%' || valor.unidad.isEmpty)) {
    atributo = 'current_position';
  }

  // «SI NO HAY MOVIMIENTO», «SIN MOVIMIENTO», «NO DETECTE MOVIMIENTO».
  //
  // CASO REAL: la negacion no se miraba y la frase
  // salia AL REVES: «si no hay movimiento en el recibidor apaga la luz» saltaba
  // con `to: "on"`, justo cuando habia alguien. El YAML era valido y no daba
  // error: el peor fallo. La palabra de negacion sale del diccionario y no
  // cuenta si forma parte del nombre del aparato («modo no molestar»).
  final voc = Vocabulario.cargar();
  final nombres = {for (final e in entidades) ...e.palabrasNombre};
  final negada = valor == null &&
      ps.any((p) => voc.negacion.containsKey(p) && !nombres.contains(p));
  if (negada) {
    const contrario = {
      'on': 'off', 'off': 'on', 'open': 'closed', 'closed': 'open',
      'locked': 'unlocked', 'unlocked': 'locked', 'home': 'not_home', 'not_home': 'home',
    };
    if (estado != null && contrario.containsKey(estado)) {
      estado = contrario[estado];
    } else if (estado == null && entidades.every((e) => e.dominio == 'binary_sensor')) {
      estado = 'off';
    }
  }

  // Con estado Y valor manda el valor: «persianas cerradas al 50%» compara la
  // posición, no el estado.
  return Requisito(
    entidades: entidades,
    textoOriginal: s.texto,
    estado: valor == null ? estado : null,
    valor: valor,
    atributo: atributo,
    duracion: s.duracion,
    cualquiera: _pideCualquiera(s.texto),
    estadoDesde: transicion?.desde,
  );
}

/// ¿El trozo solo nombra canales de aviso? «por telegram», «y por whatsapp».
bool _soloCanales(String texto) {
  final ps = palabras(texto);
  if (ps.isEmpty) return false;
  final canales = Vocabulario.cargar().canales;
  return ps.every(canales.containsKey);
}
