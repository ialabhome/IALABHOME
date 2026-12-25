"""WattSeek (el híbrido solar) sin Home Assistant.

Habla con la misma nube que usaba la integración del HASS (solar-eur.maxhub.com):
cada 30 s trae la telemetría (detailInfo + flujo de la planta) y los ajustes se
mandan con /app/device/command/send. Las entidades conservan el unique_id del HASS,
así el panel y las autos siguen igual.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import unicodedata
import urllib.request
from typing import Callable

HOSTS = {"eu": "https://solar-eur.maxhub.com", "global": "https://solar.maxhub.com"}
APP_VERSION = "1.4.119"
FLUJO = [("realTimeSOC", "%"), ("batteryPower", "W"), ("gridPower", "W"), ("generationPower", "W"), ("usePower", "W")]
MINIMO_W = 50      # por debajo de esto, una fuente no cuenta como «alimentando la casa»
CLASE = {"V": "voltage", "A": "current", "W": "power", "Hz": "frequency", "VA": "apparent_power",
         "kWh": "energy", "℃": "temperature", "°C": "temperature"}


def slug(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Nube:
    def __init__(self, region: str, usuario: str, clave: str, token: str = "",
                 pedir: Callable[[str, str, dict | None, dict], dict] | None = None) -> None:
        self.base = HOSTS.get(region, HOSTS["eu"]) + "/api"
        self.usuario, self.clave, self.token = usuario, clave, token or ""
        self._pedir = pedir or self._http

    @staticmethod
    def _http(metodo: str, url: str, cuerpo: dict | None, cabeceras: dict) -> dict:
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(url, data=datos, method=metodo, headers=cabeceras)
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))

    def _cabeceras(self) -> dict:
        return {"Content-Type": "application/json", "x-auth-token": self.token, "x-org-id": "",
                "x-app-version": APP_VERSION, "x-locale": "en", "user-access-type": "INDIVIDUAL",
                "User-Agent": "okhttp/4.9.0"}

    def entrar(self) -> None:
        cuerpo = {"username": self.usuario, "password": hashlib.md5(self.clave.encode()).hexdigest()}
        d = self._pedir("POST", self.base + "/app/account/login/by/password", cuerpo, self._cabeceras())
        if str(d.get("code")) != "000200":
            raise RuntimeError(f"WattSeek no deja entrar: {d.get('msg')}")
        dd = d.get("data") or {}
        self.token = dd.get("token") or dd.get("userToken") or ""

    def pedir(self, metodo: str, ruta: str, cuerpo: dict | None = None, reintento: bool = True):
        d = self._pedir(metodo, self.base + ruta, cuerpo, self._cabeceras())
        codigo = str(d.get("code", ""))
        if codigo == "000200":
            return d.get("data")
        if codigo in ("010000", "010001", "010002") and reintento:
            self.entrar()
            return self.pedir(metodo, ruta, cuerpo, False)
        raise RuntimeError(f"WattSeek {codigo}: {d.get('msg')}")


def modo_de(flujo: dict) -> str | None:
    """De dónde sale ahora la luz de la casa, según el flujo de la planta: «Solar», «Batería», «Red»
    o varias juntas. El inversor no dice qué prioridad tiene puesta; esto es lo que está pasando.
    En el flujo, la batería y la red en negativo son las que están dando."""
    placas, bateria, red = (_num(flujo.get(c)) for c in ("generationPower", "batteryPower", "gridPower"))
    if placas is None and bateria is None and red is None:
        return None
    de = [nombre for nombre, da in (("Solar", (placas or 0) > MINIMO_W), ("Batería", (bateria or 0) < -MINIMO_W),
                                    ("Red", (red or 0) < -MINIMO_W)) if da]
    return " + ".join(de) if de else "En espera"


def mandos(protocolo: dict):
    """(grupo, cmd, tipo, meta) de cada ajuste que ofrece el inversor."""
    for g in (protocolo or {}).get("cmdGroupList", []):
        for cmd in g.get("cmdList", []):
            cmd = dict(cmd, _group=g["groupName"])
            opciones = [o for o in (cmd.get("cmdValueList") or []) if o.get("cmdValueType") == "OPTIONS"]
            modo = cmd.get("interactiveMode")
            if modo == "SELECT" and opciones:
                textos = {str(o["text"]).upper(): o["value"] for o in opciones}
                if set(textos) == {"ON", "OFF"}:
                    yield g["groupId"], cmd, "switch", {"on": textos["ON"], "off": textos["OFF"]}
                else:
                    yield g["groupId"], cmd, "select", {"textos": [o["text"] for o in opciones],
                                                        "t2v": {o["text"]: o["value"] for o in opciones}}
            elif modo == "INPUT":
                yield g["groupId"], cmd, "number", {"sf": cmd.get("scalingFactor") or 1.0, "unidad": cmd.get("unit")}


# Cómo llama el inversor a cada prioridad de salida y cómo se dice en claro
PRIORIDAD_DE_SALIDA = {"GPB": "Utility", "PGB": "Solar", "PBG": "SBU"}


class WattSeek:
    """Proveedor del motor: telemetría por casa.desde_directo y ajustes por mandar()."""

    def __init__(self, casa, nube: Nube, id_por_unico: dict[str, str], cada: float = 30.0) -> None:
        self.casa, self.nube, self.ids, self.cada = casa, nube, id_por_unico, cada
        self.aparatos: list[dict] = []
        self.ajustes: dict[str, dict] = {}     # eid -> {did, grupo, cmd, tipo, meta}
        self.protos: dict[str, dict] = {}      # did -> el catálogo de ajustes del inversor, con sus grupos enteros
        self.flujo: dict[str, str] = {}        # campo del flujo de la planta -> entity_id
        self._parar = threading.Event()
        self.ok = False

    def _id(self, unico: str, dominio: str, nombre: str) -> str:
        """entity_id de un valor del inversor: el que ya tenía, o uno nuevo apuntado en el registro."""
        eid = self.ids.get(unico)
        if not eid:
            eid = self.casa.asignar_id("wattseek", unico, f"{dominio}.inversor_{nombre}")
            self.ids[unico] = eid
            self.casa.nombres.setdefault(eid, f"Inversor {nombre.replace('_', ' ')}")
        return eid

    def preparar(self) -> None:
        d = self.nube.pedir("GET", "/app/device/page?pageNo=1&pageSize=100") or {}
        self.aparatos = [a for a in (d.get("data") or []) if a.get("deviceType") == "INVERTER"]
        for a in self.aparatos:
            did = a["deviceId"]
            if not (self.casa.estados.get(self._id(f"{did}_last_command", "sensor", "ultima_orden")) or {}).get("state"):
                self._apuntar_orden(str(did), "Sin órdenes", True)
            try:
                proto = self.nube.pedir("GET", f"/app/cmd/protocol/{did}") or {}
            except RuntimeError as exc:
                self.casa.log(f"WATTSEEK · sin catálogo de ajustes ({exc})")
                proto = {}
            self.protos[str(did)] = proto
            for grupo, cmd, tipo, meta in mandos(proto):
                eid = self._id(f"{did}_{slug(cmd['_group'] + '_' + cmd['cmdName'])}", tipo, slug(cmd["cmdName"]))
                if eid:
                    self.ajustes[eid] = {"did": did, "grupo": grupo, "cmd": cmd, "tipo": tipo, "meta": meta}
                    # Hasta la primera lectura de los ajustes (leer_ajustes) se parte del último conocido.
                    previo = (self.casa.estados.get(eid) or {}).get("state")
                    if previo in (None, "unavailable"):
                        previo = "unknown"
                    self.casa.desde_directo(eid, {"state": previo, "attributes": {"assumed_state": True}}, "wattseek")

    def leer(self) -> int:
        n = 0
        for a in self.aparatos:
            did = a["deviceId"]
            info = self.nube.pedir("GET", f"/app/device/{did}/detailInfo?barType=REALTIME_INFO") or {}
            for mod in info.get("attrModuleList") or []:
                for at in mod.get("attrList") or []:
                    clave = f"{mod['moduleName']}::{at['attrName']}"
                    eid = self._id(f"{did}_{slug(clave)}", "sensor", slug(at["attrName"]))
                    v = _num(at.get("attrValue"))
                    if eid and v is not None:
                        unidad = (at.get("attrUnit") or "").strip()
                        self.casa.desde_directo(eid, {"state": str(v), "attributes": self._attrs(unidad)}, "wattseek")
                        n += 1
            if a.get("plantId"):
                flujo = self.nube.pedir("GET", f"/app/statistic/realtime/plant/{a['plantId']}/flow") or {}
                for campo, unidad in FLUJO:
                    eid = self._id(f"{did}_flow_{slug(campo)}", "sensor", "flujo_" + slug(campo))
                    self.flujo[campo] = eid
                    v = _num(flujo.get(campo))
                    if eid and v is not None:
                        self.casa.desde_directo(eid, {"state": str(v), "attributes": self._attrs(unidad)}, "wattseek")
                        n += 1
                modo = modo_de(flujo)
                eid = self._id(f"{did}_modo", "sensor", "modo")
                if eid and modo:
                    self.casa.desde_directo(eid, {"state": modo, "attributes": {"icon": "mdi:transmission-tower"}}, "wattseek")
                    n += 1
        return n

    def leer_ajustes(self) -> int:
        """En qué valor está de verdad cada ajuste del inversor (prioridad de salida, de carga…):
        la nube guarda lo último que el inversor confirmó, lo haya cambiado quien lo haya cambiado."""
        n = 0
        for a in self.aparatos:
            did = a["deviceId"]
            grupos = self.nube.pedir("GET", f"/app/device/cmd/value/{did}")
            if not isinstance(grupos, list):
                continue
            crudos = {str(at.get("cmdId")): at.get("cmdValue") for g in grupos for at in (g.get("attrList") or [])}
            for eid, aj in self.ajustes.items():
                crudo = crudos.get(str(aj["cmd"].get("cmdId")))
                if aj["did"] != did or crudo in (None, ""):
                    continue
                estado = self._estado_de(aj, str(crudo))
                previo = self.casa.estados.get(eid) or {}
                # también cuando el valor ya era ese pero solo estaba «mandado»: ahora lo confirma el inversor
                if estado is not None and (previo.get("state") != estado or (previo.get("attributes") or {}).get("assumed_state")):
                    self.casa.desde_directo(eid, {"state": estado, "attributes": {"assumed_state": False}}, "wattseek")
                n += 1
        return n

    @staticmethod
    def _estado_de(aj: dict, crudo: str) -> str | None:
        tipo, meta = aj["tipo"], aj["meta"]
        if tipo == "switch":
            return "on" if crudo == str(meta["on"]) else "off"
        if tipo == "select":
            return next((texto for texto, valor in meta["t2v"].items() if str(valor) == crudo), None)
        v = _num(crudo)
        return None if v is None else str(round(v / float(meta["sf"] or 1.0), 3))

    def modo_del_inversor(self) -> list[dict]:
        """El ajuste que decide de dónde tira primero la casa (la prioridad de salida), para tenerlo a mano en Solar."""
        return [{"id": eid, "etiquetas": PRIORIDAD_DE_SALIDA, "ultima_orden": self.ids.get(f"{a['did']}_last_command")}
                for eid, a in self.ajustes.items()
                if a["tipo"] == "select" and slug(a["cmd"]["cmdName"]) == "output_priority"]

    def _apuntar_orden(self, did: str, texto: str, ok: bool) -> None:
        """«Última orden»: qué se le mandó al inversor y si la nube la aceptó. Es con lo que se comprueba un cambio."""
        eid = self._id(f"{did}_last_command", "sensor", "ultima_orden")
        if eid:
            self.casa.desde_directo(eid, {"state": texto[:250], "attributes": {"icon": "mdi:history", "ok": ok}}, "wattseek")

    def para_solar(self) -> dict[str, str]:
        """Para Placas solares: los sensores del flujo de la planta (lo que enseña la app de WattSeek)."""
        cual = {"produccion": "generationPower", "consumo": "usePower", "red": "gridPower",
                "bateria": "realTimeSOC", "bateria_potencia": "batteryPower"}
        return {k: self.flujo[c] for k, c in cual.items() if c in self.flujo}

    @staticmethod
    def _attrs(unidad: str) -> dict:
        attrs = {"state_class": "total_increasing" if unidad == "kWh" else "measurement"}
        if unidad:
            attrs["unit_of_measurement"] = unidad
        if CLASE.get(unidad):
            attrs["device_class"] = CLASE[unidad]
        return attrs

    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name="wattseek", daemon=True).start()

    def _bucle(self) -> None:
        fallos = 0
        while not self._parar.is_set():
            try:
                if not self.aparatos:
                    self.preparar()
                n = self.leer()
                try:
                    self.leer_ajustes()
                except Exception as exc:  # noqa: BLE001 - sin ajustes se sigue leyendo la telemetría
                    if self.ok is False:
                        self.casa.log(f"WATTSEEK · no pude leer los ajustes ({exc})")
                if not self.ok:
                    self.casa.log(f"WATTSEEK · leyendo directo de la nube ({n} valores, {len(self.ajustes)} ajustes)")
                self.ok, fallos = True, 0
            except Exception as exc:  # noqa: BLE001 - la nube a veces falla; se reintenta
                fallos += 1
                if self.ok or fallos in (1, 10):
                    self.casa.log(f"WATTSEEK · no contesta ({exc})")
                self.ok = False
            self._parar.wait(self.cada if fallos == 0 else min(300, self.cada * (fallos + 1)))

    # --- órdenes
    def tiene(self, eid: str) -> bool:
        return eid in self.ajustes

    def valor_para(self, eid: str, accion: str, valor=None) -> str:
        a = self.ajustes[eid]
        tipo, meta = a["tipo"], a["meta"]
        if tipo == "switch":
            if accion == "toggle":
                accion = "turn_off" if (self.casa.estados.get(eid) or {}).get("state") == "on" else "turn_on"
            if accion not in ("turn_on", "turn_off"):
                raise ValueError(accion)
            return str(meta["on"] if accion == "turn_on" else meta["off"])
        if tipo == "select" and accion == "select_option":
            if valor not in meta["t2v"]:
                raise ValueError(f"opción {valor!r} no existe")
            return str(meta["t2v"][valor])
        if tipo == "number" and accion == "set_value":
            return str(int(round(float(valor) * float(meta["sf"]))))
        raise ValueError(f"{eid}: {accion} no se puede mandar")

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        crudo = self.valor_para(eid, accion, valor)
        a = self.ajustes[eid]
        que = f"{a['cmd']['cmdName']} = {valor if valor is not None else accion}"
        did, cid = str(a["did"]), str(a["cmd"]["cmdId"])
        estado = {"turn_on": "on", "turn_off": "off"}.get(accion, str(valor))
        if a["tipo"] == "switch" and accion == "toggle":
            estado = "on" if crudo == str(a["meta"]["on"]) else "off"
        # El inversor solo hace caso si se le manda el GRUPO entero de ajustes (con el cambio dentro) y luego se le
        # pide que lo lea: es lo que hace su propia app. Una orden suelta la nube la acepta, pero el inversor no cambia.
        try:
            lista = self._grupo_entero(did, a["grupo"], {cid: crudo})
            ejecucion = "?"
            for funcion in ("WRITE", "READ"):
                r = self.nube.pedir("POST", "/app/device/command/send", {"cmdGroupId": str(a["grupo"]), "operationType": "GROUP",
                                    "functionType": funcion, "deviceId": did, "cmdList": lista})
                eje = (r.get("executeId") or r.get("id")) if isinstance(r, dict) else r
                if eje:
                    ejecucion = str(eje)
                    self._esperar(ejecucion)
            self.casa.desde_directo(eid, {"state": estado, "attributes": {"assumed_state": True}}, "wattseek")
            self.leer_ajustes()                                  # lo que el inversor dice que tiene puesto ahora
            real = (self.casa.estados.get(eid) or {}).get("state")
            if str(real) != str(estado) and a["tipo"] != "number":
                raise RuntimeError(f"el inversor sigue en {real}")
        except Exception as exc:
            self._apuntar_orden(did, f"{que} [FALLO: {exc}]", False)
            raise
        self._apuntar_orden(did, f"{que} [OK]", True)
        return f"nube WattSeek (orden {ejecucion}, confirmada por el inversor)"

    def _grupo_entero(self, did: str, grupo, cambios: dict[str, str]) -> list[dict]:
        """Todos los ajustes del grupo con el valor que tienen ahora, y dentro los que se cambian."""
        grupos = self.nube.pedir("GET", f"/app/device/cmd/value/{did}") or []
        valores = {str(at.get("cmdId")): at.get("cmdValue") for g in grupos for at in (g.get("attrList") or [])}
        valores.update(cambios)
        definicion = next((g for g in (self.protos.get(did) or {}).get("cmdGroupList", []) if str(g.get("groupId")) == str(grupo)), None)
        if not definicion:
            raise RuntimeError("no encuentro ese grupo de ajustes en el inversor")
        lista, faltan = [], []
        for c in definicion.get("cmdList") or []:
            k = str(c.get("cmdId"))
            if k in valores:
                lista.append({"cmdId": k, "cmdValue": valores[k]})
            else:
                faltan.append(str(c.get("cmdName") or k))
        if faltan:
            raise RuntimeError("el inversor no da el valor actual de: " + ", ".join(faltan))
        return lista

    def _esperar(self, ejecucion: str, veces: int = 40, cada: float = 2.0) -> None:
        """Espera a que el inversor conteste a la orden. Suele tardar 2-4 s; a veces, más de medio minuto."""
        for _ in range(veces):
            rec = self.nube.pedir("GET", f"/app/device/cmd/execute/record/{ejecucion}") or {}
            situacion = rec.get("executeStatus") if isinstance(rec, dict) else None
            if situacion == "SUCCESS":
                return
            if situacion and situacion != "CMD_SEND_SUCCESS":
                raise RuntimeError(f"el inversor rechazó la orden ({situacion})")
            time.sleep(cada)
        raise RuntimeError(f"el inversor no contestó a tiempo (orden {ejecucion})")
