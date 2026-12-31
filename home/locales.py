"""El broker MQTT y Zigbee2MQTT corriendo en el PC, lanzados y vigilados por IALABHOME.

Se encienden con los ajustes «broker_propio» y «zigbee_propio» (apagados hasta el
los lanza IALABHOME). Si uno se cae, se relanza. Su salida va a datos/<nombre>.log.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import yaml

from . import config

SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def node() -> str:
    return shutil.which("node") or (r"C:\Program Files\nodejs\node.exe" if os.name == "nt" else "/usr/bin/node")


_TRABAJO = None   # Windows: «job» que se lleva por delante a los hijos si IALABHOME muere


def _atar_al_padre(proceso: subprocess.Popen) -> None:
    """En Windows los hijos sobreviven al padre: si IALABHOME se cae o la matan, el broker y
    Zigbee2MQTT se quedarían con los puertos. Se meten en un job que muere con ella.
    (En Linux lo hace systemd: al parar el servicio mata a todo su grupo.)"""
    global _TRABAJO
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if _TRABAJO is None:
        class _Basico(ctypes.Structure):
            _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", wintypes.DWORD),
                        ("f", ctypes.c_size_t), ("g", wintypes.DWORD), ("h", wintypes.DWORD)]

        class _Extendido(ctypes.Structure):
            _fields_ = [("Basic", _Basico), ("Io", ctypes.c_uint64 * 6), ("i", ctypes.c_size_t),
                        ("j", ctypes.c_size_t), ("k", ctypes.c_size_t), ("l", ctypes.c_size_t)]

        k32.CreateJobObjectW.restype = wintypes.HANDLE
        job = k32.CreateJobObjectW(None, None)
        info = _Extendido()
        info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(wintypes.HANDLE(job), 9, ctypes.byref(info), ctypes.sizeof(info))
        _TRABAJO = job
    k32.AssignProcessToJobObject(wintypes.HANDLE(_TRABAJO), wintypes.HANDLE(int(proceso._handle)))


class Proceso:
    def __init__(self, nombre: str, orden: list[str], carpeta: Path, entorno: dict, log, antes=None) -> None:
        self.nombre, self.orden, self.carpeta, self.entorno, self.log = nombre, orden, carpeta, entorno, log
        self.antes = antes                 # se llama antes de cada arranque (p. ej. para apartar lo que lo tumbó)
        self.p: subprocess.Popen | None = None
        self._parar = threading.Event()
        self._otra_vez = False             # reinicio pedido: se relanza enseguida, sin contarlo como caída

    def arrancar(self) -> None:
        threading.Thread(target=self._vigilar, name=self.nombre, daemon=True).start()

    def _vigilar(self) -> None:
        caidas = 0
        while not self._parar.is_set():
            if self.antes:
                try:
                    self.antes()
                except Exception as exc:  # noqa: BLE001
                    self.log(f"{self.nombre.upper()} · {exc}")
            salida = open(config.DATOS / f"{self.nombre}.log", "ab")
            self.p = subprocess.Popen(self.orden, cwd=self.carpeta, env={**os.environ, **self.entorno},
                                      stdout=salida, stderr=subprocess.STDOUT, creationflags=SIN_VENTANA)
            try:
                _atar_al_padre(self.p)
            except Exception:  # noqa: BLE001 - sin job sigue funcionando; solo que no muere con ella
                pass
            self.log(f"{self.nombre.upper()} · en marcha en el PC (pid {self.p.pid})")
            codigo = self.p.wait()
            salida.close()
            if self._parar.is_set():
                return
            if self._otra_vez:
                self._otra_vez = False
                self.log(f"{self.nombre.upper()} · reiniciado a petición")
                continue
            caidas += 1
            self.log(f"{self.nombre.upper()} · se ha parado (código {codigo}); lo relanzo")
            self._parar.wait(min(60, 5 * caidas))

    def reiniciar(self) -> bool:
        """Lo para y el vigilante lo vuelve a lanzar enseguida. False si no está en marcha."""
        if not (self.p and self.p.poll() is None):
            return False
        self._otra_vez = True
        self.p.terminate()
        return True

    def parar(self) -> None:
        self._parar.set()
        if self.p and self.p.poll() is None:
            self.p.terminate()


def broker(usuario: str, clave: str, log, puerto: int = 1883) -> Proceso:
    carpeta = config.RAIZ / "broker"
    return Proceso("broker", [node(), "broker.mjs"], carpeta,
                   {"IALABHOME_MQTT_PUERTO": str(puerto), "IALABHOME_MQTT_USUARIOS": json.dumps({usuario: clave})}, log)


def preparar_zigbee(usuario: str, clave: str, host: str = "127.0.0.1", puerto: int = 1883,
                    coordinador: str = "", adaptador: str = "") -> Path:
    """Configuración de Zigbee2MQTT apuntada al broker de IALABHOME. Si no existe (instalación nueva),
    se crea: puerto del coordinador, claves de red nuevas, pantalla web en el 8099 y descubrimiento
    en el tema «ialabhome». La clave MQTT va por variable de entorno, no se escribe en el YAML."""
    datos = config.RAIZ / "zigbee" / "data"
    datos.mkdir(parents=True, exist_ok=True)
    fichero = datos / "configuration.yaml"
    try:
        cfg = yaml.safe_load(fichero.read_text(encoding="utf-8")) or {}
    except OSError:
        cfg = {
            "homeassistant": {"enabled": True, "discovery_topic": "ialabhome", "status_topic": "ialabhome/status"},
            "frontend": {"enabled": True, "port": 8099},
            "advanced": {"network_key": "GENERATE", "pan_id": "GENERATE", "ext_pan_id": "GENERATE", "log_level": "info"},
        }
    cfg.setdefault("mqtt", {})
    cfg["mqtt"].setdefault("base_topic", "zigbee2mqtt")
    cfg["mqtt"]["server"] = f"mqtt://{host}:{puerto}"
    cfg["mqtt"]["user"] = usuario
    cfg["mqtt"].pop("password", None)
    # Zigbee2MQTT vigila la conexión de cada aparato: un enchufado que no contesta al ping en X minutos, o uno de
    # pilas que no dice nada en X horas, pasa a «offline» (sin comunicación). Es lo único que se avisa de
    # persianas, luces o sensores de movimiento. Los tiempos, en Ajustes → ITV.
    from . import integraciones

    aj = integraciones.datos("itv")

    def num(clave, defecto):
        try:
            return max(1, int(float(aj.get(clave) or defecto)))
        except (TypeError, ValueError):
            return defecto

    cfg["availability"] = {"enabled": True, "active": {"timeout": num("minutos_enchufados", 30)},
                           "passive": {"timeout": num("horas_pilas", 25) * 60}}
    if coordinador == "auto":                      # sin puerto, Zigbee2MQTT busca él el coordinador (USB o en la red)
        cfg.setdefault("serial", {}).pop("port", None)
        cfg["serial"].pop("adapter", None)
    elif coordinador:
        cfg.setdefault("serial", {})["port"] = coordinador
        if adaptador and adaptador != "auto":
            cfg["serial"]["adapter"] = adaptador
    fichero.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return datos


def zigbee(usuario: str, clave: str, log, coordinador: str = "", adaptador: str = "") -> Proceso:
    datos = preparar_zigbee(usuario, clave, coordinador=coordinador, adaptador=adaptador)
    carpeta = config.RAIZ / "zigbee"
    return Proceso("zigbee2mqtt", [node(), str(carpeta / "node_modules" / "zigbee2mqtt" / "index.js")], carpeta,
                   {"ZIGBEE2MQTT_DATA": str(datos), "ZIGBEE2MQTT_CONFIG_MQTT_PASSWORD": clave}, log)


def appdaemon(token: str, log, puerto_api: int = 8125, puerto: int = 5050, panel: str = "piso",
              lugar: tuple = (None, None)) -> Proceso:
    """Los paneles de la tablet de una instalación anterior (AppDaemon, en el 5050), leyendo la casa
    por la API de home/ha_api.py. Necesita la carpeta appdaemon/ con su venv y sus paneles
    (la copia herramientas/migrar_anterior.py). Sin apps: lo que hacían ya son autos."""
    carpeta = config.RAIZ / "appdaemon"
    conf = carpeta / "conf"
    (conf / "apps").mkdir(parents=True, exist_ok=True)
    lat, lon = (lugar or (None, None))[:2]
    cfg = {
        "appdaemon": {"latitude": lat if lat is not None else 0.0, "longitude": lon if lon is not None else 0.0,
                      "elevation": 0, "time_zone": config.zona(), "app_dir": str(conf / "apps"),
                      "plugins": {"HASS": {"type": "hass", "ha_url": f"http://127.0.0.1:{puerto_api}",
                                           "token": token, "enable_started_event": False}}},
        "http": {"url": f"http://0.0.0.0:{puerto}"},
        # sin «admin»: la raíz es de los paneles; home/ad_arranque.py la manda al panel elegido
        "hadashboard": {"dashboards": True},
    }
    fichero = conf / "appdaemon.yaml"
    fd = os.open(fichero, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
    py = carpeta / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    arranque = config.RAIZ / "home" / "ad_arranque.py"
    return Proceso("appdaemon", [str(py), str(arranque), "-c", str(conf)], carpeta,
                   {"IALABHOME_PANEL_TABLET": panel}, log)


def esperar_puerto(host: str, puerto: int, segundos: float = 15) -> bool:
    import socket

    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        try:
            with socket.create_connection((host, puerto), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def tunel(token: str, log) -> Proceso:
    """Túnel de Cloudflare para entrar desde fuera de casa (con el token del túnel de cada uno).
    El token va por variable de entorno; el destino (http://localhost:<puerto>) se pone en Cloudflare."""
    carpeta = config.RAIZ / "cloudflared"
    exe = carpeta / ("cloudflared.exe" if os.name == "nt" else "cloudflared")
    return Proceso("cloudflared", [str(exe), "tunnel", "--no-autoupdate", "run"], carpeta,
                   {"TUNNEL_TOKEN": token}, log)
