"""Con contraseña puesta, se pide también desde la red de casa. Sin ella (primera vez), se entra para poder instalar."""
import json
import threading
import time
import urllib.error
import urllib.request

from home import acceso, config as cfg
from home.motor import Casa
from home.web import servidor


def test_con_clave_tambien_se_pide_en_casa(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG", tmp_path / "config.json")
    srv = servidor(Casa(), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def pedir(ruta, datos=None, cab=None):
        req = urllib.request.Request(base + ruta, data=json.dumps(datos).encode() if datos is not None else None,
                                     headers={"Content-Type": "application/json", **(cab or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read() or b"{}"), r.headers.get("Set-Cookie", "")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), ""

    try:
        # primera vez, sin contraseña: desde casa se entra (para poder instalar)
        assert pedir("/api/ajustes")[0] == 200
        assert pedir("/api/clave", {"usuario": "casa", "clave": "una-clave-larga"})[0] == 200
        # con contraseña: desde casa ya no se entra sin ella
        assert pedir("/api/ajustes")[0] == 401
        assert pedir("/api/movil/emparejar", {"nombre": "Móvil"})[0] == 401
        assert pedir("/api/tablet/emparejar", {"nombre": "Tablet"})[0] == 401
        assert pedir("/api/hola")[0] == 200                       # buscar la casa sigue libre
        # con la contraseña buena, sí
        assert pedir("/api/entrar", {"usuario": "casa", "clave": "mala-mala-mala"})[0] == 401
        cod, _, galleta = pedir("/api/entrar", {"usuario": "casa", "clave": "una-clave-larga"})
        assert cod == 200 and acceso.COOKIE in galleta
        sesion = {"Cookie": galleta.split(";")[0]}
        assert pedir("/api/ajustes", cab=sesion)[0] == 200
        assert pedir("/api/movil/emparejar", {"nombre": "Móvil"}, sesion)[0] == 200
        # con un token de Ajustes (URL + token, sin usuario ni contraseña): móvil y tablet
        token = {"Authorization": "Bearer " + acceso.crear_token("Tablet de pared")["token"]}
        malo = {"Authorization": "Bearer ialabhome_no-vale"}
        assert pedir("/api/movil/emparejar", {"nombre": "Móvil"}, malo)[0] == 401
        assert pedir("/api/tablet/emparejar", {"nombre": "Tablet"}, malo)[0] == 401
        cod, j, _ = pedir("/api/movil/emparejar", {"nombre": "Móvil 2"}, token)
        assert cod == 200 and acceso.valida(j["testigo"])
        cod, j, _ = pedir("/api/tablet/emparejar", {"nombre": "Tablet"}, token)
        assert cod == 200 and j["ok"] and acceso.valida(j["testigo"])
        assert pedir("/api/ajustes", cab={"Cookie": f"{acceso.COOKIE}={j['testigo']}"})[0] == 200
        # quien la quiera abierta en su red, lo pide
        cfg.guardar({"casa_sin_clave": True})
        assert pedir("/api/ajustes")[0] == 200
    finally:
        srv.shutdown()


def test_la_sesion_que_se_usa_no_caduca(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG", tmp_path / "config.json")
    acceso.poner_clave("casa", "una-clave-larga")
    t = acceso.entrar("10.0.0.2", "casa", "una-clave-larga")
    ses = acceso._sesiones()                                       # noqa: SLF001
    h = next(iter(ses))
    ses[h] = time.time() + 3600                                    # le queda una hora
    acceso._guardar(ses)                                           # noqa: SLF001
    assert acceso.valida(t)
    assert acceso._sesiones()[h] > time.time() + acceso.DURA - 60  # noqa: SLF001  usarla la renueva entera
