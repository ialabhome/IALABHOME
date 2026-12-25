"""Cámaras: cualquier cámara con RTSP, foto JPEG por HTTP o vídeo MJPEG.

Se añaden en Ajustes → Cámaras (nombre, dirección, usuario y clave). La foto se saca:
- RTSP (rtsp://…): con ffmpeg, un fotograma.
- HTTP (http://…): si devuelve una JPEG, esa; si es MJPEG (vídeo por HTTP), el primer fotograma.

Cada cámara es una entidad camera.<nombre> («idle» si contesta, «unavailable» si no).
La lista vive en datos/camaras.json, en la carpeta privada de IALABHOME (lleva las claves).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from .config import DATOS

FICHERO = DATOS / "camaras.json"
CADA = 300            # cada cuánto se comprueba que contestan
VIGENCIA = 2.0        # segundos que vale una foto ya sacada (varias pantallas a la vez)
TIEMPO = 12           # segundos máximos para sacar una foto


class ErrorCamara(Exception):
    pass


def _slug(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "camara"


def _con_usuario(url: str, usuario: str, clave: str) -> str:
    """Mete usuario y clave en una dirección rtsp:// si no los lleva ya."""
    if not usuario:
        return url
    p = urllib.parse.urlsplit(url)
    if p.username:
        return url
    cred = urllib.parse.quote(usuario, safe="") + (":" + urllib.parse.quote(clave, safe="") if clave else "")
    return urllib.parse.urlunsplit((p.scheme, f"{cred}@{p.netloc}", p.path, p.query, p.fragment))


def _primer_jpeg(datos: bytes) -> bytes | None:
    i = datos.find(b"\xff\xd8")
    if i < 0:
        return None
    j = datos.find(b"\xff\xd9", i + 2)
    return datos[i:j + 2] if j > 0 else None


def foto(url: str, usuario: str = "", clave: str = "", ffmpeg: str | None = None) -> bytes:
    """Una foto JPEG de la cámara, o ErrorCamara con el motivo en castellano."""
    url = (url or "").strip()
    if not url:
        raise ErrorCamara("falta la dirección de la cámara")
    esquema = urllib.parse.urlsplit(url).scheme.lower()
    if esquema in ("rtsp", "rtsps", "rtmp"):
        ff = ffmpeg or shutil.which("ffmpeg")
        if not ff:
            raise ErrorCamara("falta ffmpeg en este equipo (en Linux: sudo apt install ffmpeg)")
        orden = [ff, "-hide_banner", "-loglevel", "error"]
        if esquema.startswith("rtsp"):
            orden += ["-rtsp_transport", "tcp"]
        orden += ["-i", _con_usuario(url, usuario, clave), "-frames:v", "1", "-q:v", "5", "-f", "image2", "-vcodec", "mjpeg", "pipe:1"]
        try:
            r = subprocess.run(orden, capture_output=True, timeout=TIEMPO)
        except subprocess.TimeoutExpired:
            raise ErrorCamara("la cámara no ha mandado imagen a tiempo") from None
        jpg = _primer_jpeg(r.stdout)
        if not jpg:
            err = r.stderr.decode("utf-8", "replace").strip().splitlines()
            motivo = err[-1] if err else "sin imagen"
            if "401" in motivo or "Unauthorized" in motivo:
                motivo = "usuario o clave mal"
            elif "Connection refused" in motivo or "timed out" in motivo.lower() or "No route" in motivo:
                motivo = "no contesta en esa dirección"
            raise ErrorCamara(motivo)
        return jpg
    if esquema in ("http", "https"):
        gestor = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        if usuario:
            gestor.add_password(None, url, usuario, clave)
        abrir = urllib.request.build_opener(urllib.request.HTTPBasicAuthHandler(gestor),
                                            urllib.request.HTTPDigestAuthHandler(gestor))
        try:
            with abrir.open(url, timeout=TIEMPO) as resp:
                tipo = (resp.headers.get("Content-Type") or "").lower()
                if "multipart" in tipo:      # MJPEG: leer hasta tener un fotograma entero
                    buf = b""
                    fin = time.time() + TIEMPO
                    while time.time() < fin and len(buf) < 4_000_000:
                        trozo = resp.read(16384)
                        if not trozo:
                            break
                        buf += trozo
                        jpg = _primer_jpeg(buf)
                        if jpg:
                            return jpg
                    raise ErrorCamara("el vídeo MJPEG no ha mandado ninguna imagen entera")
                datos = resp.read(8_000_000)
        except urllib.error.HTTPError as exc:
            raise ErrorCamara("usuario o clave mal" if exc.code == 401 else f"la cámara contesta {exc.code}") from None
        except (urllib.error.URLError, OSError) as exc:
            raise ErrorCamara(f"no contesta en esa dirección ({getattr(exc, 'reason', exc)})") from None
        jpg = _primer_jpeg(datos)
        if not jpg:
            raise ErrorCamara("esa dirección no devuelve una imagen (busca la de «snapshot» o la de vídeo RTSP de tu cámara)")
        return jpg
    raise ErrorCamara("la dirección tiene que empezar por rtsp:// o http://")


def leer_lista(fichero: Path = FICHERO) -> list[dict]:
    try:
        d = json.loads(fichero.read_text(encoding="utf-8"))
        return [c for c in d if isinstance(c, dict) and c.get("id") and c.get("url")]
    except (OSError, ValueError):
        return []


def escribir_lista(lista: list[dict], fichero: Path = FICHERO) -> None:
    fichero.parent.mkdir(parents=True, exist_ok=True)
    tmp = fichero.with_suffix(".tmp")
    tmp.write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except OSError:
        pass
    tmp.replace(fichero)


class Camaras:
    """Proveedor del motor: las entidades camera.* y sus fotos."""

    def __init__(self, casa, fichero: Path = FICHERO, sacar=foto) -> None:
        self.casa, self.fichero, self.sacar = casa, fichero, sacar
        self.lista = leer_lista(fichero)
        self._cache: dict[str, tuple[float, bytes]] = {}
        self._cerrojo = threading.Lock()
        self._parar = threading.Event()
        for c in self.lista:
            self._publicar(c, None)

    # ---- lista ----
    def publica(self) -> list[dict]:
        """La lista para la pantalla: sin la clave."""
        return [{"id": c["id"], "nombre": c.get("nombre") or c["id"], "url": _sin_clave(c["url"]),
                 "usuario": c.get("usuario", ""), "tiene_clave": bool(c.get("clave")),
                 "estado": (self.casa.estados.get(c["id"]) or {}).get("state")} for c in self.lista]

    def guardar(self, datos: dict) -> str:
        nombre = str(datos.get("nombre") or "").strip()
        url = str(datos.get("url") or "").strip()
        if not nombre or not url:
            raise ErrorCamara("pon el nombre y la dirección")
        cid = str(datos.get("id") or "").strip()
        viejo = next((c for c in self.lista if c["id"] == cid), None) if cid else None
        if url == "__igual__":           # la pantalla no enseña la clave de la dirección: se queda la de antes
            if not viejo:
                raise ErrorCamara("pon la dirección")
            url = viejo["url"]
        if not viejo:
            base = f"camera.{_slug(nombre)}"
            cid, n = base, 2
            while any(c["id"] == cid for c in self.lista) or (cid in self.casa.estados and (self.casa.fuente or {}).get(cid) not in ("copia", "guardado", "camaras")):
                cid, n = f"{base}_{n}", n + 1
        clave = str(datos.get("clave") or "")
        nuevo = {"id": cid, "nombre": nombre, "url": url, "usuario": str(datos.get("usuario") or "").strip(),
                 "clave": clave or (viejo or {}).get("clave", "")}
        with self._cerrojo:
            self.lista = [c for c in self.lista if c["id"] != cid] + [nuevo]
            escribir_lista(self.lista, self.fichero)
            self._cache.pop(cid, None)
        self.casa.nombres[cid] = nombre
        self.comprobar(nuevo)
        return cid

    def borrar(self, cid: str) -> bool:
        with self._cerrojo:
            antes = len(self.lista)
            self.lista = [c for c in self.lista if c["id"] != cid]
            if len(self.lista) == antes:
                return False
            escribir_lista(self.lista, self.fichero)
        self.casa.olvidar(cid)      # fuera del todo: ni en la pantalla ni al volver a arrancar
        return True

    def importar(self, yaml_camaras) -> int:
        """Las cámaras escritas a mano en la instalación anterior (ffmpeg, generic, mjpeg), con su mismo nombre."""
        n = 0
        for c in yaml_camaras if isinstance(yaml_camaras, list) else []:
            if not isinstance(c, dict):
                continue
            if "camera." + _slug(str(c.get("name") or "")) in getattr(self.casa, "borradas", ()):
                continue
            plat = str(c.get("platform") or "")
            url = ""
            if plat == "ffmpeg":
                m = re.search(r"-i\s+(\S+)", str(c.get("input") or ""))
                url = m.group(1) if m else str(c.get("input") or "").strip()
            elif plat in ("generic", "mjpeg"):
                url = str(c.get("stream_source") or c.get("mjpeg_url") or c.get("still_image_url") or "")
            if not url or "{{" in url:
                continue
            nombre = str(c.get("name") or plat)
            cid = f"camera.{_slug(nombre)}"
            if any(x["id"] == cid for x in self.lista):
                continue
            self.lista.append({"id": cid, "nombre": nombre, "url": url,
                               "usuario": str(c.get("username") or ""), "clave": str(c.get("password") or "")})
            self.casa.nombres.setdefault(cid, nombre)
            n += 1
        if n:
            escribir_lista(self.lista, self.fichero)
            for c in self.lista:
                self._publicar(c, None)
        return n

    # ---- fotos ----
    def foto_de(self, cid: str) -> bytes:
        c = next((x for x in self.lista if x["id"] == cid or cid in (x.get("alias") or [])), None)
        if not c:
            raise ErrorCamara("esa cámara no está en Ajustes → Cámaras")
        cid = c["id"]
        ahora = time.time()
        guardada = self._cache.get(cid)
        if guardada and ahora - guardada[0] < VIGENCIA:
            return guardada[1]
        try:
            jpg = self.sacar(c["url"], c.get("usuario", ""), c.get("clave", ""))
        except ErrorCamara as exc:
            self._publicar(c, str(exc))
            raise
        self._cache[cid] = (ahora, jpg)
        self._publicar(c, None, ok=True)
        return jpg

    def comprobar(self, c: dict) -> None:
        try:
            self.foto_de(c["id"])
        except ErrorCamara:
            pass

    def _publicar(self, c: dict, error: str | None, ok: bool = False) -> None:
        estado = "idle" if ok else ("unavailable" if error else (self.casa.estados.get(c["id"]) or {}).get("state") or "unknown")
        attrs = {"friendly_name": c.get("nombre") or c["id"]}
        if error:
            attrs["error"] = error
        for eid in [c["id"], *(c.get("alias") or [])]:    # las otras imágenes de la misma cámara (venían de HASS)
            self.casa.desde_directo(eid, {"state": estado, "attributes": attrs}, "camaras")

    # ---- vigilancia ----
    def traer_pendientes(self, fichero: Path | None = None) -> int:
        """Las cámaras ONVIF que venían de Home Assistant: se le pregunta a cada una su dirección de foto o
        vídeo y se ponen con el entity_id que tenían allí. Las que no contestan se prueban en el próximo arranque."""
        from . import onvif as _onvif

        f = fichero or (Path(self.fichero).parent / "camaras_pendiente.json")
        try:
            lista = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        quedan, n = [], 0
        for p in lista if isinstance(lista, list) else []:
            try:
                ficha = _onvif.ficha(str(p["onvif"]), str(p.get("usuario") or ""), str(p.get("clave") or ""))
                if not ficha.get("url"):
                    raise _onvif.ErrorOnvif("no da dirección de foto ni de vídeo")
            except Exception as exc:  # noqa: BLE001 - apagada, sin red, clave cambiada...
                quedan.append(p)
                self.casa.log(f"CÁMARAS · «{p.get('nombre')}» aún no: {exc}")
                continue
            cid = str(p.get("hass") or f"camera.{_slug(p.get('nombre') or 'camara')}")
            if not any(c["id"] == cid for c in self.lista):
                with self._cerrojo:
                    self.lista.append({"id": cid, "nombre": str(p.get("nombre") or cid), "url": ficha["url"],
                                       "usuario": str(p.get("usuario") or ""), "clave": str(p.get("clave") or ""),
                                       **({"alias": [str(x) for x in p["alias"]]} if p.get("alias") else {})})
                    escribir_lista(self.lista, self.fichero)
                self.casa.nombres.setdefault(cid, str(p.get("nombre") or cid))
                n += 1
                self.casa.log(f"CÁMARAS · «{p.get('nombre')}» puesta")
        if quedan:
            f.write_text(json.dumps(quedan, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(f, 0o600)
            except OSError:
                pass
        else:
            f.unlink(missing_ok=True)
        return n

    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name="camaras", daemon=True).start()

    def _bucle(self) -> None:
        while not self._parar.wait(5 if not self._cache else CADA):
            for c in list(self.lista):
                self.comprobar(c)


def _sin_clave(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    if p.password:
        url = urllib.parse.urlunsplit((p.scheme, f"{p.username}:***@{p.hostname}" + (f":{p.port}" if p.port else ""), p.path, p.query, p.fragment))
    return re.sub(r"(password|pass|pwd|clave)=([^&_]+)", r"\1=***", url, flags=re.I)
