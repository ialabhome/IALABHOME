"""Motor de integraciones: el de Home Assistant (Apache 2.0), escondido dentro de IALABHOME.

Lo que IALABHOME no lleva de serie (un Tesla, unas placas, cámaras, ayudantes, cualquier integración) se pone
en este motor con los mismos nombres que tenía en la copia, y IALABHOME lee y manda por él como por lo suyo.
- Se instala con IALABHOME (linux/instalar.sh): motor/venv, con su propio Python.
- Solo escucha dentro del PC (127.0.0.1:8125) y no tiene pantalla: el usuario solo ve IALABHOME.
- Las librerías que pide cada integración las baja el propio motor; antes se mira que sean libres.
- Cada integración conserva a sus autores (de su manifest.json), que IALABHOME enseña en Ajustes.
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config

PUERTO = 8125
# lo que es del propio HASS (copias, voz, su nube, su hardware…): no se pone en el motor
SIN_MOTOR = {"hassio", "backup", "cloud", "go2rtc", "homeassistant_alerts", "homeassistant_hardware",
             "homeassistant_sky_connect", "homeassistant_yellow", "homeassistant_green", "analytics",
             "default_config", "hacs", "thread", "otbr", "dhcp", "ssdp", "zeroconf", "usb", "network",
             "mobile_app", "tts", "stt", "assist_pipeline", "conversation", "wake_word", "wyoming",
             "google_drive", "onedrive", "google_translate", "radio_browser", "frontend", "lovelace", "onboarding",
             "person", "zone", "automation", "script", "scene", "ialabhome_puente", "marketplace", "ibeacon",
             "bluetooth", "upnp", "matter"}
# del .storage de la copia, lo que no va al motor (usuarios y claves de HASS, su pantalla, sus copias…)
_STORAGE_NO = re.compile(r"^(auth.*|onboarding|http.*|person|cloud|hassio|backup|trace\..*|frontend.*|lovelace.*|"
                         r"core\.uuid|core\.analytics|homeassistant\.exposed_entities|assist_pipeline.*|"
                         r"mobile_app|repairs\..*|bluetooth.*|zha\..*)$")
# ayudantes que el motor lleva si se nombran en su configuración (los de la pantalla de HASS)
AYUDANTES = ("input_boolean", "input_number", "input_select", "input_text", "input_datetime", "input_button",
             "counter", "timer", "schedule")
# del configuration.yaml de la copia, lo que no pasa al motor (lo lleva IALABHOME o es de la pantalla de HASS)
_YAML_NO = {"homeassistant", "http", "default_config", "frontend", "automation", "script", "scene", "lovelace",
            "mqtt", "telegram_bot", "recorder", "logger", "panel_iframe", "panel_custom", "cloud", "mobile_app",
            "zone", "person", "api", "websocket_api", "config", "system_health", "tts", "conversation"}


def raiz() -> Path:
    return config.RAIZ / "motor"


def hass_bin() -> Path:
    return raiz() / "venv" / "bin" / "hass"


def instalado() -> bool:
    return hass_bin().exists()


def carpeta() -> Path:
    return config.DATOS / "motor"


def cfg() -> Path:
    return carpeta() / "config"


def preparado() -> bool:
    return (cfg() / "configuration.yaml").is_file()


# ------------------------------------------------------------------ autores (de cada manifest.json)
def _manifiesto(dominio: str) -> dict:
    sitios = [cfg() / "custom_components" / dominio / "manifest.json"]
    sitios += list((raiz() / "venv" / "lib").glob(f"python3*/site-packages/homeassistant/components/{dominio}/manifest.json"))
    for f in sitios:
        try:
            return {**json.loads(f.read_text(encoding="utf-8")), "_propia": "custom_components" in f.parts}
        except (OSError, ValueError):
            continue
    return {}


def existe(dominio: str) -> bool:
    return bool(_manifiesto(dominio))


def autores(dominio: str) -> dict:
    m = _manifiesto(dominio)
    duenos = [str(x) for x in m.get("codeowners") or []]
    if m.get("_propia"):
        lic = _licencia_carpeta(cfg() / "custom_components" / dominio)
        return {"nombre": m.get("name") or dominio, "autores": duenos, "licencia": lic or "sin licencia",
                "origen": "integración de la comunidad", "documentacion": m.get("documentation") or ""}
    return {"nombre": m.get("name") or dominio, "autores": duenos, "licencia": "Apache-2.0",
            "origen": "integración libre",
            "documentacion": m.get("documentation") or ""}


def _licencia_carpeta(d: Path) -> str:
    """La licencia de una integración de la comunidad, por su fichero LICENSE (el suyo o el del repositorio)."""
    from .almacen import _LIBRE

    for f in [*d.glob("LICENSE*"), *d.glob("LICENCE*"), *d.glob("license*")]:
        try:
            m = _LIBRE.search(f.read_text(encoding="utf-8", errors="replace")[:3000])
        except OSError:
            continue
        if m:
            return m.group(1)
    try:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    m = _LIBRE.search(str(man.get("license") or ""))
    if m:
        return m.group(1)
    # la carpeta no lo dice: la licencia de su repositorio de GitHub (el de su documentación o el de sus fallos)
    for url in (man.get("issue_tracker"), man.get("documentation")):
        r = re.match(r"https?://github\.com/([\w.-]+)/([\w.-]+)", str(url or ""))
        if not r:
            continue
        lic = _licencia_repo(r.group(1), r.group(2).removesuffix(".git"))
        if lic:
            return lic
    return ""


_LIC_REPO: dict[str, str] = {}


def _licencia_repo(dueno: str, repo: str) -> str:
    """La licencia libre de un repositorio de GitHub ("" si no la tiene). Se pregunta una sola vez por repositorio
    (se guarda): la API de GitHub solo deja 60 preguntas por hora, y sin respuesta no se decide nada."""
    from .almacen import _LIBRE

    clave = f"{dueno}/{repo}".casefold()
    fichero = carpeta() / "licencias.json"
    if not _LIC_REPO:
        try:
            _LIC_REPO.update(json.loads(fichero.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    if clave in _LIC_REPO:
        return _LIC_REPO[clave]
    hay_respuesta, lic = False, ""
    # 1. el fichero LICENSE del repositorio (raw.githubusercontent.com no tiene el límite de la API)
    for nombre in ("LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "COPYING"):
        try:
            q = urllib.request.Request(f"https://raw.githubusercontent.com/{dueno}/{repo}/HEAD/{nombre}",
                                       headers={"User-Agent": "IALABHOME"})
            with urllib.request.urlopen(q, timeout=15) as f:
                texto = f.read(4000).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            hay_respuesta = hay_respuesta or e.code == 404
            continue
        except Exception:  # noqa: BLE001 - sin red
            continue
        hay_respuesta = True
        m = _LIBRE.search(texto)
        if m:
            lic = m.group(1)
            break
    # 2. si no hay fichero: lo que dice la API (la licencia que GitHub le reconoce)
    if not lic:
        try:
            q = urllib.request.Request(f"https://api.github.com/repos/{dueno}/{repo}/license",
                                       headers={"User-Agent": "IALABHOME", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(q, timeout=15) as f:
                d = json.loads(f.read()).get("license") or {}
            hay_respuesta = True
            m = _LIBRE.search(f"{d.get('spdx_id') or ''} {d.get('name') or ''}")
            lic = m.group(1) if m else ""
        except urllib.error.HTTPError as e:
            hay_respuesta = hay_respuesta and e.code == 404
        except Exception:  # noqa: BLE001 - sin red
            hay_respuesta = False
    if lic or hay_respuesta:                       # solo se guarda una respuesta de verdad, no un fallo de red
        _LIC_REPO[clave] = lic
        try:
            fichero.parent.mkdir(parents=True, exist_ok=True)
            fichero.write_text(json.dumps(_LIC_REPO, indent=1), encoding="utf-8")
        except OSError:
            pass
    return lic


def requisitos(dominio: str, vistos: set | None = None) -> list[str]:
    """Las librerías que pide una integración y las de las integraciones de las que depende."""
    vistos = vistos if vistos is not None else set()
    if dominio in vistos:
        return []
    vistos.add(dominio)
    m = _manifiesto(dominio)
    sal = [str(r) for r in m.get("requirements") or []]
    for d in [*(m.get("dependencies") or []), *(m.get("after_dependencies") or [])]:
        sal += requisitos(str(d), vistos)
    return sal


def licencias_malas(dominio: str) -> list[str]:
    """Librerías de la integración que dicen tener una licencia que no es libre. Sin internet: no se bloquea."""
    reqs = sorted(set(requisitos(dominio)))
    if not reqs:
        return []
    from . import almacen

    try:
        malas = almacen.revisar_requisitos(reqs)
    except Exception:  # noqa: BLE001 - sin red o pip no sabe: el motor las mirará al instalarlas
        return []
    # «sin licencia» en los datos de PyPI no es «no libre»: solo se para lo que dice otra licencia
    return [m for m in malas if not m.endswith("(sin licencia)")]


# ------------------------------------------------------------------ preparar desde la copia
def preparar(origen: Path, entradas: list[dict], dominios: set[str], lugar: dict, yaml_copia: dict | None = None) -> dict:
    """Escribe la configuración del motor: las integraciones de `dominios` con sus datos, nombres y aparatos
    de la copia (sacada en `origen`). Devuelve {"puestas": […], "no_libres": {dominio: [librerías]}}."""
    c = cfg()
    guardar = {}
    for n in ("ialabhome_token", ".storage/auth", ".storage/auth_provider.homeassistant"):
        if (c / n).is_file():
            guardar[n] = (c / n).read_bytes()
    if c.exists():
        shutil.rmtree(c)
    (c / ".storage").mkdir(parents=True)
    for n, datos in guardar.items():
        (c / n).write_bytes(datos)
    # la pieza de IALABHOME (la llave)
    shutil.copytree(config.RAIZ / "puente_motor" / "ialabhome_puente", c / "custom_components" / "ialabhome_puente")
    # integraciones de la comunidad que traía la copia (custom_components) y que hacen falta
    comunidad = origen / "custom_components"
    for d in sorted(dominios):
        if (comunidad / d / "manifest.json").is_file():
            shutil.copytree(comunidad / d, c / "custom_components" / d)
    no_libres: dict[str, list[str]] = {}
    puestas = []
    for d in sorted(dominios):
        if not existe(d):
            continue
        if _manifiesto(d).get("_propia") and not _licencia_carpeta(c / "custom_components" / d):
            no_libres[d] = ["la integración no dice que sea libre"]
            shutil.rmtree(c / "custom_components" / d, ignore_errors=True)
            continue
        malas = licencias_malas(d)
        if malas:
            no_libres[d] = malas
            continue
        puestas.append(d)
    # .storage de la copia: registros (mismos nombres), últimos valores, ayudantes y lo propio de cada integración
    st = origen / ".storage"
    for f in sorted(st.iterdir()) if st.is_dir() else []:
        if f.is_file() and not _STORAGE_NO.match(f.name) and f.name != "core.config_entries":
            shutil.copy2(f, c / ".storage" / f.name)
    _completar_registros(c / ".storage")
    forzar_solo_dentro()
    try:                                            # la cabecera (versión) de la copia, tal cual
        cab = json.loads((st / "core.config_entries").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cab = {}
    ahora = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    base = {"version": 1, "minor_version": 1, "source": "user", "options": {}, "pref_disable_new_entities": False,
            "pref_disable_polling": False, "unique_id": None, "disabled_by": None, "discovery_keys": {},
            "subentries": [], "created_at": ahora, "modified_at": ahora}
    elegidas = [{**base, "title": e.get("domain"), **e} for e in entradas if e.get("domain") in puestas]
    (c / ".storage" / "core.config_entries").write_text(json.dumps(
        {"version": cab.get("version", 1), "minor_version": cab.get("minor_version", 1), "key": "core.config_entries",
         "data": {"entries": elegidas}}, ensure_ascii=False), encoding="utf-8")
    _escribir_yaml(c, lugar, yaml_copia or {}, origen)
    (c / ".storage").chmod(0o700)
    return {"puestas": puestas, "no_libres": no_libres}


# campos de un aparato y de una entidad en los registros de esta versión del motor (con su valor de «nada»)
_CAMPOS_APARATO = {"area_id": None, "config_entry_id": None, "config_subentry_id": None, "configuration_url": None,
                   "connections": [], "disabled_by": None, "entry_type": None, "hw_version": None, "identifiers": [],
                   "labels": [], "composite_device_id": None, "composite_primary_config_entry": None, "split_at": None,
                   "manufacturer": None, "model": None, "model_id": None, "name_by_user": None, "name": None,
                   "has_composite_identifiers": False, "primary_config_entry": None, "serial_number": None,
                   "sw_version": None, "via_device_id": None}
_CAMPOS_ENTIDAD = {"aliases": [], "area_id": None, "categories": {}, "capabilities": None, "compat_name": None,
                   "config_entry_id": None, "config_subentry_id": None, "device_class": None, "device_id": None,
                   "disabled_by": None, "entity_category": None, "hidden_by": None, "icon": None, "has_entity_name": False,
                   "labels": [], "name": None, "object_id_base": None, "options": {}, "original_device_class": None,
                   "original_icon": None, "original_name": None, "suggested_object_id": None, "supported_features": 0,
                   "translation_key": None, "previous_unique_id": None, "unit_of_measurement": None}
_VERSIONES: dict | None = None


def _versiones() -> dict:
    """Versión de cada registro que usa el motor instalado: {"core.device_registry": (3, 4), …}."""
    global _VERSIONES
    if _VERSIONES is None:
        import subprocess

        py = ("import homeassistant.helpers.device_registry as d, homeassistant.helpers.entity_registry as e;"
              "print(d.STORAGE_VERSION_MAJOR, d.STORAGE_VERSION_MINOR, e.STORAGE_VERSION_MAJOR, e.STORAGE_VERSION_MINOR)")
        try:
            n = [int(x) for x in subprocess.run([str(raiz() / "venv" / "bin" / "python"), "-c", py], capture_output=True,
                                                text=True, timeout=120).stdout.split()]
            _VERSIONES = {"core.device_registry": (n[0], n[1]), "core.entity_registry": (n[2], n[3])}
        except Exception:  # noqa: BLE001 - sin poder preguntarlo, los registros van tal cual
            _VERSIONES = {}
    return _VERSIONES


def _completar_registros(st: Path) -> None:
    """Un registro de la misma versión que el motor, pero al que le falta algún campo, tumbaría el motor entero:
    se rellena lo que falte con su «nada». Los de versiones anteriores los pone al día el propio motor."""
    import uuid

    ahora = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    for nombre, lista, campos in (("core.device_registry", "devices", _CAMPOS_APARATO),
                                  ("core.entity_registry", "entities", _CAMPOS_ENTIDAD)):
        f = st / nombre
        version = _versiones().get(nombre)
        if not f.is_file() or not version:
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            f.unlink()
            continue
        if "version" in d and (d.get("version"), d.get("minor_version", 1)) < version:
            continue                                # más vieja: la migra el motor como haría HASS
        d["version"], d["minor_version"], d["key"] = version[0], version[1], nombre
        datos = d.setdefault("data", {})
        for x in datos.get(lista) or []:
            if lista == "devices" and not x.get("config_entry_id"):
                x["config_entry_id"] = x.get("primary_config_entry") or next(iter(x.get("config_entries") or []), None)
            for k, v in campos.items():
                x.setdefault(k, json.loads(json.dumps(v)))
            x.setdefault("id", uuid.uuid4().hex)
            x.setdefault("created_at", ahora)
            x.setdefault("modified_at", ahora)
            if lista == "entities":
                x.setdefault("aliases_v2", [None, *x.get("aliases", [])])
        if lista == "devices":
            datos.setdefault("child_devices", [])
            datos.setdefault("deleted_devices", [])
        else:
            datos.setdefault("deleted_entities", [])
            datos.setdefault("settings", {"entity_id_parts": None})
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


# lo que se le pregunta al motor para tener su configuración de red entera (cada versión pide sus campos)
ORDEN_RED = """
import json
import homeassistant.components.http.config as m
c = m.HTTP_STORAGE_SCHEMA({"server_host": ["127.0.0.1"], "server_port": PUERTO, "cors_allowed_origins": [],
                           "ip_ban_enabled": True, "use_x_forwarded_for": False, "trusted_proxies": []})
d = {k: (v.value if hasattr(v, "value") else v) for k, v in c.items()}
d["_v"] = [m.STORAGE_VERSION, m.STORAGE_MINOR_VERSION]
print(json.dumps(d))
"""


def _red_del_motor() -> dict | None:
    """La configuración de red entera (todos sus campos) para 127.0.0.1:PUERTO, hecha por el propio motor."""
    import subprocess

    py = ORDEN_RED.replace("PUERTO", str(PUERTO))
    try:
        r = subprocess.run([str(raiz() / "venv" / "bin" / "python"), "-c", py], capture_output=True, text=True,
                           timeout=120)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return None


def forzar_solo_dentro() -> None:
    """El motor solo escucha dentro del PC: 127.0.0.1:8125. Esta versión guarda su dirección en .storage/http
    y desde entonces no mira el YAML: se escribe entera (con los campos que pide esta versión) antes de cada
    arranque, como configuración buena («stable»), sin prueba pendiente que se deshaga a los 5 minutos."""
    f = cfg() / ".storage" / "http"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    datos = d.get("data") or {}

    def bien(c) -> bool:
        return (isinstance(c, dict) and "ssl_profile" in c and c.get("server_port") == PUERTO
                and list(c.get("server_host") or []) == ["127.0.0.1"] and not c.get("ssl_certificate"))

    if bien(datos.get("stable")) and datos.get("pending") is None and datos.get("yaml_migration_done"):
        return
    red = _red_del_motor()
    if red is None:                                 # sin poder preguntarle: que lo rehaga él desde el YAML
        f.unlink(missing_ok=True)
        return
    ahora = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    v, menor = red.pop("_v", [3, 2])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"version": v, "minor_version": menor, "key": "http", "data": {
        "stable": {**red, "created_at": ahora, "error": None, "error_message": None},
        "pending": None, "yaml_migration_done": True}}, ensure_ascii=False), encoding="utf-8")


def _escribir_yaml(c: Path, lugar: dict, yaml_copia: dict, origen: Path) -> None:
    import yaml

    casa = {k: lugar[k] for k in ("latitude", "longitude", "elevation", "time_zone", "country", "currency",
                                  "unit_system", "radius") if lugar.get(k) not in (None, "")}
    if lugar.get("unit_system") in ("metric", "us_customary"):
        casa["unit_system"] = lugar["unit_system"]
    texto = {"homeassistant": {"name": "motor", **casa},
             "http": {"server_host": "127.0.0.1", "server_port": PUERTO},
             "api": None, "websocket_api": None, "ialabhome_puente": None,
             # SIN su historial: el historial lo lleva IALABHOME. Si una integración de la copia lo
             # necesita (contar horas, filtros, energía), lo declara en su manifiesto y el motor lo
             # carga solo para ella.
             **{d: None for d in AYUDANTES}}
    # lo escrito a mano en su configuration.yaml (plantillas, sensores, grupos…), sin lo que lleva IALABHOME
    for k, v in (yaml_copia or {}).items():
        if k in _YAML_NO or k in texto and texto[k] is not None:
            continue
        texto[k] = v
    try:
        cuerpo = yaml.safe_dump(texto, allow_unicode=True, sort_keys=False)
    except yaml.YAMLError:
        cuerpo = yaml.safe_dump({k: v for k, v in texto.items() if k not in (yaml_copia or {})}, allow_unicode=True)
    (c / "configuration.yaml").write_text(cuerpo.replace(": null\n", ":\n"), encoding="utf-8")
    if (origen / "secrets.yaml").is_file():
        shutil.copy2(origen / "secrets.yaml", c / "secrets.yaml")
        (c / "secrets.yaml").chmod(0o600)


# ------------------------------------------------------------------ casa nueva: el motor vacío, a la primera
_ENCENDER = threading.Lock()


def preparar_vacio() -> bool:
    """Casa nueva (sin copia de HASS): el motor sin ninguna integración, listo para ponerlas desde la pantalla."""
    if preparado():
        return True
    if not instalado():
        return False
    c = cfg()
    (c / ".storage").mkdir(parents=True, exist_ok=True)
    shutil.copytree(config.RAIZ / "puente_motor" / "ialabhome_puente", c / "custom_components" / "ialabhome_puente",
                    dirs_exist_ok=True)
    forzar_solo_dentro()
    _escribir_yaml(c, {}, {}, c)
    (c / ".storage").chmod(0o700)
    return True


def encender(casa, espera: float = 180.0):
    """El motor en marcha (preparándolo y arrancándolo si hace falta); None si no está instalado.
    Espera a que conteste: la primera vez tarda un poco."""
    with _ENCENDER:
        m = getattr(casa, "motor", None)
        if m is None:
            if not preparar_vacio():
                return None
            from . import integraciones

            if not integraciones.activa("motor"):
                integraciones.guardar("motor", True, {})
            m = Motor(casa, casa.log)
            m.arrancar()
            casa.motor = m
            casa.proveedores.append(m)
            casa.log("MOTOR · arrancado para poner una integración nueva")
    fin = time.time() + espera
    while not m.conectado and time.time() < fin:
        time.sleep(1)
    return m


_CATALOGO: list[dict] | None = None


def catalogo() -> list[dict]:
    """Las integraciones que trae el motor y se ponen con un formulario (para «Añadir una integración»)."""
    global _CATALOGO
    if _CATALOGO is None:
        sal = []
        for f in sorted((raiz() / "venv" / "lib").glob("python3*/site-packages/homeassistant/components/*/manifest.json")):
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            d = m.get("domain") or f.parent.name
            if not m.get("config_flow") or d in SIN_MOTOR or m.get("integration_type") in ("system", "hardware", "virtual"):
                continue
            sal.append({"dominio": d, "nombre": m.get("name") or d})
        _CATALOGO = sal
    return _CATALOGO


# ------------------------------------------------------------------ actualizar el motor
def version() -> str:
    try:
        return (config.RAIZ / "motor_version.txt").read_text().strip()
    except OSError:
        return ""


def ultima_version() -> str:
    """La última versión estable del motor publicada (PyPI), o "" si no hay red."""
    try:
        req = urllib.request.Request("https://pypi.org/pypi/homeassistant/json", headers={"User-Agent": "IALABHOME"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())["info"]["version"]
    except Exception:  # noqa: BLE001
        return ""


def _instalar(v: str) -> tuple[bool, str]:
    import subprocess

    uv = raiz() / "uv"
    if not uv.exists():
        return False, "falta uv"
    orden = [str(uv), "pip", "install", "-q", "--python", str(raiz() / "venv" / "bin" / "python")]
    entorno = {**__import__("os").environ, "UV_CACHE_DIR": str(raiz() / "cache")}
    r = subprocess.run([*orden, f"homeassistant=={v}"], capture_output=True, text=True, timeout=1800, env=entorno)
    if r.returncode == 0:
        # Las piezas, en las versiones que el motor fija. Si no, las cambia él solo al arrancar, cuando ya las tiene
        # cargadas, y las integraciones que las usan fallan hasta el siguiente arranque.
        fijas = next((raiz() / "venv" / "lib").glob("python*/site-packages/homeassistant/package_constraints.txt"), None)
        if fijas:
            subprocess.run([*orden, "-c", str(fijas), f"homeassistant=={v}"], capture_output=True, text=True,
                           timeout=1800, env=entorno)
    return r.returncode == 0, (r.stderr or "")[-300:]


def actualizar(motor, log) -> dict:
    """Pone la última versión; si el motor no arranca con ella en 5 min, vuelve a la de antes."""
    antes, nueva = version() or "2026.12.2", ultima_version()
    if not nueva:
        return {"ok": False, "texto": "No hay red para mirar la versión nueva."}
    if nueva == antes:
        return {"ok": True, "texto": f"Ya tienes la última ({antes})."}
    log(f"MOTOR · actualizando de {antes} a {nueva}")
    motor.parar()
    motor.conectado = False
    time.sleep(3)
    ok, err = _instalar(nueva)
    if ok:
        (config.RAIZ / "motor_version.txt").write_text(nueva)
        motor._parar.clear()
        motor.arrancar()
        for _ in range(60):
            time.sleep(5)
            if motor.conectado:
                log(f"MOTOR · actualizado a {nueva}")
                return {"ok": True, "texto": f"Actualizado de {antes} a {nueva}."}
        motor.parar()
        motor.conectado = False
        time.sleep(3)
    log(f"MOTOR · {nueva} no arranca ({err.strip()[:120]}); vuelvo a {antes}")
    _instalar(antes)
    (config.RAIZ / "motor_version.txt").write_text(antes)
    motor._parar.clear()
    motor.arrancar()
    return {"ok": False, "texto": f"La {nueva} no arrancaba bien; sigues con la {antes}."}


# ------------------------------------------------------------------ formularios legibles
def _textos(dominio: str) -> dict:
    """Los textos de una integración en castellano (o en inglés si no los trae)."""
    sitios = [cfg() / "custom_components" / dominio / "translations"]
    sitios += list((raiz() / "venv" / "lib").glob(f"python3*/site-packages/homeassistant/components/{dominio}/translations"))
    for d in sitios:
        for idioma in ("es", "en"):
            try:
                return json.loads((d / f"{idioma}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
    return {}


def _qr_svg(texto: str) -> str:
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(texto, error="m").svg_data_uri(scale=6, border=2, dark="#000", light="#fff")


def _paso_legible(r: dict) -> dict:
    """Un paso de formulario del motor con sus textos y sus QR, para la pantalla de IALABHOME."""
    dom, paso = r.get("handler") or "", r.get("step_id") or ""
    t = _textos(dom)
    lugar = {k: str(v) for k, v in (r.get("description_placeholders") or {}).items()}

    def poner(x: str) -> str:
        for k, v in lugar.items():
            x = x.replace("{" + k + "}", v)
        return x

    if r.get("type") == "form":
        tp = ((t.get("config") or {}).get("step") or {}).get(paso) or {}
        campos = []
        for c in r.get("data_schema") or []:
            sel = c.get("selector") or {}
            if "qr_code" in sel:
                campos.append({"nombre": c["name"], "tipo": "qr", "qr": _qr_svg(str(sel["qr_code"].get("data") or ""))})
                continue
            tipo = "secreto" if c.get("type") == "string" and ("password" in c["name"] or "text" in sel and
                                                                   (sel["text"] or {}).get("type") == "password") else "texto"
            if c.get("type") == "boolean" or "boolean" in sel:
                tipo = "si_no"
            opciones = [o if isinstance(o, list) else [o, o] for o in (c.get("options") or [])]
            if "select" in sel:
                opciones = [[o.get("value"), o.get("label")] if isinstance(o, dict) else [o, o]
                            for o in (sel["select"] or {}).get("options") or []]
            campos.append({"nombre": c["name"], "tipo": "opciones" if opciones else tipo, "opciones": opciones,
                           "obligatorio": bool(c.get("required")), "defecto": c.get("default"),
                           "etiqueta": ((tp.get("data") or {}).get(c["name"]) or c["name"])})
        errores = [((t.get("config") or {}).get("error") or {}).get(v, v) for v in (r.get("errors") or {}).values()]
        return {"tipo": "formulario", "flujo": r.get("flow_id"), "dominio": dom, "titulo": poner(tp.get("title") or ""),
                "texto": poner(tp.get("description") or ""), "campos": campos, "errores": [poner(e) for e in errores]}
    if r.get("type") == "create_entry":
        return {"tipo": "hecho", "dominio": dom, "texto": "Hecho: la integración ya está puesta."}
    if r.get("type") == "abort":
        motivo = r.get("reason") or ""
        txt = ((t.get("config") or {}).get("abort") or {}).get(motivo) or motivo
        bien = motivo.startswith(("reauth_successful", "reconfigure_successful"))
        return {"tipo": "hecho" if bien else "parado", "dominio": dom, "texto": poner(txt)}
    if r.get("type") == "progress":
        return {"tipo": "esperando", "flujo": r.get("flow_id"), "dominio": dom, "texto": "Esperando…"}
    return {"tipo": "parado", "dominio": dom, "texto": "Este paso no se puede hacer desde aquí."}


# ------------------------------------------------------------------ el motor en marcha
class Motor:
    """Proveedor de la casa: los aparatos que lleva el motor se leen y se mandan como los demás."""

    def __init__(self, casa, log) -> None:
        self.casa, self.log = casa, log
        self.mios: set[str] = set()
        self.plataforma: dict[str, str] = {}
        self.proceso = None
        self._ws = None
        self._id = 0
        self._esperan: dict[int, list] = {}
        self._cerrojo = threading.Lock()
        self._parar = threading.Event()
        self.conectado = False
        self.entradas: list[dict] = []
        # ESPEJO: lo que lleva IALABHOME (MQTT, Zigbee...) se le pasa al motor,
        # para que sus plantillas e integrales tengan datos. Lo que vuelve de ahi
        # es eco y no se toma como suyo.
        self._espejo: set[str] = set()
        self._por_mandar: dict[str, dict] = {}
        self._hay_que_mandar = threading.Event()
        threading.Thread(target=self._mandar_espejo, name="motor-espejo", daemon=True).start()
        try:
            casa.al_cambiar.append(self._al_cambiar)
        except AttributeError:
            pass

    # --- espejo: IALABHOME -> motor
    def _al_cambiar(self, eid: str, _previo: dict, nuevo: dict) -> None:
        if not self._de_ialabhome(eid):
            return
        with self._cerrojo:
            self._por_mandar[eid] = nuevo
        self._hay_que_mandar.set()

    def _mandar_espejo(self) -> None:
        while not self._parar.is_set():
            self._hay_que_mandar.wait(5)
            self._hay_que_mandar.clear()
            if not self.conectado:
                continue
            with self._cerrojo:
                tanda, self._por_mandar = self._por_mandar, {}
            for eid, e in tanda.items():
                self._espejo.add(eid)
                cuerpo = json.dumps({"state": str(e.get("state")),
                                     "attributes": dict(e.get("attributes") or {})}, default=str).encode()
                req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}/api/states/{eid}", data=cuerpo,
                                             method="POST", headers={"Authorization": f"Bearer {self.token()}",
                                                                     "Content-Type": "application/json"})
                try:
                    urllib.request.urlopen(req, timeout=10).read()
                except Exception:  # noqa: BLE001 - se reintenta con el siguiente cambio
                    pass

    def token(self) -> str:
        try:
            return (cfg() / "ialabhome_token").read_text().strip()
        except OSError:
            return ""

    def arrancar(self) -> None:
        from . import locales

        self.proceso = locales.Proceso("motor", [str(hass_bin()), "-c", str(cfg())], carpeta(),
                                       {"UV_CACHE_DIR": str(raiz() / "cache"), "HOME": str(carpeta())}, self.log,
                                       antes=self._apuntar_arranque)
        self.proceso.arrancar()
        threading.Thread(target=self._bucle, name="motor-cliente", daemon=True).start()

    def parar(self) -> None:
        self._parar.set()
        if self.proceso:
            self.proceso.parar()

    # ficheros de la copia que, si están mal, tumban el motor entero al arrancar (módulo que los lee → fichero)
    _LEE = {"restore_state": "core.restore_state", "device_registry": "core.device_registry",
            "entity_registry": "core.entity_registry", "area_registry": "core.area_registry",
            "floor_registry": "core.floor_registry", "label_registry": "core.label_registry",
            "category_registry": "core.category_registry"}

    def _apartar_roto(self) -> None:
        """Antes de cada arranque: solo dentro del PC y, si el último se cayó leyendo un fichero de la copia,
        ese fichero se aparta y se dice."""
        forzar_solo_dentro()
        f = cfg() / "home-assistant.log"
        try:
            texto = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        i = texto.rfind("Uncaught exception")
        if i < 0:
            return
        traza = texto[i:i + 20000]
        for modulo, fichero in self._LEE.items():
            p = cfg() / ".storage" / fichero
            if f"helpers/{modulo}.py" in traza and p.is_file():
                rotos = cfg() / ".storage" / "_apartados"
                rotos.mkdir(exist_ok=True)
                p.replace(rotos / fichero)
                self.log(f"MOTOR · «{fichero}» de la copia no se puede leer: lo aparto y arranco sin él")
                break
        f.replace(f.with_suffix(".log.caido"))           # para no volver a leer la misma caída

    # --- conexión
    def _bucle(self) -> None:
        from websockets.sync.client import connect

        espera = 3
        while not self._parar.is_set():
            tok = self.token()
            if not tok:
                self._parar.wait(3)
                continue
            try:
                with connect(f"ws://127.0.0.1:{PUERTO}/api/websocket", max_size=None, open_timeout=10) as ws:
                    json.loads(ws.recv())
                    ws.send(json.dumps({"type": "auth", "access_token": tok}))
                    if json.loads(ws.recv()).get("type") != "auth_ok":
                        raise RuntimeError("la llave del motor no vale")
                    self._ws = ws
                    threading.Thread(target=self._empezar, name="motor-estados", daemon=True).start()
                    espera = 3
                    for texto in ws:
                        self._mensaje(json.loads(texto))
            except Exception as exc:  # noqa: BLE001 - motor aún arrancando, reiniciado…
                if self.conectado:
                    self.log(f"MOTOR · desconectado ({exc}); reintentando")
            self._ws, self.conectado = None, False
            self._parar.wait(espera)
            espera = min(30, espera + 3)

    def _relanzar_si_instalo(self) -> None:
        """La primera vez el motor instala las librerías de las integraciones con otras ya cargadas en memoria,
        y las que dependen de ellas no arrancan hasta el siguiente arranque. Si ha instalado algo en este
        arranque, se relanza solo una vez, cuando ha terminado de instalar."""
        p = self.proceso.p if self.proceso else None
        if p is None or getattr(self, "_relanzos", 0) >= 2:      # tope: nunca en bucle
            return
        try:
            sitios = list((raiz() / "venv").glob("lib/python*/site-packages"))
            inicio = getattr(self, "_arranque_motor", time.time())
        except Exception:  # noqa: BLE001
            return

        def ultimo() -> float:
            return max((s.stat().st_mtime for s in sitios if s.is_dir()), default=0.0)

        quieto = 0
        visto = ultimo()
        for _ in range(60):                                # como mucho media hora instalando
            if self._parar.wait(30) or not self.proceso or self.proceso.p is not p or p.poll() is not None:
                return
            ahora = ultimo()
            try:
                pendientes = [x for x in (self.pedir({"type": "config_entries/get"}) or [])
                              if x.get("state") == "setup_in_progress"]
            except Exception:  # noqa: BLE001
                return
            quieto = quieto + 1 if ahora == visto and not pendientes else 0
            visto = ahora
            if quieto >= 3:
                break
        if visto <= inicio:
            return                                         # no ha instalado nada: no hay nada que relanzar
        self._relanzos = getattr(self, "_relanzos", 0) + 1
        self.log("MOTOR · ha instalado librerías nuevas: lo relanzo una vez para que las use")
        p.terminate()

    def _apuntar_arranque(self) -> None:
        self._arranque_motor = time.time()
        self._apartar_roto()

    def _empezar(self) -> None:
        try:
            reg = self.pedir({"type": "config/entity_registry/list"}) or []
            self.plataforma = {e["entity_id"]: e.get("platform") or "" for e in reg}
            self.entradas = self.pedir({"type": "config_entries/get"}) or []
            self.pedir({"type": "subscribe_events", "event_type": "state_changed"})
            n = 0
            for e in self.pedir({"type": "get_states"}) or []:
                n += self._poner(e["entity_id"], e)
            self.conectado = True
            # lo que ya mide IALABHOME y el motor usa, se le pasa de entrada
            with self._cerrojo:
                for eid in self.plataforma:
                    if self._de_ialabhome(eid):
                        e = self.casa.estados.get(eid)
                        if e:
                            self._por_mandar[eid] = e
            self._hay_que_mandar.set()
            malas = [f"{x['domain']} ({x.get('reason') or x.get('state')})" for x in self.entradas
                     if x.get("state") not in ("loaded", "not_loaded", "setup_in_progress") and not x.get("disabled_by")]
            self.log(f"MOTOR · conectado: {n} entidades de {len(self.entradas)} integraciones"
                     + (f"; no arrancan: {', '.join(malas)}" if malas else ""))
            threading.Thread(target=self._relanzar_si_instalo, name="motor-librerias", daemon=True).start()
        except Exception as exc:  # noqa: BLE001
            self.log(f"MOTOR · no puedo leer sus estados: {exc}")

    def _mensaje(self, m: dict) -> None:
        if m.get("type") == "result":
            with self._cerrojo:
                espera = self._esperan.pop(m.get("id"), None)
            if espera:
                espera[1] = m
                espera[0].set()
        elif m.get("type") == "event":
            d = (m.get("event") or {}).get("data") or {}
            nuevo = d.get("new_state")
            if d.get("entity_id"):
                self._poner(d["entity_id"], nuevo or {"state": "unavailable", "attributes": {}})

    def _poner(self, eid: str, e: dict) -> int:
        dom = eid.split(".", 1)[0]
        if dom in SIN_MOTOR or self.plataforma.get(eid) in SIN_MOTOR or dom in ("persistent_notification", "update"):
            return 0
        if eid in self._espejo:                         # eco de lo que le pasa IALABHOME
            return 0
        attrs = e.get("attributes") or {}
        suya = self.plataforma.get(eid, dom) in self._suyas()
        if e.get("state") in ("unavailable", "unknown") and eid not in self.mios and (
                not suya or (attrs.get("restored") and eid in self.casa.estados)):
            # hueco del motor: una entidad de la copia cuya integracion no lleva el (MQTT, Telegram…);
            # no pisa el dato bueno (lo lleva IALABHOME, o queda el de la copia). Si la integracion
            # es suya (un Broadlink apagado), su «no disponible» si vale. Y si es suya, aún no ha dicho nada
            # (un sensor Bluetooth que todavía no se ha oído) y la casa no la tiene, se enseña «no disponible»:
            # que exista en pantalla, en vez de faltar.
            return 0
        otro = self.casa.propias.get(eid)
        if otro and otro != "motor":                    # ya lo lleva IALABHOME por su cuenta
            return 0
        self.mios.add(eid)
        self.casa.desde_directo(eid, {"state": e.get("state"), "attributes": dict(e.get("attributes") or {})}, "motor")
        return 1

    def _de_ialabhome(self, eid: str) -> bool:
        """¿Se le pasa al motor? Solo lo que mide IALABHOME de verdad (MQTT, Zigbee…) y el motor usa:
        nunca lo de sus propias integraciones, ni un valor guardado o de la copia (no es una medida)."""
        if eid in self.mios or eid not in self.plataforma or self.plataforma.get(eid) in self._suyas():
            return False
        return self.casa.fuente.get(eid) not in (None, "motor", "copia", "guardado")

    def _suyas(self) -> set[str]:
        """Las integraciones que lleva el motor (las de sus entradas)."""
        return {x.get("domain") for x in (self.entradas or []) if x.get("domain")}

    def pedir(self, msg: dict, segundos: float = 30):
        ws = self._ws
        if ws is None:
            raise RuntimeError("el motor de integraciones no está en marcha")
        espera = [threading.Event(), None]
        with self._cerrojo:
            self._id += 1
            n = self._id
            self._esperan[n] = espera
            ws.send(json.dumps({**msg, "id": n}))
        if not espera[0].wait(segundos):
            with self._cerrojo:
                self._esperan.pop(n, None)
            raise RuntimeError("el motor no contesta")
        m = espera[1] or {}
        if not m.get("success"):
            raise RuntimeError((m.get("error") or {}).get("message") or "el motor dice que no")
        return m.get("result")

    # --- órdenes
    def tiene(self, eid: str) -> bool:
        return eid in self.mios

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        from .motor import _ACCION_DE_SERVICIO

        campo = next((c for s, (a, c) in _ACCION_DE_SERVICIO.items() if a == accion), None)
        datos = {} if campo is None or valor is None else {campo: valor}
        self.servicio(eid.split(".", 1)[0], accion, {"entity_id": eid, **datos})
        return "motor"

    def servicio(self, dominio: str, servicio: str, datos: dict) -> str:
        datos = dict(datos)
        objetivo = {"entity_id": datos.pop("entity_id")} if "entity_id" in datos else {}
        self.pedir({"type": "call_service", "domain": dominio, "service": servicio,
                    "service_data": datos, **({"target": objetivo} if objetivo else {})})
        return "motor"

    def conexion(self, eid: str) -> dict:
        p = self.plataforma.get(eid) or eid.split(".", 1)[0]
        return {"camino": "Integración", "detalle": f"por la integración {autores(p)['nombre']}"}

    def foto(self, eid: str) -> bytes:
        req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}/api/camera_proxy/{eid}",
                                     headers={"Authorization": f"Bearer {self.token()}"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read()

    # ---- formularios del motor (volver a entrar en una cuenta, añadir una integración…), sin su pantalla
    def _rest(self, metodo: str, ruta: str, cuerpo: dict | None = None):
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}{ruta}", data=datos, method=metodo,
                                     headers={"Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as exc:
            try:
                msg = json.loads(exc.read()).get("message")
            except Exception:  # noqa: BLE001
                msg = None
            raise ValueError(msg or f"el motor dice {exc.code}") from None

    def pendientes(self) -> list[dict]:
        """Lo que el motor está esperando de la persona (sobre todo: volver a entrar en una cuenta caducada)."""
        if not self.conectado:
            return []
        try:
            flujos = self.pedir({"type": "config_entries/flow/progress"}, 10) or []
        except Exception:  # noqa: BLE001
            return []
        return [{"id": f.get("flow_id"), "dominio": f.get("handler"), "nombre": autores(f.get("handler") or "")["nombre"],
                 "motivo": {"reauth": "volver a entrar", "user": "configurar", "reconfigure": "configurar",
                            "import": "configurar"}.get((f.get("context") or {}).get("source") or "", "encontrado")}
                for f in flujos if (f.get("handler") or "") not in SIN_MOTOR]

    def formulario(self, flujo: str | None = None, dominio: str | None = None, datos: dict | None = None) -> dict:
        """Un paso de un formulario del motor, listo para pintar: empezar (dominio), ver (flujo) o contestar (flujo+datos)."""
        if dominio:
            r = self._rest("POST", "/api/config/config_entries/flow", {"handler": dominio, "show_advanced_options": False})
        elif datos is not None:
            r = self._rest("POST", f"/api/config/config_entries/flow/{flujo}", datos)
        else:
            r = self._rest("GET", f"/api/config/config_entries/flow/{flujo}")
        return _paso_legible(r or {})

    def integraciones(self) -> list[dict]:
        """Para Ajustes: cada integración del motor, su estado (el de ahora, no el del arranque) y sus autores."""
        if self.conectado:
            try:
                self.entradas = self.pedir({"type": "config_entries/get"}, 10) or self.entradas
            except Exception:  # noqa: BLE001 - sin respuesta: lo último que se supo
                pass
        sal = []
        for e in self.entradas:
            if (e.get("domain") or "") in SIN_MOTOR or e.get("source") == "ignore":
                continue                                    # piezas internas del motor / lo que en HASS estaba «ignorado»
            a = autores(e.get("domain") or "")
            sal.append({"dominio": e.get("domain"), "titulo": e.get("title"), "estado": e.get("state"),
                        "motivo": e.get("reason") or "", **a})
        return sal
