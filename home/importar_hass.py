"""Traer una casa de Home Assistant desde su copia de seguridad (el .tar que guarda HASS).

Pasos (los da Ajustes → «Traer mi casa de Home Assistant»):
  1. subir el .tar   → datos/hass_copia/copia.tar
  2. abrir(clave)    → saca de la copia solo lo que hace falta (sin la base de datos de historia)
                       y devuelve un resumen; no cambia nada de la casa
  3. importar()      → copia de seguridad de IALABHOME y luego pone aparatos, nombres, panel, autos,
                       scripts, mandos, cuentas y la red Zigbee como estaban en HASS. Hay que reiniciar.

Lo que no se puede traer (integraciones que IALABHOME no tiene) sale en el resumen.
Las claves de la copia nunca se enseñan.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import tarfile
import threading
import unicodedata
import urllib.parse
import zlib
from pathlib import Path

import yaml

from . import config

# dominios de HASS que IALABHOME sabe traer (con su nombre para el resumen)
SABE = {"mqtt": "Zigbee (Zigbee2MQTT)", "localtuya": "Tuya", "broadlink": "Broadlink", "wattseek": "WattSeek",
        "iammeter_http": "IAMMETER", "telegram_bot": "Telegram", "sonoff": "eWeLink (Sonoff)",
        "alexa_media": "Alexa", "ecowitt": "Estación Ecowitt", "met": "Tiempo"}
# las que IALABHOME usa por dentro (avisar, hablar, la red Zigbee): siempre las suyas, nunca por el motor.
# El resto de SABE va al motor con los nombres de la copia tal cual; si el motor no puede, entra la propia.
SIEMPRE_PROPIAS = {"mqtt", "telegram_bot", "alexa_media"}
# tipos de entidad que salen de un aparato o de una integración: si la copia los recuerda pero no los tiene
# dados de alta, son fantasmas (espejos de otra instalación, restos) y no se siembran
_DE_APARATO = {"sensor", "binary_sensor", "switch", "light", "cover", "climate", "fan", "lock", "number", "select",
               "button", "media_player", "camera", "vacuum", "siren", "valve", "humidifier", "water_heater",
               "alarm_control_panel", "device_tracker", "remote", "text", "scene"}
# cosas propias de HASS que no son aparatos de la casa: ni se traen ni se cuentan como pérdida
PROPIAS_HASS = {"sun", "backup", "hassio", "go2rtc", "radio_browser", "shopping_list", "google_translate", "cloud",
                "homeassistant_alerts", "homeassistant_hardware", "homeassistant_sky_connect", "analytics",
                "default_config", "hacs", "thread", "otbr", "upnp", "dhcp", "bluetooth",
                "ssdp", "zeroconf", "usb", "network", "person", "zone", "tts", "stt", "assist_pipeline",
                "conversation", "wake_word", "wyoming", "google_drive", "onedrive", "mobile_app", "ibeacon",
                "local_calendar", "local_todo", "workday", "season", "moon", "uptime", "systemmonitor", "time_date",
                "marketplace"}

# en HASS van por otra integración; en IALABHOME, por una que ya hay (sus datos salen de la copia)
EQUIVALE = {"midea_ac": "Aires Midea", "midea_ac_lan": "Aires Midea", "onvif": "Cámaras ONVIF",
            "shelly": "Shelly (red de casa)", "wled": "WLED (red de casa)", "tasmota": "Tasmota (red de casa)"}
A_RED = {"shelly", "wled", "tasmota"}
# ayudantes de HASS que IALABHOME calcula ella misma (home/calculados.py)
AYUDANTES = {"integration": "Sumas en el tiempo (de W a kWh)", "utility_meter": "Contadores por periodo",
             "template": "Plantillas", "group": "Grupos", "min_max": "Mínimo, máximo y media",
             "threshold": "Umbrales", "derivative": "Ritmo de cambio", "tod": "Franjas horarias"}

ALMACEN = (".storage/core.device_registry", ".storage/core.entity_registry", ".storage/core.config_entries",
           ".storage/core.config", ".storage/core.area_registry", ".storage/core.restore_state",
           ".storage/lovelace", ".storage/lovelace_dashboards")


def carpeta() -> Path:
    return config.DATOS / "hass_copia"


def subida() -> Path:
    return carpeta() / "copia.tar"


def extraido() -> Path:
    return carpeta() / "extraido"


def _clave_aes(clave: str) -> bytes:
    """La clave de cifrado de las copias de HASS, como la calcula HASS."""
    k = clave.strip().encode()
    for _ in range(100):
        k = hashlib.sha256(k).digest()
    return k[:16]


# del .storage de HASS no se saca: sus usuarios y claves de entrada, su historial de trazas, sus copias
_STORAGE_FUERA = re.compile(r"^(auth.*|onboarding|http.*|cloud|hassio|backup|trace\..*|core\.uuid|core\.analytics)$")


_IMAGEN = re.compile(r"\.(svg|png|jpe?g|webp|gif)$", re.I)


def _quiero(nombre: str) -> str | None:
    """Ruta relativa (sin «data/») si este fichero de la copia hace falta; None si no."""
    n = nombre.lstrip("./")
    if not n.startswith("data/"):
        return None
    r = n[len("data/"):]
    if ".." in Path(r).parts:
        return None
    if r.startswith(".storage/") and "/" not in r[len(".storage/"):] and not _STORAGE_FUERA.match(r[len(".storage/"):]):
        return r
    if r.startswith("custom_components/") and "/__pycache__/" not in r and not r.endswith(".pyc"):
        return r
    if r in ALMACEN or re.fullmatch(r"\.storage/lovelace\.[\w-]+", r) or re.fullmatch(r"\.storage/broadlink_remote_\w+_codes", r):
        return r
    if re.fullmatch(r"[\w-]+\.yaml", r):                                  # configuration.yaml, automations.yaml…
        return r
    if r.startswith("custom_components/smartir/codes/") and r.endswith(".json"):
        return r
    if r.startswith("www/") and not r.startswith("www/community/") and _IMAGEN.search(r):      # los dibujos del Floorplan
        return r
    if r.startswith("zigbee2mqtt/") and "/log/" not in r and ".tmp." not in r and not r.endswith(".log"):
        return r
    return None


def _sacar(tar: tarfile.TarFile, destino: Path) -> int:
    n = 0
    for m in tar:
        if not m.isfile():
            continue
        nombre = m.name.lstrip("./")
        r = _quiero(nombre if nombre.startswith("data/") else "data/" + nombre)   # share.tar: sin «data/»
        if not r or (r.startswith("www/") and m.size > 40_000_000):
            continue
        f = destino / r
        f.parent.mkdir(parents=True, exist_ok=True)
        with tar.extractfile(m) as origen:
            f.write_bytes(origen.read())
        n += 1
    return n


_abriendo = threading.Lock()


def abrir(clave: str = "") -> dict:
    """Saca de la copia subida lo que hace falta y devuelve el resumen. No toca la casa."""
    with _abriendo:
        try:
            return _abrir(clave)
        except (EOFError, tarfile.TarError, zlib.error) as exc:
            raise ValueError("La copia está incompleta o dañada: vuelve a copiarla de Home Assistant") from exc


def _abrir(clave: str) -> dict:
    p = subida()
    if not p.is_file():
        raise ValueError("Primero sube la copia de seguridad de Home Assistant (el fichero .tar)")
    dest = extraido()
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    try:
        exterior = tarfile.open(p, "r:")
    except (tarfile.TarError, OSError) as exc:
        raise ValueError("Ese fichero no es una copia de Home Assistant (.tar)") from exc
    with exterior:
        nombres = {m.name.lstrip("./"): m for m in exterior.getmembers()}
        try:
            info = json.loads(exterior.extractfile(nombres["backup.json"]).read())
        except (KeyError, ValueError, AttributeError) as exc:
            raise ValueError("Ese .tar no es una copia de Home Assistant (le falta backup.json)") from exc
        protegida = bool(info.get("protected"))
        if protegida and not clave.strip():
            raise ValueError("Esta copia va cifrada: escribe su clave (en HASS: Ajustes → Sistema → Copias de seguridad)")
        n = 0
        for nombre in ("homeassistant.tar.gz", "homeassistant.tar", "share.tar.gz", "share.tar"):
            m = nombres.get(nombre)
            if m is None:
                continue
            interior = carpeta() / ("_" + nombre)
            with exterior.extractfile(m) as origen, open(interior, "wb") as f:
                shutil.copyfileobj(origen, f, 1 << 20)
            try:
                if protegida:
                    n += _sacar_cifrada(interior, dest, clave, nombre.endswith(".gz"))
                else:
                    with tarfile.open(interior, "r:gz" if nombre.endswith(".gz") else "r:") as t:
                        n += _sacar(t, dest)
            finally:
                interior.unlink(missing_ok=True)
        # Zigbee2MQTT como complemento de HASS: su red y sus opciones (el coordinador) van en su propia copia
        for nombre, m in nombres.items():
            if not re.fullmatch(r"[0-9a-f]+_zigbee2mqtt\.tar(\.gz)?", nombre):
                continue
            interior = carpeta() / ("_" + nombre)
            with exterior.extractfile(m) as origen, open(interior, "wb") as f:
                shutil.copyfileobj(origen, f, 1 << 20)
            try:
                _sacar_z2m(interior, dest, clave if protegida else "", nombre.endswith(".gz"))
            except Exception:  # noqa: BLE001 - sin esta parte se trae todo lo demás
                pass
            finally:
                interior.unlink(missing_ok=True)
    if not (dest / ".storage" / "core.entity_registry").is_file():
        raise ValueError("No encuentro los aparatos dentro de la copia: ¿está entera y es de Home Assistant?")
    (carpeta() / "info.json").write_text(json.dumps({"nombre": info.get("name"), "fecha": info.get("date"),
                                                     "version": (info.get("homeassistant") or {}).get("version")},
                                                    ensure_ascii=False), encoding="utf-8")
    return resumen()


Z2M_FICHEROS = {"configuration.yaml", "database.db", "coordinator_backup.json", "state.json", "devices.yaml", "groups.yaml"}


def _buscar_serie(o) -> dict | None:
    """El {"port": …, "adapter": …} de las opciones del complemento, esté donde esté.
    El «schema» del complemento tiene la misma forma pero con tipos («str?»): ese no vale."""
    if isinstance(o, dict):
        serie = o.get("serial")
        if isinstance(serie, dict) and re.match(r"(/dev/|tcp://|socket://|mdns://)", str(serie.get("port") or "")):
            return serie
        for k, v in o.items():
            if k == "schema":
                continue
            r = _buscar_serie(v)
            if r:
                return r
    elif isinstance(o, list):
        for v in o:
            r = _buscar_serie(v)
            if r:
                return r
    return None


def _sacar_z2m(interior: Path, dest: Path, clave: str, gz: bool) -> None:
    """De la copia del complemento Zigbee2MQTT: su red (si no venía ya en la configuración de HASS) y el coordinador."""
    import io

    def mirar(t: tarfile.TarFile, z: Path, ya: bool) -> None:
        for m in t:
            if not m.isfile():
                continue
            base = m.name.rsplit("/", 1)[-1]
            if base == "addon.json" or (base == "options.json" and "/" in m.name):
                try:
                    serie = _buscar_serie(json.loads(t.extractfile(m).read()))
                except ValueError:
                    serie = None
                if serie:
                    z.mkdir(parents=True, exist_ok=True)
                    (z / "_complemento.json").write_text(json.dumps({"serial": serie}), encoding="utf-8")
            elif base.endswith((".tar.gz", ".tar")) and m.size < 500 * 2**20:
                with tarfile.open(fileobj=io.BytesIO(t.extractfile(m).read()), mode="r:*") as dentro:
                    mirar(dentro, z, ya)
            elif base in Z2M_FICHEROS and not ya and "/log/" not in m.name:
                z.mkdir(parents=True, exist_ok=True)
                (z / base).write_bytes(t.extractfile(m).read())

    z = dest / "zigbee2mqtt"
    ya = (z / "configuration.yaml").is_file()
    if clave:
        from securetar import SecureTarFile

        try:
            st = SecureTarFile(interior, password=clave.strip(), gzip=gz)          # securetar actual
        except TypeError:
            st = SecureTarFile(interior, "r", key=_clave_aes(clave), gzip=gz)     # securetar antiguo
        with st as t:
            mirar(t, z, ya)
    else:
        with tarfile.open(interior, "r:gz" if gz else "r:") as t:
            mirar(t, z, ya)


def _coordinador() -> tuple[str, str]:
    """(puerto, adaptador) del coordinador Zigbee: el de su configuración o, si no, el de las opciones del complemento."""
    serie = ((_yaml("zigbee2mqtt/configuration.yaml", {}) or {}).get("serial") or {})
    if not serie.get("port"):
        try:
            serie = json.loads((extraido() / "zigbee2mqtt" / "_complemento.json").read_text(encoding="utf-8"))["serial"]
        except (OSError, ValueError, KeyError):
            serie = {}
    adaptador = str(serie.get("adapter") or "auto")
    return str(serie.get("port") or ""), adaptador if adaptador in ("zstack", "ember", "deconz", "zigate", "zboss") else "auto"


def _sacar_cifrada(interior: Path, dest: Path, clave: str, gz: bool) -> int:
    try:
        from securetar import SecureTarFile
    except ImportError as exc:
        raise ValueError("Para abrir copias cifradas falta instalar «securetar» en IALABHOME") from exc
    try:
        try:
            st = SecureTarFile(interior, password=clave.strip(), gzip=gz)          # securetar actual
        except TypeError:
            st = SecureTarFile(interior, "r", key=_clave_aes(clave), gzip=gz)     # securetar antiguo
        with st as t:
            return _sacar(t, dest)
    except Exception as exc:  # noqa: BLE001 - clave mala o copia rota: lo mismo para quien la sube
        raise ValueError("La clave no es correcta (o la copia está dañada)") from exc


# ------------------------------------------------------------------ leer lo sacado

def _almacen(nombre: str, defecto=None):
    try:
        return json.loads((extraido() / ".storage" / nombre).read_text(encoding="utf-8")).get("data", defecto)
    except (OSError, ValueError, AttributeError):
        return defecto


class _Cargador(yaml.SafeLoader):
    pass


def _secretos() -> dict:
    try:
        return yaml.safe_load((extraido() / "secrets.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _etiqueta(loader, sufijo, nodo):
    if sufijo == "secret" and isinstance(nodo, yaml.ScalarNode):
        return _secretos().get(loader.construct_scalar(nodo))
    if sufijo == "include" and isinstance(nodo, yaml.ScalarNode):
        return _yaml(loader.construct_scalar(nodo), None)
    return None


_Cargador.add_multi_constructor("!", _etiqueta)


def _yaml(nombre: str, defecto):
    f = extraido() / nombre
    if not f.is_file() or ".." in Path(nombre).parts:
        return defecto
    try:
        v = yaml.load(f.read_text(encoding="utf-8"), Loader=_Cargador)
        return defecto if v is None else v
    except yaml.YAMLError:
        return defecto


def _slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", t)).strip("_")


def _autos_scripts(entidades: list[dict], estados: dict[str, dict]) -> dict:
    por_unico = {str(e.get("unique_id")): e["entity_id"] for e in entidades
                 if e.get("platform") == "automation" and e.get("entity_id")}
    autos = []
    for cfg in _yaml("automations.yaml", []) or []:
        if not isinstance(cfg, dict):
            continue
        eid = por_unico.get(str(cfg.get("id"))) or "automation." + _slug(cfg.get("alias") or cfg.get("id") or "auto")
        autos.append({"entity_id": eid, "estado": (estados.get(eid) or {}).get("state") or "on", "cfg": cfg})
    scripts = [{"entity_id": "script." + k, "cfg": v} for k, v in (_yaml("scripts.yaml", {}) or {}).items()
               if isinstance(v, dict)]
    return {"autos": autos, "scripts": scripts}


def _panel() -> dict | None:
    """El panel principal: el de por defecto de HASS o, si lo cambiaron, el que se llama «lovelace»;
    si no, el panel guardado con más pestañas; y si no hay ninguno, el escrito a mano (ui-lovelace.yaml)."""
    def vistas(nombre):
        p = _almacen(nombre)
        c = p.get("config") if isinstance(p, dict) else None
        return c if isinstance(c, dict) and c.get("views") else None

    for nombre in ("lovelace", "lovelace.lovelace"):
        if vistas(nombre):
            return vistas(nombre)
    otros = [vistas(f.name) for f in (extraido() / ".storage").glob("lovelace.*")]
    otros = [o for o in otros if o]
    if otros:
        return max(otros, key=lambda c: len(c["views"]))
    y = _yaml("ui-lovelace.yaml", None)
    return y if isinstance(y, dict) and y.get("views") else None


def _floorplans() -> int:
    from .plano3d_buscar import tarjetas

    return len(tarjetas(_panel() or {}))


def _dibujos(panel: dict) -> int:
    """Copia a datos/local las imágenes que nombra el panel (/local/…): sin ellas el Floorplan saldría vacío."""
    n, origen, destino = 0, (extraido() / "www").resolve(), (config.DATOS / "local").resolve()
    for r in set(re.findall(r"/local/([^\"?#]+)", json.dumps(panel, ensure_ascii=False))):
        r = urllib.parse.unquote(r)
        de, a = (origen / r).resolve(), (destino / r).resolve()
        if origen in de.parents and destino in a.parents and _IMAGEN.search(r) and de.is_file():
            a.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(de, a)
            n += 1
    return n


def _del_almacen() -> dict[str, dict]:
    """Dominio de HASS → paquete libre del almacén que lo sustituye (lo que IALABHOME ya trae va primero)."""
    try:
        from . import almacen
        return {d: p for d, p in almacen.para_hass().items() if d not in SABE and d not in EQUIVALE}
    except Exception:
        return {}


def _sabe() -> dict[str, str]:
    from . import motor_hass

    if motor_hass.instalado():                      # con el motor, todo lo que exista (de serie o de la comunidad)
        entradas = ((_almacen("core.config_entries", {}) or {}).get("entries") or [])
        del_motor = {}
        for d in {e.get("domain") for e in entradas} - SIEMPRE_PROPIAS - motor_hass.SIN_MOTOR:
            if motor_hass.existe(d) or (extraido() / "custom_components" / str(d) / "manifest.json").is_file():
                del_motor[d] = motor_hass.autores(d)["nombre"] if motor_hass.existe(d) else str(d)
        return {**SABE, **del_motor}
    return {**SABE, **EQUIVALE, **AYUDANTES, **{d: p["nombre"] + " (del almacén)" for d, p in _del_almacen().items()}}


def _sin_integracion(ents: list[dict], entradas: list[dict], cubre: dict[str, set] | None = None) -> dict[str, str]:
    """entity_id → dominio, de las entidades que vienen de integraciones que IALABHOME no tiene.
    cubre: dominio → entity_id que lleva su paquete del almacén (el resto de ese dominio tampoco vive)."""
    sabe = {**(SABE if cubre is not None else _sabe()), **AYUDANTES}
    cubre = cubre or {}
    dom = {e.get("entry_id"): e.get("domain") for e in entradas}
    sal = {}
    for e in ents:
        d = dom.get(e.get("config_entry_id"))
        if not d or d in PROPIAS_HASS or not e.get("entity_id"):
            continue
        if d in cubre:
            if e["entity_id"] not in cubre[d]:
                sal[e["entity_id"]] = d
        elif d not in sabe:
            sal[e["entity_id"]] = d
    return sal


def _entradas_de(aparato: dict) -> set:
    """Las integraciones de un aparato (HASS lo ha guardado de varias formas según la versión)."""
    return ({*(aparato.get("config_entries") or [])}
            | {x for x in (aparato.get("config_entry_id"), aparato.get("primary_config_entry")) if x})


def _usa(o, eids) -> bool:
    t = json.dumps(o, ensure_ascii=False) if o is not None else ""
    return any(f'"{e}"' in t or f" {e}" in t or f"{e}," in t for e in eids)


def _perdido(ents, aps, entradas, autos, panel) -> list[dict]:
    """Por cada integración que no se trae: cuántos aparatos y qué autos y tarjetas dejan de funcionar."""
    muertas = _sin_integracion(ents, entradas)
    por_dom: dict[str, list[str]] = {}
    for eid, d in muertas.items():
        por_dom.setdefault(d, []).append(eid)
    titulos = {e.get("domain"): e.get("title") or e.get("domain") for e in entradas if not e.get("disabled_by")}
    ids_entrada = {}
    for e in entradas:
        ids_entrada.setdefault(e.get("domain"), set()).add(e.get("entry_id"))
    sal = []
    for d in sorted(set(titulos) - set(_sabe()) - PROPIAS_HASS):
        eids = por_dom.get(d, [])
        n_aps = len([a for a in aps if _entradas_de(a) & ids_entrada.get(d, set())])
        sal.append({"dominio": d, "nombre": titulos.get(d) or d, "aparatos": n_aps, "entidades": len(eids),
                    "sobra": "",
                    "autos": [a["cfg"].get("alias") or a["entity_id"] for a in autos if eids and _usa(a["cfg"], eids)],
                    "tarjetas": sum(1 for v in (panel or {}).get("views") or [] for c in v.get("cards") or []
                                    if eids and _usa(c, eids))})
    return sal


def resumen() -> dict:
    ents = (_almacen("core.entity_registry", {}) or {}).get("entities") or []
    aps = (_almacen("core.device_registry", {}) or {}).get("devices") or []
    entradas = (_almacen("core.config_entries", {}) or {}).get("entries") or []
    acti = [e for e in entradas if not e.get("disabled_by")]
    dominios = sorted({e.get("domain") for e in acti if e.get("domain")})
    estados = {x["state"].get("entity_id"): x["state"] for x in (_almacen("core.restore_state", []) or [])
               if isinstance(x, dict) and isinstance(x.get("state"), dict)}
    au = _autos_scripts(ents, estados)
    panel = _panel() or {}
    z2m = (extraido() / "zigbee2mqtt" / "configuration.yaml").is_file()
    zigbee = len((_yaml("zigbee2mqtt/configuration.yaml", {}) or {}).get("devices") or {}) if z2m else 0
    try:
        info = json.loads((carpeta() / "info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        info = {}
    sabe = _sabe()
    trae = [sabe[d] for d in dominios if d in sabe]
    if _yaml("configuration.yaml", {}) and any(isinstance(b, dict) and b.get("platform") == "smartir"
                                                for b in (_yaml("configuration.yaml", {}) or {}).get("climate") or []):
        trae.append("Aires por infrarrojos (SmartIR)")
    return {"ok": True, "copia": info,
            "aparatos": len([a for a in aps if not a.get("disabled_by") and a.get("entry_type") != "service"]),
            "entidades": len([e for e in ents if not e.get("disabled_by")]),
            "autos": len(au["autos"]), "scripts": len(au["scripts"]),
            "pestanas": len(panel.get("views") or []) if isinstance(panel, dict) else 0,
            "floorplans": _floorplans(),
            "zigbee": zigbee, "zigbee_red": z2m,
            "trae": trae,
            **_clasificar(_perdido(ents, aps, entradas, au["autos"], panel)),
            "autos_encendidas": len([a for a in au["autos"] if a["estado"] == "on"])}


def _clasificar(perdido: list[dict]) -> dict:
    """Lo que no se trae, por montones: Tuya por la nube (se trae con la cuenta), lo que no hace falta,
    lo que venía vacío y lo que de verdad se pierde."""
    tuya = next((x for x in perdido if x["dominio"] == "tuya"), None)
    sobran = [x for x in perdido if x["sobra"]]
    vacias = [x for x in perdido if not x["sobra"] and x["dominio"] != "tuya" and not x["aparatos"] and not x["entidades"]]
    no_trae = [x for x in perdido if x not in sobran and x not in vacias and x is not tuya]
    return {"no_trae": no_trae, "tuya_nube": tuya,
            "sobran": [{"nombre": x["nombre"], "motivo": x["sobra"]} for x in sobran],
            "vacias": [x["nombre"] for x in vacias]}


_PV = re.compile(r"pv|solar|photovolt|fotovolt|placa|panel|generation|generaci|produc|yield", re.I)
_RED = re.compile(r"grid|red\b|_red_|import|export|meter|contador", re.I)
_BAT = re.compile(r"batt|bater", re.I)
_CASA = re.compile(r"load|consum|house|home|casa|hogar", re.I)


def _solar_generico(ents: list[dict], por_eid: dict[str, dict]) -> dict:
    """Solar para cualquier casa: del panel de Energía de HASS (placas, red, batería) y, si no, de los
    sensores de potencia que hay. Devuelve los campos de la integración «solar» (vacío si no hay placas)."""
    energia = _almacen("energy", {}) or {}
    disp = {e["entity_id"]: e.get("device_id") for e in ents if e.get("entity_id")}
    clase_reg = {e["entity_id"]: e.get("device_class") or e.get("original_device_class") for e in ents if e.get("entity_id")}

    def attrs(eid):
        return (por_eid.get(eid) or {}).get("attributes") or {}

    def potencia(eid):
        return eid.startswith("sensor.") and ((attrs(eid).get("device_class") or clase_reg.get(eid)) == "power"
                                              or attrs(eid).get("unit_of_measurement") in ("W", "kW"))

    def carga(eid):
        return eid.startswith("sensor.") and ((attrs(eid).get("device_class") or clase_reg.get(eid)) == "battery"
                                              or (attrs(eid).get("unit_of_measurement") == "%" and _BAT.search(eid)))

    todos = sorted(set(disp) | set(por_eid))

    def tasa(o):                                   # sensor de potencia que ya apunta el panel de Energía
        if isinstance(o, dict):
            for k, v in o.items():
                if ("rate" in k or "power" in k) and isinstance(v, str) and v.startswith("sensor."):
                    return v
                r = tasa(v) if isinstance(v, (dict, list)) else None
                if r:
                    return r
        if isinstance(o, list):
            for v in o:
                r = tasa(v)
                if r:
                    return r
        return None

    def hermano(eid, patron, que=potencia):        # del mismo aparato que su sensor de energía
        d = disp.get(eid)
        cand = [x for x in todos if que(x) and (d and disp.get(x) == d)]
        return next((x for x in cand if patron.search(x)), cand[0] if len(cand) == 1 else None)

    cfg: dict = {}
    for f in energia.get("energy_sources") or []:
        t = f.get("type")
        if t == "solar" and not cfg.get("produccion"):
            cfg["produccion"] = tasa(f) or hermano(f.get("stat_energy_from"), _PV)
        elif t == "grid" and not cfg.get("red"):
            de = next((x.get("stat_energy_from") for x in f.get("flow_from") or [] if x.get("stat_energy_from")), None)
            cfg["red"] = tasa(f) or hermano(de, _RED)
        elif t == "battery" and not cfg.get("bateria_potencia"):
            cfg["bateria_potencia"] = tasa(f) or hermano(f.get("stat_energy_from"), _BAT)
            cfg["bateria"] = hermano(f.get("stat_energy_from"), _BAT, carga)
    pot = [x for x in todos if potencia(x)]
    if not cfg.get("produccion"):
        cfg["produccion"] = next((x for x in pot if _PV.search(x) and not _BAT.search(x)), None)
    if not cfg.get("produccion"):
        return {}
    cerca = [x for x in pot if disp.get(x) and disp.get(x) == disp.get(cfg["produccion"])]
    if not cfg.get("red"):
        cfg["red"] = next((x for x in cerca + pot if _RED.search(x) and not _PV.search(x)), None)
    cfg["consumo"] = next((x for x in cerca + pot if _CASA.search(x) and not _PV.search(x) and not _BAT.search(x)), None)
    if not cfg.get("bateria"):
        cfg["bateria"] = next((x for x in todos if carga(x) and disp.get(x) and disp.get(x) == disp.get(cfg["produccion"])), None)
    if not cfg.get("bateria_potencia"):
        cfg["bateria_potencia"] = next((x for x in cerca if _BAT.search(x)), None)
    return {k: v for k, v in cfg.items() if v}


def _equivalentes(entradas: list[dict], ents: list[dict], aps: list[dict], prueba: bool,
                  tuya: dict | None) -> tuple[list[tuple[str, bool, dict]], dict[str, set], list[str]]:
    """Lo que en HASS iba por otra integración y aquí por una que ya hay: (lo que poner en Ajustes,
    dominio → entity_id que siguen vivos, notas). Los entity_id de HASS se conservan."""
    from . import config as _config

    poner, cubre, notas = [], {}, []
    acti = [e for e in entradas if not e.get("disabled_by")]
    por_entrada: dict[str, list[dict]] = {}
    for x in ents:
        if not x.get("disabled_by"):
            por_entrada.setdefault(x.get("config_entry_id"), []).append(x)

    # aires Midea: dirección, id, token y clave están en la copia
    aires = []
    for e in acti:
        if e.get("domain") not in ("midea_ac", "midea_ac_lan"):
            continue
        d = e.get("data") or {}
        ip, ident = d.get("host") or d.get("ip_address"), d.get("id") or d.get("device_id")
        clima = next((x["entity_id"] for x in por_entrada.get(e.get("entry_id"), []) if x["entity_id"].startswith("climate.")), "")
        if not ip or not ident:
            continue
        aires.append({"nombre": e.get("title") or "Aire", "ip": ip, "id": int(ident), "puerto": int(d.get("port") or 6444),
                      "token": d.get("token") or "", "clave": d.get("k1") or d.get("key") or "",
                      **({"entidad": clima} if clima else {})})
        if clima:
            cubre.setdefault(e["domain"], set()).add(clima)
    if aires:
        poner.append(("midea", not prueba, {"aparatos": aires}))

    # cámaras ONVIF: su dirección de vídeo se le pregunta a la cámara al arrancar
    camaras = []
    for e in acti:
        if e.get("domain") != "onvif":
            continue
        d = e.get("data") or {}
        if not d.get("host"):
            continue
        # todas las imágenes de la cámara (principal, secundaria…): la encendida en HASS manda, las otras son alias
        cams = sorted((x for x in por_entrada.get(e.get("entry_id"), []) if x["entity_id"].startswith("camera.")),
                      key=lambda x: (bool(x.get("disabled_by")), str(x.get("unique_id"))))
        hass = cams[0]["entity_id"] if cams else ""
        camaras.append({"onvif": f"http://{d['host']}:{int(d.get('port') or 80)}/onvif/device_service",
                        "nombre": d.get("name") or e.get("title") or d["host"], "usuario": d.get("username") or "",
                        "clave": d.get("password") or "", "hass": hass, "alias": [x["entity_id"] for x in cams[1:]]})
        cubre.setdefault("onvif", set()).update(x["entity_id"] for x in cams)
    if camaras:
        f = _config.DATOS / "camaras_pendiente.json"
        f.write_text(json.dumps(camaras, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
        poner.append(("camaras", True, {}))
        notas.append(f"{len(camaras)} cámaras ONVIF: se ponen solas al arrancar (IALABHOME le pregunta a cada una su vídeo)")

    # Shelly, WLED, Tasmota: «Red de casa» los añade solos al arrancar, por su IP
    red = []
    for a in aps:
        doms = {e.get("domain") for e in acti if e.get("entry_id") in _entradas_de(a)} & A_RED
        if not doms or a.get("disabled_by"):
            continue
        entrada = next(e for e in acti if e.get("entry_id") in _entradas_de(a) and e.get("domain") in doms)
        d = entrada.get("data") or {}
        url = str(a.get("configuration_url") or "")
        ip = d.get("host") or (urllib.parse.urlparse(url).netloc if url.startswith("http") else "")
        if not ip:
            continue
        mias = [x for x in ents if x.get("device_id") == a.get("id") and not x.get("disabled_by")]
        red.append({"ip": ip, "nombre": a.get("name_by_user") or a.get("name") or entrada.get("title") or ip,
                    "usuario": d.get("username") or "", "clave": d.get("password") or "",
                    "hass": [{"entity_id": x["entity_id"], "dominio": x["entity_id"].split(".")[0],
                              "unico": str(x.get("unique_id") or ""),
                              "clase": x.get("original_device_class") or x.get("device_class") or ""} for x in mias]})
        for dom in doms:
            cubre.setdefault(dom, set()).update(x["entity_id"] for x in mias)
    if red:
        f = _config.DATOS / "red_pendiente.json"
        f.write_text(json.dumps(red, ensure_ascii=False), encoding="utf-8")
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
        poner.append(("red", True, {}))
        notas.append(f"{len(red)} aparatos Shelly/WLED/Tasmota: se añaden solos al arrancar, por su IP")

    # Tuya por la nube de HASS: con la cuenta de Smart Life se traen todos (y conservan su entity_id)
    if tuya and tuya.get("correo") and tuya.get("contrasena") and any(e.get("domain") == "tuya" for e in acti):
        ids = {e.get("entry_id") for e in acti if e.get("domain") == "tuya"}
        cubre["tuya"] = {x["entity_id"] for x in ents if x.get("config_entry_id") in ids}
        poner.append(("tuya", not prueba, {"correo": str(tuya["correo"]).strip(), "contrasena": str(tuya["contrasena"]),
                                           "pais": str(tuya.get("pais") or "34").strip()}))
    return poner, cubre, notas


# ------------------------------------------------------------------ importar

def _instalar_del_almacen(entradas: list[dict], ents: list[dict], hecho: list[str]) -> tuple[dict, dict]:
    """Instala los paquetes del almacén que hacen falta para esta copia y saca sus datos de ella.
    Devuelve (paquete → valores para Ajustes, dominio → entity_id que lleva)."""
    from . import almacen

    paquetes, cubre = {}, {}
    acti = [e for e in entradas if not e.get("disabled_by")]
    for d, p in sorted(_del_almacen().items()):
        suyas = [e for e in acti if e.get("domain") == d]
        if not suyas:
            continue
        try:
            if not p.get("instalado"):
                almacen.instalar(p["id"])
                hecho.append(f"Instalada del almacén: {p['nombre']} (licencia {p['licencia']})")
            ids = {e.get("entry_id") for e in suyas}
            m = almacen.modulo(p["id"])
            f = getattr(m, "desde_hass", None)
            valores = f(suyas, [x for x in ents if x.get("config_entry_id") in ids]) if f else {}
        except Exception as exc:
            hecho.append(f"No se ha podido poner {p['nombre']} del almacén: {exc}")
            continue
        conocidas = {x.get("entity_id") for x in ents}
        usadas: set[str] = set()

        def mirar(o):
            if isinstance(o, dict):
                for v in o.values():
                    mirar(v)
            elif isinstance(o, list):
                for v in o:
                    mirar(v)
            elif isinstance(o, str) and o in conocidas:
                usadas.add(o)

        mirar(valores)
        paquetes[p["id"]] = valores
        cubre[d] = usadas
    return paquetes, cubre


def _migrar():
    """Las piezas comunes con el paso desde la IALABHOME anterior (herramientas/migrar_anterior.py)."""
    f = Path(__file__).resolve().parent.parent / "herramientas" / "migrar_anterior.py"
    spec = importlib.util.spec_from_file_location("migrar_anterior", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def importar(encender_autos: bool = True, prueba: bool = False, tuya: dict | None = None) -> list[str]:
    """Pone la casa de HASS en IALABHOME. Antes hace una copia de seguridad. Hay que reiniciar después.
    Lo que viene de integraciones que IALABHOME no tiene entra «sin integración» (no parece vivo) y las
    autos que lo usan entran apagadas, con una nota. Cada integración se prueba en la red antes de activarla.
    prueba: la casa de Home Assistant (u otra) sigue en marcha en esta red: no se conecta a lo que solo admite
    una conexión (coordinador Zigbee, Tuya por la red de casa), y las autos entran apagadas."""
    from . import copias, integraciones
    from .secreto import SecureSecretStore

    if not (extraido() / ".storage" / "core.entity_registry").is_file():
        raise ValueError("Primero abre la copia (paso 2)")
    mig = _migrar()
    c = copias.hacer("antes_de_traer_hass")
    hecho = [f"Copia de seguridad de IALABHOME hecha antes ({c['fecha']})"]
    if prueba:
        encender_autos = False
        hecho.append("Modo prueba: todo en marcha menos lo que solo admite una conexión (el Zigbee y los Tuya por la red "
                     "de casa), y con las autos apagadas. Cuando apagues la otra casa, actívalos en Ajustes y enciende las autos.")

    ents = (_almacen("core.entity_registry", {}) or {}).get("entities") or []
    aps = (_almacen("core.device_registry", {}) or {}).get("devices") or []
    estados = [x.get("state") for x in (_almacen("core.restore_state", []) or []) if isinstance(x, dict) and x.get("state")]
    por_eid = {s.get("entity_id"): s for s in estados}
    entradas_f = json.loads((extraido() / ".storage" / "core.config_entries").read_text(encoding="utf-8"))
    entradas = (entradas_f.get("data") or {}).get("entries") or []
    from . import motor_hass

    motor_puesto = None
    if motor_hass.instalado():
        # todo lo que IALABHOME no lleva de serie va al motor de integraciones, con sus mismos nombres
        al_motor = {e.get("domain") for e in entradas if not e.get("disabled_by")} - SIEMPRE_PROPIAS - motor_hass.SIN_MOTOR
        if "zha" in al_motor and (prueba or (extraido() / "zigbee2mqtt" / "configuration.yaml").is_file()):
            al_motor.discard("zha")            # el coordinador Zigbee solo admite una conexión
            if prueba:
                hecho.append("Zigbee (ZHA) sin conectar en modo prueba: el coordinador lo está usando la otra casa")
        motor_puesto = motor_hass.preparar(extraido(), entradas, al_motor, _almacen("core.config", {}) or {},
                                           _yaml("configuration.yaml", {}) or {})
        paquetes, equivalentes, notas_eq = {}, [], []
        cubre = {d: {e["entity_id"] for e in ents if e.get("entity_id") and
                     next((x.get("domain") for x in entradas if x.get("entry_id") == e.get("config_entry_id")), None) == d}
                 for d in motor_puesto["puestas"]}
        a_lo_propio = {d for d in al_motor - set(motor_puesto["puestas"]) if d in EQUIVALE}
        if a_lo_propio:
            equivalentes, cubre_eq, notas_eq = _equivalentes([e for e in entradas if e.get("domain") in a_lo_propio],
                                                             ents, aps, False, None)
            cubre.update(cubre_eq)
        for d, malas in motor_puesto["no_libres"].items():
            if d in a_lo_propio or d in SABE:      # las de SABE entran con lo propio de IALABHOME
                continue
            cubre[d] = set()
            hecho.append(f"«{motor_hass.autores(d)['nombre']}» no se trae: usa librerías que no son libres ({', '.join(malas[:3])})")
    else:
        paquetes, cubre = _instalar_del_almacen(entradas, ents, hecho)
        equivalentes, cubre_eq, notas_eq = _equivalentes(entradas, ents, aps, prueba, tuya)
        cubre.update(cubre_eq)
    muertas = _sin_integracion(ents, entradas, cubre)
    for eid, d in muertas.items():                 # sin integración: se ve como no disponible, no con el valor viejo
        s = por_eid.get(eid)
        if s is None:
            s = por_eid[eid] = {"entity_id": eid, "attributes": {}}
            estados.append(s)
        s["state"] = "unavailable"
        s["attributes"] = {**(s.get("attributes") or {}), "sin_integracion": d}

    # 1. lo que sabía HASS, en datos/anterior (lo leen home/anterior.py, los mandos y las autos)
    destino = config.DATOS / "anterior"
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)

    def escribe(nombre, o):
        (destino / nombre).write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")

    # Fantasmas fuera: lo que la otra casa recordaba sin tenerlo dado de alta (espejos de otra instalación,
    # restos de aparatos quitados) y lo de los servicios que IALABHOME lleva dentro. Si algo de eso existe
    # de verdad, quien lo da (el motor, una integración propia) lo publicará él.
    plataforma = {e.get("entity_id"): e.get("platform") for e in ents}
    dentro = SIEMPRE_PROPIAS - {"mqtt"}
    antes_n = len(estados)
    # Lo que la casa anterior tenía dado de alta, o usa en su panel, sus automatizaciones o sus scripts, se trae
    # SIEMPRE, tenga dato o no: es su casa tal cual. Lo que la copia no guardó lo publica quien lo lleve.
    try:
        usadas = set(re.findall(r"[a-z_]+\.[a-z0-9_]+", json.dumps([_panel() or {}, _autos_scripts(ents, por_eid)],
                                                                  ensure_ascii=False, default=str)))
    except Exception:  # noqa: BLE001
        usadas = set()
    estados = [s for s in estados
               if s.get("entity_id") in muertas
               or s.get("entity_id") in usadas
               or (s.get("entity_id") in plataforma and plataforma[s.get("entity_id")] not in dentro)
               or str(s.get("entity_id") or "").split(".")[0] not in _DE_APARATO]
    if antes_n - len(estados):
        hecho.append(f"{antes_n - len(estados)} entidades que la otra casa recordaba pero ya no tenía: no se traen")
    escribe("entidades.json", ents)
    escribe("aparatos.json", aps)
    escribe("estados.json", estados)
    escribe("ha_config_entries.json", entradas_f)
    escribe("config.json", _almacen("core.config", {}) or {})
    escribe("zonas.json", (_almacen("core.area_registry", {}) or {}).get("areas") or [])
    au = _autos_scripts(ents, por_eid)
    apagadas = 0
    for a in au["autos"]:
        usa = [e for e in muertas if _usa(a["cfg"], [e])]
        if usa:
            doms = sorted({muertas[e] for e in usa})
            a["estado"] = "off"
            a["cfg"]["description"] = (f"IALABHOME la ha dejado apagada: usa {', '.join(usa[:3])}"
                                       f"{'…' if len(usa) > 3 else ''}, de {', '.join(doms)}, que IALABHOME no tiene. "
                                       + str(a["cfg"].get("description") or "")).strip()
            apagadas += 1
    escribe("autos_scripts.json", au)
    escribe("ayudantes_pantalla.json", {d: (_almacen(d, {}) or {}).get("items") or []
                                         for d in ("input_boolean", "input_number", "input_select", "input_text",
                                                   "input_datetime", "input_button", "counter", "timer")})
    activas = {a["entity_id"]: True for a in au["autos"] if a["estado"] == "on"} if encender_autos else {}
    from .autos import GUARDADO

    (config.DATOS / GUARDADO).write_text(json.dumps({"activas": activas}, ensure_ascii=False, indent=1), encoding="utf-8")
    if (extraido() / "configuration.yaml").is_file():
        shutil.copy2(extraido() / "configuration.yaml", destino / "ha_configuration.yaml")
    codigos = extraido() / "custom_components" / "smartir" / "codes" / "climate"
    if codigos.is_dir():
        shutil.copytree(codigos, destino / "smartir")
    panel = _panel()
    if isinstance(panel, dict) and panel.get("views"):
        escribe("panel.json", panel)
        if n := _dibujos(panel):
            hecho.append(f"{n} imágenes del panel (Floorplan)")
        (config.DATOS / "panel.json").write_text(json.dumps(panel, ensure_ascii=False, indent=1), encoding="utf-8")
        hecho.append(f"Panel con {len(panel['views'])} pestañas")
    hecho.append(f"{len([a for a in aps if a.get('entry_type') != 'service'])} aparatos y {len(ents)} entidades con sus nombres")
    hecho.append(f"{len(au['autos'])} autos y {len(au['scripts'])} scripts"
                 + (f" ({len(activas)} encendidas como en Home Assistant)" if encender_autos else " (todas apagadas)")
                 + (f"; {apagadas} apagadas porque usan cosas que IALABHOME no tiene" if apagadas else ""))

    # 2. el mismo nombre interno para cada aparato
    reg = mig.registro(ents)
    (config.DATOS / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, sort_keys=True),
                                                encoding="utf-8")

    # 3. la red Zigbee tal cual (claves de red y aparatos emparejados)
    z_origen = extraido() / "zigbee2mqtt"
    coord = ""
    if (z_origen / "configuration.yaml").is_file():
        # se pone al arrancar (aplicar_zigbee_pendiente): con Zigbee2MQTT en marcha, al pararse escribiría encima
        if zigbee_pendiente().exists():
            shutil.rmtree(zigbee_pendiente())
        shutil.copytree(z_origen, zigbee_pendiente())
        coord, adaptador = _coordinador()
        if not coord:                              # la copia no dice dónde está: lo busca Zigbee2MQTT (USB o en la red)
            coord = "auto"
        hecho.append("Red Zigbee con sus aparatos emparejados" + (" (el coordinador lo busca solo)" if coord == "auto"
                     else f" (coordinador {coord.split('://')[0]})"))

    # 4. integraciones con sus cuentas
    secretos = SecureSecretStore()
    puestas: list[str] = []
    paradas: list[str] = []

    def poner(nombre: str, activa: bool, valores: dict) -> None:
        nom = (integraciones.CATALOGO.get(nombre) or {}).get("nombre", nombre)
        ok, nota = contesta(nombre, valores) if activa else (None, "")
        if ok is False:                            # no contesta: se guarda apagada, con su cuenta, para luego
            activa = False
            paradas.append(f"{nom}: {nota}")
        integraciones.guardar(nombre, activa, valores, secretos)
        if activa:
            puestas.append(nom + (f": {nota}" if nota else ""))

    if coord:
        poner("zigbee", not prueba, {"coordinador": coord, "adaptador": adaptador})
    del_motor = set(motor_puesto["puestas"]) if motor_puesto is not None else set()
    # lo propio de IALABHOME solo para lo que el motor no lleva (con el motor, los nombres de la copia tal cual)
    propia_de = {"broadlink": "broadlink", "iammeter": "iammeter_http", "ewelink": "sonoff", "wattseek": "wattseek",
                 "tuya": "localtuya"}

    def poner_si_no_motor(nombre: str, activa: bool, valores: dict) -> None:
        if propia_de.get(nombre) not in del_motor:
            poner(nombre, activa, valores)

    mig.poner_integraciones([e for e in entradas if e.get("domain") not in del_motor], ents, aps, destino, {},
                            poner_si_no_motor, secretos, prueba=prueba)
    if not integraciones.activa("solar"):           # placas de cualquier marca: del panel de Energía de la copia
        cfg_sol = _solar_generico(ents, por_eid)
        if cfg_sol:
            poner("solar", True, cfg_sol)
    if motor_puesto is not None:
        if motor_puesto["puestas"]:
            poner("motor", True, {})
            hecho.append("Integraciones traídas tal cual: " + ", ".join(
                motor_hass.autores(d)["nombre"] for d in motor_puesto["puestas"]))
    for pid, valores in paquetes.items():
        poner(pid, True, valores)
    for nombre, activa, valores in equivalentes:
        if nombre == "tuya":                       # se suma a lo que ya traía (Local Tuya)
            antes = integraciones.datos("tuya", secretos)
            valores = {**antes, "aparatos": antes.get("aparatos") if isinstance(antes.get("aparatos"), list) else [], **valores}
        poner(nombre, activa, valores)
    hecho.extend(notas_eq)
    if reg["ecowitt"] and "ecowitt" not in del_motor:
        poner("estacion", True, {"tipo": "ecowitt", "ip": ""})
    if "met" not in del_motor:
        poner("tiempo", True, {})
    if puestas:
        hecho.append("Integraciones activadas: " + ", ".join(puestas))
    for p in paradas:
        hecho.append("Sin activar, no contesta en la red — " + p + ". Actívala en Ajustes cuando esté encendido.")

    # 5. ubicación y nombre de la casa
    cfg_ha = _almacen("core.config", {}) or {}
    actual = json.loads((config.DATOS / "config.json").read_text(encoding="utf-8")) if (config.DATOS / "config.json").is_file() else {}
    if cfg_ha.get("latitude") is not None:
        actual["ubicacion"] = {"lat": cfg_ha["latitude"], "lon": cfg_ha["longitude"],
                               **({"zona": cfg_ha["time_zone"]} if cfg_ha.get("time_zone") else {})}
    if cfg_ha.get("location_name"):
        actual["nombre_casa"] = cfg_ha["location_name"]
    actual["configurada"] = True
    (config.DATOS / "config.json").write_text(json.dumps(actual, ensure_ascii=False, indent=1), encoding="utf-8")

    # la copia subida ya no hace falta (lleva claves): fuera
    shutil.rmtree(carpeta(), ignore_errors=True)
    hecho.append("Falta reiniciar IALABHOME para que arranque con todo")
    return hecho


# ------------------------------------------------------------------ ¿contesta cada integración?

def _abre(host: str, puerto: int, espera: float = 2.0) -> bool:
    import socket

    try:
        with socket.create_connection((host, int(puerto)), timeout=espera):
            return True
    except (OSError, ValueError):
        return False


def _internet() -> bool:
    return _abre("1.1.1.1", 443) or _abre("8.8.8.8", 443)


NUBE = {"telegram", "ewelink", "alexa", "wattseek", "tiempo"}


def tuya_que_se_anuncian(segundos: float = 7.0) -> set[str]:
    """Los Tuya avisan solos por la red cada pocos segundos (UDP 6666/6667). Escuchar no les molesta:
    conectarse sí (solo admiten una conexión y echarían a quien ya esté conectado)."""
    import select
    import socket
    import time

    socks = []
    for puerto in (6666, 6667, 7000):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        try:
            s.bind(("", puerto))
            socks.append(s)
        except OSError:
            s.close()
    ids: set[str] = set()
    fin = time.time() + segundos
    try:
        while socks and time.time() < fin:
            listos, _, _ = select.select(socks, [], [], max(0.0, fin - time.time()))
            for s in listos:
                datos = s.recv(4096)
                try:
                    import tinytuya

                    try:
                        txt = tinytuya.decrypt_udp(datos)
                    except Exception:  # noqa: BLE001 - el 6666 va sin cifrar
                        txt = datos[20:-8].decode("utf-8", "replace")
                    gw = json.loads(txt if isinstance(txt, str) else txt.decode("utf-8", "replace")).get("gwId")
                    if gw:
                        ids.add(str(gw))
                except Exception:  # noqa: BLE001
                    continue
    finally:
        for s in socks:
            s.close()
    return ids


def contesta(nombre: str, valores: dict) -> tuple[bool | None, str]:
    """(True, nota) si contesta; (False, por qué) si no; (None, nota) si no se puede saber desde aquí."""
    from . import almacen
    if nombre in almacen.instalados():
        return almacen.contesta(nombre, valores)
    if nombre == "zigbee":
        c = str(valores.get("coordinador") or "")
        if c.startswith("tcp://"):
            # por su página web: al puerto Zigbee no, que solo admite una conexión y echaría a quien la tenga
            host = c[len("tcp://"):].rpartition(":")[0]
            return (True, "coordinador de red") if _abre(host, 80) or _abre(host, 443) else \
                (False, f"el coordinador de red {host} no contesta")
        if c.startswith("/dev/"):
            return (True, "coordinador USB") if Path(c).exists() else (False, "el coordinador USB no está enchufado")
        return None, ""
    if nombre == "tuya" and valores.get("correo"):
        return (True, "con tu cuenta de Smart Life") if _internet() else (False, "sin internet")
    if nombre == "tuya":
        ids = [str(a.get("id")) for a in valores.get("aparatos") or [] if a.get("id")]
        if not ids:
            return None, ""
        vistos = tuya_que_se_anuncian()
        vivos = len([i for i in ids if i in vistos])
        if not vivos:
            return False, f"ninguno de sus {len(ids)} aparatos se anuncia en la red"
        return True, f"{vivos} de {len(ids)} aparatos en la red"
    if nombre == "iammeter":
        return (True, "") if _abre(str(valores.get("ip") or "").split(":")[0], 80) else (False, "el medidor no contesta")
    if nombre == "broadlink":
        try:
            import broadlink

            n = len(broadlink.discover(timeout=3))
        except Exception:  # noqa: BLE001
            return None, ""
        return (True, f"{n} mandos en la red") if n else (False, "no encuentro ningún mando Broadlink en la red")
    if nombre in NUBE:
        return (True, "por internet") if _internet() else (False, "sin internet")
    return None, ""


# ------------------------------------------------------------------ la copia en un USB

USB = ("/media", "/run/media", "/mnt", "/boot/firmware")


def _es_copia(f: Path) -> dict | None:
    try:
        with tarfile.open(f, "r:") as t:
            for m in t:
                if m.name.lstrip("./") == "backup.json":
                    return json.loads(t.extractfile(m).read())
    except (tarfile.TarError, OSError, ValueError, AttributeError):
        return None
    return None


def buscar_usb(raices=USB) -> list[dict]:
    """Copias de Home Assistant (.tar) en los USB enchufados (hasta 3 carpetas de hondo)."""
    vistas, sal = set(), []
    for r in raices:
        base = Path(r)
        if not base.is_dir():
            continue
        for patron in ("*.tar", "*/*.tar", "*/*/*.tar", "*/*/*/*.tar"):
            try:
                ficheros = list(base.glob(patron))
            except OSError:
                continue
            for f in ficheros:
                try:
                    clave = f.resolve()
                    tam = f.stat().st_size
                except OSError:
                    continue
                if clave in vistas or tam < 1024:
                    continue
                vistas.add(clave)
                info = _es_copia(f)
                if info is not None:
                    sal.append({"ruta": str(f), "nombre": info.get("name") or f.stem, "fecha": info.get("date"),
                                "mb": round(tam / 2 ** 20), "cifrada": bool(info.get("protected"))})
    return sorted(sal, key=lambda x: str(x.get("fecha") or ""), reverse=True)


def usar_usb(ruta: str) -> None:
    """Copia del USB la copia elegida (solo una de las que da buscar_usb)."""
    if ruta not in {x["ruta"] for x in buscar_usb()}:
        raise ValueError("Esa copia ya no está en el USB")
    carpeta().mkdir(parents=True, exist_ok=True)
    tmp = subida().with_suffix(f".subiendo{threading.get_ident()}")    # dos subidas a la vez no se pisan
    shutil.copyfile(ruta, tmp)
    with _abriendo:                                   # no se cambia la copia mientras otra se está abriendo
        tmp.replace(subida())


def preparada() -> dict | None:
    """La copia que ya está lista para abrir (subida, traída del USB o puesta por el instalador)."""
    if not subida().is_file():
        return None
    info = _es_copia(subida()) or {}
    return {"nombre": info.get("name") or "copia", "fecha": info.get("date"),
            "mb": round(subida().stat().st_size / 2 ** 20), "cifrada": bool(info.get("protected"))}


def zigbee_pendiente() -> Path:
    return config.DATOS / "zigbee_pendiente"


def aplicar_zigbee_pendiente() -> bool:
    """Al arrancar, antes de Zigbee2MQTT: pone la red Zigbee traída de HASS (lo de antes queda en la copia)."""
    origen = zigbee_pendiente()
    if not (origen / "configuration.yaml").is_file():
        return False
    destino = config.RAIZ / "zigbee" / "data"
    destino.mkdir(parents=True, exist_ok=True)
    for f in origen.rglob("*"):
        if f.is_file():
            d = destino / f.relative_to(origen)
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, d)
    shutil.rmtree(origen, ignore_errors=True)
    return True


def guardar_subida(leer, largo: int) -> int:
    """Guarda el .tar que llega por la web, a trozos (puede pesar cientos de MB)."""
    carpeta().mkdir(parents=True, exist_ok=True)
    tmp = subida().with_suffix(f".subiendo{threading.get_ident()}")    # dos subidas a la vez no se pisan
    falta = largo
    with open(tmp, "wb") as f:
        while falta > 0:
            trozo = leer(min(1 << 20, falta))
            if not trozo:
                break
            f.write(trozo)
            falta -= len(trozo)
    if falta:
        tmp.unlink(missing_ok=True)
        raise ValueError("La subida se ha cortado: vuelve a intentarlo")
    with _abriendo:
        tmp.replace(subida())
    return largo

