"""Copia de seguridad diaria de la casa y «volver a un día» con un botón.

Cada noche se guarda en datos/copias un .tar.gz con todo lo que la casa ha aprendido o le han puesto:
autos, scripts, panel, nombres, ajustes e integraciones (con sus claves), aparatos guardados, historial,
plano y la red Zigbee (zigbee/data). Los registros (.log) y la caché de imágenes no van: se rehacen solos.

Restaurar no pisa nada con la casa en marcha: deja apuntada la copia elegida y reinicia; al arrancar,
antes de que Zigbee ni nada abra sus ficheros, guarda una copia de cómo estaba («antes de restaurar»,
por si hay que deshacer) y pone la elegida.
"""
from __future__ import annotations

import re
import tarfile
import time
from pathlib import Path

from . import config

NOMBRE = re.compile(r"^copia_\d{8}_\d{6}(_[a-z_]+)?\.tar\.gz$")
FUERA = {"copias", "cache_imagenes"}          # dentro de datos/, lo que no se copia
MOTIVOS = {"diaria": "Diaria", "a_mano": "Hecha a mano", "antes_de_restaurar": "Antes de restaurar",
           "antes_de_cambiar": "Antes de cambiar un aparato"}


def carpeta() -> Path:
    d = config.DATOS / "copias"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _zigbee() -> Path:
    return config.RAIZ / "zigbee" / "data"


def _vale(p: Path) -> bool:
    return not p.name.endswith(".log") and p.name not in ("log",)


def _anadir(tar: tarfile.TarFile, raiz: Path, nombre_en_copia: str, fuera: set[str]) -> None:
    if not raiz.is_dir():
        return
    for p in sorted(raiz.rglob("*")):
        rel = p.relative_to(raiz)
        if rel.parts[0] in fuera or not p.is_file() or not all(_vale(Path(x)) for x in rel.parts):
            continue
        tar.add(p, arcname=f"{nombre_en_copia}/{rel.as_posix()}", recursive=False)


def hacer(motivo: str = "diaria") -> dict:
    """Hace una copia ahora. Devuelve sus datos (nombre, tamaño…)."""
    nombre = f"copia_{time.strftime('%Y%m%d_%H%M%S')}_{motivo}.tar.gz"
    destino = carpeta() / nombre
    tmp = destino.with_suffix(".parcial")
    with tarfile.open(tmp, "w:gz") as tar:
        _anadir(tar, config.DATOS, "datos", FUERA)
        _anadir(tar, _zigbee(), "zigbee", set())
    tmp.replace(destino)
    return _ficha(destino)


def _ficha(p: Path) -> dict:
    m = re.match(r"copia_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})_?([a-z_]*)", p.name)
    motivo = m.group(7) if m else ""
    return {"nombre": p.name, "fecha": f"{m.group(3)}/{m.group(2)}/{m.group(1)} {m.group(4)}:{m.group(5)}" if m else "",
            "motivo": MOTIVOS.get(motivo, motivo), "mb": round(p.stat().st_size / 1_048_576, 1)}


def lista() -> list[dict]:
    return [_ficha(p) for p in sorted(carpeta().glob("copia_*.tar.gz"), reverse=True)]


def ruta(nombre: str) -> Path:
    if not NOMBRE.match(nombre or ""):
        raise ValueError("esa copia no existe")
    p = carpeta() / nombre
    if not p.is_file():
        raise ValueError("esa copia no existe")
    return p


def limpiar(dias: float) -> int:
    """Borra las copias diarias más viejas que «dias». Las hechas a mano y las de antes de restaurar se quedan
    hasta que pasen el doble, por si acaso. Nunca deja la casa sin ninguna copia."""
    todas = sorted(carpeta().glob("copia_*.tar.gz"))
    ahora, n = time.time(), 0
    for p in todas[:-1]:
        limite = dias * 86400 * (1 if p.name.endswith("_diaria.tar.gz") else 2)
        if ahora - p.stat().st_mtime > limite:
            p.unlink(missing_ok=True)
            n += 1
    return n


def _pendiente() -> Path:
    return carpeta() / "restaurar.txt"


def pedir_restaurar(nombre: str) -> None:
    p = ruta(nombre)
    try:                                           # que se pueda leer antes de reiniciar por ella
        with tarfile.open(p, "r:gz") as tar:
            tar.getmembers()
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise ValueError(f"la copia está dañada ({exc})") from exc
    _pendiente().write_text(nombre, encoding="utf-8")


def aplicar_pendiente() -> str:
    """Al arrancar: si hay una copia pedida, la pone (guardando antes cómo estaba). Devuelve qué hizo."""
    f = _pendiente()
    if not f.is_file():
        return ""
    nombre = f.read_text(encoding="utf-8").strip()
    f.unlink(missing_ok=True)
    try:
        p = ruta(nombre)
        antes = hacer("antes_de_restaurar")
        destinos = {"datos": config.DATOS, "zigbee": _zigbee()}
        n = 0
        with tarfile.open(p, "r:gz") as tar:
            for m in tar.getmembers():
                partes = Path(m.name).parts
                if not m.isfile() or len(partes) < 2 or partes[0] not in destinos or ".." in partes or Path(m.name).is_absolute():
                    continue
                destino = destinos[partes[0]].joinpath(*partes[1:])
                destino.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(m) as origen:
                    tmp = destino.with_name(destino.name + ".restaurando")
                    tmp.write_bytes(origen.read())
                    tmp.replace(destino)
                n += 1
        return f"COPIAS · casa vuelta a la copia {_ficha(p)['fecha']} ({n} ficheros). Cómo estaba antes: {antes['nombre']}"
    except Exception as exc:  # noqa: BLE001
        return f"COPIAS · no pude volver a la copia {nombre}: {exc}"
