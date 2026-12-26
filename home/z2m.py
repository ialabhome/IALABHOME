"""Zigbee y MQTT directos: IALABHOME habla con el broker MQTT y con Zigbee2MQTT.

Lee las descripciones que Zigbee2MQTT publica (ialabhome/.../config, o el tema de
descubrimiento que tenga configurado): para
cada entidad dicen de qué tema sale el estado, qué clave del JSON mirar y a qué
tema mandar la orden. Con eso no hay que escribir nada a mano por aparato.
"""
from __future__ import annotations

import json
import re
import time
import uuid
import threading
from datetime import datetime
from typing import Callable

import paho.mqtt.client as mqtt

from .plantilla import clave_de, crudo_de, rellenar

_ABREV = {
    "stat_t": "state_topic", "val_tpl": "value_template", "uniq_id": "unique_id",
    "cmd_t": "command_topic", "cmd_tpl": "command_template", "unit_of_meas": "unit_of_measurement",
    "dev_cla": "device_class", "pl_on": "payload_on", "pl_off": "payload_off",
    "stat_on": "state_on", "stat_off": "state_off", "pos_t": "position_topic",
    "pos_tpl": "position_template", "set_pos_t": "set_position_topic", "set_pos_tpl": "set_position_template",
}
TIPOS = ("binary_sensor", "sensor", "switch", "light", "cover", "select", "number", "button", "fan", "lock")


def _normal(desc: dict) -> dict:
    return {_ABREV.get(k, k): v for k, v in desc.items()}


def _igual(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return str(a).lower() == str(b).lower()
    return str(a) == str(b)


class Entidad:
    def __init__(self, entity_id: str, dominio: str, desc: dict) -> None:
        self.id = entity_id
        self.dominio = dominio
        self.d = desc
        self.clave = clave_de(desc.get("value_template")) if desc.get("value_template") else None
        self.clave_pos = clave_de(desc.get("position_template")) if desc.get("position_template") else None
        # Estados que llegan como texto suelto (no JSON con claves): solar_assistant, sensores de YAML…
        self.crudo = None if (self.clave or self.clave_pos) else crudo_de(desc.get("value_template"))

    @property
    def directa(self) -> bool:
        if self.dominio == "button":
            return bool(self.d.get("command_topic"))
        return bool(self.d.get("state_topic")) and bool(self.clave or self.clave_pos or self.crudo)

    def estado_crudo(self, texto: str, previo: dict | None) -> dict | None:
        """Estado a partir de un mensaje de texto suelto."""
        if not self.crudo:
            return None
        try:
            v = self.crudo(texto)
        except (TypeError, ValueError):
            return None
        return self.estado_de({"__v": v}, previo, clave="__v")

    def estado_de(self, js: dict, previo: dict | None, clave: str | None = None) -> dict | None:
        """Estado (state + attributes) a partir del JSON del aparato; None si el mensaje no lo trae."""
        if not isinstance(js, dict):
            return None
        attrs = dict((previo or {}).get("attributes") or {})
        for k in ("device_class", "unit_of_measurement", "state_class", "icon"):   # lo que dice el aparato de sí mismo
            if self.d.get(k) and k not in attrs:
                attrs[k] = self.d[k]
        estado = (previo or {}).get("state")
        cambia = False
        clave = clave or self.clave
        if clave and clave in js:
            v = js[clave]
            cambia = True
            if self.dominio == "binary_sensor":
                estado = "on" if _igual(v, self.d.get("payload_on", "ON")) else "off"
            elif self.dominio in ("switch", "light", "fan"):
                on = self.d.get("state_on", self.d.get("payload_on", "ON"))
                estado = "on" if _igual(v, on) else "off"
            elif self.dominio == "cover":
                estado = {
                    str(self.d.get("state_open", "OPEN")): "open",
                    str(self.d.get("state_closed", "CLOSE")): "closed",
                    str(self.d.get("state_opening", "OPENING")): "opening",
                    str(self.d.get("state_closing", "CLOSING")): "closing",
                    str(self.d.get("state_stopped", "STOP")): "stopped",
                }.get(str(v), str(v).lower())
            elif self.dominio == "lock":
                estado = "locked" if _igual(v, self.d.get("state_locked", "LOCK")) else "unlocked"
            else:
                estado = "unknown" if v is None else str(v)
        if self.clave_pos and self.clave_pos in js:
            attrs["current_position"] = js[self.clave_pos]
            cambia = True
            if not clave:
                estado = "closed" if js[self.clave_pos] in (0, "0") else "open"
        return {"state": estado, "attributes": attrs} if cambia else None

    def orden(self, accion: str, valor=None) -> list[tuple[str, str]]:
        """Mensajes MQTT (tema, carga) para una acción; ValueError si no se sabe."""
        d = self.d
        cmd = d.get("command_topic")
        if self.dominio in ("switch", "light", "fan"):
            if accion == "toggle":
                raise ValueError("toggle se resuelve arriba")
            if accion not in ("turn_on", "turn_off") or not cmd:
                raise ValueError(accion)
            on = accion == "turn_on"
            if "payload_on" in d:
                carga = d["payload_on"] if on else d["payload_off"]
            else:
                carga = json.dumps({"state": "ON" if on else "OFF"})
            return [(cmd, carga if isinstance(carga, str) else json.dumps(carga))]
        if self.dominio == "cover":
            if accion == "set_cover_position" and d.get("set_position_topic"):
                return [(d["set_position_topic"], rellenar(d.get("set_position_template"), int(valor)))]
            cargas = {"open_cover": d.get("payload_open", "OPEN"), "close_cover": d.get("payload_close", "CLOSE"),
                      "stop_cover": d.get("payload_stop", "STOP")}
            if accion in cargas and cmd:
                return [(cmd, str(cargas[accion]))]
            raise ValueError(accion)
        if self.dominio in ("select", "number") and accion in ("select_option", "set_value") and cmd:
            return [(cmd, rellenar(d.get("command_template"), valor))]
        if self.dominio == "button" and accion == "press" and cmd:
            return [(cmd, str(d.get("payload_press", "PRESS")))]
        if self.dominio == "lock" and accion in ("lock", "unlock") and cmd:
            return [(cmd, d.get("payload_lock", "LOCK") if accion == "lock" else d.get("payload_unlock", "UNLOCK"))]
        raise ValueError(accion)


class Zigbee:
    plataforma = "zigbee"           # con qué nombre se guardan sus entity_id (home/registro.py)

    def __init__(self, host: str, puerto: int, usuario: str, clave: str | None,
                 id_por_unico: dict[str, str], al_estado: Callable[[str, dict], None],
                 registro: Callable[[str], None] = print, base: str = "zigbee2mqtt",
                 asignar: Callable[[str, str, str], str] | None = None,
                 descubrir: tuple[str, ...] = ("ialabhome", "homeassistant")) -> None:
        self.host, self.puerto = host, puerto
        self.id_por_unico = dict(id_por_unico)
        self.asignar = asignar          # registro propio: el mismo aparato, siempre el mismo entity_id
        self.descubrir = tuple(p.rstrip("/") + "/" for p in descubrir)
        self.al_estado = al_estado
        self.log = registro
        self.base = base
        self.entidades: dict[str, Entidad] = {}
        self._por_tema: dict[str, list[Entidad]] = {}
        self._estados: dict[str, dict] = {}
        self._cerrojo = threading.RLock()
        self.conectado = False
        self.puente = ""   # «online»/«offline» de Zigbee2MQTT (zigbee2mqtt/bridge/state)
        self.al_accion: Callable[[str, str], None] | None = None
        self.al_nombre: Callable[[str, str], None] | None = None   # nombre que trae el aparato (lo apunta la casa)
        self._ieee_por_tema: dict[str, str] = {}
        # Último mensaje de cada tema de Zigbee2MQTT: manda el estado guardado de los aparatos de
        # pilas al arrancar, a veces antes que sus anuncios, y un aparato tiene varias entidades
        # (batería, contacto…) en el mismo tema que se anuncian una a una.
        self._ultimo: dict[str, bytes] = {}
        self._temporizadores: dict[str, threading.Timer] = {}   # PIR de pilas: quitar «hay movimiento» colgado
        # Para la ITV: cuándo habló de verdad cada aparato (no cuenta lo guardado que reenvía el
        # servidor al conectar), si es de pilas y si Zigbee2MQTT lo da por desconectado.
        self.hablo: dict[str, float] = {}
        self.aparatos_z: dict[str, dict] = {}
        self.disponible: dict[str, str] = {}
        self.unidos: dict[str, dict] = {}                 # «＋ Añadir aparato»: los que han entrado mientras se emparejaba
        self.emparejando_hasta = 0.0
        self.confirmado: dict[str, float] = {}            # cuándo dijo Zigbee2MQTT «online» en vivo (no el repetido)
        self.cliente = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"ialabhome-{uuid.uuid4().hex[:8]}")   # único: dos IALABHOME en el mismo servidor no se echan
        if usuario:
            self.cliente.username_pw_set(usuario, clave)
        self.cliente.on_connect = self._al_conectar
        self.cliente.on_disconnect = self._al_caer
        self.cliente.on_message = self._al_mensaje
        self.cliente.reconnect_delay_set(1, 30)

    # --- conexión
    def arrancar(self) -> None:
        self.cliente.connect_async(self.host, self.puerto, 30)
        self.cliente.loop_start()

    def parar(self) -> None:
        self.cliente.loop_stop()
        self.cliente.disconnect()

    def _al_conectar(self, cl, _u, _f, rc, _p=None) -> None:
        if getattr(rc, "is_failure", False) or (isinstance(rc, int) and rc != 0):
            self.log(f"ZIGBEE · Mosquitto rechaza la conexión ({rc})")
            return
        self.conectado = True
        self._recien = time.time()
        # Todo el broker: además de Zigbee2MQTT puede haber Tasmota, tablets, inversores…
        cl.subscribe("#", 0)
        # Zigbee2MQTT vuelve a anunciar todos sus aparatos cuando oye «online» en el tema de estado
        # del descubrimiento: así, aunque el broker se haya reiniciado y perdido lo guardado, aparecen.
        for pref in self.descubrir:
            cl.publish(pref + "status", "online", qos=1)
        self.log(f"ZIGBEE · conectado a Mosquitto {self.host}:{self.puerto}")

    def _al_caer(self, *_a) -> None:
        if self.conectado:
            self.log("ZIGBEE · Mosquitto desconectado; reintentando")
        self.conectado = False

    # --- mensajes
    def _al_mensaje(self, _cl, _u, m) -> None:
        try:
            if m.topic.startswith(self.descubrir) and m.topic.endswith("/config"):
                self._descripcion(m.topic, m.payload)
            else:
                guardado = bool(getattr(m, "retain", False))
                if not guardado:
                    self._oido(m.topic)
                self._estado(m.topic, m.payload, guardado)
        except Exception as exc:
            self.log(f"ZIGBEE · mensaje raro en {m.topic}: {exc}")

    def _descripcion(self, tema: str, carga: bytes) -> None:
        partes = tema.split("/")
        dominio = partes[1] if len(partes) > 2 else ""
        if dominio not in TIPOS or not carga:
            return
        self._registrar(dominio, _normal(json.loads(carga)))

    def cargar_yaml(self, mqtt_yaml: dict | list | None, nombre_a_id: Callable[[str, str], str | None]) -> int:
        """Entidades MQTT escritas a mano en configuration.yaml (sección mqtt:)."""
        n = 0
        for bloque in (mqtt_yaml if isinstance(mqtt_yaml, list) else [mqtt_yaml or {}]):
            for dominio, items in (bloque or {}).items():
                if dominio not in TIPOS:
                    continue
                for it in items or []:
                    if not isinstance(it, dict):
                        continue
                    d = _normal(dict(it))
                    if not d.get("unique_id"):
                        d["default_entity_id"] = nombre_a_id(dominio, str(d.get("name") or ""))
                    if self._registrar(dominio, d):
                        n += 1
        return n

    def _registrar(self, dominio: str, d: dict) -> bool:
        unico = d.get("unique_id")
        eid = self.id_por_unico.get(unico) if unico else None
        if not eid:
            propuesto = d.get("default_entity_id") or (f"{dominio}.{d['object_id']}" if d.get("object_id") else None)
            if not propuesto and d.get("name"):
                dev = (d.get("device") or {}).get("name") or ""
                propuesto = f"{dominio}.{dev}_{d['name']}" if dev else f"{dominio}.{d['name']}"
            if not propuesto:
                return False
            eid = self.asignar(self.plataforma, unico, propuesto) if (unico and self.asignar) else propuesto
            if unico:
                self.id_por_unico[unico] = eid
        if d.get("name") or (d.get("device") or {}).get("name"):
            dev = (d.get("device") or {}).get("name") or ""
            nom = d.get("name")
            d.setdefault("_nombre", f"{dev} {nom}".strip() if nom and dev and nom.lower() not in dev.lower() else (dev or nom))
        ent = Entidad(eid, dominio, d)
        if not ent.directa:
            return False
        with self._cerrojo:
            viejo = self.entidades.get(eid)
            if viejo:
                for t in (viejo.d.get("state_topic"), viejo.d.get("position_topic")):
                    if t and viejo in self._por_tema.get(t, []):
                        self._por_tema[t].remove(viejo)
            self.entidades[eid] = ent
            temas = {d.get("state_topic"), d.get("position_topic")} - {None}
            for t in temas:
                self._por_tema.setdefault(t, []).append(ent)
            pendientes = [(t, self._ultimo[t]) for t in temas if t in self._ultimo]
        if self.al_nombre and d.get("_nombre"):
            self.al_nombre(eid, d["_nombre"])
        for t, carga in pendientes:
            self._aplicar([ent], t, carga)
        return True

    def _estado(self, tema: str, carga: bytes, guardado: bool = False) -> None:
        if tema == f"{self.base}/bridge/state":
            texto = carga.decode("utf-8", "replace") if isinstance(carga, bytes) else str(carga)
            antes = getattr(self, "puente", None)
            try:
                self.puente = str(json.loads(texto).get("state", texto))
            except (ValueError, AttributeError):
                self.puente = texto.strip()
            if self.puente == "online" and antes != "online":
                self._recien = time.time()        # Zigbee2MQTT acaba de arrancar: repite lo que tenía guardado
            return
        if tema == f"{self.base}/bridge/event":
            if not guardado:
                self._evento(carga)
            return
        if tema == f"{self.base}/bridge/devices":
            try:
                lista = json.loads(carga)
                nuevos, ieees = {}, {}
                for a in lista:
                    if a.get("friendly_name") and a.get("ieee_address"):
                        ieees[f"{self.base}/{a['friendly_name']}"] = a["ieee_address"]
                    if a.get("friendly_name") and a.get("type") != "Coordinator":
                        nuevos[f"{self.base}/{a['friendly_name']}"] = {
                            "nombre": a["friendly_name"], "pilas": a.get("power_source") == "Battery",
                            "tipo": a.get("type") or "", "ieee": a.get("ieee_address") or "",
                            "modelo": ((a.get("definition") or {}).get("model") or a.get("model_id") or ""),
                            "desactivado": bool(a.get("disabled"))}
                if isinstance(lista, list):
                    self.aparatos_z, self._ieee_por_tema = nuevos, ieees
            except (ValueError, TypeError, AttributeError):
                pass
            return
        if tema.endswith("/availability") and tema.startswith(self.base + "/"):
            texto = carga.decode("utf-8", "replace") if isinstance(carga, bytes) else str(carga)
            try:
                texto = str(json.loads(texto).get("state", texto))
            except (ValueError, AttributeError):
                pass
            self.disponible[tema[: -len("/availability")]] = texto.strip()
            if not guardado and texto.strip() == "online":
                self.confirmado[tema[: -len("/availability")]] = time.time()   # Zigbee2MQTT lo da por vivo AHORA
            return
        with self._cerrojo:
            ents = list(self._por_tema.get(tema, []))
        ieee = self._ieee_por_tema.get(tema)
        self._visto(tema, carga)
        if tema.startswith(self.base + "/") and "/bridge/" not in tema and (tema in self._ultimo or len(self._ultimo) < 5000):
            with self._cerrojo:
                self._ultimo[tema] = carga
        if not ents and not ieee:
            return
        js = self._aplicar(ents, tema, carga)
        self._vigilar_movimiento(tema, js, guardado)
        if ieee and isinstance(js, dict) and js.get("action") and self.al_accion:
            self.al_accion(ieee, str(js["action"]))

    def _aplicar(self, ents: list, tema: str, carga: bytes):
        texto = carga.decode("utf-8", "replace") if isinstance(carga, bytes) else str(carga)
        try:
            js = json.loads(texto)
        except ValueError:
            js = None
        for ent in ents:
            if ent.crudo:
                nuevo = ent.estado_crudo(texto, self._estados.get(ent.id))
            else:
                nuevo = ent.estado_de(js, self._estados.get(ent.id))
            if nuevo:
                self._estados[ent.id] = nuevo
                self.al_estado(ent.id, nuevo)
        return js

    # Un PIR de pilas solo dice «hay movimiento»; el «ya no» lo pone Zigbee2MQTT al rato. Si Zigbee2MQTT se reinicia
    # con «hay movimiento» guardado, nadie lo quita y el PIR se queda colgado hasta que vuelva a ver a alguien.
    # Si un PIR de pilas lleva este rato sin decir nada y sigue en «hay movimiento», se pone «sin movimiento».
    # SOLO si ese «hay movimiento» es de lo guardado (mensaje retenido, o llegado justo al conectar o al arrancar
    # Zigbee2MQTT). Si lo manda el PIR de verdad, manda el PIR: mientras alguien sigue delante no vuelve a avisar,
    # y quitarlo a la fuerza apagaba la luz con gente en la cocina.
    MOVIMIENTO_MAX = 300
    RECIEN = 90

    def _vigilar_movimiento(self, tema: str, js, guardado: bool = False) -> None:
        if not isinstance(js, dict) or "occupancy" not in js:
            return
        viejo = self._temporizadores.pop(tema, None)
        if viejo:
            viejo.cancel()
        if js.get("occupancy") is not True or not (self.aparatos_z.get(tema) or {}).get("pilas"):
            return
        if not guardado and time.time() - getattr(self, "_recien", 0) > self.RECIEN:
            return

        def quitar():
            with self._cerrojo:
                ultimo = self._ultimo.get(tema)
            try:
                d = json.loads(ultimo)
            except (TypeError, ValueError):
                return
            if d.get("occupancy") is True:
                d["occupancy"] = False
                self.log(f"ZIGBEE · «{tema[len(self.base) + 1:]}» llevaba {self.MOVIMIENTO_MAX // 60} min en «hay movimiento» sin decir nada: lo pongo en «sin movimiento»")
                self._estado(tema, json.dumps(d).encode())

        t = threading.Timer(self.MOVIMIENTO_MAX, quitar)
        t.daemon = True
        self._temporizadores[tema] = t
        t.start()

    def _oido(self, tema: str) -> None:
        if tema.startswith(self.base + "/") and "/bridge/" not in tema and not tema.endswith(("/set", "/get", "/availability")):
            self.hablo[tema] = time.time()

    def _visto(self, tema: str, carga) -> None:
        """Si el aparato manda «last_seen» (opción de Zigbee2MQTT), vale más que la hora de llegada:
        también sirve para los mensajes guardados que reenvía el servidor al conectar."""
        if not isinstance(carga, (bytes, str)) or b'last_seen' not in (carga if isinstance(carga, bytes) else carga.encode()):
            return
        try:
            v = json.loads(carga).get("last_seen")
        except (ValueError, AttributeError):
            return
        ts = None
        if isinstance(v, (int, float)):
            ts = v / 1000 if v > 1e11 else float(v)
        elif isinstance(v, str):
            try:
                ts = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
            except ValueError:
                ts = None
        if ts and ts > self.hablo.get(tema, 0):
            self.hablo[tema] = ts

    # --- emparejar aparatos nuevos
    def emparejar(self, segundos: int = 240, publicar=None) -> None:
        """Abre (o cierra, con 0) la red Zigbee a aparatos nuevos. Se cierra sola al acabar el tiempo."""
        segundos = max(0, min(int(segundos), 254))
        enviar = publicar or (lambda t, c: self.cliente.publish(t, c, qos=1))
        enviar(f"{self.base}/bridge/request/permit_join", json.dumps({"value": segundos > 0, "time": segundos}))
        if segundos:
            self.unidos = {}
        self.emparejando_hasta = time.time() + segundos if segundos else 0.0
        self.log(f"ZIGBEE · emparejando aparatos nuevos durante {segundos} s" if segundos else "ZIGBEE · emparejar: cerrado")

    def _evento(self, carga) -> None:
        """Lo que cuenta Zigbee2MQTT mientras entra un aparato: ha llegado, lo estoy conociendo, ya está (o no pude)."""
        try:
            ev = json.loads(carga)
            d = ev.get("data") or {}
            ieee = str(d.get("ieee_address") or "")
        except (ValueError, AttributeError, TypeError):
            return
        if not ieee or ev.get("type") not in ("device_joined", "device_interview", "device_announce"):
            return
        if ev["type"] == "device_announce" and ieee not in self.unidos:
            return                                          # uno de los de siempre que despierta, no uno nuevo
        u = self.unidos.setdefault(ieee, {"ieee": ieee, "nombre": "", "paso": "llegando", "marca": "", "modelo": "",
                                          "que_es": "", "conocido": True, "cuando": time.time()})
        u["nombre"] = str(d.get("friendly_name") or u["nombre"] or ieee)
        if ev["type"] == "device_interview":
            u["paso"] = {"started": "conociendo", "successful": "listo", "failed": "fallo"}.get(str(d.get("status")), u["paso"])
            df = d.get("definition") or {}
            u["marca"], u["modelo"] = str(df.get("vendor") or u["marca"]), str(df.get("model") or u["modelo"])
            u["que_es"] = str(df.get("description") or u["que_es"])
            if d.get("status") == "successful":
                u["conocido"] = bool(d.get("supported", True))
                self.log(f"ZIGBEE · aparato nuevo: «{u['nombre']}» {u['marca']} {u['modelo']}".rstrip())

    def renombrar(self, ieee: str, nombre: str, publicar=None) -> str:
        """El nombre con el que se queda un aparato recién entrado (antes de usarlo en ningún sitio)."""
        nombre = re.sub(r"[/#+]+", " ", str(nombre)).strip()[:60]
        if not nombre:
            raise ValueError("escribe un nombre")
        if any(a["nombre"].lower() == nombre.lower() and a.get("ieee") != ieee for a in self.aparatos_z.values()):
            raise ValueError(f"ya hay un aparato Zigbee que se llama «{nombre}»")
        enviar = publicar or (lambda t, c: self.cliente.publish(t, c, qos=1))
        enviar(f"{self.base}/bridge/request/device/rename", json.dumps({"from": ieee, "to": nombre, "homeassistant_rename": True}))
        if ieee in self.unidos:
            self.unidos[ieee]["nombre"] = nombre
        return nombre

    def borrar_aparato(self, nombre: str, publicar=None) -> list[str]:
        """Quita el aparato de Zigbee2MQTT (aunque no conteste) y de IALABHOME. Devuelve sus entidades."""
        tema = f"{self.base}/{nombre}"
        with self._cerrojo:
            ids = [i for i, x in self.entidades.items()
                   if tema in (x.d.get("state_topic"), x.d.get("position_topic"))]
            for i in ids:
                ent = self.entidades.pop(i)
                for t in (ent.d.get("state_topic"), ent.d.get("position_topic")):
                    if t and ent in self._por_tema.get(t, []):
                        self._por_tema[t].remove(ent)
            self.aparatos_z.pop(tema, None)
            self.disponible.pop(tema, None)
            self.hablo.pop(tema, None)
        enviar = publicar or (lambda t, c: self.cliente.publish(t, c, qos=1))
        enviar(f"{self.base}/bridge/request/device/remove", json.dumps({"id": nombre, "force": True}))
        self.log(f"ZIGBEE · «{nombre}» borrado de Zigbee y de IALABHOME")
        return ids

    def aparatos_zigbee(self) -> list[dict]:
        """Cada aparato Zigbee: nombre, si es de pilas, cuándo habló por última vez y sus entidades."""
        with self._cerrojo:
            ents = {t: [e.id for e in l] for t, l in self._por_tema.items() if l}   # un tema vacío = nombre viejo
        temas = set(self.aparatos_z) | {t for t in ents if t.startswith(self.base + "/") and "/bridge/" not in t}
        sal = []
        for t in sorted(temas):
            a = self.aparatos_z.get(t, {})
            if a.get("desactivado"):
                continue
            sal.append({"tema": t, "nombre": a.get("nombre") or t[len(self.base) + 1:], "pilas": a.get("pilas"),
                        "tipo": a.get("tipo", ""), "ieee": a.get("ieee", ""),
                        "modelo": a.get("modelo", ""), "hablo": self.hablo.get(t), "disponible": self.disponible.get(t),
                        "entidades": ents.get(t, [])})
        return sal

    # --- lo que pide el motor
    def aparatos(self) -> list[dict]:
        """Todos los aparatos Zigbee con sus entidades (por su tema MQTT), como los dispositivos de HASS."""
        por_tema: dict[str, list[str]] = {}
        for i, x in self.entidades.items():
            tema = str(x.d.get("state_topic") or "")
            if tema.startswith(self.base + "/") and "/bridge/" not in tema:
                por_tema.setdefault(tema, []).append(i)
        out = []
        for tema, ids in por_tema.items():
            ap = self.aparatos_z.get(tema) or {}
            out.append({"id": "zigbee:" + tema.rsplit("/", 1)[-1], "nombre": ap.get("nombre") or tema.rsplit("/", 1)[-1],
                        "ieee": ap.get("ieee") or self._ieee_por_tema.get(tema, ""),
                        "modelo": ap.get("modelo", ""), "integracion": "zigbee", "ids": ids,
                        "pilas": ap.get("pilas", False)})
        return out

    def aparato_de(self, eid: str) -> dict | None:
        """El aparato Zigbee de una entidad (por su tema MQTT) y todas sus entidades."""
        ent = self.entidades.get(eid)
        tema = str((ent.d.get("state_topic") if ent else "") or "")
        if not tema:
            return None
        ap = self.aparatos_z.get(tema) or {}
        return {"nombre": ap.get("nombre") or tema.rsplit("/", 1)[-1], "tipo": ap.get("modelo", ""),
                "ids": [i for i, x in self.entidades.items() if x.d.get("state_topic") == tema]}

    def tiene(self, eid: str) -> bool:
        return eid in self.entidades

    def sembrar(self, eid: str, estado: dict) -> None:
        """Estado de partida (los sensores a pilas solo hablan cuando cambian)."""
        self._estados.setdefault(eid, {"state": estado.get("state"), "attributes": dict(estado.get("attributes") or {})})

    def mandar(self, eid: str, accion: str, valor=None, publicar=None) -> list[tuple[str, str]]:
        ent = self.entidades[eid]
        if accion == "toggle":
            accion = "turn_off" if (self._estados.get(eid) or {}).get("state") == "on" else "turn_on"
        mensajes = ent.orden(accion, valor)
        enviar = publicar or (lambda t, c: self.cliente.publish(t, c, qos=1))
        for tema, carga in mensajes:
            enviar(tema, carga)
        return mensajes

    def pedir_estados(self) -> None:
        """Pide estado a los aparatos con corriente (los de pilas no contestan)."""
        temas = set()
        for ent in self.entidades.values():
            if ent.dominio in ("switch", "light", "cover") and ent.d.get("state_topic"):
                temas.add(ent.d["state_topic"])
        for t in temas:
            self.cliente.publish(f"{t}/get", json.dumps({"state": ""}))


class MqttFuera(Zigbee):
    """Otro servidor MQTT que se escucha además del propio (SolarAssistant, un inversor, otra casa…).
    Sus aparatos salen de sus anuncios (los de Home Assistant: homeassistant/…/config), sin escribir nada."""
    plataforma = "mqtt_fuera"
