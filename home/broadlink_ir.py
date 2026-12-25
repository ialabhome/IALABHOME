"""Broadlink directo: cortinas y ventiladores por radio (RF) y aires por infrarrojos (SmartIR).

Los aparatos se hacen desde la pantalla (Ajustes → Broadlink): IALABHOME busca los mandos
en la red, aprende el código de cada botón del mando de verdad y lo guarda en
datos/broadlink.json. Tres tipos: interruptor (encender/apagar), botón (una pulsación) y
cortina (subir/bajar/parar).

Todo sale de lo que ya tenía montado HA (copiado con home.importar):
- interruptores «platform: broadlink» con sus códigos command_on / command_off;
- cortinas «template cover» que pulsan esos interruptores;
- aires «platform: smartir» con su fichero de códigos (device_code).
Los mandos Broadlink se buscan en la red por su MAC.

Estos aparatos no dicen su estado (son de «ida»): IALABHOME recuerda lo último
que mandó, igual que hacía HA (assumed_state).
"""
from __future__ import annotations

import base64
import json
import re
import socket
import threading
import time
import unicodedata
import uuid
from typing import Callable

import yaml

from . import config


def _slug(nombre: str) -> str:
    t = unicodedata.normalize("NFKD", str(nombre)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", t)).strip("_")


class _Cargador(yaml.SafeLoader):
    pass


def _etiqueta(loader, sufijo, nodo):  # !include, !secret...: no hacen falta aquí
    return None


_Cargador.add_multi_constructor("!", _etiqueta)


def leer_config_ha(texto: str) -> dict:
    return yaml.load(texto, Loader=_Cargador) or {}


class Mandos:
    """Los Broadlink de la red, por MAC; se reconectan solos."""

    def __init__(self, log: Callable[[str], None]) -> None:
        self.log = log
        self.por_mac: dict[str, object] = {}
        self._cerrojo = threading.Lock()

    def buscar(self) -> None:
        import broadlink

        try:   # la IP de este PC en la red de casa (no se conecta a nada: solo elige la tarjeta)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                ip = s.getsockname()[0]
        except OSError:
            ip = None
        for d in broadlink.discover(timeout=4, local_ip_address=ip):
            try:
                d.auth()
                self.por_mac[d.mac.hex(":").lower()] = d
            except Exception as exc:
                self.log(f"BROADLINK · {d.host[0]} no acepta conexión (¿bloqueado en su app? quita «bloquear dispositivo»): {exc}")
        self.log(f"BROADLINK · {len(self.por_mac)} mandos en la red: "
                 + ", ".join(f"{getattr(d, 'model', '?')} {d.host[0]}" for d in self.por_mac.values()))

    def _mando(self, mac: str):
        """El mando con esa dirección. Si al arrancar no contestó a la búsqueda, se le vuelve a buscar ahora
        (como mucho una vez cada 20 s): un mando que tardó en responder no se queda fuera hasta el próximo reinicio."""
        d = self.por_mac.get(mac)
        if d is None and time.time() - getattr(self, "_rebuscado", 0) > 20:
            self._rebuscado = time.time()
            try:
                self.buscar()
            except Exception as exc:  # noqa: BLE001
                self.log(f"BROADLINK · no pude volver a buscar mandos: {exc}")
            d = self.por_mac.get(mac)
        return d

    def mandar(self, mac: str, codigo_b64: str) -> None:
        mac = mac.lower()
        d = self._mando(mac)
        if d is None:
            raise RuntimeError(f"el Broadlink {mac} no está en la red")
        datos = base64.b64decode(codigo_b64)
        with self._cerrojo:
            try:
                d.send_data(datos)
            except Exception:
                d.auth()  # tras un corte de red pide volver a entrar
                d.send_data(datos)


    def lista(self) -> list[dict]:
        return [{"mac": mac, "ip": d.host[0], "modelo": getattr(d, "model", "") or getattr(d, "type", ""),
                 "rf": hasattr(d, "sweep_frequency")} for mac, d in self.por_mac.items()]

    def aprender(self, mac: str, rf: bool, fase: Callable[[str], None], parar: threading.Event,
                 espera: float = 25) -> str:
        """Aprende un botón del mando de verdad. Devuelve el código en base64.

        Infrarrojos: apunta el mando al Broadlink y pulsa el botón una vez.
        Radio (RF): primero mantén pulsado el botón hasta que encuentre la frecuencia;
        después suéltalo y púlsalo una vez.
        """
        d = self._mando(mac.lower())
        if d is None:
            raise RuntimeError(f"el Broadlink {mac} no está en la red")

        def esperar_codigo() -> bytes:
            fin = time.time() + espera
            while time.time() < fin and not parar.is_set():
                time.sleep(0.5)
                try:
                    return d.check_data()
                except Exception:  # noqa: BLE001 - «aún no hay código»: se sigue esperando
                    continue
            raise TimeoutError("no ha llegado ningún código: vuelve a intentarlo, más cerca del Broadlink")

        with self._cerrojo:
            d.auth()
            if not rf:
                d.enter_learning()
                fase("pulsa")
                return base64.b64encode(esperar_codigo()).decode()
            if not hasattr(d, "sweep_frequency"):
                raise RuntimeError("este Broadlink no tiene radio (RF): solo infrarrojos")
            d.sweep_frequency()
            fase("manten")
            fin, hallada = time.time() + espera, False
            while time.time() < fin and not parar.is_set():
                time.sleep(1)
                if d.check_frequency()[0]:
                    hallada = True
                    break
            if not hallada:
                d.cancel_sweep_frequency()
                raise TimeoutError("no he encontrado la frecuencia: mantén pulsado el botón más rato, cerca del Broadlink")
            d.find_rf_packet()
            fase("suelta")
            return base64.b64encode(esperar_codigo()).decode()


TIPOS = {
    "interruptor": {"dominio": "switch", "codigos": ("on", "off")},
    "boton": {"dominio": "button", "codigos": ("press",)},
    "cortina": {"dominio": "cover", "codigos": ("open", "close", "stop")},
}


class Broadlink:
    """Proveedor para el motor: dice qué entidades lleva y las manda."""

    def __init__(self, casa, mandos: Mandos | None = None, enviar: Callable[[str, str], None] | None = None) -> None:
        self.casa = casa
        self.mandos = mandos or Mandos(casa.log)
        self._enviar = enviar or self.mandos.mandar
        self.interruptores: dict[str, dict] = {}   # switch.x -> {mac, on, off, nombre}
        self.cortinas: dict[str, dict] = {}        # cover.x -> {open/close/stop: [switch...]}
        self.climas: dict[str, dict] = {}          # climate.x -> {mac, codigos, sensor, estado}
        self.propios: dict[str, dict] = {}         # los hechos en la pantalla: eid -> {tipo, mac, codigos, nombre}
        self._estados_guardados = config.DATOS / "broadlink_estados.json"
        self._fichero = config.DATOS / "broadlink.json"
        self.aprendiendo: dict[str, dict] = {}     # id -> {fase, codigo, error}

    # --- los aparatos hechos en la pantalla
    def cargar_propios(self) -> int:
        try:
            lista = json.loads(self._fichero.read_text(encoding="utf-8")).get("aparatos") or []
        except (OSError, ValueError):
            lista = []
        self.propios = {a["id"]: a for a in lista if isinstance(a, dict) and a.get("id")}
        return len(self.propios)

    def _escribir_propios(self) -> None:
        config.DATOS.mkdir(parents=True, exist_ok=True)
        tmp = self._fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps({"aparatos": list(self.propios.values())}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._fichero)

    def guardar_aparato(self, datos: dict) -> str:
        tipo = str(datos.get("tipo") or "")
        if tipo not in TIPOS:
            raise ValueError("tipo desconocido (interruptor, botón o cortina)")
        nombre = str(datos.get("nombre") or "").strip()
        if not nombre:
            raise ValueError("ponle un nombre")
        mac = str(datos.get("mac") or "").lower()
        if not re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise ValueError("elige el Broadlink que lo manda")
        codigos = {k: _limpio(v) for k, v in (datos.get("codigos") or {}).items() if k in TIPOS[tipo]["codigos"] and v}
        for k, v in codigos.items():
            try:
                base64.b64decode(v, validate=True)
            except ValueError as exc:
                raise ValueError(f"el código de «{k}» no es válido") from exc
        necesarios = {"interruptor": ("on",), "boton": ("press",), "cortina": ("open", "close")}[tipo]
        if any(k not in codigos for k in necesarios):
            raise ValueError("faltan códigos por aprender: " + ", ".join(k for k in necesarios if k not in codigos))
        eid = str(datos.get("id") or "")
        if not eid:
            base = f"{TIPOS[tipo]['dominio']}.{_slug(nombre) or 'mando'}"
            eid, n = base, 2
            while eid in self.casa.estados or eid in self.propios:
                eid, n = f"{base}_{n}", n + 1
        elif eid not in self.propios:
            raise ValueError(f"«{eid}» no existe")
        self.propios[eid] = {"id": eid, "tipo": tipo, "nombre": nombre, "mac": mac, "codigos": codigos}
        self._escribir_propios()
        self._sembrar_uno(eid)
        self.casa.log(f"BROADLINK · «{nombre}» guardado ({tipo}, {len(codigos)} códigos)")
        return eid

    def borrar_aparato(self, eid: str) -> None:
        a = self.propios.pop(eid)
        self._escribir_propios()
        self.casa.estados.pop(eid, None)
        self.casa.log(f"BROADLINK · «{a['nombre']}» borrado")

    def _sembrar_uno(self, eid: str) -> None:
        a = self.propios[eid]
        previo = self.casa.estados.get(eid) or {}
        inicial = {"switch": "off", "cover": "closed", "button": "unknown"}[TIPOS[a["tipo"]]["dominio"]]
        attrs = {"friendly_name": a["nombre"], "assumed_state": True}
        if a["tipo"] == "cortina":
            attrs["supported_features"] = 11 if a["codigos"].get("stop") else 3   # abrir, cerrar (y parar)
        self.casa.desde_directo(eid, {"state": previo.get("state") or inicial, "attributes": attrs}, "broadlink")

    def empezar_aprender(self, mac: str, rf: bool) -> str:
        """Aprende en segundo plano; la pantalla pregunta cómo va con el id."""
        tid = uuid.uuid4().hex[:10]
        estado = {"fase": "preparando", "codigo": "", "error": "", "parar": threading.Event(), "ts": time.time()}
        self.aprendiendo = {k: v for k, v in self.aprendiendo.items() if time.time() - v["ts"] < 600}
        self.aprendiendo[tid] = estado

        def trabajo() -> None:
            try:
                estado["codigo"] = self.mandos.aprender(mac, rf, lambda f: estado.update(fase=f), estado["parar"])
                estado["fase"] = "hecho"
            except Exception as exc:  # noqa: BLE001 - se le enseña tal cual a quien aprende
                estado["fase"], estado["error"] = "fallo", str(exc)

        threading.Thread(target=trabajo, name="broadlink-aprender", daemon=True).start()
        return tid

    def probar(self, mac: str, codigo: str) -> None:
        self._enviar(mac.lower(), _limpio(codigo))

    # --- cargar lo copiado de HA
    def cargar(self, texto_yaml: str, mac_de_remote: dict[str, str], dir_smartir) -> dict:
        cfg = leer_config_ha(texto_yaml)
        for bloque in cfg.get("switch") or []:
            if not isinstance(bloque, dict) or bloque.get("platform") != "broadlink":
                continue
            mac = str(bloque.get("mac", "")).lower()
            for sw in bloque.get("switches") or []:
                eid = f"switch.{_slug(sw.get('name', ''))}"
                self.interruptores[eid] = {"mac": mac, "on": _limpio(sw.get("command_on")),
                                           "off": _limpio(sw.get("command_off")), "nombre": sw.get("name")}
        for bloque in cfg.get("template") or []:
            for cv in (bloque or {}).get("cover") or []:
                eid = f"cover.{_slug(cv.get('name', ''))}"
                pasos = {}
                for acc in ("open_cover", "close_cover", "stop_cover"):
                    pasos[acc] = [_objetivo(x) for x in cv.get(acc) or []]
                if all(all(p for p in v) for v in pasos.values()):
                    self.cortinas[eid] = {"pasos": pasos, "nombre": cv.get("name")}
        for bloque in cfg.get("climate") or []:
            if not isinstance(bloque, dict) or bloque.get("platform") != "smartir":
                continue
            eid = f"climate.{_slug(bloque.get('name', ''))}"
            mac = mac_de_remote.get(bloque.get("controller_data", ""), "")
            fichero = dir_smartir / f"climate_{bloque.get('device_code')}.json"
            if not mac or not fichero.is_file():
                continue
            self.climas[eid] = {"mac": mac, "codigos": json.loads(fichero.read_text(encoding="utf-8")),
                                "sensor": bloque.get("temperature_sensor"), "nombre": bloque.get("name")}
        # solo los que HA llegó a crear (los de un mando que ya no está se quedan fuera)
        if self.casa.estados:
            self.interruptores = {k: v for k, v in self.interruptores.items() if k in self.casa.estados}
        return {"interruptores": len(self.interruptores), "cortinas": len(self.cortinas), "aires": len(self.climas)}

    # --- estado de partida (lo último que sabía HA o lo que guardé yo)
    def sembrar(self) -> None:
        guardado = {}
        try:
            guardado = json.loads(self._estados_guardados.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        for eid in self.propios:
            if eid in guardado:
                self.casa.desde_directo(eid, {"state": guardado[eid].get("state"), "attributes": {}}, "broadlink")
            self._sembrar_uno(eid)
        for eid in list(self.interruptores) + list(self.cortinas) + list(self.climas):
            previo = guardado.get(eid) or self.casa.estados.get(eid) or {}
            attrs = dict(previo.get("attributes") or {})
            attrs["assumed_state"] = True
            if eid in self.climas:
                c = self.climas[eid]["codigos"]
                attrs.update({"hvac_modes": ["off", *c.get("operationModes", [])], "fan_modes": c.get("fanModes", []),
                              "min_temp": c.get("minTemperature", 16), "max_temp": c.get("maxTemperature", 30),
                              "target_temp_step": c.get("precision", 1)})
                attrs.setdefault("temperature", c.get("minTemperature", 24))
                attrs.setdefault("fan_mode", (c.get("fanModes") or ["auto"])[0])
                if attrs.get("fan_mode") not in c.get("fanModes", []):
                    attrs["fan_mode"] = (c.get("fanModes") or ["auto"])[0]
            self.casa.desde_directo(eid, {"state": previo.get("state") or "off", "attributes": attrs}, "broadlink")

    def _guardar(self) -> None:
        datos = {eid: {"state": self.casa.estados[eid]["state"], "attributes": self.casa.estados[eid]["attributes"]}
                 for eid in list(self.interruptores) + list(self.cortinas) + list(self.climas) + list(self.propios)
                 if eid in self.casa.estados}
        self._estados_guardados.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")

    # --- motor
    def tiene(self, eid: str) -> bool:
        return eid in self.interruptores or eid in self.cortinas or eid in self.climas or eid in self.propios

    def _mandar_propio(self, eid: str, accion: str) -> str:
        a = self.propios[eid]
        cods = a["codigos"]
        estado_ahora = (self.casa.estados.get(eid) or {}).get("state")
        if a["tipo"] == "interruptor":
            if accion == "toggle":
                accion = "turn_off" if estado_ahora == "on" else "turn_on"
            if accion not in ("turn_on", "turn_off"):
                raise ValueError(f"«{a['nombre']}» no sabe «{accion}»")
            # muchos mandos de infrarrojos usan el mismo botón para encender y apagar
            codigo = cods["on"] if accion == "turn_on" else (cods.get("off") or cods["on"])
            nuevo = "on" if accion == "turn_on" else "off"
        elif a["tipo"] == "boton":
            if accion not in ("press", "turn_on"):
                raise ValueError(f"«{a['nombre']}» solo se pulsa")
            codigo, nuevo = cods["press"], time.strftime("%Y-%m-%dT%H:%M:%S")
        else:
            clave = {"open_cover": "open", "close_cover": "close", "stop_cover": "stop"}.get(accion)
            if not clave or not cods.get(clave):
                raise ValueError(f"«{a['nombre']}» no sabe «{accion}»")
            codigo, nuevo = cods[clave], {"open": "open", "close": "closed", "stop": "stopped"}[clave]
        self._enviar(a["mac"], codigo)
        self.casa.desde_directo(eid, {"state": nuevo, "attributes": {}}, "broadlink")
        self._guardar()
        return a["mac"]

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        if eid in self.propios:
            return self._mandar_propio(eid, accion)
        if eid in self.interruptores:
            sw = self.interruptores[eid]
            if accion == "toggle":
                accion = "turn_off" if self.casa.estados.get(eid, {}).get("state") == "on" else "turn_on"
            codigo = sw["on"] if accion == "turn_on" else sw["off"] if accion == "turn_off" else None
            if not codigo:
                raise ValueError(f"{eid} no tiene código para {accion}")
            self._enviar(sw["mac"], codigo)
            self.casa.desde_directo(eid, {"state": "on" if accion == "turn_on" else "off", "attributes": {}}, "broadlink")
            self._guardar()
            return sw["mac"]
        if eid in self.cortinas:
            pasos = self.cortinas[eid]["pasos"].get(accion)
            if not pasos:
                raise ValueError(f"la cortina no sabe «{accion}»")
            for (servicio, objetivo) in pasos:
                self.mandar(objetivo, servicio)
            estado = {"open_cover": "open", "close_cover": "closed", "stop_cover": "stopped"}[accion]
            self.casa.desde_directo(eid, {"state": estado, "attributes": {}}, "broadlink")
            self._guardar()
            return "cortina"
        if eid in self.climas:
            return self._clima(eid, accion, valor)
        raise KeyError(eid)

    def _clima(self, eid: str, accion: str, valor) -> str:
        c = self.climas[eid]
        cod = c["codigos"]
        estado = self.casa.estados.get(eid) or {"state": "off", "attributes": {}}
        modo = estado.get("state") or "off"
        attrs = dict(estado.get("attributes") or {})
        ultimo = attrs.get("ultimo_modo") or (cod.get("operationModes") or ["cool"])[0]
        if accion == "turn_off":
            modo = "off"
        elif accion == "turn_on":
            modo = ultimo
        elif accion == "set_hvac_mode":
            modo = str(valor)
        elif accion == "set_temperature":
            attrs["temperature"] = float(valor)
        elif accion == "set_fan_mode":
            attrs["fan_mode"] = str(valor)
        else:
            raise ValueError(f"el aire no sabe «{accion}»")
        if modo != "off":
            attrs["ultimo_modo"] = modo
        codigo = codigo_smartir(cod, modo, attrs.get("fan_mode"), attrs.get("temperature"))
        if accion == "set_temperature" and modo == "off":
            codigo = None  # apagado: solo se recuerda la temperatura (igual que SmartIR)
        if codigo:
            if "on" in cod.get("commands", {}) and estado.get("state") == "off" and modo != "off":
                self._enviar(c["mac"], cod["commands"]["on"])
            self._enviar(c["mac"], codigo)
        sensor = (self.casa.estados.get(c["sensor"]) or {}).get("state") if c.get("sensor") else None
        try:
            attrs["current_temperature"] = float(sensor)
        except (TypeError, ValueError):
            pass
        self.casa.desde_directo(eid, {"state": modo, "attributes": attrs}, "broadlink")
        self._guardar()
        return c["mac"]


def codigo_smartir(cod: dict, modo: str, ventilador: str | None, grados) -> str:
    """El código IR que mandaría SmartIR para ese estado."""
    cmds = cod.get("commands", {})
    if modo == "off":
        if "off" not in cmds:
            raise ValueError("el fichero SmartIR no tiene código de apagado")
        return cmds["off"]
    por_modo = cmds.get(modo)
    if not isinstance(por_modo, dict):
        raise ValueError(f"el aire no tiene modo {modo}")
    vent = ventilador if ventilador in por_modo else next(iter(por_modo))
    tabla = por_modo[vent]
    if isinstance(tabla, str):
        return tabla
    prec = float(cod.get("precision", 1))
    g = float(grados if grados is not None else cod.get("minTemperature", 24))
    g = max(float(cod.get("minTemperature", g)), min(float(cod.get("maxTemperature", g)), g))
    clave = str(int(g)) if prec >= 1 else str(round(g / prec) * prec)
    if clave not in tabla:
        raise ValueError(f"sin código para {modo}/{vent}/{clave}")
    return tabla[clave]


def _limpio(codigo) -> str | None:
    if not codigo:
        return None
    return re.sub(r"\s+", "", str(codigo))


def _objetivo(paso) -> tuple[str, str] | None:
    """('turn_on', 'switch.x') de un paso «service: switch.turn_on, target: entity_id: ...»."""
    if not isinstance(paso, dict):
        return None
    srv = paso.get("service") or paso.get("action") or ""
    ids = (paso.get("target") or {}).get("entity_id") or paso.get("entity_id")
    if isinstance(ids, list):
        ids = ids[0] if len(ids) == 1 else None
    if not srv or not ids:
        return None
    return srv.split(".", 1)[1], ids
