"""Tuya con cuenta (Smart Life / Tuya Smart): en Ajustes → Tuya se pone el correo y la contraseña.

La cuenta solo sirve para sacar, de vez en cuando, la lista de aparatos con su clave local y qué
es cada DP (el esquema del producto). Luego todo va por la red de casa (puerto 6668), también los
aparatos Zigbee que cuelgan de un gateway Tuya: van por la conexión de su gateway con su «cid».
Si la nube no contesta se usa la última lista guardada. Quitar el correo borra la lista guardada.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from . import config

FICHERO = "tuya_cuenta.json"          # lista de aparatos con sus claves locales (permisos 600)
FICHERO_LAN = "tuya_lan.json"          # dev_id -> IP de la red de casa


def _fichero(nombre: str) -> Path:
    return config.DATOS / nombre


def borrar_guardado() -> None:
    for n in (FICHERO,):
        try:
            _fichero(n).unlink()
        except FileNotFoundError:
            pass


def _guardar(nombre: str, datos) -> None:
    config.DATOS.mkdir(parents=True, exist_ok=True)
    f = _fichero(nombre)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    tmp.replace(f)


def _leer(nombre: str, defecto):
    try:
        return json.loads(_fichero(nombre).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


# --- nube: una vez, para la lista y las claves
def dps_de(d: dict) -> dict:
    """Los valores de un aparato tal como los da la nube (van dentro de dataPointInfo)."""
    dpi = d.get("dataPointInfo") or d.get("dps") or {}
    if isinstance(dpi, dict) and isinstance(dpi.get("dps"), dict):
        return dpi["dps"]
    return dpi if isinstance(dpi, dict) else {}


def _nube():
    """El cliente de la nube de Tuya. No va en las instalaciones para otros (usa código de Tuya con copyright)."""
    try:
        from .tuya_nube.cliente import ClienteTuya
        from .tuya_nube.motor.tuya_native import FirmadorNativo
    except ImportError:
        raise ValueError("Entrar con la cuenta de Smart Life no va en esta instalación. Los Tuya llegan solos con "
                         "la copia al traer tu casa, o por la red de casa (Ajustes → Tuya → Buscar).") from None
    return ClienteTuya, FirmadorNativo


def id_terminal() -> str:
    """El «móvil» con el que IALABHOME entra en la cuenta: siempre el mismo. Uno nuevo en cada arranque hacía que
    Smart Life avisara cada vez de un aparato nuevo conectado a la cuenta."""
    f = config.DATOS / "tuya_terminal.txt"
    try:
        t = f.read_text(encoding="utf-8").strip()
        if len(t) == 44:
            return t
    except OSError:
        pass
    from .tuya_nube.cliente import nuevo_device_id

    t = nuevo_device_id()
    config.DATOS.mkdir(parents=True, exist_ok=True)
    f.write_text(t, encoding="utf-8")
    return t


def leer_cuenta(correo: str, contrasena: str, pais: str = "34", cli=None) -> list[dict]:
    """Entra en la cuenta y devuelve sus aparatos tal cual, con el esquema de cada producto."""
    if cli is None:
        ClienteTuya, FirmadorNativo = _nube()
        cli = ClienteTuya(FirmadorNativo(), id_terminal())
        cli.login(correo, contrasena, str(pais or "34"))
    devs = cli.dispositivos()
    pids = [str(d.get("productId") or "") for d in devs]
    cats = cli.categorias(pids)
    out = []
    for d in devs:
        pid = str(d.get("productId") or "")
        topo = d.get("deviceTopo") if isinstance(d.get("deviceTopo"), dict) else {}
        dps = dps_de(d)
        out.append({
            "id": str(d.get("devId") or d.get("id") or ""), "nombre": str(d.get("name") or ""),
            "clave": str(d.get("localKey") or ""), "categoria": str(d.get("category") or cats.get(pid) or ""),
            "padre": str(topo.get("parentDevId") or d.get("parentId") or ""),
            "cid": str(topo.get("nodeId") or d.get("nodeId") or ""),
            "version": str(d.get("pv") or d.get("protocolVersion") or ""),
            "esquema": cli.esquema(pid) if pid else {}, "dps": dps,
        })
    return out


def buscar_ips(segundos: int = 10) -> dict:
    """{dev_id: {"ip", "version"}} de los aparatos Tuya que se anuncian en la red de casa."""
    import tinytuya

    lan = _leer(FICHERO_LAN, {})
    for ip, d in (tinytuya.deviceScan(verbose=False, maxretry=segundos) or {}).items():
        dev = d.get("gwId") or d.get("id")
        if dev:
            lan[str(dev)] = {"ip": ip, "version": str(d.get("version") or "")}
    _guardar(FICHERO_LAN, lan)
    return lan


# --- de la lista de la cuenta a aparatos de TuyaLan
_FASES = {"phase_a": "", "phase_b": " B", "phase_c": " C"}


def _entidades(ap: dict) -> list[dict]:
    nombre = ap["nombre"] or ap["id"]
    sw = [dp for dp, e in ap["esquema"].items() if e.get("type") == "bool" and e.get("mode") != "ro"
          and str(e.get("code", "")).startswith("switch")]
    out = []
    for dp, e in sorted(ap["esquema"].items(), key=lambda x: int(x[0]) if str(x[0]).isdigit() else 999):
        code, tipo, modo = str(e.get("code") or dp), e.get("type"), e.get("mode") or "rw"
        nom = nombre if (len(sw) == 1 and dp == sw[0]) else f"{nombre} {code.replace('_', ' ')}"
        base = {"id": dp, "friendly_name": nom, "code": code}
        if tipo == "bool":
            out.append({**base, "platform": "binary_sensor" if modo == "ro" else "switch"})
        elif tipo == "value":
            escala = 10 ** -int(e.get("scale") or 0)
            c = {**base, "platform": "sensor" if modo == "ro" else "number", "scaling": escala}
            if e.get("unit"):
                c["unit_of_measurement"] = str(e["unit"])
            if modo != "ro":
                c.update({"min_value": float(e.get("min", 0)) * escala, "max_value": float(e.get("max", 100)) * escala,
                          "step_size": float(e.get("step", 1)) * escala})
            out.append(c)
        elif tipo == "enum":
            if modo == "ro":
                out.append({**base, "platform": "sensor"})
            else:
                out.append({**base, "platform": "select", "select_options": {str(v): str(v) for v in e.get("range") or []}})
        elif code in _FASES:
            for que, unidad in (("voltage", "V"), ("current", "A"), ("power", "W")):
                out.append({"id": dp, "platform": "sensor", "fase": que, "unit_of_measurement": unidad,
                            "friendly_name": f"{nombre}{_FASES[code]} {que}", "unico": f"{ap['id']}_{dp}_{que}",
                            "propuesto": f"sensor.{nombre}{_FASES[code]} {que}"})
    return out


def aparatos(lista: list[dict], lan: dict) -> list[dict]:
    """Formato de Ajustes → Tuya (el de TuyaLan.cargar_aparatos), con padre/cid para los Zigbee."""
    por_id = {a["id"]: a for a in lista}
    out = []
    for a in lista:
        sitio = lan.get(a["id"]) or {}
        ap = {"id": a["id"], "nombre": a["nombre"], "clave": a["clave"], "ip": sitio.get("ip", ""),
              "version": sitio.get("version") or a.get("version") or "", "categoria": a.get("categoria", ""),
              "entities": _entidades(a)}
        if a.get("padre") and a.get("cid") and a["padre"] in por_id:
            ap.update({"padre": a["padre"], "cid": a["cid"], "clave": por_id[a["padre"]]["clave"]})
        out.append(ap)
    return out


class TuyaCuenta:
    """Trae la lista de la cuenta en segundo plano y la mete en TuyaLan."""

    def __init__(self, casa, tuya_lan, correo: str, contrasena: str, pais: str, buscar_ip) -> None:
        self.casa, self.lan_prov = casa, tuya_lan
        self.correo, self.contrasena, self.pais = correo, contrasena, pais
        self.buscar_ip = buscar_ip
        self.error = ""
        self.leyendo = True
        self.cli = None
        self._cerrojo = threading.Lock()

    def arrancar(self) -> None:
        threading.Thread(target=self._traer, name="tuya-cuenta", daemon=True).start()

    def _cliente(self):
        ClienteTuya, FirmadorNativo = _nube()
        cli = ClienteTuya(FirmadorNativo(), id_terminal())
        cli.login(self.correo, self.contrasena, str(self.pais or "34"))
        self.cli = cli
        return cli

    def controlar(self, dev_id: str, dps: dict) -> None:
        """Orden por la nube, para lo que no contesta por la red de casa."""
        with self._cerrojo:
            try:
                (self.cli or self._cliente()).controlar(dev_id, dps)
            except Exception:  # noqa: BLE001 — sesión caducada: entrar otra vez y repetir
                self._cliente().controlar(dev_id, dps)

    def _vigilar(self) -> None:
        """Cada minuto, los valores por la nube de los aparatos que no se ven por la red."""
        import time

        while True:
            time.sleep(60)
            try:
                sin_red = self.lan_prov.sin_red()
                if not sin_red:
                    continue
                with self._cerrojo:
                    try:
                        devs = (self.cli or self._cliente()).dispositivos()
                    except Exception:  # noqa: BLE001
                        devs = self._cliente().dispositivos()
                for d in devs:
                    dev = str(d.get("devId") or d.get("id") or "")
                    if dev in sin_red and dps_de(d):
                        self.lan_prov.al_dps(dev, {str(k): v for k, v in dps_de(d).items()})
                self.error = ""
            except Exception as exc:  # noqa: BLE001
                self.error = str(exc)

    def _traer(self) -> None:
        guardado = _leer(FICHERO, {})
        lista = guardado.get("aparatos") if guardado.get("correo") == self.correo else None
        try:
            lista = leer_cuenta(self.correo, self.contrasena, self.pais, cli=self._cliente())
            _guardar(FICHERO, {"correo": self.correo, "aparatos": lista})
            self.error = ""
        except Exception as exc:  # noqa: BLE001 — sin nube se sigue con lo guardado
            self.error = str(exc)
            self.casa.log(f"TUYA · la cuenta no contesta ({exc})" + ("; uso la lista guardada" if lista else ""))
        if not lista:
            self.leyendo = False
            return
        lan = _leer(FICHERO_LAN, {})
        if any(not a.get("padre") and a["id"] not in lan for a in lista):
            try:
                lan = buscar_ips()
            except Exception as exc:  # noqa: BLE001
                self.casa.log(f"TUYA · no pude buscar los aparatos en la red: {exc}")
        nuevos = aparatos(lista, lan)
        n = self.lan_prov.cargar_aparatos(nuevos)
        self.lan_prov.arrancar(self.buscar_ip)
        for a in lista:                       # lo último que sabe la nube, hasta que el aparato hable
            if a.get("dps"):
                self.lan_prov.al_dps(a["id"], {str(k): v for k, v in a["dps"].items()})
        self.leyendo = False
        self.lan_prov.nube = self.controlar
        threading.Thread(target=self._vigilar, name="tuya-nube", daemon=True).start()
        sin_ip = [a["nombre"] for a in nuevos if not a.get("padre") and not a["ip"]]
        self.casa.log(f"TUYA · cuenta: {len(lista)} aparatos, {n} entidades"
                      + (f"; no los veo en la red: {', '.join(sin_ip)}" if sin_ip else ""))
