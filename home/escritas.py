"""Autos escritas: «cuando se abra la puerta, enciende la luz del salón» → auto en YAML.

La frase la entiende el motor de frases (Dart, en escritas/). Se arranca una vez y se queda
abierto; se le pasa la frase con los aparatos de la casa y devuelve la auto. IALABHOME no la
guarda sola: la enseña para que la persona la revise y pulse Guardar (que además la comprueba).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading

from . import config

CARPETA = config.RAIZ / "escritas"
# servicios que sabe hacer IALABHOME con cada tipo de aparato (los que el motor puede proponer)
_SERVICIOS = {
    "light": ("turn_on", "turn_off", "toggle"), "switch": ("turn_on", "turn_off", "toggle"),
    "fan": ("turn_on", "turn_off", "toggle", "set_percentage"),
    "cover": ("open_cover", "close_cover", "stop_cover", "set_cover_position"),
    "climate": ("turn_on", "turn_off", "set_temperature", "set_hvac_mode", "set_fan_mode"),
    "select": ("select_option",), "number": ("set_value",), "button": ("press",), "lock": ("lock", "unlock"),
    "script": ("turn_on",), "automation": ("turn_on", "turn_off", "trigger"),
}


def _orden() -> list[str] | None:
    """El motor compilado si está (escritas/escritas[.exe]); si no, con `dart run`: primero el Dart
    que pone el instalador dentro de IALABHOME (dart-sdk/), si no el del sistema."""
    exe = CARPETA / ("escritas.exe" if os.name == "nt" else "escritas")
    if exe.is_file():
        return [str(exe), str(CARPETA)]
    propio = CARPETA.parent / "dart-sdk" / "bin" / ("dart.exe" if os.name == "nt" else "dart")
    dart = str(propio) if propio.is_file() else shutil.which("dart")
    if dart and (CARPETA / "bin" / "escritas.dart").is_file():
        return [dart, "run", "--verbosity=error", "bin/escritas.dart", str(CARPETA)]
    return None


class Escritas:
    def __init__(self, casa) -> None:
        self.casa = casa
        self.p: subprocess.Popen | None = None
        self._cerrojo = threading.Lock()

    @staticmethod
    def disponible() -> bool:
        return _orden() is not None

    def _arrancar(self) -> None:
        orden = _orden()
        if not orden:
            raise RuntimeError("falta el motor de frases (escritas/): instala Dart o pon el motor compilado")
        self.p = subprocess.Popen(orden, cwd=CARPETA, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            from .locales import _atar_al_padre

            _atar_al_padre(self.p)
        except Exception:  # noqa: BLE001
            pass

    def _estados(self) -> list[dict]:
        salida = []
        for eid, v in self.casa.todo().items():
            attrs = dict(v.get("attrs") or {})
            attrs["friendly_name"] = v.get("nombre") or eid
            salida.append({"entity_id": eid, "state": v.get("estado") or "", "attributes": attrs})
        return salida

    def _servicios(self) -> list[dict]:
        dominios = {eid.split(".", 1)[0] for eid in self.casa.estados}
        lista = [{"domain": d, "services": {s: {} for s in _SERVICIOS[d]}} for d in sorted(dominios) if d in _SERVICIOS]
        propios: dict[str, dict] = {}
        for nombre in getattr(self.casa, "servicios_propios", {}):
            dom, _, srv = nombre.partition(".")
            propios.setdefault(dom, {})[srv] = {}
        lista += [{"domain": d, "services": s} for d, s in propios.items()]
        return lista

    def traducir(self, frase: str, idioma: str = "es") -> dict:
        """Entiende la frase. Si la primera lectura se queda corta (palabras sin usar o sin «cuándo»), prueba
        otras formas de decir lo mismo y se queda con la que lo usa todo: la gente escribe
        «pir recibidor on por 1 minuto, enciende luz recibidor» sin «cuando» y con el tiempo delante."""
        frase = " ".join(str(frase).split())
        if not frase:
            raise ValueError("escribe qué quieres que haga la casa")
        r = self._traducir_una(frase, idioma)
        if r.get("completa") and not r.get("no_usados"):
            return r
        for otra in variantes(frase):
            r2 = self._traducir_una(otra, idioma)
            if r2.get("completa") and not r2.get("no_usados") and not r2.get("orden_directa"):
                r2["yaml"] = re.sub(r"^description: .*$", lambda _m: "description: " + json.dumps(f"«{frase}»", ensure_ascii=False),
                                    r2.get("yaml", ""), count=1, flags=re.M)
                r2.setdefault("notas", []).append(f"Lo he leído como: «{otra}»")
                return r2
        return r

    def _traducir_una(self, frase: str, idioma: str) -> dict:
        peticion = json.dumps({"frase": frase, "idioma": idioma, "estados": self._estados(),
                               "servicios": self._servicios()}, ensure_ascii=False)
        with self._cerrojo:
            for intento in (1, 2):
                if self.p is None or self.p.poll() is not None:
                    self._arrancar()
                try:
                    self.p.stdin.write(peticion + "\n")
                    self.p.stdin.flush()
                    linea = self.p.stdout.readline()
                    if linea:
                        break
                except (BrokenPipeError, OSError):
                    pass
                self.p = None
                if intento == 2:
                    raise RuntimeError("el motor de frases no contesta")
        r = json.loads(linea)
        if not r.get("ok"):
            raise RuntimeError(r.get("error") or "el motor de frases ha fallado")
        # Lo entendido en palabras, tal como lo dice el motor en el idioma elegido
        # («→ Apagar Luz cocina (pasados 5 min)»). Sin los nombres internos entre
        # corchetes y sin los «no he usado», que la pantalla enseña aparte.
        lineas = []
        for linea in (r.get("detalle") or "").splitlines():
            if not linea.strip() or linea.lstrip().startswith("⚠"):
                continue
            ids = re.findall(r"\[([^\]]+)\]\s*$", linea)
            linea = re.sub(r"\s*\[[^\]]+\]\s*$", "", linea).rstrip()
            if ids and "«" not in linea:     # el nombre que se ve en IALABHOME, entre comillas
                for eid in (x.strip() for x in ids[0].split(",")):
                    nombre = self.casa.vista(eid)["nombre"] if eid in self.casa.estados else ""
                    if nombre and nombre in linea:
                        linea = linea.replace(nombre, f"«{nombre}»", 1)
            lineas.append(linea)
        r["explicacion"] = "\n".join(lineas)
        r["yaml"] = re.sub(r"^description: .*$", lambda _m: "description: " + json.dumps(f"«{frase}»", ensure_ascii=False),
                           r.get("yaml", ""), count=1, flags=re.M)
        return r

    def parar(self) -> None:
        if self.p and self.p.poll() is None:
            self.p.terminate()


_DURACION = re.compile(r"\s*\b(?:por|durante)?\s*(\d+(?:[.,]\d+)?\s*(?:segundos?|seg|s|minutos?|min|m|horas?|h))\b", re.I)


def variantes(frase: str) -> list[str]:
    """Otras formas de la misma frase: con el tiempo («por 1 minuto») al final de lo que se hace,
    y con «cuando» delante si la primera parte es la situación. Solo se prueban; manda el motor."""
    salida: list[str] = []
    if "," in frase:
        primera, resto = frase.split(",", 1)
        m = _DURACION.search(primera)
        if m:
            sin = (primera[:m.start()] + primera[m.end():]).strip()
            salida.append(f"{sin}, {resto.strip()} {m.group(1)}")
    for f in list(salida) + [frase]:
        if not re.match(r"\s*(cuando|si|en cuanto|siempre que|cada vez que)\b", f, re.I):
            salida.append("cuando " + f)
    return [x for i, x in enumerate(salida) if x != frase and x not in salida[:i]]
