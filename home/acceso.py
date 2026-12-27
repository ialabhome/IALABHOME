"""Usuario y contraseña de IALABHOME.

- En cuanto la casa tiene contraseña, se pide SIEMPRE, también desde la red de casa. Solo sin
  contraseña puesta (la primera vez, para poder instalar) se entra desde casa sin ella. Quien
  quiera la casa abierta en su red lo pide con el ajuste «casa_sin_clave»: true.
- Desde fuera (lo que llega por el túnel de Cloudflare trae Cf-Connecting-Ip o
  X-Forwarded-For) hace falta entrar con usuario y contraseña. Sin contraseña puesta,
  desde fuera no se entra.
- La contraseña se guarda como PBKDF2-SHA256 con sal; las sesiones, como huella
  SHA-256 del testigo (el testigo solo lo tiene el navegador, en una cookie HttpOnly).
- 5 intentos fallidos desde una IP en 10 minutos la bloquean 10 minutos.
- Tokens de acceso (Ajustes → Tokens de acceso): para que un programa entre sin la contraseña, con la
  cabecera «Authorization: Bearer …». Se enseñan una vez al crearlos; aquí solo queda su huella SHA-256.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import threading
import time

from . import config

FICHERO = lambda: config.DATOS / "acceso.json"  # noqa: E731
SESIONES = lambda: config.DATOS / "sesiones.json"  # noqa: E731
TOKENS = lambda: config.DATOS / "tokens.json"  # noqa: E731
COOKIE = "ialabhome_sesion"
DURA = 30 * 24 * 3600
VUELTAS = 240_000
_cerrojo = threading.Lock()
_fallos: dict[str, list[float]] = {}


def _huella(clave: str, sal: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, VUELTAS).hex()


def hay_clave() -> bool:
    return FICHERO().is_file()


def poner_clave(usuario: str, clave: str) -> None:
    if len(clave) < 10:
        raise ValueError("la contraseña tiene que tener al menos 10 caracteres")
    if not usuario.strip():
        raise ValueError("falta el usuario")
    sal = secrets.token_bytes(16)
    FICHERO().write_text(json.dumps({"usuario": usuario.strip(), "sal": sal.hex(), "huella": _huella(clave, sal)}),
                         encoding="utf-8")
    SESIONES().unlink(missing_ok=True)   # contraseña nueva: fuera todas las sesiones


def de_casa(ip: str, cabeceras) -> bool:
    if cabeceras.get("Cf-Connecting-Ip") or cabeceras.get("X-Forwarded-For") or cabeceras.get("Forwarded"):
        return False
    try:
        return ipaddress.ip_address(ip).is_private
    except ValueError:
        return False


def _bloqueada(ip: str) -> bool:
    ahora = time.time()
    lista = [t for t in _fallos.get(ip, []) if ahora - t < 600]
    _fallos[ip] = lista
    return len(lista) >= 5


def entrar(ip: str, usuario: str, clave: str) -> str | None:
    """Devuelve el testigo de sesión, o None."""
    with _cerrojo:
        if _bloqueada(ip):
            raise PermissionError("demasiados intentos; espera 10 minutos")
        try:
            d = json.loads(FICHERO().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        ok = hmac.compare_digest(usuario.strip(), d["usuario"]) & hmac.compare_digest(
            _huella(clave, bytes.fromhex(d["sal"])), d["huella"])
        if not ok:
            _fallos.setdefault(ip, []).append(time.time())
            return None
        return _nueva_sesion()


def nueva_sesion() -> str:
    """Una sesión nueva (la que pide la tablet cuando se empareja con un token)."""
    with _cerrojo:
        return _nueva_sesion()


def _nueva_sesion() -> str:
    testigo = secrets.token_urlsafe(32)
    ses = _sesiones()
    ses[hashlib.sha256(testigo.encode()).hexdigest()] = time.time() + DURA
    _guardar(ses)
    return testigo


def _sesiones() -> dict:
    try:
        ses = json.loads(SESIONES().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ses = {}
    ahora = time.time()
    return {k: v for k, v in ses.items() if v > ahora}


def _guardar(ses: dict) -> None:
    SESIONES().write_text(json.dumps(ses), encoding="utf-8")


def testigo_de(cabecera_cookie: str | None) -> str | None:
    for trozo in (cabecera_cookie or "").split(";"):
        k, _, v = trozo.strip().partition("=")
        if k == COOKIE and v:
            return v
    return None


def valida(testigo: str | None) -> bool:
    if not testigo:
        return False
    with _cerrojo:
        ses = _sesiones()
        h = hashlib.sha256(testigo.encode()).hexdigest()
        if h not in ses:
            return False
        if ses[h] - time.time() < DURA / 2:          # la que se usa no caduca: tablet y móvil siguen dentro
            ses[h] = time.time() + DURA
            _guardar(ses)
        return True


def salir(testigo: str | None) -> None:
    if not testigo:
        return
    with _cerrojo:
        ses = _sesiones()
        ses.pop(hashlib.sha256(testigo.encode()).hexdigest(), None)
        _guardar(ses)


# --- tokens de acceso para programas
def _tokens() -> list[dict]:
    try:
        return list(json.loads(TOKENS().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _guardar_tokens(lista: list[dict]) -> None:
    TOKENS().write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")


def crear_token(nombre: str) -> dict:
    """Crea un token. El token en claro solo sale aquí: se enseña una vez y no se guarda."""
    nombre = " ".join(str(nombre or "").split())[:60]
    if not nombre:
        raise ValueError("ponle un nombre al token")
    token = "ialabhome_" + secrets.token_urlsafe(32)
    with _cerrojo:
        lista = _tokens()
        if any(x["nombre"].lower() == nombre.lower() for x in lista):
            raise ValueError(f"ya hay un token que se llama «{nombre}»")
        nuevo = {"id": secrets.token_hex(6), "nombre": nombre, "huella": hashlib.sha256(token.encode()).hexdigest(),
                 "creado": time.time(), "usado": 0}
        _guardar_tokens(lista + [nuevo])
    return {"id": nuevo["id"], "nombre": nombre, "token": token}


def lista_tokens() -> list[dict]:
    return [{k: x[k] for k in ("id", "nombre", "creado", "usado")} for x in _tokens()]


def borrar_token(tid: str) -> bool:
    with _cerrojo:
        lista = _tokens()
        quedan = [x for x in lista if x["id"] != tid]
        _guardar_tokens(quedan)
    return len(quedan) < len(lista)


def bearer_de(cabeceras) -> str:
    a = str(cabeceras.get("Authorization") or "")
    return a[7:].strip() if a[:7].lower() == "bearer " else ""


def valida_token(token: str | None) -> bool:
    if not token:
        return False
    huella = hashlib.sha256(token.encode()).hexdigest()
    with _cerrojo:
        lista = _tokens()
        for x in lista:
            if hmac.compare_digest(x["huella"], huella):
                if time.time() - x.get("usado", 0) > 60:       # no se escribe el fichero en cada petición
                    x["usado"] = time.time()
                    _guardar_tokens(lista)
                return True
    return False


def permitido(ip: str, cabeceras) -> bool:
    if de_casa(ip, cabeceras) and (not hay_clave() or config.leer().get("casa_sin_clave", False)):
        return True
    return valida(testigo_de(cabeceras.get("Cookie"))) or valida_token(bearer_de(cabeceras))
