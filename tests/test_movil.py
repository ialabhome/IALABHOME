"""La app del móvil: buscar la casa, emparejar, avisos y quitar el móvil (sin móvil de verdad)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

from home.motor import Casa  # noqa: E402


def test_movil_empareja_recibe_avisos_y_se_quita(tmp_path, monkeypatch):
    from home import config as cfg, movil
    from home.web import servidor

    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(cfg, "RAIZ", tmp_path)
    cfg.guardar({**cfg.leer(), "nombre_casa": "Casa de prueba", "configurada": True})
    casa = Casa()
    mandados = []
    casa.servicios_propios["telegram_bot.send_message"] = movil.con_buzon(lambda d: mandados.append(d) or 1)
    srv = servidor(casa, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def pedir(ruta, datos=None, cab=None):
        req = urllib.request.Request(base + ruta, data=json.dumps(datos).encode() if datos is not None else None,
                                     headers={"Content-Type": "application/json", **(cab or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    fuera = {"Cf-Connecting-Ip": "8.8.8.8"}
    try:
        # buscar la casa: /api/hola contesta aunque venga de fuera, y no enseña nada más
        c, _, cuerpo = pedir("/api/hola", cab=fuera)
        assert c == 200 and json.loads(cuerpo) == {"ialabhome": 1, "nombre": "Casa de prueba"}
        # emparejar: desde fuera sin sesión, no
        assert pedir("/api/movil/emparejar", {"nombre": "Pixel"}, fuera)[0] == 401
        c, _, cuerpo = pedir("/api/movil/emparejar", {"nombre": "Pixel de prueba"})
        r = json.loads(cuerpo)
        assert c == 200 and r["testigo"] and r["nombre"] == "Casa de prueba"
        cookie = {"Cookie": f"{r['cookie']}={r['testigo']}"}
        # con su testigo entra desde fuera (como la web con sesión)
        assert pedir("/api/estados", cab={**fuera, **cookie})[0] == 200
        # un aviso de la casa va al buzón y a Telegram
        casa.servicio("telegram_bot", "send_message", {"message": "Fuga de agua en la cocina", "title": "💧"})
        assert mandados and mandados[0]["message"] == "Fuga de agua en la cocina"
        av = json.loads(pedir("/api/movil/avisos?desde=0", cab={**fuera, **cookie})[2])
        assert av["ultimo"] == 1 and av["avisos"][0]["texto"] == "Fuga de agua en la cocina"
        assert json.loads(pedir("/api/movil/avisos?desde=1", cab={**fuera, **cookie})[2])["avisos"] == []
        # sin APK todavía; con APK se baja
        assert json.loads(pedir("/api/movil")[2])["hay_apk"] is False
        assert pedir("/app/IALABHOME.apk")[0] == 404
        (tmp_path / "movil").mkdir()
        (tmp_path / "movil" / "IALABHOME.apk").write_bytes(b"PK-falso")
        c, cab, cuerpo = pedir("/app/IALABHOME.apk", cab=fuera)
        assert c == 200 and cuerpo == b"PK-falso" and "android" in cab["Content-Type"]
        # el móvil sale en Ajustes y al quitarlo ya no entra
        lista = json.loads(pedir("/api/movil")[2])["moviles"]
        assert [m["nombre"] for m in lista] == ["Pixel de prueba"]
        assert json.loads(pedir("/api/movil/quitar", {"id": lista[0]["id"]})[2])["ok"] is True
        assert pedir("/api/estados", cab={**fuera, **cookie})[0] == 401
        assert json.loads(pedir("/api/movil")[2])["moviles"] == []
    finally:
        srv.shutdown()


def test_buzon_sin_telegram_y_tope(tmp_path, monkeypatch):
    from home import config as cfg, movil

    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    s = movil.con_buzon(None)
    assert s({"message": "hola"}) == 1
    assert s({"message": "  "}) == 1                    # vacío: no se guarda
    for i in range(movil.MAX_AVISOS + 5):
        movil.guardar_aviso(f"aviso {i}")
    d = movil.avisos(0)
    assert len(d["avisos"]) == movil.MAX_AVISOS and d["avisos"][-1]["texto"] == f"aviso {movil.MAX_AVISOS + 4}"
    assert d["ultimo"] == movil.MAX_AVISOS + 6
