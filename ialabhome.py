"""IALABHOME: arranca la casa (servidor MQTT, Zigbee, integraciones, autos) y su pantalla.

    python ialabhome.py            (abre la pantalla en el navegador)
    python ialabhome.py --sin-abrir

La primera vez la pantalla lleva al asistente de bienvenida (/bienvenida): nombre de la casa,
ubicación, contraseña para entrar desde fuera e integraciones. Todo lo demás se pone en Ajustes.
"""
from __future__ import annotations

import json
import os
import secrets as _azar
import socket
import sys
import threading
import time
import webbrowser

if __name__ == "__main__" and "--con-reinicio" not in sys.argv:
    from home import vuelta             # lo primero: si una actualización dejó esto sin arrancar, vuelve a la de antes

    vuelta.al_arrancar()

from home import anterior, config, integraciones
from home.motor import Casa
from home.secreto import SecureSecretStore
from home.web import arrancar_en_hilo, servidor


def _ip_local() -> str:
    """IP de este PC en la red de casa (sin mandar nada: solo se pregunta qué salida usaría)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _registro():
    """Traza a datos/ialabhome.log (y a la consola si la hay)."""
    config.DATOS.mkdir(parents=True, exist_ok=True)
    fichero = open(config.DATOS / "ialabhome.log", "a", encoding="utf-8", buffering=1)

    def escribir(linea: str) -> None:
        fichero.write(linea + "\n")
        if sys.stdout is not None:
            try:
                print(linea, flush=True)
            except (OSError, ValueError):
                pass

    return escribir


def _buscar_puerto(puerto: int) -> str:
    """Primera IP de la red de casa con ese puerto abierto (la estación Ecowitt usa el 45000)."""
    import concurrent.futures

    base = _ip_local().rsplit(".", 1)[0]

    def prueba(ip: str):
        try:
            with socket.create_connection((ip, puerto), 0.4):
                return ip
        except OSError:
            return None

    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        for ip in ex.map(prueba, [f"{base}.{i}" for i in range(1, 255)]):
            if ip:
                return ip
    return ""


def _ubicacion() -> tuple[float, float] | None:
    u = config.leer().get("ubicacion") or {}
    try:
        return float(u["lat"]), float(u["lon"])
    except (KeyError, TypeError, ValueError):
        return None


# --- integraciones (cada una solo si está activa en Ajustes) ------------------------------------

def _mqtt_fuera(casa: Casa, secretos: SecureSecretStore) -> None:
    """Otro servidor MQTT que solo se escucha (SolarAssistant…): sus anuncios dan los aparatos."""
    if not integraciones.activa("mqtt_fuera"):
        return
    d = integraciones.datos("mqtt_fuera", secretos)
    host, _, p = str(d.get("direccion") or "").strip().partition(":")
    if not host:
        casa.log("MQTT DE FUERA · activo pero sin dirección: ponla en Ajustes")
        return
    from home.z2m import MqttFuera

    temas = tuple(x.strip() for x in str(d.get("descubrimiento") or "homeassistant").split(",") if x.strip())
    m = MqttFuera(host, int(p or 1883), str(d.get("usuario") or ""), d.get("clave") or None,
                  casa.id_por_unico("mqtt_fuera"), lambda eid, est: casa.desde_directo(eid, est, "mqtt_fuera"),
                  lambda t: casa.log(str(t).replace("ZIGBEE ·", "MQTT DE FUERA ·").replace("Mosquitto", "el servidor")),
                  "-", asignar=casa.asignar_id, descubrir=temas or ("homeassistant",))
    m.al_nombre = lambda eid, nom: casa.nombres.setdefault(eid, nom)
    m.arrancar()
    casa.mqtt_fuera = m
    casa.proveedores.append(m)
    casa.log(f"MQTT DE FUERA · escuchando {host}:{p or 1883}")


def _mqtt(casa: Casa, secretos: SecureSecretStore) -> None:
    """Servidor MQTT propio (o uno de fuera) y, si está activo, Zigbee2MQTT."""
    from home import locales
    from home.z2m import Zigbee

    d = integraciones.datos("mqtt", secretos)
    usuario = d.get("usuario") or "ialabhome"
    clave = d.get("clave")
    if not clave:   # primera vez: una clave larga al azar, guardada cifrada
        clave = _azar.token_urlsafe(24)
        integraciones.guardar("mqtt", True, {"usuario": usuario, "clave": clave, "externo": d.get("externo", "")}, secretos)
    puerto = int(config.leer().get("mqtt_puerto") or 1883)
    host = "127.0.0.1"
    if d.get("externo"):
        host, _, p = str(d["externo"]).partition(":")
        puerto = int(p or 1883)
    else:
        casa.locales.append(locales.broker(usuario, clave, casa.log, puerto))
        casa.locales[-1].arrancar()
        if not locales.esperar_puerto("127.0.0.1", puerto):
            casa.log("MQTT · el servidor no abre el puerto; mira datos/broker.log")
    if integraciones.activa("zigbee"):
        z = integraciones.datos("zigbee", secretos)
        if z.get("coordinador"):
            casa.locales.append(locales.zigbee(usuario, clave, casa.log, z["coordinador"], z.get("adaptador") or "auto"))
            casa.locales[-1].arrancar()
        else:
            casa.log("ZIGBEE · activo pero sin coordinador: ponlo en Ajustes → Zigbee")

    casa.zigbee = Zigbee(host, puerto, usuario, clave, casa.id_por_unico("zigbee"), casa.desde_zigbee, casa.log,
                         config.leer().get("z2m_base", "zigbee2mqtt"), asignar=casa.asignar_id)
    casa.zigbee.al_nombre = lambda eid, nom: casa.nombres.setdefault(eid, nom)
    if anterior.hay():
        from home.broadlink_ir import _slug

        n = casa.zigbee.cargar_yaml(anterior.yaml().get("mqtt"), lambda dom, nombre: f"{dom}.{_slug(nombre)}" if nombre else None)
        casa.log(f"MQTT · {n} sensores escritos a mano de la instalación anterior")
    casa.zigbee.arrancar()

    def publicar(datos: dict) -> None:
        carga = datos.get("payload", "")
        if not isinstance(carga, str):
            carga = json.dumps(carga, ensure_ascii=False)
        casa.zigbee.cliente.publish(str(datos["topic"]), carga, qos=int(datos.get("qos") or 0), retain=bool(datos.get("retain")))

    casa.servicios_propios["mqtt.publish"] = publicar
    from home import tablet

    tablet.preparar(casa, usuario, clave, puerto, d.get("externo", ""))   # las tablets de pared y sus aparatos

    def pedir() -> None:
        # Zigbee2MQTT tarda en anunciar sus aparatos: se espera a que pare y se les pide el estado
        time.sleep(6)
        antes, quietos = -1, 0
        for _ in range(36):
            n = len(casa.zigbee.entidades)
            quietos = quietos + 1 if n == antes else 0
            if quietos >= 2:
                break
            antes = n
            time.sleep(5)
        casa.zigbee.pedir_estados()
        casa.log(f"ZIGBEE · {len(casa.zigbee.entidades)} entidades")

    threading.Thread(target=pedir, daemon=True).start()


def _lectores(casa: Casa, secretos: SecureSecretStore) -> None:
    from home.directos import Iammeter, Tiempo

    if integraciones.activa("iammeter"):
        ip = integraciones.datos("iammeter", secretos).get("ip")
        if ip:
            lector = Iammeter(ip, anterior.iammeter_prefijos() or ["iammeter"], casa.desde_directo, casa.log)
            casa.lectores.append(lector)
            lector.arrancar()
    _estacion(casa, secretos)
    if integraciones.activa("voz"):
        from home.voz import Voz

        casa.voz = Voz(casa, integraciones.datos("voz", secretos))
        casa.voz.arrancar()
    lugar = _ubicacion()
    if integraciones.activa("tiempo") and lugar:
        eid = anterior.tiempo_entidad() or "weather.casa"
        casa.nombres.setdefault(eid, "Tiempo")
        lector = Tiempo(lugar[0], lugar[1], eid, casa.desde_directo, casa.log)
        casa.lectores.append(lector)
        lector.arrancar()


def _estacion(casa: Casa, secretos: SecureSecretStore) -> None:
    """La estación meteorológica: leerla (o recibirla) y mandar sus datos a los servicios puestos."""
    from home.estacion import Estacion

    casa.estacion = None
    if integraciones.activa("estacion"):
        cfg = integraciones.datos("estacion", secretos)
    elif integraciones.activa("ecowitt"):           # instalaciones de antes: solo la Ecowitt, con su IP
        cfg = {"tipo": "ecowitt", "ip": integraciones.datos("ecowitt", secretos).get("ip") or ""}
    else:
        return
    cfg["tipo"] = cfg.get("tipo") or "ecowitt"
    if cfg["tipo"] == "ecowitt" and not cfg.get("ip"):
        cfg["ip"] = _buscar_puerto(45000) or ""
        if not cfg["ip"]:
            casa.log("ESTACIÓN · no encuentro la Ecowitt en la red; pon su IP en Ajustes")
            return
        if integraciones.activa("estacion"):
            integraciones.guardar("estacion", True, cfg, secretos)
    try:
        e = Estacion(cfg, casa.desde_directo, casa.log, casa.asignar_id, casa.nombres, _ubicacion())
    except ValueError as exc:
        casa.log(f"ESTACIÓN · {exc}")
        return
    casa.estacion = e
    e.arrancar()
    servicios = e.puestos()
    casa.log(f"ESTACIÓN · {cfg['tipo']}" + (f"; manda a {', '.join(servicios)}" if servicios else ""))


def _buscar_ip_tuya(dev_id: str) -> str | None:
    """Si el router le cambia la IP a un aparato Tuya: escuchar sus anuncios por la red."""
    try:
        import tinytuya

        return (tinytuya.find_device(dev_id=dev_id) or {}).get("ip")
    except Exception:  # noqa: BLE001
        return None


def _tuya(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("tuya"):
        return
    from home.tuya_lan import TuyaLan

    from home import tuya_cuenta

    d = integraciones.datos("tuya", secretos)
    t = TuyaLan(casa)
    casa.tuya = t
    n = t.cargar_aparatos(d.get("aparatos") or [])
    if n:
        t.arrancar(_buscar_ip_tuya)
        casa.log(f"TUYA · {n} entidades de {len(t.conexiones)} aparatos por la red de casa")
    correo = str(d.get("correo") or "").strip()
    if correo and d.get("contrasena"):
        casa.tuya_cuenta = tuya_cuenta.TuyaCuenta(casa, t, correo, d["contrasena"], str(d.get("pais") or "34"), _buscar_ip_tuya)
        casa.tuya_cuenta.arrancar()
    else:
        tuya_cuenta.borrar_guardado()          # sin cuenta no se guarda ninguna clave suya
        if not correo:
            secretos.delete("integ.tuya.contrasena")
    if n or correo:
        casa.proveedores.append(t)


def _midea(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("midea"):
        return
    from home.midea import Midea

    m = Midea(casa)
    n = m.cargar(integraciones.datos("midea", secretos).get("aparatos") or [])
    if n:
        casa.proveedores.append(m)
        m.arrancar()
        casa.log(f"MIDEA · {n} aires por la red de casa")


def _wattseek(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("wattseek"):
        return
    d = integraciones.datos("wattseek", secretos)
    if not d.get("clave"):
        return
    from home.wattseek import Nube, WattSeek

    w = WattSeek(casa, Nube(d.get("region") or "eu", d.get("usuario", ""), d["clave"], ""), casa.id_por_unico("wattseek"))
    casa.proveedores.append(w)
    casa.wattseek = w
    w.arrancar()


def _telegram(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("telegram"):
        return
    d = integraciones.datos("telegram", secretos)
    chats = [c.strip() for c in str(d.get("chats") or "").split(",") if c.strip().lstrip("-").isdigit()]
    if not d.get("token") or not chats:
        casa.log("TELEGRAM · falta el token o algún chat en Ajustes")
        return
    from home.avisos import Telegram

    tg = Telegram(d["token"], chats)
    casa.telegram = tg
    casa.servicios_propios.update(tg.servicios(["telegram", "avisos"] + anterior.notify_telegram()))
    casa.log(f"TELEGRAM · avisos a {len(chats)} chat(s)")


def _movil(casa: Casa) -> None:
    """Todo aviso va también al buzón de la app del móvil (aunque no haya Telegram)."""
    from home import movil

    for nombre in ("telegram_bot.send_message", "notify.telegram", "notify.avisos", "notify.movil"):
        casa.servicios_propios[nombre] = movil.con_buzon(casa.servicios_propios.get(nombre))


def _sonoff(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("ewelink"):
        return
    d = integraciones.datos("ewelink", secretos)
    if not d.get("clave"):
        return
    from home.ewelink import ClienteEwelink, TiempoRealEwelink
    from home.sonoff import Sonoff

    cliente = ClienteEwelink(d.get("usuario"), d["clave"], d.get("pais") or "+34")

    def montar_sonoff() -> None:
        for intento in range(1, 1000):
            try:
                cliente.login()
                s = Sonoff(casa, cliente)
                n = s.cargar(cliente.dispositivos())
                if not n:
                    return
                s.tr = TiempoRealEwelink(cliente, s.al_cambiar, casa.log)
                s.tr.arrancar()
                casa.proveedores.append(s)
                casa.log(f"SONOFF · {n} entidades por eWeLink")
                return
            except Exception as exc:  # noqa: BLE001 - sin internet: se reintenta
                if intento in (1, 5):
                    casa.log(f"SONOFF · eWeLink no contesta ({exc}); reintento")
                time.sleep(min(300, 10 * intento))

    threading.Thread(target=montar_sonoff, name="sonoff", daemon=True).start()


def _alexa(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("alexa"):
        return
    d = integraciones.datos("alexa", secretos)
    carpeta = config.DATOS / "alexa"
    carpeta.mkdir(parents=True, exist_ok=True)
    from home.alexa import Alexa

    try:   # la sesión de Amazon de una instalación anterior, si la trajo (así no hay que volver a entrar)
        oauth = json.loads(secretos.get("integ.alexa.oauth") or "null")
    except ValueError:
        oauth = None
    a = Alexa(casa, d.get("dominio") or "amazon.es", d.get("correo", ""), d.get("clave") or "", oauth, str(carpeta) + os.sep)
    a.al_caer = lambda texto: _avisar(casa, texto)
    casa.alexa = a
    casa.proveedores.append(a)
    a.arrancar()


def _tunel(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("tunel"):
        return
    from home import acceso, locales

    token = integraciones.datos("tunel", secretos).get("token")
    if not token:
        return
    if not acceso.hay_clave():
        casa.log("TÚNEL · no lo abro: IALABHOME aún no tiene contraseña (ponla en Ajustes)")
        return
    casa.locales.append(locales.tunel(token, casa.log))
    casa.locales[-1].arrancar()


def _inversores(casa: Casa, secretos: SecureSecretStore) -> None:
    """Inversores y baterías leídos directos (Modbus, palito Solarman, SunSpec). Solo se leen."""
    casa.inversores = []
    if not integraciones.activa("inversores"):
        return
    from home.inversor import Inversor
    from home.voltronic import Voltronic

    for cfg in integraciones.datos("inversores", secretos).get("aparatos") or []:
        if not isinstance(cfg, dict) or not cfg.get("mapa"):
            continue
        try:
            if cfg["mapa"] == "voltronic":          # IALABSOLAR: Axpert y clones por cable; además manda sus prioridades
                lec = Voltronic(cfg, casa.desde_directo, casa.log, casa.asignar_id, casa.nombres)
                casa.proveedores.append(lec)
            else:
                lec = Inversor(cfg, casa.desde_directo, casa.log, casa.asignar_id, casa.nombres)
                if lec._escribibles():               # por cable y con ajustes en su mapa (JS Solar: las prioridades)
                    casa.proveedores.append(lec)
        except Exception as exc:
            casa.log(f"INVERSOR · {cfg.get('nombre') or cfg.get('mapa')}: no lo puedo preparar ({exc})")
            continue
        casa.inversores.append(lec)
        casa.lectores.append(lec)
        lec.arrancar()


def _solar(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("solar"):
        return
    from home.solar import Solar

    s = Solar(casa, integraciones.datos("solar", secretos), _ubicacion(), avisar=lambda t: _avisar(casa, t))
    casa.solar = s
    s.arrancar()
    casa.log(f"SOLAR · contando producción ({s.kwp} kWp)")


def _apagon(casa: Casa, secretos: SecureSecretStore) -> None:
    if not integraciones.activa("apagon"):
        return
    from home.apagon import Apagon

    a = Apagon(casa, integraciones.datos("apagon", secretos), avisar=lambda t: _avisar(casa, t))
    casa.apagon = a
    a.arrancar()
    casa.log(f"APAGÓN · vigilando la red con {a.sensor or '¿sin sensor?'} (apagón por debajo de {a.vmin:.0f} V)")


def _sabe(casa: Casa) -> None:
    """Lo que sale de la historia de la casa: simular que hay alguien, el medidor afinado para
    reconocer aparatos y el Telegram que contesta «¿por qué…?»."""
    from home import sabe

    casa.presencia = sabe.Presencia(casa)
    casa.proveedores.append(casa.presencia)
    casa.presencia.arrancar()
    potencia = sabe.sensor_consumo()
    if potencia:
        casa.historial.finos[potencia] = 40       # W: los saltos de 40 W o más se apuntan al momento
        casa.log(f"CONSUMO · aprendiendo los aparatos por los saltos de {potencia}")
    if casa.telegram:
        casa.telegram.escuchar(lambda texto: sabe.responder(casa, texto), casa.log)
        casa.log("TELEGRAM · contesto a «¿por qué…?», «pilas», «sol» y «ayuda» desde los chats de la casa")


def _almacen(casa: Casa, secretos: SecureSecretStore) -> None:
    """Las integraciones instaladas del almacén (Ajustes → Almacén)."""
    from home import almacen

    try:
        almacen.arrancar(casa, secretos)
    except Exception as exc:
        casa.log(f"ALMACÉN · no puedo cargar los paquetes ({exc})")


def _camaras(casa: Casa) -> None:
    """Cámaras de Ajustes → Cámaras (RTSP, foto HTTP o MJPEG)."""
    if not integraciones.activa("camaras"):
        return
    from home.camaras import Camaras

    k = Camaras(casa)
    if not k.lista and not __import__("pathlib").Path(k.fichero).exists() and anterior.hay():   # solo la primera vez: si las borra, no vuelven
        n = k.importar(anterior.yaml().get("camera"))
        if n:
            casa.log(f"CÁMARAS · {n} de la instalación anterior")
    casa.camaras = k
    if (config.DATOS / "camaras_pendiente.json").is_file():       # las ONVIF que venían de Home Assistant
        threading.Thread(target=k.traer_pendientes, name="camaras-hass", daemon=True).start()
    k.arrancar()
    casa.log(f"CÁMARAS · {len(k.lista)} puesta(s)")


def _alexa_skill(casa: Casa) -> None:
    """Tu skill de Alexa (Smart Home) habla con IALABHOME, como con Home Assistant."""
    from home.alexa_skill import AlexaSkill

    casa.alexa_skill = AlexaSkill(casa)


def _hue(casa: Casa) -> None:
    """Puente Hue local (opcional, «alexa_voz»: true en config): Alexa ve los aparatos sin skill."""
    if config.leer().get("alexa_voz") is not True:
        return
    from home.hue import PuenteHue

    h = PuenteHue(casa)
    casa.hue = h
    h.arrancar()


def _broadlink(casa: Casa) -> None:
    """Mandos Broadlink: los aparatos hechos en Ajustes → Broadlink, aprendidos del mando de verdad."""
    if not integraciones.activa("broadlink"):
        return
    from home.broadlink_ir import Broadlink

    b = Broadlink(casa)
    n = b.cargar_propios()
    if anterior.hay() and anterior.texto_yaml():
        c = b.cargar(anterior.texto_yaml(), anterior.mac_de_remote(), anterior.carpeta() / "smartir")
        casa.log(f"BROADLINK · de la instalación anterior: {c['cortinas']} cortinas, {c['aires']} aires y {c['interruptores']} interruptores")
    b.sembrar()
    casa.proveedores.append(b)
    casa.broadlink = b

    def buscar() -> None:
        try:
            b.mandos.buscar()
        except Exception as exc:  # noqa: BLE001 - sin mandos en la red, IALABHOME sigue
            casa.log(f"BROADLINK · no pude buscar mandos: {exc}")

    threading.Thread(target=buscar, name="broadlink-buscar", daemon=True).start()
    casa.log(f"BROADLINK · {n} aparatos propios; buscando mandos en la red")


def _red(casa: Casa, secretos: SecureSecretStore) -> None:
    """Shelly, Tasmota, WLED y los botones enseñados de otras páginas: directos por la red de casa."""
    if not integraciones.activa("red"):
        return
    from home.red_local import RedLocal

    r = RedLocal(casa, secretos)
    n = r.cargar()
    casa.proveedores.append(r)
    casa.red = r
    r.arrancar()
    casa.log(f"RED · {n} aparatos con página propia")
    if (config.DATOS / "red_pendiente.json").is_file():          # los que venían de Home Assistant
        threading.Thread(target=r.traer_pendientes, name="red-hass", daemon=True).start()


def _propios(casa: Casa) -> None:
    """El sol y los scripts los lleva IALABHOME."""
    from home.propios import Propios

    lugar = _ubicacion() or (None, None)
    p = Propios(casa, lugar[0], lugar[1])
    if anterior.hay() and not _con_motor():       # con el motor, los ayudantes de HASS los lleva él
        p.cargar_yaml(anterior.yaml())
        p.cargar_pantalla(anterior._json("ayudantes_pantalla.json", {}), anterior.entidades())
    p.autos = casa.autos
    p.sembrar()
    casa.proveedores.append(p)
    p.arrancar()


def _con_motor() -> bool:
    from home import integraciones, motor_hass

    return motor_hass.instalado() and motor_hass.preparado() and integraciones.activa("motor")


def _motor(casa: Casa) -> None:
    """El motor de integraciones: lo de la casa anterior que IALABHOME no lleva de serie."""
    casa.motor = None
    if not _con_motor():
        return
    from home import motor_hass

    try:                                         # pase lo que pase con el motor, la casa arranca
        m = motor_hass.Motor(casa, casa.log)
        m.arrancar()
    except Exception as exc:  # noqa: BLE001
        casa.log(f"MOTOR · no arranca: {exc}")
        return
    casa.motor = m
    casa.proveedores.append(m)


def _calculados(casa: Casa) -> None:
    """Los ayudantes calculados de HASS (sumas de energía, contadores por periodo, grupos, plantillas…)."""
    if not anterior.hay() or _con_motor():
        return
    from home.calculados import Calculados

    c = Calculados(casa)
    try:
        n = c.cargar()
    except Exception as exc:  # noqa: BLE001 - sin calculados la casa sigue
        casa.log(f"CALCULADOS · no los puedo leer: {exc}")
        return
    if n:
        casa.proveedores.append(c)
        c.arrancar()
        casa.log(f"CALCULADOS · {n} calculados de la otra instalación")


def _appdaemon(casa: Casa) -> None:
    """La puerta de tipo Home Assistant (websocket de /api/websocket, con los tokens de Ajustes), siempre; y los
    paneles de la tablet de la instalación anterior (AppDaemon en el 5050), si los tenía."""
    ajustes = config.leer()
    from home import locales
    from home.ha_api import ApiHA

    almacen = SecureSecretStore()
    token = almacen.get("ha_api_token")
    if not token:
        token = _azar.token_urlsafe(32)
        almacen.set("ha_api_token", token)
    lugar = _ubicacion() or (None, None)
    casa.api_ha = ApiHA(casa, token, lugar[0], lugar[1])
    casa.api_ha.arrancar()
    if not ajustes.get("appdaemon_propio"):
        return
    proceso = locales.appdaemon(token, casa.log, panel=str(ajustes.get("panel_tablet") or "piso"), lugar=lugar)
    casa.locales.append(proceso)
    proceso.arrancar()


# --- vigilancia --------------------------------------------------------------------------------

def _avisar(casa: Casa, texto: str) -> None:
    try:
        casa.servicio("telegram_bot", "send_message", {"message": texto})
    except Exception as exc:  # noqa: BLE001
        casa.log(f"AVISO · no pude mandar a Telegram: {exc}")


def _vigia(casa: Casa) -> None:
    """Si Zigbee se cae más de 5 minutos, aviso a Telegram (y otro cuando vuelve)."""
    time.sleep(180)
    malo_desde, avisado = None, False
    while True:
        z = casa.zigbee
        problema = ""
        if z is not None and integraciones.activa("zigbee"):
            if not z.conectado:
                problema = "IALABHOME no llega al servidor MQTT"
            elif z.puente and z.puente != "online":
                problema = f"Zigbee2MQTT está «{z.puente}»"
        if problema:
            malo_desde = malo_desde or time.monotonic()
            if not avisado and time.monotonic() - malo_desde > 300:
                casa.log(f"VIGÍA · {problema}")
                _avisar(casa, f"⚠️ {config.leer().get('nombre_casa')}: Zigbee no funciona ({problema}).")
                avisado = True
        else:
            if avisado:
                _avisar(casa, f"✅ {config.leer().get('nombre_casa')}: Zigbee vuelve a funcionar.")
            malo_desde, avisado = None, False
        time.sleep(60)


def _itv_diaria(casa: Casa) -> None:
    """Con la ITV activada en Ajustes: una vez al día, a su hora, manda por Telegram lo que esté mal."""
    from home import itv, web

    hecho = ""
    while True:
        time.sleep(30)
        try:
            if not integraciones.activa("itv"):
                continue
            d = integraciones.datos("itv")
            hoy = time.strftime("%Y-%m-%d")
            if hecho == hoy or time.strftime("%H:%M") < str(d.get("hora") or "09:00")[:5]:
                continue
            hecho = hoy
            texto = itv.texto_aviso(itv.revisar(casa, web._panel(), d), config.leer().get("nombre_casa") or "")
            casa.log(f"ITV · {texto.splitlines()[0] if texto else 'todo bien'}")
            if texto:
                _avisar(casa, texto)
        except Exception as exc:  # noqa: BLE001
            casa.log(f"ITV · no pude hacer la ITV diaria: {exc}")


def _costumbres_diarias(casa: Casa) -> None:
    """Con el aviso de costumbres activado: una vez al día manda las costumbres NUEVAS (cada una, una sola vez)."""
    from home import sabe

    hecho = ""
    while True:
        time.sleep(60)
        try:
            if not integraciones.activa("costumbres") or not getattr(casa, "autos", None):
                continue
            d = integraciones.datos("costumbres")
            hoy = time.strftime("%Y-%m-%d")
            if hecho == hoy or time.strftime("%H:%M") < str(d.get("hora") or "20:00")[:5]:
                continue
            hecho = hoy
            texto = sabe.aviso_costumbres(casa.autos)
            if texto:
                casa.log("COSTUMBRES · aviso de costumbres nuevas")
                _avisar(casa, texto)
        except Exception as exc:  # noqa: BLE001
            casa.log(f"COSTUMBRES · {exc}")


def _copia_diaria(casa: Casa) -> None:
    """Con la copia activada: una vez al día, a su hora, copia de seguridad y borra las que sobran."""
    from home import copias

    hecho = ""
    while True:
        time.sleep(60)
        try:
            if not integraciones.activa("copias"):
                continue
            d = integraciones.datos("copias")
            hoy = time.strftime("%Y-%m-%d")
            if hecho == hoy or time.strftime("%H:%M") < str(d.get("hora") or "03:30")[:5]:
                continue
            hecho = hoy
            if any(copias.carpeta().glob(f"copia_{time.strftime('%Y%m%d')}_*_diaria.tar.gz")):
                continue                     # ya hecha hoy (IALABHOME se ha reiniciado)
            c = copias.hacer("diaria")
            fuera = copias.limpiar(float(d.get("dias") or 14))
            casa.log(f"COPIAS · copia del día hecha ({c['mb']} MB)" + (f"; borradas {fuera} viejas" if fuera else ""))
        except Exception as exc:  # noqa: BLE001
            casa.log(f"COPIAS · no pude hacer la copia del día: {exc}")
            _avisar(casa, f"⚠️ {config.leer().get('nombre_casa') or 'IALABHOME'}: no pude hacer la copia de seguridad de hoy ({exc}).")


def _arranque_en_caja(casa: Casa) -> None:
    """Tras arrancar (un reinicio o la vuelta de un apagón), qué ha vuelto ya con dato en vivo y qué sigue con el
    dato guardado de antes: para no tomar un estado viejo por el de ahora."""
    caja = casa.caja
    for i in caja.lista():                     # un arranque anterior que no llegó a acabar (otro reinicio en medio)
        if i["tipo"] == "arranque" and not i.get("fin"):
            caja.cerrar(i["clave"], "Se volvió a reiniciar antes de acabar de mirar")
    clave = f"arranque:{int(time.time())}"
    caja.abrir(clave, "arranque", "IALABHOME ha arrancado", [], "Arranca IALABHOME (reinicio o vuelta de la luz): "
               "lo que había antes es dato guardado hasta que cada aparato vuelva a hablar", "info")

    from home.caja_negra import diagnostico

    arranco = time.time()

    def foto(minutos: int, final: bool) -> None:
        d = diagnostico(casa, arranco)
        pend = [casa.vista(e)["nombre"] for e, o in list(casa.ultima_orden.items()) if o.get("resultado") == "esperando"]
        texto = f"A los {minutos} min: " + d["texto"] + (f" Órdenes sin confirmar: {', '.join(pend)}." if pend else "")
        if final:
            caja.paso(clave, texto, "mal" if d["grave"] or d["pct"] < 100 else "bien")
            caja.cerrar(clave, "Comprobación terminada")
        else:
            caja.paso(clave, texto, "mal" if d["grave"] or d["pct"] < 100 else "bien")

    time.sleep(180)
    foto(3, False)
    time.sleep(420)
    foto(10, True)


def _aviso_al_momento(casa: Casa) -> None:
    """Con el aviso activado: cada 5 minutos mira lo que la ITV ve en «Comunicación» y «Aparatos» y avisa
    al momento de lo NUEVO (una sola vez), y otra vez cuando se arregla. Lo de Zigbee entero ya lo avisa el vigía."""
    import json as _json

    from home import itv

    fichero = config.DATOS / "aviso_momento.json"
    try:
        avisados = _json.loads(fichero.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        avisados = {}
    time.sleep(240)
    while True:
        try:
            r = itv.revisar(casa, None, integraciones.datos("itv"))
            if getattr(casa, "caja", None):
                casa.caja.itv(r)                       # la caja negra lo apunta siempre, avise o no
            if integraciones.activa("aviso_momento"):
                for texto in itv.avisos_al_momento(r, avisados, config.leer().get("nombre_casa") or ""):
                    casa.log("AVISO · " + texto.split(": ", 1)[-1].splitlines()[0])
                    _avisar(casa, texto)
                fichero.write_text(_json.dumps(avisados, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            casa.log(f"AVISO · no pude revisar: {exc}")
        time.sleep(300)


def _autochequeo(casa: Casa) -> None:
    """IALABHOME se revisa a sí misma a los 5 minutos de arrancar (cuando las integraciones ya han conectado) y cada
    6 horas. Lo apunta cuando cambia algo, y tras una actualización avisa de lo que falta respecto a antes."""
    from home import autochequeo, web

    dicho = None
    time.sleep(300)
    while True:
        try:
            r = autochequeo.revisar(casa, web._panel(), len(casa.autos.reglas) if casa.autos else 0)
            clave = (r["huella"], tuple(p["titulo"] for p in r["puntos"]))
            if clave != dicho:
                t = autochequeo.texto(r, config.leer().get("nombre_casa") or "")
                casa.log("PROGRAMA · " + t.split(": ", 1)[-1].replace("\n", " "))
                if r["puntos"] and (r["actualizada"] or not r["ok"]) and integraciones.activa("aviso_momento"):
                    _avisar(casa, t)
                dicho = clave
        except Exception as exc:  # noqa: BLE001
            casa.log(f"PROGRAMA · no pude revisarme: {exc}")
        time.sleep(6 * 3600)


def _aparatos_nuevos(casa: Casa) -> None:
    """La casa se adelanta: mira sola si ha aparecido un aparato nuevo y lo dice, sin que nadie pulse nada."""
    from home import anadir

    time.sleep(180)
    while True:
        try:
            frescos = anadir.vigilar(casa)
            if frescos:
                nombres = ", ".join(x["nombre"] for x in frescos[:5])
                casa.log(f"AÑADIR · he visto {'un aparato nuevo' if len(frescos) == 1 else f'{len(frescos)} aparatos nuevos'} en casa: {nombres}")
                if integraciones.activa("aviso_momento"):
                    _avisar(casa, (f"{config.leer().get('nombre_casa') or 'La casa'}: he visto "
                                   f"{'un aparato nuevo' if len(frescos) == 1 else f'{len(frescos)} aparatos nuevos'}: {nombres}. "
                                   "Si es tuyo, ábreme y pulsa «＋ AÑADIR»; si no, dime que no es tuyo y no aviso más."))
        except Exception as exc:  # noqa: BLE001
            casa.log(f"AÑADIR · no pude mirar si hay aparatos nuevos: {exc}")
        time.sleep(30 * 60)


def _actualizaciones(casa: Casa) -> None:
    from home import actualizar, movil

    def avisar(texto: str) -> None:
        nombre = config.leer().get("nombre_casa") or "La casa"
        if integraciones.activa("telegram"):
            _avisar(casa, f"{nombre}: {texto}")
        else:
            movil.guardar_aviso(texto, nombre)

    actualizar.vigilar(casa, avisar)


def _foto_periodica(casa: Casa) -> None:
    while True:
        time.sleep(300)
        try:
            casa.guardar_estados()
        except OSError as exc:
            casa.log(f"ESTADOS · no pude guardar la foto de la casa ({exc})")


def montar(abrir: bool = True) -> Casa:
    from home import copias

    restaurada = copias.aplicar_pendiente()        # antes que nada abra sus ficheros (Zigbee incluido)
    from home import importar_hass

    if importar_hass.aplicar_zigbee_pendiente():   # la red Zigbee traída de Home Assistant
        restaurada = (restaurada + " · " if restaurada else "") + "HASS · red Zigbee de la copia de Home Assistant puesta"
    ajustes = config.leer()
    secretos = SecureSecretStore()
    casa = Casa(registro=_registro())
    casa.cargar_guardado()
    if restaurada:
        casa.log(restaurada)
    casa.graficadas = set()
    if anterior.hay():
        n = anterior.sembrar(casa)
        casa.graficadas = anterior.graficadas()
        casa.log(f"ANTERIOR · casa que viene de la instalación anterior ({n} valores de partida)")

    casa.encendedores = {"red": lambda: _red(casa, secretos), "camaras": lambda: _camaras(casa)}   # «＋ Añadir aparato»
    _mqtt(casa, secretos)
    _mqtt_fuera(casa, secretos)
    _lectores(casa, secretos)
    _tuya(casa, secretos)
    _midea(casa, secretos)
    _wattseek(casa, secretos)
    _telegram(casa, secretos)
    _movil(casa)
    _sonoff(casa, secretos)
    _alexa(casa, secretos)
    _tunel(casa, secretos)
    _inversores(casa, secretos)
    _solar(casa, secretos)
    _apagon(casa, secretos)
    _broadlink(casa)
    _almacen(casa, secretos)
    _camaras(casa)
    _alexa_skill(casa)
    _hue(casa)
    _red(casa, secretos)

    from home.autos import Autos

    casa.autos = Autos(casa, calma=90)
    cuenta = casa.autos.importar()
    if casa.zigbee:
        casa.zigbee.al_accion = casa.autos.al_accion_zigbee
    casa.autos.arrancar()
    _propios(casa)
    _calculados(casa)
    _motor(casa)
    _appdaemon(casa)
    _sabe(casa)
    threading.Thread(target=_vigia, args=(casa,), name="vigia", daemon=True).start()
    threading.Thread(target=_foto_periodica, args=(casa,), name="foto", daemon=True).start()
    threading.Thread(target=_autochequeo, args=(casa,), name="autochequeo", daemon=True).start()
    threading.Thread(target=_aparatos_nuevos, args=(casa,), name="aparatos-nuevos", daemon=True).start()
    threading.Thread(target=_itv_diaria, args=(casa,), name="itv", daemon=True).start()
    threading.Thread(target=_actualizaciones, args=(casa,), name="actualizaciones", daemon=True).start()
    threading.Thread(target=_costumbres_diarias, args=(casa,), name="costumbres", daemon=True).start()
    threading.Thread(target=_copia_diaria, args=(casa,), name="copias", daemon=True).start()
    from home.caja_negra import CajaNegra

    casa.caja = CajaNegra(casa)
    threading.Thread(target=_arranque_en_caja, args=(casa,), name="caja_arranque", daemon=True).start()
    threading.Thread(target=_aviso_al_momento, args=(casa,), name="aviso_momento", daemon=True).start()
    activas = sum(1 for r in casa.autos.reglas.values() if r["activa"])
    casa.log(f"AUTOS · {cuenta.get('autos', 0)} autos, {activas} encendidas")

    srv = servidor(casa, ajustes.get("escuchar_en", "0.0.0.0"), int(ajustes.get("puerto") or 8124))
    arrancar_en_hilo(srv)
    puerto = srv.server_address[1]
    casa.log(f"IALABHOME · pantalla en http://127.0.0.1:{puerto}  (tablet/móvil: http://{_ip_local()}:{puerto})")
    if abrir:
        webbrowser.open(f"http://127.0.0.1:{puerto}")
    return casa


def _vigilar_y_reiniciar() -> None:
    """Modo «--con-reinicio» (Windows, sin systemd): lanza IALABHOME y la vuelve a lanzar si
    pide reinicio desde Ajustes (sale con 3) o si se cae; para del todo con Ctrl+C."""
    import subprocess

    otros = [a for a in sys.argv[1:] if a != "--con-reinicio"]
    while True:
        r = subprocess.call([sys.executable, os.path.abspath(__file__), *otros])
        if r == 0:
            return
        time.sleep(2 if r == 3 else 10)
        if "--sin-abrir" not in otros:
            otros.append("--sin-abrir")   # el navegador solo se abre la primera vez


if __name__ == "__main__":
    if "--con-reinicio" in sys.argv:
        try:
            _vigilar_y_reiniciar()
        except KeyboardInterrupt:
            pass
        sys.exit(0)
    casa_ = montar(abrir="--sin-abrir" not in sys.argv)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        casa_.guardar_estados()
