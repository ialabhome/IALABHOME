"""Tuya por la red de casa, sin Home Assistant ni nube.

Lee los aparatos que el HASS tenía en LocalTuya (dev_id, IP, local_key, versión y
qué DP es cada entidad) y habla con ellos directo por el puerto 6668 con tinytuya.
Cada aparato tiene una conexión permanente: el aparato EMPUJA sus cambios.
Las entidades conservan el entity_id del HASS (unique_id local_<dev>_<dp>), así el
panel y las autos siguen igual.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Callable


def _fase(v, que: str):
    """Los diferenciales y medidores Tuya mandan la fase en 8 bytes (base64):
    tensión (2 bytes, 0,1 V), corriente (3 bytes, mA) y potencia (3 bytes, W)."""
    import base64

    try:
        b = base64.b64decode(str(v))
    except ValueError:
        return None
    if len(b) < 8:
        return None
    if que == "voltage":
        return round(int.from_bytes(b[0:2], "big") / 10, 1)
    if que == "current":
        return round(int.from_bytes(b[2:5], "big") / 1000, 3)
    return int.from_bytes(b[5:8], "big")


def _num(v, escala: float | None):
    try:
        x = float(v) * float(escala if escala not in (None, "") else 1)
    except (TypeError, ValueError):
        return None
    x = round(x, 6)
    return int(x) if x == int(x) and (escala in (None, "", 1, 1.0)) else x



_HASS: dict[str, str] | None = None


def _de_hass(dev_id: str, cfg: dict) -> str | None:
    """Si la casa viene de Home Assistant: el entity_id que tenía ese dato allí (su Tuya los llama
    «tuya.<aparato><código>»), para que las autos y el panel traídos sigan funcionando."""
    global _HASS
    if _HASS is None:
        try:
            from . import anterior
            _HASS = {str(e.get("unique_id")): e["entity_id"] for e in anterior.entidades()
                     if e.get("platform") == "tuya" and e.get("entity_id")}
        except Exception:
            _HASS = {}
    if cfg.get("fase") or not cfg.get("code"):
        return None
    return _HASS.get(f"tuya.{dev_id}{cfg['code']}")

class Conexion:
    """Una conexión permanente con un aparato Tuya; `al_dps(dev_id, dps)` con cada cambio."""

    def __init__(self, dev_id: str, ip: str, clave: str, version: str, al_dps: Callable[[str, dict], None],
                 log: Callable[[str], None], buscar_ip: Callable[[str], str | None] | None = None) -> None:
        self.dev_id, self.ip, self.clave = dev_id, ip, clave
        self.version = float(version) if version else 0.0      # 0 = no se sabe: se prueba 3.5, 3.4 y 3.3
        self.al_dps, self.log, self.buscar_ip = al_dps, log, buscar_ip
        self.conectado = threading.Event()
        self._parar = threading.Event()
        self._cerrojo = threading.Lock()
        self._dev = None
        self.hijos: dict[str, str] = {}          # gateway Zigbee: cid (nodeId) -> dev_id del aparato colgado
        self._subs: dict[str, object] = {}

    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name=f"tuya-{self.dev_id[-6:]}", daemon=True).start()

    def parar(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        espera, fallos = 2.0, 0
        while not self._parar.is_set():
            try:
                self._sesion()
                espera, fallos = 2.0, 0
            except Exception as exc:  # noqa: BLE001 - se reconecta solo
                fallos += 1
                if fallos in (1, 5) or fallos % 30 == 0:
                    self.log(f"TUYA · {self.ip} ({self.dev_id[-6:]}) no contesta: {exc}")
                if self.buscar_ip and (fallos == 1 or fallos % 5 == 0):
                    nueva = self.buscar_ip(self.dev_id)
                    if nueva and nueva != self.ip:
                        self.log(f"TUYA · {self.dev_id[-6:]} ahora está en {nueva}")
                        self.ip, espera = nueva, 2.0
            self.conectado.clear()
            if self._parar.wait(espera):
                return
            espera = min(espera * 2, 120.0)

    def _sesion(self) -> None:
        import tinytuya

        dev = primero = None
        versiones = [self.version] + [v for v in (3.5, 3.4, 3.3) if v != self.version] if self.version else [3.5, 3.4, 3.3]
        for v in versiones:                   # la nube no siempre dice la versión: la que conteste
            dev = tinytuya.Device(self.dev_id, self.ip, self.clave, version=v, persist=True)
            dev.set_socketPersistent(True)
            dev.set_socketTimeout(2.0)
            with self._cerrojo:
                primero = dev.status()
            if isinstance(primero, dict) and not primero.get("Error") and "dps" in primero:
                if v != self.version:
                    self.log(f"TUYA · {self.dev_id[-6:]} habla la versión {v}")
                self.version = v
                break
            try:
                dev.close()
            except Exception:  # noqa: BLE001
                pass
        else:
            raise RuntimeError(str((primero or {}).get("Error") if isinstance(primero, dict) else primero))
        dev.set_socketTimeout(1.0)
        self._dev = dev
        self._avisar(primero)
        # Gateway Zigbee: registrar los aparatos que cuelgan de él; así manda sus cambios con su cid.
        self._subs = {cid: tinytuya.Device(sub, cid=cid, parent=dev) for cid, sub in self.hijos.items()}
        if self._subs:
            with self._cerrojo:
                dev.subdev_query(nowait=True)
                for sub in self._subs.values():
                    sub.status(nowait=True)
        self.conectado.set()
        self.log(f"TUYA · conectado {self.ip} ({self.dev_id[-6:]})" + (f" con {len(self._subs)} aparatos Zigbee" if self._subs else ""))
        latido = time.monotonic() + 10
        while not self._parar.is_set():
            with self._cerrojo:
                m = dev.receive()
            if m:
                if isinstance(m, dict) and m.get("Error") and m.get("Err") not in ("904", "900", None):
                    raise RuntimeError(m.get("Error"))
                if not (isinstance(m, dict) and m.get("Error")):   # 900 = un mensaje que no se entiende: se salta
                    self._avisar(m)
            if time.monotonic() >= latido:
                with self._cerrojo:
                    dev.heartbeat(nowait=True)
                latido = time.monotonic() + 10
            time.sleep(0.05)

    def _avisar(self, m) -> None:
        if not isinstance(m, dict):
            return
        datos = m.get("data") if isinstance(m.get("data"), dict) else {}
        dps = m.get("dps") or datos.get("dps")
        cid = str(m.get("cid") or datos.get("cid") or "")
        if isinstance(dps, dict) and dps:
            self.al_dps(self.hijos.get(cid, self.dev_id) if cid else self.dev_id, {str(k): v for k, v in dps.items()})

    def mandar(self, dps: dict, cid: str = "") -> None:
        if self._dev is None or not self.conectado.is_set():
            raise RuntimeError(f"el aparato Tuya {self.ip} no está conectado")
        with self._cerrojo:
            if cid:
                import tinytuya

                sub = self._subs.get(cid) or tinytuya.Device(self.hijos.get(cid, cid), cid=cid, parent=self._dev)
                self._subs[cid] = sub
                r = sub.set_multiple_values(dps, nowait=True)
            else:
                r = self._dev.set_multiple_values(dps, nowait=True)
        if isinstance(r, dict) and r.get("Error"):
            raise RuntimeError(r["Error"])


class TuyaLan:
    """Proveedor para el motor: tiene()/mandar() y estados por casa.desde_directo."""

    def __init__(self, casa, conectar: Callable[..., Conexion] = Conexion) -> None:
        self.casa = casa
        self._conectar = conectar
        self.entidades: dict[str, dict] = {}          # eid -> {dev, dp, plataforma, cfg}
        self._por_dp: dict[tuple[str, str], list[str]] = {}
        self.conexiones: dict[str, Conexion] = {}
        self._aparatos: dict[str, dict] = {}
        self.nube = None          # controlar(dev_id, dps) por la cuenta Tuya, si la hay

    def _vivo(self, dev_id: str) -> bool:
        ap = self._aparatos.get(dev_id) or {}
        con = self.conexiones.get(str(ap.get("padre") or "") or dev_id)
        if con is None:
            return False
        ev = getattr(con, "conectado", None)
        return True if ev is None else ev.is_set()

    def sin_red(self) -> set[str]:
        """Aparatos con entidades que ahora no contestan por la red de casa."""
        return {d for d in self._aparatos if not self._vivo(d) and any(e["dev"] == d for e in self.entidades.values())}

    def cargar(self, config_entries: dict, id_por_unico: dict[str, str]) -> int:
        for entrada in config_entries.get("data", {}).get("entries", []):
            if entrada.get("domain") != "localtuya":
                continue
            for dev_id, ap in (entrada.get("data", {}).get("devices") or {}).items():
                self._aparatos[dev_id] = ap
                for cfg in ap.get("entities") or []:
                    dp = str(cfg.get("id"))
                    eid = id_por_unico.get(f"local_{dev_id}_{dp}")
                    if not eid:
                        continue
                    self.entidades[eid] = {"dev": dev_id, "dp": dp, "plataforma": cfg.get("platform"), "cfg": cfg}
                    self._por_dp.setdefault((dev_id, dp), []).append(eid)
        return len(self.entidades)

    def cargar_aparatos(self, aparatos: list[dict]) -> int:
        """Aparatos Tuya puestos en IALABHOME (Ajustes → Tuya): id, ip, clave local, versión y sus DP.
        Cada DP: {"id": 1, "platform": "switch", "friendly_name": "…", "unit_of_measurement": …}."""
        for ap in aparatos or []:
            dev_id = str(ap.get("id") or ap.get("dev_id") or "")
            if not dev_id:
                continue
            if dev_id in self._aparatos:          # ya puesto a mano: completar con lo que sabe la cuenta
                viejo = self._aparatos[dev_id]
                for k in ("categoria", "padre", "cid"):
                    if ap.get(k) and not viejo.get(k):
                        viejo[k] = ap[k]
                if ap.get("nombre") and not viejo.get("nombre"):
                    viejo["nombre"] = ap["nombre"]
                codigos = {str(c.get("id")): c.get("code") for c in ap.get("entities") or [] if c.get("code")}
                for (d, dp), eids in self._por_dp.items():
                    if d == dev_id and codigos.get(dp):
                        for eid in eids:
                            self.entidades[eid]["cfg"].setdefault("code", codigos[dp])
                continue
            ap = {**ap, "host": ap.get("host") or ap.get("ip", ""), "local_key": ap.get("local_key") or ap.get("clave", ""),
                  "protocol_version": ap.get("protocol_version") or ap.get("version") or ""}
            self._aparatos[dev_id] = ap
            nombre_ap = ap.get("nombre") or ap.get("friendly_name") or dev_id
            for cfg in ap.get("entities") or []:
                dp = str(cfg.get("id"))
                plat = cfg.get("platform") or "sensor"
                nom = cfg.get("friendly_name") or f"{nombre_ap} {dp}"
                propuesto = cfg.get("propuesto") or _de_hass(dev_id, cfg) or f"{plat}.{nom}"
                eid = self.casa.asignar_id("tuya", cfg.get("unico") or f"{dev_id}_{dp}", propuesto)
                self.casa.nombres.setdefault(eid, nom)
                self.entidades[eid] = {"dev": dev_id, "dp": dp, "plataforma": plat, "cfg": cfg}
                self._por_dp.setdefault((dev_id, dp), []).append(eid)
        return len(self.entidades)

    def arrancar(self, buscar_ip: Callable[[str], str | None] | None = None) -> None:
        """Conecta los aparatos con entidades y los gateways que tienen aparatos colgados
        (los colgados van por la conexión de su gateway). Los ya conectados no se repiten."""
        hijos: dict[str, dict[str, str]] = {}
        for dev_id, ap in self._aparatos.items():
            if ap.get("padre") and ap.get("cid") and any(e["dev"] == dev_id for e in self.entidades.values()):
                hijos.setdefault(str(ap["padre"]), {})[str(ap["cid"])] = dev_id
        for dev_id, ap in self._aparatos.items():
            if dev_id in self.conexiones or ap.get("padre"):
                continue
            if not (dev_id in hijos or any(e["dev"] == dev_id for e in self.entidades.values())):
                continue
            if not ap.get("host") or not ap.get("local_key"):
                continue
            c = self._conectar(dev_id, ap.get("host", ""), ap.get("local_key", ""), str(ap.get("protocol_version") or ""),
                               self.al_dps, self.casa.log, buscar_ip)
            if dev_id in hijos:
                c.hijos = hijos[dev_id]
            self.conexiones[dev_id] = c
            c.arrancar()

    _CONFIG = ("lock", "countdown", "timer", "light mode", "power-on", "power on", "relay status", "factory", "reset",
               "coe", "test", "self checking", "correction", "upper", "lower", "frost", "dormant", "week", "qidong",
               "master state", "overcharge", "cold hot")
    _TIPOS = {"kg": "Interruptor", "cz": "Enchufe", "pc": "Regleta", "dlq": "Diferencial / magnetotérmico",
              "wg2": "Gateway Zigbee", "wg": "Gateway", "mcs": "Sensor de puerta", "rqbj": "Detector de gas",
              "wk": "Termostato", "wkf": "Termostato", "ms": "Cerradura", "kj": "Purificador de aire",
              "dj": "Luz", "dd": "Tira LED", "cl": "Persiana", "pir": "Sensor de movimiento", "wsdcg": "Temperatura y humedad"}

    _ES = {"current": "Corriente", "power": "Potencia", "voltage": "Tensión", "add ele": "Energía", "electricity": "Energía",
           "temp value": "Temperatura", "leakage current": "Corriente de fuga", "child lock": "Bloqueo infantil",
           "light mode": "Modo del piloto", "relay status": "Al volver la luz", "power-on behavior": "Al volver la luz",
           "countdown": "Temporizador", "countdown 1": "Temporizador", "self checking": "Autotest", "battery": "Batería",
           "battery percentage": "Batería", "fault": "Fallo", "overcharge": "Protección de sobrecarga",
           "switch 1": "Interruptor 1", "switch 2": "Interruptor 2", "switch 1 timer": "Temporizador 1",
           "switch 2 timer": "Temporizador 2", "temp current": "Temperatura", "temp set": "Temperatura objetivo",
           "mode": "Modo", "speed": "Velocidad", "filter": "Filtro", "air quality": "Calidad del aire",
           "prm switch": "Puerta abierta", "factory reset": "Restablecer de fábrica", "master state": "Estado"}

    def unico_hass(self, eid: str) -> tuple[str, str] | None:
        """El unique_id que le da la integración Tuya de HASS: «tuya.<id><código del DP>»."""
        e = self.entidades.get(eid)
        if not e or not e["cfg"].get("code"):
            return None
        return ("tuya", f"tuya.{e['dev']}{e['cfg']['code']}")

    def aparatos(self) -> list[dict]:
        out = []
        for dev_id, ap in self._aparatos.items():
            ids = [i for i, x in self.entidades.items() if x["dev"] == dev_id]
            if not ids:
                continue
            padre = str(ap.get("padre") or "")
            out.append({"id": "tuya:" + dev_id, "nombre": ap.get("nombre") or ap.get("friendly_name") or dev_id,
                        "modelo": self._TIPOS.get(str(ap.get("categoria") or ""), ""), "fabricante": "Tuya",
                        "integracion": "tuya", "ids": ids,
                        "via": (self._aparatos.get(padre) or {}).get("nombre", "") if padre else "",
                        "conectado": self._vivo(dev_id), "nube": bool(self.nube) and not self._vivo(dev_id),
                        "ip": (self.conexiones.get(padre or dev_id).ip if self.conexiones.get(padre or dev_id) else ap.get("host", ""))})
        return out

    def aparato_de(self, eid: str) -> dict | None:
        e = self.entidades.get(eid)
        if not e:
            return None
        dev = e["dev"]
        ap = self._aparatos.get(dev) or {}
        padre = str(ap.get("padre") or "")
        con = self.conexiones.get(padre or dev)
        return {"nombre": ap.get("nombre") or ap.get("friendly_name") or dev,
                "tipo": self._TIPOS.get(str(ap.get("categoria") or ""), ""),
                "conectado": bool(con and con.conectado.is_set()),
                "ids": [i for i, x in self.entidades.items() if x["dev"] == dev]}

    def lista(self) -> list[dict]:
        """Para Ajustes → Tuya, como la página de un aparato en HASS: controles, sensores y configuración."""
        out = []
        for dev_id, ap in self._aparatos.items():
            padre = str(ap.get("padre") or "")
            con = self.conexiones.get(padre or dev_id)
            nombre_ap = ap.get("nombre") or ap.get("friendly_name") or dev_id
            ents = []
            for eid, e in self.entidades.items():
                if e["dev"] != dev_id:
                    continue
                st = self.casa.estados.get(eid) or {}
                nom = self.casa.nombres.get(eid, eid)
                corto = nom[len(nombre_ap):].strip(" -·:") if nom.lower().startswith(nombre_ap.lower()) else nom
                plat = e["plataforma"]
                n = (corto or nom).lower()
                grupo = ("config" if any(p in n for p in self._CONFIG) else
                         "sensor" if plat in ("sensor", "binary_sensor") else "control")
                cfg = e["cfg"]
                corto = self._ES.get(corto.lower().removeprefix("cur ").strip(), corto)
                ents.append({"id": eid, "nombre": (corto[:1].upper() + corto[1:]) if corto else "Encendido",
                             "plataforma": plat, "grupo": grupo, "estado": st.get("state"),
                             "unidad": (st.get("attributes") or {}).get("unit_of_measurement", ""),
                             "opciones": list((cfg.get("select_options") or {}).values()) if plat == "select" else []})
            out.append({"id": dev_id, "nombre": nombre_ap,
                        "tipo": self._TIPOS.get(str(ap.get("categoria") or ""), str(ap.get("categoria") or "")),
                        "ip": (con.ip if con else ap.get("host", "")) or "",
                        "gateway": (self._aparatos.get(padre) or {}).get("nombre", "") if padre else "",
                        "es_gateway": any(str(o.get("padre") or "") == dev_id for o in self._aparatos.values()),
                        "conectado": bool(con and con.conectado.is_set()),
                        "nube": bool(self.nube) and not self._vivo(dev_id), "entidades": ents})
        out.sort(key=lambda a: (a["gateway"] or a["nombre"]).lower() + ("1" if a["gateway"] else "0") + a["nombre"].lower())
        return out

    # --- estados
    def estado_de(self, eid: str, v) -> dict:
        e = self.entidades[eid]
        cfg, plat = e["cfg"], e["plataforma"]
        attrs = {}
        for k in ("unit_of_measurement", "device_class", "state_class", "icon"):
            if cfg.get(k) not in (None, "", "None"):
                attrs[k] = cfg[k]
        if plat == "switch":
            estado = "on" if v is True or str(v).lower() in ("true", "1", "on") else "off"
        elif plat == "binary_sensor":
            estado = "on" if str(v) == str(cfg.get("state_on", "True")) or v is True else "off"
        elif plat == "sensor" and cfg.get("fase"):
            x = _fase(v, cfg["fase"])
            estado = "unknown" if x is None else str(x)
        elif plat in ("sensor", "number"):
            x = _num(v, cfg.get("scaling"))
            estado = str(v) if x is None else str(x)
            if plat == "number":
                attrs.update({"min": cfg.get("min_value", 0), "max": cfg.get("max_value", 100), "step": cfg.get("step_size", 1)})
        elif plat == "select":
            opciones = cfg.get("select_options") or {}
            estado = opciones.get(str(v), str(v))
            attrs["options"] = list(opciones.values())
        else:
            estado = str(v)
        return {"state": estado, "attributes": attrs}

    def al_dps(self, dev_id: str, dps: dict) -> None:
        for dp, v in dps.items():
            for eid in self._por_dp.get((dev_id, dp), []):
                self.casa.desde_directo(eid, self.estado_de(eid, v), "tuya")

    # --- órdenes
    def tiene(self, eid: str) -> bool:
        return eid in self.entidades

    def conexion(self, eid: str) -> dict:
        dev = self.entidades[eid]["dev"]
        ap = self._aparatos.get(dev) or {}
        if self._vivo(dev):
            return {"camino": "Red de casa", "detalle": "Tuya por la red de casa" + (" (a través de su gateway)" if ap.get("padre") else "")}
        if self.nube:
            return {"camino": "Nube", "detalle": "Tuya por la nube: ahora no contesta por la red de casa"}
        return {"camino": "Sin conexión", "detalle": "no contesta por la red de casa y no hay cuenta Tuya para la nube"}

    def dps_para(self, eid: str, accion: str, valor=None) -> dict:
        e = self.entidades[eid]
        cfg, plat, dp = e["cfg"], e["plataforma"], e["dp"]
        if plat == "switch":
            if accion == "toggle":
                accion = "turn_off" if (self.casa.estados.get(eid) or {}).get("state") == "on" else "turn_on"
            if accion not in ("turn_on", "turn_off"):
                raise ValueError(accion)
            return {dp: accion == "turn_on"}
        if plat == "number" and accion == "set_value":
            escala = float(cfg.get("scaling") or 1)
            return {dp: int(round(float(valor) / escala))}
        if plat == "select" and accion == "select_option":
            for clave, texto in (cfg.get("select_options") or {}).items():
                if valor in (clave, texto):
                    return {dp: clave}
            raise ValueError(f"opción {valor!r} no existe")
        raise ValueError(f"{eid}: {accion} no se puede mandar")

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        dps = self.dps_para(eid, accion, valor)
        dev = self.entidades[eid]["dev"]
        ap = self._aparatos.get(dev) or {}
        if not self._vivo(dev) and self.nube:
            self.nube(dev, dps)
            return f"nube Tuya dp {json.dumps(dps)}"
        if ap.get("padre"):
            con = self.conexiones.get(str(ap["padre"]))
            if con is None:
                raise RuntimeError("su gateway Tuya no está conectado")
            con.mandar(dps, cid=str(ap.get("cid")))
            return f"{con.ip} (gateway) dp {json.dumps(dps)}"
        self.conexiones[dev].mandar(dps)
        return f"{self.conexiones[dev].ip} dp {json.dumps(dps)}"
