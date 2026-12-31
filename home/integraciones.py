"""Integraciones de IALABHOME: qué lleva cada casa y con qué datos.

Todo se pone desde la pantalla (Ajustes). Lo normal va en datos/integraciones.json; las claves
(contraseñas, tokens) van aparte, cifradas, en el almacén de secretos (home/secreto.py), y nunca
se devuelven a la pantalla: solo se dice si están puestas.

El CATALOGO dice qué pide cada integración; la pantalla de Ajustes se pinta a partir de él.
Las marcadas «nube» usan servicios de terceros por vías no oficiales: pueden dejar de funcionar
si el fabricante cambia algo, y se activan bajo la responsabilidad de cada uno.
"""
from __future__ import annotations

import json
import threading

from . import config
from .secreto import SecureSecretStore

_cerrojo = threading.RLock()

# tipo de campo: texto | numero | secreto | opcion | si_no | lista_json
CATALOGO: dict[str, dict] = {
    "zigbee": {
        "nombre": "Zigbee", "grupo": "Casa", "descripcion": "Luces, enchufes, sensores y persianas Zigbee con un coordinador USB o de red (Zigbee2MQTT va incluido).",
        "campos": [
            {"clave": "coordinador", "nombre": "Coordinador", "tipo": "texto",
             "ayuda": "Puerto USB (p. ej. /dev/ttyUSB0 o COM3) o de red (tcp://192.168.1.50:6638)."},
            {"clave": "adaptador", "nombre": "Tipo de coordinador", "tipo": "opcion",
             "opciones": ["auto", "zstack", "ember", "deconz", "zigate", "zboss"], "defecto": "auto",
             "ayuda": "Si no lo sabes, «auto»: IALABHOME lo averigua."},
        ],
    },
    "mqtt": {
        "nombre": "MQTT", "grupo": "Casa", "descripcion": "IALABHOME trae su propio servidor MQTT. Aquí se cambia su usuario o se usa otro de fuera.",
        "siempre": True,
        "campos": [
            {"clave": "usuario", "nombre": "Usuario", "tipo": "texto", "defecto": "ialabhome"},
            {"clave": "clave", "nombre": "Contraseña", "tipo": "secreto", "ayuda": "Vacío = se genera una sola la primera vez."},
            {"clave": "externo", "nombre": "Servidor MQTT de fuera (opcional)", "tipo": "texto",
             "ayuda": "Déjalo vacío para usar el de IALABHOME. Si lo pones (192.168.1.20:1883), no se arranca el propio."},
        ],
    },
    "tuya": {
        "nombre": "Tuya (por la red de casa)", "grupo": "Casa", "descripcion": "Enchufes, SAI, diferenciales y sensores Tuya, también los Zigbee de un gateway Tuya. "
                       "Con el correo y la contraseña de la app (Smart Life o Tuya Smart) trae solo todos los aparatos "
                       "y sus claves; después todo va directo por la red de casa. Para quitar la cuenta, borra el correo y guarda.",
        "campos": [
            {"clave": "correo", "nombre": "Correo de la cuenta", "tipo": "texto"},
            {"clave": "contrasena", "nombre": "Contraseña", "tipo": "secreto"},
            {"clave": "pais", "nombre": "Prefijo del país", "tipo": "texto", "defecto": "34"},
            {"clave": "aparatos", "nombre": "Aparatos", "tipo": "lista_json",
             "ayuda": 'Lista: [{"id": "...", "ip": "192.168.1.30", "clave": "clave local", "version": "3.3", "nombre": "Enchufe tele", '
                      '"entities": [{"id": 1, "platform": "switch", "friendly_name": "Enchufe tele"}]}]'},
        ],
    },
    "midea": {
        "nombre": "Aires Midea (por la red de casa)", "grupo": "Casa",
        "descripcion": "Aires acondicionados Midea (y marcas que usan su WiFi) directos por la red, sin nube.",
        "campos": [
            {"clave": "aparatos", "nombre": "Aires", "tipo": "lista_json",
             "ayuda": 'Lista: [{"nombre": "Aire salón", "ip": "192.168.1.50", "id": 123456789, "puerto": 6444, '
                      '"token": "…", "clave": "…"}]. El token y la clave se sacan una vez de la nube de Midea.'},
        ],
    },
    "camaras": {
        "nombre": "Cámaras", "grupo": "Casa",
        "descripcion": "Cualquier cámara con vídeo RTSP, foto por HTTP (snapshot) o vídeo MJPEG. Se ven en las tarjetas de cámara del panel.",
        "campos": [], "pantalla": "/ajustes#camaras",
    },
    "broadlink": {
        "nombre": "Broadlink", "grupo": "Casa", "descripcion": "Mandos por infrarrojos y radio (aires, cortinas, ventiladores).",
        "campos": [], "pantalla": "/ajustes#broadlink",
    },
    "red": {
        "nombre": "Aparatos con página propia (Shelly, Tasmota, WLED…)", "grupo": "Casa",
        "descripcion": "Busca en la red de casa los aparatos que traen su propia página web y los maneja directos, sin nube: "
                       "Shelly, Tasmota y WLED los reconoce solo. Con cualquier otro, «Enséñale el dispositivo»: abres su página "
                       "a través de IALABHOME y le enseñas sus órdenes (encender, temperatura, modo…) y sus datos (potencia, estado…).",
        "campos": [], "pantalla": "/ajustes#red",
    },
    "motor": {
        "nombre": "Integraciones traídas", "grupo": "Casa",
        "descripcion": "Las integraciones de tu casa anterior que IALABHOME no lleva de serie (un coche, unas placas, "
                       "cámaras…), traídas tal cual con su motor, que es libre. Cada una conserva a sus autores.",
        "campos": [],
    },
    "solar": {
        "nombre": "Placas solares", "grupo": "Energía",
        "descripcion": "Lo que producen los paneles cada día, si rinden lo que deberían y cuánto ahorras. Crece sola desde hoy.",
        "campos": [
            {"clave": "produccion", "nombre": "Sensor de producción (W o kW)", "tipo": "texto",
             "ayuda": "El nombre interno del sensor, p. ej. sensor.inversor_pv_power (lo ves en EDITAR → buscar aparato)."},
            {"clave": "consumo", "nombre": "Sensor de consumo de la casa (W o kW)", "tipo": "texto", "ayuda": "Opcional."},
            {"clave": "red", "nombre": "Sensor de la red (W, positivo = compras)", "tipo": "texto", "ayuda": "Opcional."},
            {"clave": "bateria", "nombre": "Batería: carga (%)", "tipo": "texto", "ayuda": "Opcional, si tienes batería."},
            {"clave": "bateria_potencia", "nombre": "Batería: potencia (W o kW)", "tipo": "texto", "ayuda": "Opcional."},
            {"clave": "bateria_signo", "nombre": "La potencia de la batería, en positivo, es…", "tipo": "opcion",
             "opciones": ["carga", "descarga"], "defecto": "descarga",
             "ayuda": "Cada inversor lo cuenta a su manera. Si en Solar sale «cargando» cuando está descargando, cámbialo."},
            {"clave": "aires", "nombre": "Aires acondicionados que van con las placas", "tipo": "numero",
             "ayuda": "Opcional. Con esto, Solar te dice cuántos aires más puedes encender con el sol de ahora."},
            {"clave": "aire_w", "nombre": "Lo que gasta cada aire (W)", "tipo": "numero", "defecto": 1000,
             "ayuda": "Unos 1000 W para uno de 3000 frigorías; mira la etiqueta si la tienes."},
            {"clave": "red_signo", "nombre": "La potencia de la red, en positivo, es…", "tipo": "opcion",
             "opciones": ["compra", "venta"], "defecto": "compra",
             "ayuda": "Lo normal: positivo = compras. Si en Solar sale «vendiendo» cuando compras, cámbialo."},
            {"clave": "radiacion", "nombre": "Sensor de radiación solar (W/m²)", "tipo": "texto",
             "ayuda": "Opcional, pero sin él no se puede saber si los paneles rinden poco (p. ej. el de la estación Ecowitt)."},
            {"clave": "radiacion_buena", "nombre": "Radiación de sol bueno (W/m²)", "tipo": "numero", "defecto": 350,
             "ayuda": "Por encima de esto, cinco minutos seguidos y con las placas dando lo mismo en W, el sol es «bueno»."},
            {"clave": "bateria_voltios", "nombre": "Batería: voltios", "tipo": "texto",
             "ayuda": "Opcional. Con él, Solar dice el riesgo de descarga."},
            {"clave": "bateria_v_alto", "nombre": "Riesgo alto por debajo de (V)", "tipo": "numero", "defecto": 24.4,
             "ayuda": "Con poco sol (placas por debajo de 300 W). 24,4 V en una batería de 24 V."},
            {"clave": "bateria_v_medio", "nombre": "Riesgo medio por debajo de (V)", "tipo": "numero", "defecto": 25.0,
             "ayuda": "25 V en una batería de 24 V."},
            {"clave": "kwp", "nombre": "Potencia de los paneles (kWp)", "tipo": "numero", "ayuda": "La suma de los paneles: 10 × 450 W = 4.5."},
            {"clave": "rendimiento", "nombre": "Rendimiento de la instalación", "tipo": "numero", "defecto": 0.8,
             "ayuda": "0.8 es lo normal (pérdidas de inversor, cables y calor)."},
            {"clave": "precio_kwh", "nombre": "Precio de la luz (por kWh, en tu moneda)", "tipo": "numero", "ayuda": "Opcional: para calcular lo ahorrado."},
            {"clave": "precio_venta_kwh", "nombre": "Lo que te pagan por lo que vendes (por kWh)", "tipo": "numero",
             "ayuda": "Opcional: la compensación de excedentes de tu factura."},
            {"clave": "precio_bateria_kwh", "nombre": "Precio de la batería (por kWh)", "tipo": "numero",
             "ayuda": "Opcional: para saber en cuántos años se paga. Si lo dejas vacío, 280 por kWh (orientativo de SolarLab)."},
            {"clave": "precio_paneles_kwp", "nombre": "Precio de los paneles (por kWp)", "tipo": "numero",
             "ayuda": "Opcional. Si lo dejas vacío, 720 por kWp (orientativo de SolarLab)."},
            {"clave": "avisar_sobra_w", "nombre": "Avisar cuando sobren (W)", "tipo": "numero",
             "ayuda": "Opcional: p. ej. 1500 → un Telegram al día cuando sobren 1500 W o más durante 10 minutos "
                      "(«buen momento para la lavadora»). Vacío = sin aviso; el semáforo se ve igual en la pestaña Solar."},
            {"clave": "prevision_manana", "nombre": "El sol de mañana (previsión)", "tipo": "opcion", "opciones": ["sí", "no"],
             "defecto": "sí", "ayuda": "Cuánto pueden dar las placas mañana, con la previsión de radiación (Open-Meteo) afinada con lo medido en tu casa."},
            {"clave": "aviso_manana_hora", "nombre": "Mandar «El sol de mañana» por Telegram a las", "tipo": "texto",
             "ayuda": "HH:MM, p. ej. 21:00. Vacío = no se manda."},
        ],
    },
    "inversores": {
        "nombre": "Inversores y baterías", "grupo": "Energía",
        "descripcion": "IALABSOLAR: lee el inversor directamente, sin nube ni Raspberry aparte: por el palito WiFi Solarman "
                       "(Deye, Sofar, Solis, Afore…), por la red (Huawei, Victron, y SMA, Fronius y demás que hablan SunSpec), "
                       "por cable RS485, o por el cable USB/RS232 de los Voltronic (Axpert, EASun, MPP Solar, PowMr, MUST…). "
                       "Pulsa «Buscar»: IALABHOME mira la red y los cables y te propone cuál es. En los Voltronic se cambian "
                       "desde la casa la prioridad de salida y la de carga; lo demás solo se lee.",
        "campos": [
            {"clave": "aparatos", "nombre": "Inversores", "tipo": "lista_json",
             "ayuda": "Se rellena con «Buscar en la red» → Añadir. A mano: [{\"nombre\": \"Inversor\", \"mapa\": \"deye_hybrid\", "
                      "\"conexion\": \"solarman\", \"ip\": \"192.168.1.50\", \"serie\": 2712345678, \"mppt\": 2, \"fases\": 1}]. "
                      "Por cable: \"conexion\": \"rtu\", \"cable\": \"/dev/ttyUSB0\", \"baudios\": 9600. "
                      "Voltronic: {\"nombre\": \"Inversor\", \"mapa\": \"voltronic\", \"cable\": \"/dev/hidraw0\"}."},
        ],
        "pantalla": "/ajustes#inversores",
    },
    "consumo": {
        "nombre": "Qué aparato gasta", "grupo": "Energía",
        "descripcion": "Con el medidor de consumo de toda la casa, IALABHOME aprende a reconocer los aparatos por sus saltos "
                       "de potencia (horno, lavadora, aire…) y te dice cuánto gasta cada uno. Sin enchufes medidores.",
        "campos": [
            {"clave": "potencia", "nombre": "Sensor de consumo de la casa (W o kW)", "tipo": "texto",
             "ayuda": "El de tu medidor (IAMMETER, Shelly EM, el del inversor…). Vacío = el de consumo de Placas solares."},
        ],
    },
    "iammeter": {
        "nombre": "IAMMETER", "grupo": "Energía", "descripcion": "Medidor de consumo de la casa (lectura local).",
        "campos": [{"clave": "ip", "nombre": "IP del medidor", "tipo": "texto"}],
    },
    "estacion": {
        "nombre": "Estación meteorológica", "grupo": "Tiempo",
        "descripcion": "Lee tu estación (Ecowitt, Davis, Tempest…) y, si quieres, manda sus datos a Wunderground, AWEKAS, CWOP, "
                       "Windy, Weathercloud y otros. Rellena solo los que uses.",
        "campos": [
            {"clave": "tipo", "nombre": "Cómo se lee la estación", "tipo": "opcion", "opciones": ["ecowitt", "recibir", "weatherlink_live", "davis_vantage", "tempest", "weather_display"], "defecto": "ecowitt", "ayuda": "ecowitt = Ecowitt / Fine Offset por la red (GW1000, GW1100, GW2000, WH2650, WN19…). recibir = la estación manda ella sus datos (Ecowitt, Ambient, Froggit, Bresser, Sainlogic, Misol…): en su app, «servidor personalizado» con la IP de IALABHOME, su puerto y la ruta /estacion/ecowitt (protocolo Ecowitt) o /estacion/wu (protocolo Wunderground). weatherlink_live = Davis WeatherLink Live. davis_vantage = Davis Vantage Pro2 / Vue por WeatherLinkIP o por cable. tempest = WeatherFlow Tempest. weather_display = lo que escribe Weather Display en clientraw.txt: vale para cualquier estación que lea Weather Display."},
            {"clave": "ip", "nombre": "IP de la estación (o el cable)", "tipo": "texto", "ayuda": "Ecowitt: vacío = la busca sola. Davis por cable: COM3 o /dev/ttyUSB0."},
            {"clave": "fichero", "nombre": "clientraw.txt de Weather Display", "tipo": "texto", "ayuda": "Solo con weather_display: la ruta del fichero o su dirección web (http://…/clientraw.txt)."},
            {"clave": "altitud", "nombre": "Altitud de la estación (m)", "tipo": "numero", "ayuda": "Para la presión al nivel del mar cuando la estación solo da la absoluta (Tempest)."},
            {"clave": "cubeta", "nombre": "Pluviómetro Davis", "tipo": "opcion", "opciones": ["0.01in", "0.2mm"], "defecto": "0.01in", "ayuda": "Solo Davis Vantage: lo que vale cada golpe de la cubeta."},
            {"clave": "wu_id", "nombre": "Wunderground: ID de la estación", "tipo": "texto"},
            {"clave": "wu_clave", "nombre": "Wunderground: clave de la estación", "tipo": "secreto"},
            {"clave": "pws_id", "nombre": "PWSWeather: ID de la estación", "tipo": "texto"},
            {"clave": "pws_clave", "nombre": "PWSWeather: clave (API key)", "tipo": "secreto"},
            {"clave": "wow_id", "nombre": "WOW (Met Office): Site ID", "tipo": "texto"},
            {"clave": "wow_clave", "nombre": "WOW: Authentication Key", "tipo": "secreto"},
            {"clave": "awekas_usuario", "nombre": "AWEKAS: usuario", "tipo": "texto"},
            {"clave": "awekas_clave", "nombre": "AWEKAS: contraseña", "tipo": "secreto"},
            {"clave": "cwop_indicativo", "nombre": "CWOP: indicativo (el que te dieron al apuntar la estación)", "tipo": "texto", "ayuda": "Usa la ubicación de la casa (Ajustes → Casa)."},
            {"clave": "windy_clave", "nombre": "Windy: API key de la estación", "tipo": "secreto"},
            {"clave": "windy_estacion", "nombre": "Windy: número de estación", "tipo": "texto", "ayuda": "Normalmente 0."},
            {"clave": "weathercloud_id", "nombre": "Weathercloud: WID", "tipo": "texto"},
            {"clave": "weathercloud_clave", "nombre": "Weathercloud: Key", "tipo": "secreto"},
            {"clave": "owm_clave", "nombre": "OpenWeatherMap: API key", "tipo": "secreto"},
            {"clave": "owm_estacion", "nombre": "OpenWeatherMap: station_id", "tipo": "texto", "ayuda": "El id que da OpenWeatherMap al registrar la estación."},
            {"clave": "meteotemplate_url", "nombre": "Meteotemplate: dirección de api.php", "tipo": "texto", "ayuda": "P. ej. https://tu-web/template/api.php"},
            {"clave": "meteotemplate_clave", "nombre": "Meteotemplate: contraseña de la API", "tipo": "secreto"}
        ],
        "pantalla": "/ajustes#estacion",
    },
    "voz": {
        "nombre": "Voz", "grupo": "Casa",
        "descripcion": "Manda a la casa hablando: enchufa a este equipo un altavoz con micrófono por USB (los de conferencia van muy bien) "
                       "y di «IALAB, apaga la luz del salón». Todo pasa en este equipo y sin internet; la primera vez baja el "
                       "modelo y la voz del idioma de la casa (español, inglés o portugués; unos 120 MB). Necesita Linux.",
        "campos": [
            {"clave": "nombre", "nombre": "Cómo se llama", "tipo": "texto", "defecto": "IALAB",
             "ayuda": "La palabra para llamarla. Se dice antes de la orden, o sola y luego la orden tras el pitido."},
            {"clave": "como_suena", "nombre": "Cómo suena el nombre", "tipo": "texto", "defecto": "ia lab, ya lab, y a lab, i a lab",
             "ayuda": "Palabras del idioma de la casa que suenan como el nombre, separadas por comas. Si el nombre es una palabra normal (casa, hola), déjalo vacío."},
            {"clave": "idioma", "nombre": "Idioma en que le hablas", "tipo": "opcion", "opciones": ["casa", "es", "en", "pt-BR"],
             "defecto": "casa", "ayuda": "es = español, en = inglés, pt-BR = portugués; casa = el idioma de la casa. Cambiar el idioma de la pantalla no lo cambia."},
            {"clave": "micro", "nombre": "Micrófono", "tipo": "texto", "defecto": "auto", "ayuda": "auto = el primero USB. O el de ALSA, p. ej. plughw:1,0. «ninguno» = este equipo no escucha."},
            {"clave": "altavoz", "nombre": "Altavoz", "tipo": "texto", "defecto": "auto", "ayuda": "auto = el primero USB. O el de ALSA, p. ej. plughw:1,0."},
            {"clave": "volumen_micro", "nombre": "Volumen del micrófono (%)", "tipo": "numero", "defecto": 90},
            {"clave": "volumen_altavoz", "nombre": "Volumen del altavoz (%)", "tipo": "numero", "defecto": 85},
            {"clave": "respuesta", "nombre": "Qué contesta", "tipo": "opcion", "opciones": ["corta", "larga"], "defecto": "corta",
             "ayuda": "corta = «Hecho» al momento; larga = dice lo que ha hecho (tarda unos segundos más)."},
            {"clave": "pitido", "nombre": "Pitido al oír el nombre", "tipo": "opcion", "opciones": ["si", "no"], "defecto": "si"},
            {"clave": "espera_orden", "nombre": "Segundos para decir la orden tras el pitido", "tipo": "numero", "defecto": 6},
            {"clave": "seguridad", "nombre": "Exigencia al oír el nombre (0-1)", "tipo": "numero", "defecto": 0.55,
             "ayuda": "Más alto = salta menos sin querer, pero hay que decirlo más claro."},
            {"clave": "modelo_url", "nombre": "Modelo para entender (dirección)", "tipo": "texto",
             "defecto": "https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
             "ayuda": "La de serie es la de español; si la casa está en inglés o portugués, baja sola la de ese idioma."},
            {"clave": "voz_url", "nombre": "Voz que contesta (dirección del .onnx)", "tipo": "texto",
             "defecto": "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx"},
        ],
    },
    "tiempo": {
        "nombre": "Previsión del tiempo", "grupo": "Tiempo", "descripcion": "Previsión de met.no para la ubicación de la casa (gratis, sin cuenta).",
        "campos": [],
    },
    "apagon": {
        "nombre": "Modo apagón", "grupo": "Energía",
        "descripcion": "Si se va la luz de la calle (y tienes SAI o baterías que mantengan encendidos este PC, el router y la "
                       "fibra), te avisa por Telegram (y por Alexa si pones los Echos) y, si lo eliges, apaga los aires y las luces. "
                       "Al volver la luz, espera unos minutos, avisa y vuelve a encender lo que apagó. Si no hay SAI ni baterías, "
                       "el PC se apaga con la luz y no se puede avisar. "
                       "No calcula cuánto aguanta la batería: con baterías de ácido el % no es fiable.",
        "campos": [
            {"clave": "sensor_red", "nombre": "Sensor de tensión de la red (V)", "tipo": "texto",
             "ayuda": "Vacío = el del inversor (Grid voltage), si lo encuentra."},
            {"clave": "voltios_min", "nombre": "Apagón por debajo de (V)", "tipo": "numero", "defecto": 180},
            {"clave": "interruptor_red", "nombre": "Interruptor de la red: apagado = apagón", "tipo": "texto",
             "ayuda": "Nombre interno del diferencial o interruptor con relé (varios, separados por comas). "
                      "Vacío = solo se mira la tensión."},
            {"clave": "segundos", "nombre": "Durante al menos (segundos)", "tipo": "numero", "defecto": 30},
            {"clave": "apagar", "nombre": "En un apagón, apagar", "tipo": "opcion",
             "opciones": ["no", "lo prescindible", "todos los aires y luces"],
             "defecto": "no", "ayuda": "«no» = solo avisa. Los enchufes no se apagan nunca."},
            {"clave": "no_apagar", "nombre": "Aires y luces que NO se apagan", "tipo": "texto",
             "ayuda": "Se marca abajo, en la lista."},
            {"clave": "prescindibles", "nombre": "Lo prescindible (nombres internos, separados por comas)", "tipo": "texto",
             "ayuda": "P. ej. climate.aire_salon, switch.termo. Nunca pongas la nevera ni el router."},
            {"clave": "reencender", "nombre": "Al volver la luz, encender lo que apagó", "tipo": "opcion",
             "opciones": ["sí", "solo las luces", "no"], "defecto": "sí",
             "ayuda": "«solo las luces» = los aires se quedan apagados."},
            {"clave": "minutos_vuelta", "nombre": "La luz tiene que llevar de vuelta (minutos)", "tipo": "numero", "defecto": 5,
             "ayuda": "Antes de dar el apagón por acabado y volver a encender."},
            {"clave": "alexa", "nombre": "Avisar también por Alexa (Echos, separados por comas)", "tipo": "texto",
             "ayuda": "P. ej. media_player.en_todas_partes. Vacío = solo Telegram."},
        ],
    },
    "costumbres": {
        "nombre": "Aviso de costumbres", "grupo": "Avisos",
        "descripcion": "Una vez al día, si la casa ve algo que haces casi cada día a la misma hora (o al anochecer), te lo "
                       "manda por Telegram y te propone automatizarlo. Cada costumbre se avisa una sola vez.",
        "campos": [{"clave": "hora", "nombre": "Hora del aviso", "tipo": "texto", "defecto": "20:00"}],
    },
    "aviso_momento": {
        "nombre": "Aviso al momento si algo deja de funcionar", "grupo": "Avisos",
        "descripcion": "Mira cada 5 minutos si algún aparato o servicio se ha desconectado o lleva demasiado rato sin "
                       "dar señal y te avisa en ese momento por Telegram y en la app del móvil, sin esperar a la ITV. "
                       "Avisa una sola vez de cada cosa, y otra cuando vuelve a funcionar. Los tiempos «callado a partir "
                       "de» son los de la ITV de la casa.",
        "campos": [],
    },
    "copias": {
        "nombre": "Copia de seguridad diaria", "grupo": "Casa",
        "descripcion": "Cada noche guarda autos, scripts, panel, nombres, ajustes, aparatos, historial y la red Zigbee. "
                       "Si algo se estropea, eliges el día y la casa vuelve a como estaba (se reinicia sola).",
        "campos": [
            {"clave": "hora", "nombre": "Hora de la copia", "tipo": "texto", "defecto": "03:30", "ayuda": "HH:MM."},
            {"clave": "dias", "nombre": "Días que se guardan", "tipo": "numero", "defecto": 14},
        ],
    },
    "itv": {
        "nombre": "ITV de la casa", "grupo": "Avisos",
        "descripcion": "Repasa cada día aparatos desconectados o callados, pilas, aparatos que no hacen caso, autos que "
                       "fallan y servicios que dejan de mandar datos. Activada, te manda por Telegram lo que encuentre "
                       "(solo si hay algo). La ITV se puede ver siempre en «Qué pasa».",
        "campos": [
            {"clave": "hora", "nombre": "Hora del aviso diario", "tipo": "texto", "defecto": "09:00", "ayuda": "HH:MM."},
            {"clave": "minutos_enchufados", "nombre": "Aparato enchufado sin comunicación a partir de (minutos)", "tipo": "numero",
             "defecto": 30, "ayuda": "Persianas, luces, enchufes: no contestan a Zigbee en este rato. Se aplica al reiniciar."},
            {"clave": "horas_pilas", "nombre": "Aparato de pilas sin comunicación a partir de (horas)", "tipo": "numero",
             "defecto": 25, "ayuda": "Movimiento, contactos, botones. Se aplica al reiniciar."},
            {"clave": "horas_temperatura", "nombre": "Sensor de temperatura sin datos a partir de (horas)", "tipo": "numero", "defecto": 2},
            {"clave": "horas_congelada", "nombre": "Temperatura que no cambia (dato congelado) a partir de (horas)", "tipo": "numero",
             "defecto": 6, "ayuda": "El sensor sigue hablando pero la temperatura es siempre la misma."},
            {"clave": "minutos_luz", "nombre": "Luz encendida a partir de (minutos)", "tipo": "numero", "defecto": 180},
            {"clave": "horas_servicio", "nombre": "Servicio sin mandar datos a partir de (horas)", "tipo": "numero", "defecto": 2,
             "ayuda": "Inversor, medidor, estación…"},
            {"clave": "pila_baja", "nombre": "Pila baja por debajo de (%)", "tipo": "numero", "defecto": 20},
            {"clave": "dias_pila", "nombre": "Avisar si a la pila le quedan menos de (días)", "tipo": "numero", "defecto": 14},
        ],
    },
    "telegram": {
        "nombre": "Telegram", "grupo": "Avisos", "descripcion": "Avisos al móvil: autos, caídas de Zigbee, diagnóstico diario.",
        "campos": [
            {"clave": "token", "nombre": "Token del bot", "tipo": "secreto", "ayuda": "Lo da @BotFather al crear el bot."},
            {"clave": "chats", "nombre": "Chats que reciben avisos", "tipo": "texto", "ayuda": "Números de chat separados por comas."},
        ],
    },
    "ewelink": {
        "nombre": "Sonoff (eWeLink)", "grupo": "Nube", "nube": True,
        "descripcion": "Aparatos Sonoff por la cuenta de eWeLink.",
        "campos": [
            {"clave": "usuario", "nombre": "Correo o teléfono", "tipo": "texto"},
            {"clave": "clave", "nombre": "Contraseña", "tipo": "secreto"},
            {"clave": "pais", "nombre": "Prefijo del país", "tipo": "texto", "defecto": "+34"},
        ],
    },
    "alexa": {
        "nombre": "Alexa", "grupo": "Nube", "nube": True,
        "descripcion": "Que los Echo hablen los avisos. Tras guardar, entra en la página Alexa para iniciar sesión.",
        "campos": [
            {"clave": "dominio", "nombre": "Amazon de", "tipo": "opcion", "opciones": ["amazon.es", "amazon.com", "amazon.de", "amazon.fr", "amazon.it", "amazon.co.uk"], "defecto": "amazon.es"},
            {"clave": "correo", "nombre": "Correo de Amazon", "tipo": "texto"},
            {"clave": "clave", "nombre": "Contraseña de Amazon", "tipo": "secreto"},
        ],
    },
    "wattseek": {
        "nombre": "Inversor WattSeek", "grupo": "Nube", "nube": True,
        "descripcion": "Inversor híbrido WattSeek por su nube: producción, batería y ajustes.",
        "campos": [
            {"clave": "usuario", "nombre": "Usuario", "tipo": "texto"},
            {"clave": "clave", "nombre": "Contraseña", "tipo": "secreto"},
            {"clave": "region", "nombre": "Región", "tipo": "opcion", "opciones": ["eu", "global"], "defecto": "eu"},
        ],
    },
    "mqtt_fuera": {
        "nombre": "Otro servidor MQTT (SolarAssistant…)", "grupo": "Casa",
        "descripcion": "Escuchar también el MQTT de otro aparato, como SolarAssistant (inversor, batería y placas) o "
                       "cualquiera que anuncie sus sensores como para Home Assistant. Aparecen solos, sin tocar el MQTT "
                       "propio ni el Zigbee.",
        "campos": [
            {"clave": "direccion", "nombre": "Dirección del servidor", "tipo": "texto",
             "ayuda": "IP y puerto, p. ej. 192.168.1.40:1883 (en SolarAssistant: Configuration → MQTT)."},
            {"clave": "usuario", "nombre": "Usuario", "tipo": "texto"},
            {"clave": "clave", "nombre": "Contraseña", "tipo": "secreto"},
            {"clave": "descubrimiento", "nombre": "Tema de los anuncios", "tipo": "texto", "defecto": "homeassistant",
             "ayuda": "Casi siempre homeassistant. Varios, separados por comas."},
        ],
    },
    "tunel": {
        "nombre": "Entrar desde fuera (Cloudflare)", "grupo": "Acceso",
        "descripcion": "Abrir IALABHOME desde fuera de casa con un túnel de Cloudflare (pide usuario y contraseña).",
        "campos": [{"clave": "token", "nombre": "Token del túnel", "tipo": "secreto"},
                   {"clave": "direccion", "nombre": "Dirección de fuera (para la app del móvil)", "tipo": "texto",
                    "ayuda": "La que abres desde fuera de casa, por ejemplo https://micasa.midominio.es"}],
    },
}


def _fichero():
    return config.DATOS / "integraciones.json"


def _leer_todo() -> dict:
    try:
        d = json.loads(_fichero().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _campos(nombre: str) -> list[dict]:
    return CATALOGO.get(nombre, {}).get("campos", [])


def activa(nombre: str) -> bool:
    if CATALOGO.get(nombre, {}).get("siempre"):
        return True
    return bool(_leer_todo().get(nombre, {}).get("activa"))


def datos(nombre: str, secretos: SecureSecretStore | None = None) -> dict:
    """Los datos de una integración, con sus claves (solo para uso interno, nunca para la pantalla)."""
    d = dict(_leer_todo().get(nombre, {}))
    secretos = secretos or SecureSecretStore()
    for c in _campos(nombre):
        if c["tipo"] == "secreto":
            d[c["clave"]] = secretos.get(f"integ.{nombre}.{c['clave']}") or ""
        elif c["clave"] not in d and "defecto" in c:
            d[c["clave"]] = c["defecto"]
    return d


def direccion_de_fuera() -> str:
    """La dirección pública de la casa (sin claves), para que la app del móvil entre desde fuera."""
    d = _leer_todo().get("tunel", {})
    v = str(d.get("direccion") or "").strip().rstrip("/") if d.get("activa", True) else ""
    return v if v.startswith("https://") or v.startswith("http://") else ""


def para_pantalla(secretos: SecureSecretStore | None = None) -> list[dict]:
    """Catálogo + lo puesto, sin las claves (de un secreto solo se dice si está puesto)."""
    from . import almacen
    almacen.registrar()                            # los paquetes instalados del almacén, como una más
    todo = _leer_todo()
    secretos = secretos or SecureSecretStore()
    salida = []
    for nombre, cat in CATALOGO.items():
        puesto = todo.get(nombre, {})
        valores = {}
        for c in cat.get("campos", []):
            if c["tipo"] == "secreto":
                valores[c["clave"]] = {"puesto": bool(secretos.get(f"integ.{nombre}.{c['clave']}"))}
            else:
                valores[c["clave"]] = puesto.get(c["clave"], c.get("defecto", ""))
        salida.append({"id": nombre, **{k: v for k, v in cat.items() if k != "campos"}, "campos": cat.get("campos", []),
                       "activa": activa(nombre), "puesta": nombre in todo, "valores": valores})
    return salida


def guardar(nombre: str, activa_: bool, valores: dict, secretos: SecureSecretStore | None = None) -> None:
    """Guarda una integración. Un secreto vacío no borra el que hay (para no tener que reescribirlo)."""
    if nombre not in CATALOGO:
        from . import almacen
        almacen.registrar()
    if nombre not in CATALOGO:
        raise ValueError(f"no conozco la integración «{nombre}»")
    secretos = secretos or SecureSecretStore()
    with _cerrojo:
        todo = _leer_todo()
        d = {"activa": bool(activa_)}
        for c in _campos(nombre):
            v = valores.get(c["clave"])
            if c["tipo"] == "secreto":
                if isinstance(v, str) and v.strip():
                    secretos.set(f"integ.{nombre}.{c['clave']}", v.strip())
                elif v is None or v == {"borrar": True}:
                    pass
                continue
            if c["tipo"] == "numero" and v not in (None, ""):
                v = float(v)
            if c["tipo"] == "si_no":
                v = bool(v)
            if c["tipo"] == "lista_json":
                if isinstance(v, str):
                    v = json.loads(v or "[]")
                if not isinstance(v, list):
                    raise ValueError(f"«{c['nombre']}» tiene que ser una lista")
            if c["tipo"] == "opcion" and v not in (None, "") and v not in c.get("opciones", []):
                raise ValueError(f"«{c['nombre']}»: «{v}» no es una opción")
            d[c["clave"]] = v if v is not None else c.get("defecto", "")
        todo[nombre] = d
        config.DATOS.mkdir(parents=True, exist_ok=True)
        tmp = _fichero().with_suffix(".tmp")
        tmp.write_text(json.dumps(todo, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_fichero())
