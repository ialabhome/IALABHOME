"""Actualizar IALABHOME desde su GitHub, sin imagen nueva ni reinstalar.

- Hay versión nueva cuando el version.json publicado es mayor que el de esta casa. Cada versión es una etiqueta vX.
- Solo se bajan los ficheros que cambian, y cada uno se comprueba con su huella (la de git) antes de ponerlo.
- Antes de cambiar nada se prueba que lo nuevo carga. Lo de antes se guarda; si la nueva no arranca, home/vuelta.py la devuelve.
- Los datos de la casa (datos/), la red Zigbee, el motor de integraciones y lo instalado aparte no se tocan.
- A GitHub solo se le pide el fichero: no se manda nada de la casa.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import config, vuelta

SITIO = "ialabhome/IALABHOME"
# lo que una casa no usa (apps, pruebas, manual) o necesita instalarse aparte (Zigbee y MQTT con npm)
FUERA = ("datos/", "venv/", "motor/", "dart-sdk/", "cloudflared/", "apps/", "tests/", "manual/", "herramientas/", "broker/", "zigbee/", ".git", "README")
MODOS = {"avisar", "solas", "no"}
_cerrojo = threading.Lock()
marcha: dict = {"va": False, "texto": "", "error": ""}


class NoSePuede(RuntimeError):
    pass


def _baja(url: str, tope: int = 60_000_000) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "IALABHOME"}), timeout=30) as r:
            d = r.read(tope + 1)
    except (OSError, urllib.error.URLError) as exc:
        raise NoSePuede("no he podido llegar a GitHub, prueba más tarde") from exc
    if len(d) > tope:
        raise NoSePuede("un fichero es demasiado grande")
    return d


def crudo(etiqueta: str, ruta: str) -> str:
    return f"{os.environ.get('IALABHOME_ACT_FICHEROS') or 'https://raw.githubusercontent.com'}/{SITIO}/{etiqueta}/{urllib.parse.quote(ruta)}"


def arbol(etiqueta: str) -> str:
    return f"{os.environ.get('IALABHOME_ACT_LISTA') or 'https://api.github.com'}/repos/{SITIO}/git/trees/{etiqueta}?recursive=1"


def numero(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v or "0").split("."))
    except ValueError:
        return (0,)


def version() -> str:
    try:
        return str(json.loads((config.RAIZ / "version.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        return ""


def _f_vista():
    return vuelta.carpeta() / "vista.json"


def _vista() -> dict:
    try:
        return json.loads(_f_vista().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def buscar() -> dict:
    """Mira si hay versión nueva y lo apunta."""
    try:
        d = json.loads(_baja(crudo("main", "version.json"), 200_000))
        if not all(x.isdigit() for x in str(d["version"]).split(".")):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise NoSePuede("la versión publicada no se entiende") from exc
    vuelta.carpeta().mkdir(parents=True, exist_ok=True)
    _f_vista().write_text(json.dumps({**_vista(), "version": str(d["version"]), "novedades": d.get("novedades") or {}, "ts": time.time()}, ensure_ascii=False), encoding="utf-8")
    return ficha()


def ficha() -> dict:
    v, mia, e, c = _vista(), version(), vuelta.estado(), config.leer()
    hay = numero(v.get("version")) > numero(mia)
    return {"ok": True, "version": mia, "nueva": v.get("version") if hay else "", "novedades": (v.get("novedades") or {}) if hay else {}, "mirado": v.get("ts") or 0,
            "modo": c.get("actualizaciones") if c.get("actualizaciones") in MODOS else "avisar", "hora": int(c.get("actualizar_hora", 4)),
            "fase": e.get("fase") or "", "motivo": e.get("motivo") or "", "rota": e.get("rota") or "", "anterior": e.get("de") if (vuelta.carpeta() / "anterior" / "lista.json").is_file() and e.get("fase") != "vuelta" else None,
            "no_tocar": sorted(no_tocar()), "marcha": dict(marcha)}


def no_tocar() -> set:
    """Ficheros que esta casa tiene a su manera: las actualizaciones los dejan como están."""
    try:
        return {str(x) for x in json.loads((vuelta.carpeta() / "no_tocar.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        return set()


def huella(d: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(d) + d, usedforsecurity=False).hexdigest()


def _igual(f, sha: str) -> bool:
    try:
        d = f.read_bytes()
    except OSError:
        return False
    lf = d.replace(b"\r\n", b"\n")
    return sha in {huella(d), huella(lf), huella(lf.replace(b"\n", b"\r\n"))}      # con saltos de Windows o de Linux es lo mismo


def cambios(etiqueta: str) -> list[dict]:
    """Los ficheros de esa versión que en esta casa faltan o son distintos."""
    try:
        t = json.loads(_baja(arbol(etiqueta)))
    except ValueError as exc:
        raise NoSePuede("GitHub no ha dado la lista de ficheros") from exc
    if t.get("truncated") or not isinstance(t.get("tree"), list):
        raise NoSePuede("GitHub no ha dado la lista de ficheros entera")
    quietos, sale = no_tocar(), []
    for x in t["tree"]:
        r = str(x.get("path"))
        if x.get("type") != "blob" or x.get("mode") == "120000" or r.startswith(FUERA) or r in quietos:
            continue
        if r.startswith("/") or "\\" in r or ":" in r or ".." in r.split("/"):
            raise NoSePuede("la lista de ficheros no es de fiar")
        if not _igual(config.RAIZ / r, x["sha"]):
            sale.append({"ruta": r, "sha": x["sha"], "pesa": int(x.get("size") or 0)})
    return sale


def _di(texto: str) -> None:
    marcha["texto"] = texto


def _prueba(lista: list[dict], nueva) -> None:
    """¿Lo nuevo se lee y carga? Se monta el programa entero aparte y se carga con el Python de la casa."""
    for x in lista:
        if x["ruta"].endswith(".py"):
            try:
                ast.parse((nueva / x["ruta"]).read_bytes())
            except (SyntaxError, ValueError) as exc:
                raise NoSePuede(f"la versión nueva viene mal ({x['ruta']})") from exc
    junto = vuelta.carpeta() / "prueba"
    shutil.rmtree(junto, ignore_errors=True)
    try:
        shutil.copytree(config.RAIZ / "home", junto / "home", ignore=shutil.ignore_patterns("__pycache__"))
        for x in lista:
            if x["ruta"].startswith("home/"):
                vuelta.copia(nueva / x["ruta"], junto / x["ruta"])
        r = subprocess.run([sys.executable, "-B", "-c", "from home import web, motor, integraciones, vuelta, actualizar"], cwd=junto, capture_output=True, text=True, timeout=180,
                           env={**os.environ, "IALABHOME_RAIZ": str(junto), "IALABHOME_DATOS": str(junto / "datos"), "PYTHONPATH": str(junto)})
        if r.returncode:
            raise NoSePuede("la versión nueva no carga en este equipo: " + (r.stderr.strip().splitlines() or ["?"])[-1][:160])
    finally:
        shutil.rmtree(junto, ignore_errors=True)


def poner(casa=None) -> str:
    """Baja, prueba y pone la versión nueva. Devuelve la versión puesta; el reinicio lo hace quien llama."""
    f = buscar()
    if not f["nueva"]:
        raise NoSePuede("ya tienes la última versión")
    v, et = f["nueva"], "v" + f["nueva"]
    _di("Mirando qué ha cambiado…")
    lista = cambios(et)
    if not any(x["ruta"] == "version.json" for x in lista):
        raise NoSePuede("la versión nueva aún no está entera en GitHub, prueba en un rato")
    pesa, base = sum(x["pesa"] for x in lista), vuelta.carpeta()
    if shutil.disk_usage(config.RAIZ).free < 3 * pesa + 400_000_000:
        raise NoSePuede("queda poco sitio en el disco")
    nueva = base / "nueva"
    shutil.rmtree(nueva, ignore_errors=True)
    hechos = [0]

    def una(x: dict) -> None:
        d = _baja(crudo(et, x["ruta"]))
        if huella(d) != x["sha"]:
            raise NoSePuede(f"un fichero no ha llegado bien ({x['ruta']}), prueba otra vez")
        a = nueva / x["ruta"]
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_bytes(d)
        hechos[0] += 1
        _di(f"Bajando {hechos[0]} de {len(lista)}…")
    with ThreadPoolExecutor(6) as hilos:
        list(hilos.map(una, lista))
    rutas = [x["ruta"] for x in lista]
    if json.loads((nueva / "version.json").read_text(encoding="utf-8")).get("version") != v:
        raise NoSePuede("la versión nueva aún no está entera en GitHub, prueba en un rato")
    if "requirements.txt" in rutas:
        _di("Poniendo las librerías nuevas…")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-cache-dir", "-r", str(nueva / "requirements.txt")], capture_output=True, text=True, timeout=1500)
        if r.returncode:
            raise NoSePuede("no he podido poner las librerías nuevas")
    _di("Probando la versión nueva…")
    _prueba(lista, nueva)

    _di("Guardando la de ahora…")
    antes = base / "anterior"
    shutil.rmtree(antes, ignore_errors=True)
    lleva = {"cambiados": [r for r in rutas if (config.RAIZ / r).is_file()], "nuevos": [r for r in rutas if not (config.RAIZ / r).exists()]}
    for r in lleva["cambiados"]:
        vuelta.copia(config.RAIZ / r, antes / "ficheros" / r)
    antes.mkdir(parents=True, exist_ok=True)
    (antes / "lista.json").write_text(json.dumps(lleva, ensure_ascii=False), encoding="utf-8")
    vuelta.apunta(fase="probando", de=version(), a=v, intentos=0, motivo="", rota="", ts=time.time())
    _di("Poniéndola…")
    try:
        for r in sorted(rutas, key=lambda r: r == "version.json"):       # la versión, lo último
            vuelta.copia(nueva / r, config.RAIZ / r)
    except OSError as exc:
        vuelta.restaura("no se pudo escribir en el disco")
        raise NoSePuede("no he podido escribir los ficheros; sigue la de antes") from exc
    shutil.rmtree(nueva, ignore_errors=True)
    dart = config.RAIZ / "dart-sdk" / "bin" / ("dart.exe" if os.name == "nt" else "dart")
    if dart.is_file() and any(r.startswith("escritas/") for r in rutas):
        subprocess.run([str(dart), "pub", "get", "--offline"], cwd=config.RAIZ / "escritas", capture_output=True, check=False, timeout=300, env={**os.environ, "HOME": str(config.RAIZ)})
    if casa is not None:
        casa.log(f"ACTUALIZAR · puesta la {v} ({len(rutas)} ficheros); reinicio")
    return v


def reiniciar(casa) -> None:
    casa.guardar_estados()
    if getattr(casa, "solar", None):
        casa.solar.guardar()
    for proc in casa.locales:
        proc.parar()
    time.sleep(1.5)
    os._exit(3)


def en_marcha(casa, que) -> bool:
    """Lanza «poner» o «volver» aparte y reinicia al acabar. False si ya hay una en marcha."""
    if not _cerrojo.acquire(blocking=False):
        return False
    marcha.update(va=True, texto="Empezando…", error="")

    def hilo() -> None:
        try:
            if que == "volver":
                _di("Volviendo a la de antes…")
                if not vuelta.restaura("la quitaste tú"):
                    raise NoSePuede("no hay ninguna versión de antes guardada")
                casa.log("ACTUALIZAR · se vuelve a la versión de antes; reinicio")
            else:
                poner(casa)
            _di("Reiniciando… la página vuelve sola.")
            time.sleep(2.5)
            reiniciar(casa)
        except Exception as exc:  # noqa: BLE001
            marcha.update(va=False, texto="", error=str(exc) if isinstance(exc, NoSePuede) else f"no ha salido ({exc})")
            casa.log(f"ACTUALIZAR · {marcha['error']}")
        finally:
            shutil.rmtree(vuelta.carpeta() / "nueva", ignore_errors=True)
            _cerrojo.release()
    threading.Thread(target=hilo, name="actualizar", daemon=True).start()
    return True


def vigilar(casa, avisar) -> None:
    """Mira dos veces al día. Según Ajustes: avisa una vez por versión, la pone sola a su hora o no hace nada."""
    e = vuelta.estado()
    if e.get("fase") == "vuelta" and not e.get("avisado"):
        vuelta.apunta(avisado=True)
        if e.get("motivo") != "la quitaste tú":
            avisar(f"La versión {e.get('rota')} no iba bien ({e.get('motivo')}). He vuelto sola a la de antes.")
    time.sleep(600)
    mirado = 0.0
    while True:
        try:
            f = ficha()
            if f["modo"] != "no" and time.time() - mirado > 12 * 3600:
                mirado, f = time.time(), buscar()
            if f["nueva"] and f["nueva"] != f["rota"]:
                if f["modo"] == "solas" and time.localtime().tm_hour == f["hora"]:
                    en_marcha(casa, "poner")
                elif f["modo"] == "avisar" and _vista().get("avisada") != f["nueva"]:
                    _f_vista().write_text(json.dumps({**_vista(), "avisada": f["nueva"]}, ensure_ascii=False), encoding="utf-8")
                    avisar(f"Hay una versión nueva de IALABHOME ({f['nueva']}). Se pone en Ajustes → Actualizaciones.")
        except NoSePuede:
            pass
        except Exception as exc:  # noqa: BLE001
            casa.log(f"ACTUALIZAR · {exc}")
        time.sleep(1200)
