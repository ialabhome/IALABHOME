"""El guardián de las actualizaciones: si la versión nueva no arranca, vuelve sola a la de antes.

Se carga lo primero de todo y solo usa piezas de Python: tiene que funcionar aunque lo demás esté roto.
Estado en datos/actualizar/estado.json: fase «probando» (recién puesta), «bien» o «vuelta» (se volvió atrás).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

RAIZ = Path(os.environ.get("IALABHOME_RAIZ") or Path(__file__).resolve().parent.parent)
DATOS = Path(os.environ.get("IALABHOME_DATOS") or RAIZ / "datos")
ARRANQUES, ESPERA, CALMA = 3, 300, 60        # arranques fallidos, segundos para contestar y segundos seguidos bien


def carpeta() -> Path:
    return DATOS / "actualizar"


def estado() -> dict:
    try:
        d = json.loads((carpeta() / "estado.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def apunta(**k) -> dict:
    d = {**estado(), **k}
    carpeta().mkdir(parents=True, exist_ok=True)
    t = carpeta() / "estado.nuevo"
    t.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(t, carpeta() / "estado.json")
    return d


def copia(de: Path, a: Path) -> None:
    """De golpe: nunca queda un fichero a medias aunque se vaya la luz."""
    a.parent.mkdir(parents=True, exist_ok=True)
    t = a.with_name(a.name + ".nuevo~")
    shutil.copyfile(de, t)
    if a.exists():
        shutil.copymode(a, t)
    os.replace(t, a)


def restaura(motivo: str) -> bool:
    """Pone otra vez los ficheros de antes (datos/actualizar/anterior). Los datos de la casa no se tocan."""
    e, antes = estado(), carpeta() / "anterior"
    if not (antes / "lista.json").is_file():
        return False
    lista = json.loads((antes / "lista.json").read_text(encoding="utf-8"))
    for r in lista["cambiados"]:
        copia(antes / "ficheros" / r, RAIZ / r)
    for r in lista["nuevos"]:
        (RAIZ / r).unlink(missing_ok=True)
    if "requirements.txt" in lista["cambiados"]:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-cache-dir", "-r", str(RAIZ / "requirements.txt")], check=False, timeout=1500)
    apunta(fase="vuelta", motivo=motivo, version=e.get("de"), rota=e.get("a"), ts=time.time())
    return True


def _contesta() -> bool:
    try:
        puerto = int(json.loads((DATOS / "config.json").read_text(encoding="utf-8")).get("puerto") or 8124)
    except (OSError, ValueError):
        puerto = 8124
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/hola", timeout=5) as r:
            return r.status == 200
    except OSError:
        return False


def _vigila() -> None:
    t0, bien = time.time(), None
    while True:
        time.sleep(3)
        if _contesta():
            bien = bien or time.time()
            if time.time() - bien >= CALMA:
                apunta(fase="bien", intentos=0, ts=time.time())
                return
        else:
            bien = None
            if time.time() - t0 > ESPERA:
                restaura("la pantalla no contestaba")
                os._exit(3)


def al_arrancar() -> None:
    e = estado()
    if e.get("fase") != "probando":
        return
    n = int(e.get("intentos") or 0) + 1
    apunta(intentos=n)
    if n > ARRANQUES and restaura("no arrancaba"):
        os._exit(3)                                     # el servicio la vuelve a arrancar, ya con la de antes
    threading.Thread(target=_vigila, name="actualizacion", daemon=True).start()
