"""Almacén de integraciones: paquetes que se instalan aparte, como los de Linux. Solo con licencia libre.

Un paquete es una carpeta con dos ficheros:
- paquete.json: {"id", "nombre", "version", "licencia", "descripcion", "grupo", "hass": [dominios de HASS
  que sustituye], "requisitos": ["libreria==x.y"], "campos": [como en integraciones.CATALOGO]}
- integracion.py: arrancar(casa, datos, log) -> lista de proveedores (con tiene/mandar) o nada.
  Opcionales: desde_hass(entradas, entidades) -> valores de sus campos, sacados de la copia de HASS;
  contesta(valores) -> (True/False/None, nota), para probar en la red antes de activarla.

De dónde salen:
- la carpeta almacen/ que va con IALABHOME (y con el USB del instalador);
- si se pone una dirección en datos/config.json («almacen_url»), su indice.json: [{"id", "version",
  "licencia", "zip", "sha256"}]. El zip se comprueba con su sha256 antes de abrirlo.
Instalados viven en datos/paquetes/<id>/. Antes de instalar se mira la licencia del paquete y la de
cada librería que pida (pip --dry-run --report): si alguna no es libre, no se instala.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import config

RAIZ = Path(__file__).resolve().parent.parent
INCLUIDO = RAIZ / "almacen"
AGENTE = "IALABHOME/1.0"

# licencias libres que se aceptan (en el paquete y en cada librería que pida)
_LIBRE = re.compile(r"\b(MIT|Apache|BSD|GPL|LGPL|AGPL|MPL|Mozilla Public|ISC|PSF|Python Software Foundation|"
                    r"Unlicense|Zlib|0BSD|CC0|EUPL|Artistic|HPND|Public Domain)\b", re.I)
_CLASIFICADOR_LIBRE = "License :: OSI Approved"
_PROPIA = "IALABHOME"          # paquetes escritos para IALABHOME, sin código de terceros


def instalados_dir() -> Path:
    return config.DATOS / "paquetes"


def es_libre(licencia: str) -> bool:
    return bool(licencia) and (licencia.strip() == _PROPIA or bool(_LIBRE.search(licencia)))


def _leer_paquete(carpeta: Path) -> dict | None:
    try:
        p = json.loads((carpeta / "paquete.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(p, dict) or not re.fullmatch(r"[a-z0-9_]+", str(p.get("id") or "")):
        return None
    if not (carpeta / "integracion.py").is_file():
        return None
    return p


def _url() -> str:
    try:
        d = json.loads((config.DATOS / "config.json").read_text(encoding="utf-8"))
        return str(d.get("almacen_url") or "").strip().rstrip("/")
    except (OSError, ValueError):
        return ""


def _indice_red() -> list[dict]:
    url = _url()
    if not url:
        return []
    try:
        req = urllib.request.Request(url + "/indice.json", headers={"User-Agent": AGENTE})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
        return [x for x in d if isinstance(x, dict) and x.get("id")] if isinstance(d, list) else []
    except Exception:
        return []


def _version(v) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", str(v or "0")))


def instalados() -> dict[str, dict]:
    sal = {}
    base = instalados_dir()
    if base.is_dir():
        for c in sorted(base.iterdir()):
            p = _leer_paquete(c) if c.is_dir() else None
            if p and p["id"] == c.name:
                sal[p["id"]] = p
    return sal


def catalogo(red: bool = True) -> list[dict]:
    """Lo que hay para instalar (incluido + de la red) y lo ya instalado, sin repetir."""
    inst = instalados()
    vistos: dict[str, dict] = {}
    if INCLUIDO.is_dir():
        for c in sorted(INCLUIDO.iterdir()):
            p = _leer_paquete(c) if c.is_dir() else None
            if p:
                vistos[p["id"]] = {**p, "origen": "incluido"}
    for x in (_indice_red() if red else []):
        if x["id"] not in vistos or _version(x.get("version")) > _version(vistos[x["id"]].get("version")):
            vistos[x["id"]] = {**vistos.get(x["id"], {}), **x, "origen": "red"}
    for pid, p in inst.items():
        vistos.setdefault(pid, {**p, "origen": "instalado"})
    sal = []
    for pid, p in sorted(vistos.items()):
        i = inst.get(pid)
        sal.append({"id": pid, "nombre": p.get("nombre") or pid, "version": p.get("version") or "",
                    "licencia": p.get("licencia") or "", "libre": es_libre(p.get("licencia") or ""),
                    "descripcion": p.get("descripcion") or "", "hass": p.get("hass") or [],
                    "requisitos": p.get("requisitos") or [], "origen": p["origen"],
                    "instalado": i.get("version") if i else None,
                    "nueva": bool(i) and _version(p.get("version")) > _version(i.get("version"))})
    return sal


def para_hass() -> dict[str, dict]:
    """Dominio de HASS → paquete (libre) que lo sustituye."""
    sal = {}
    for p in catalogo(red=True):
        if p["libre"]:
            for d in p["hass"]:
                sal.setdefault(d, p)
    return sal


# ------------------------------------------------------------------ licencias de las librerías

def _licencia_de(meta: dict) -> str:
    for k in ("license_expression", "license"):
        v = str(meta.get(k) or "").strip()
        if v and v.upper() not in ("UNKNOWN", "NONE") and len(v) < 200:
            return v
    clas = [c for c in meta.get("classifier") or [] if c.startswith("License ::")]
    return "; ".join(clas)


def _libreria_libre(meta: dict) -> bool:
    if any(c.startswith(_CLASIFICADOR_LIBRE) for c in meta.get("classifier") or []):
        return True
    return bool(_LIBRE.search(_licencia_de(meta)))


def revisar_requisitos(requisitos: list[str]) -> list[str]:
    """Las librerías (y las que ellas piden) que no son libres. Vacío = todo libre. Error si pip no puede."""
    if not requisitos:
        return []
    with tempfile.TemporaryDirectory() as t:
        informe = Path(t) / "informe.json"
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--dry-run", "--quiet", "--disable-pip-version-check",
                            "--report", str(informe), *requisitos], capture_output=True, text=True, timeout=600)
        if r.returncode != 0 or not informe.is_file():
            raise RuntimeError("no puedo mirar las librerías (¿sin internet?): " + (r.stderr or r.stdout).strip()[-300:])
        d = json.loads(informe.read_text(encoding="utf-8"))
    malas = []
    for x in d.get("install") or []:
        meta = x.get("metadata") or {}
        if not _libreria_libre(meta):
            malas.append(f"{meta.get('name')} ({_licencia_de(meta) or 'sin licencia'})")
    return malas


def _pip_instalar(requisitos: list[str]) -> None:
    if not requisitos:
        return
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *requisitos],
                       capture_output=True, text=True, timeout=1200)
    if r.returncode != 0:
        raise RuntimeError("no se han podido instalar sus librerías: " + (r.stderr or r.stdout).strip()[-300:])


# ------------------------------------------------------------------ instalar / quitar

def _traer(pid: str, origen: Path) -> Path:
    """Deja el paquete en una carpeta temporal dentro de datos (incluido: copia; red: zip comprobado)."""
    tmp = Path(tempfile.mkdtemp(prefix=f"paq_{pid}_", dir=config.DATOS))
    if (INCLUIDO / pid / "paquete.json").is_file():
        shutil.copytree(INCLUIDO / pid, tmp / pid, ignore=shutil.ignore_patterns("__pycache__"))
        return tmp
    x = next((x for x in _indice_red() if x["id"] == pid), None)
    if not x or not x.get("zip") or not x.get("sha256"):
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError(f"no encuentro «{pid}» en el almacén")
    url = x["zip"] if "://" in x["zip"] else _url() + "/" + x["zip"].lstrip("/")
    req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(req, timeout=60) as r:
        datos = r.read(20 * 1024 * 1024 + 1)
    if len(datos) > 20 * 1024 * 1024 or hashlib.sha256(datos).hexdigest() != str(x["sha256"]).lower():
        shutil.rmtree(tmp, ignore_errors=True)
        raise ValueError(f"el paquete «{pid}» no es el que dice el almacén (sha256 distinto): no lo instalo")
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        for n in z.namelist():
            destino = (tmp / pid / n).resolve()
            if not str(destino).startswith(str((tmp / pid).resolve())):
                shutil.rmtree(tmp, ignore_errors=True)
                raise ValueError(f"el paquete «{pid}» trae rutas raras: no lo instalo")
        z.extractall(tmp / pid)
    return tmp


def instalar(pid: str) -> dict:
    """Instala (o actualiza) un paquete. Devuelve su paquete.json. Hace falta reiniciar para que arranque."""
    config.DATOS.mkdir(parents=True, exist_ok=True)
    tmp = _traer(pid, INCLUIDO)
    try:
        p = _leer_paquete(tmp / pid)
        if not p or p["id"] != pid:
            raise ValueError(f"«{pid}» no es un paquete válido (faltan paquete.json o integracion.py)")
        if not es_libre(p.get("licencia") or ""):
            raise ValueError(f"«{p.get('nombre') or pid}» no tiene licencia libre ({p.get('licencia') or 'ninguna'}): no se instala")
        malas = revisar_requisitos(p.get("requisitos") or [])
        if malas:
            raise ValueError(f"«{p.get('nombre') or pid}» pide librerías sin licencia libre: {', '.join(malas)}. No se instala")
        _pip_instalar(p.get("requisitos") or [])
        destino = instalados_dir() / pid
        instalados_dir().mkdir(parents=True, exist_ok=True)
        if destino.exists():
            shutil.rmtree(destino)
        shutil.move(str(tmp / pid), str(destino))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    registrar()
    return p


def quitar(pid: str) -> None:
    """Quita el paquete (sus datos en Ajustes se quedan, por si se vuelve a poner)."""
    if not re.fullmatch(r"[a-z0-9_]+", pid or ""):
        raise ValueError("paquete no válido")
    shutil.rmtree(instalados_dir() / pid, ignore_errors=True)
    from . import integraciones
    integraciones.CATALOGO.pop(pid, None)


# ------------------------------------------------------------------ cargar en la casa

def modulo(pid: str):
    f = instalados_dir() / pid / "integracion.py"
    spec = importlib.util.spec_from_file_location(f"ialabhome_paquete_{pid}", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def registrar() -> list[str]:
    """Pone los paquetes instalados en el catálogo de integraciones (salen en Ajustes como las demás)."""
    from . import integraciones

    sal = []
    for pid, p in instalados().items():
        if pid in integraciones.CATALOGO and not integraciones.CATALOGO[pid].get("paquete"):
            continue                                   # nunca pisar una integración de IALABHOME
        integraciones.CATALOGO[pid] = {"nombre": p.get("nombre") or pid, "grupo": p.get("grupo") or "Almacén",
                                       "descripcion": p.get("descripcion") or "", "campos": p.get("campos") or [],
                                       "paquete": p.get("version") or True, "licencia": p.get("licencia") or ""}
        sal.append(pid)
    return sal


def arrancar(casa, secretos) -> list[str]:
    """Arranca los paquetes instalados y activos. Uno que falla no tumba a los demás ni a la casa."""
    from . import integraciones

    sal = []
    for pid in registrar():
        if not integraciones.activa(pid):
            continue
        nom = integraciones.CATALOGO[pid]["nombre"]
        try:
            provs = modulo(pid).arrancar(casa, integraciones.datos(pid, secretos), casa.log) or []
            for prov in provs:
                if hasattr(prov, "tiene") and hasattr(prov, "mandar"):
                    casa.proveedores.append(prov)
            casa.log(f"ALMACÉN · {nom} en marcha")
            sal.append(pid)
        except Exception as exc:
            casa.log(f"ALMACÉN · {nom} no arranca ({type(exc).__name__}: {exc})")
    return sal


def contesta(pid: str, valores: dict) -> tuple[bool | None, str]:
    try:
        f = getattr(modulo(pid), "contesta", None)
        return f(valores) if f else (None, "")
    except Exception as exc:
        return None, f"no lo he podido probar ({exc})"
