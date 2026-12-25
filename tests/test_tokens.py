"""Tokens de acceso: se crean con nombre, se enseñan una vez, dejan entrar desde fuera y se borran."""
import json
import threading
import urllib.error
import urllib.request

from home import acceso, config as cfg
from home.motor import Casa
from home.web import servidor


def test_tokens_por_la_web(tmp_path, monkeypatch):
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
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    fuera = {"Cf-Connecting-Ip": "8.8.8.8"}
    try:
        assert pedir("/api/tokens/crear", {"nombre": ""})[0] == 400
        cod, r = pedir("/api/tokens/crear", {"nombre": "Programa"})
        assert cod == 200 and r["token"].startswith("ialabhome_")
        token = r["token"]
        assert pedir("/api/tokens/crear", {"nombre": "programa"})[0] == 400              # nombre repetido
        # el token no se guarda en claro
        assert token not in (tmp_path / "tokens.json").read_text(encoding="utf-8")
        lista = pedir("/api/tokens")[1]["tokens"]
        assert [x["nombre"] for x in lista] == ["Programa"] and "token" not in lista[0] and "huella" not in lista[0]
        # desde fuera: sin token no, con token sí; uno inventado no
        assert pedir("/api/estados", cab=fuera)[0] == 401
        assert pedir("/api/estados", cab={**fuera, "Authorization": "Bearer " + token})[0] == 200
        assert pedir("/api/estados", cab={**fuera, "Authorization": "Bearer ialabhome_inventado"})[0] == 401
        assert pedir("/api/tokens")[1]["tokens"][0]["usado"] > 0
        # con un token no se crean ni se borran tokens
        assert pedir("/api/tokens/crear", {"nombre": "otro"}, {**fuera, "Authorization": "Bearer " + token})[0] == 403
        # borrado: deja de entrar
        assert pedir("/api/tokens/borrar", {"id": lista[0]["id"]})[1]["ok"]
        assert pedir("/api/estados", cab={**fuera, "Authorization": "Bearer " + token})[0] == 401
    finally:
        srv.shutdown()


def test_bearer_de():
    assert acceso.bearer_de({"Authorization": "Bearer abc"}) == "abc"
    assert acceso.bearer_de({"Authorization": "bearer  abc "}) == "abc"
    assert acceso.bearer_de({"Authorization": "Basic abc"}) == ""
    assert acceso.bearer_de({}) == ""
