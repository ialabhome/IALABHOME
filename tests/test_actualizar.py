"""Actualizar desde GitHub: baja solo lo cambiado, comprueba, y vuelve atrás si no va."""
import json

import pytest

from home import actualizar as a, vuelta


@pytest.fixture
def casa(tmp_path, monkeypatch):
    raiz, datos = tmp_path / "casa", tmp_path / "casa" / "datos"
    (raiz / "web").mkdir(parents=True), datos.mkdir()
    for m, r, d in ((a.config, "RAIZ", "DATOS"), (vuelta, "RAIZ", "DATOS")):
        monkeypatch.setattr(m, r, raiz), monkeypatch.setattr(m, d, datos)
    monkeypatch.setattr(a, "_prueba", lambda lista, nueva: None)
    (raiz / "version.json").write_text('{"version": "2027.1.1"}'), (raiz / "web" / "a.js").write_bytes(b"uno\r\ndos\r\n"), (raiz / "web" / "b.js").write_bytes(b"viejo"), (datos / "mio.txt").write_text("mio")
    git = {"version.json": b'{"version": "2027.1.2", "novedades": {"es": ["Algo"]}}', "web/a.js": b"uno\ndos\n", "web/b.js": b"nuevo", "web/c.js": b"c", "datos/mio.txt": b"malo", "apps/x.dart": b"x", "zigbee/package.json": b"{}"}
    mal, bajados = set(), []

    def baja(url, tope=0):
        if "/git/trees/" in url:
            return json.dumps({"truncated": False, "tree": [{"path": r, "type": "blob", "mode": "100644", "sha": a.huella(d), "size": len(d)} for r, d in git.items()]}).encode()
        r = url.split("/", 6)[6]
        bajados.append(r)
        return git[r] + (b"!" if r in mal else b"")
    monkeypatch.setattr(a, "_baja", baja)
    return raiz, git, mal, bajados


def test_solo_baja_lo_cambiado_y_no_toca_los_datos(casa):
    raiz, _, _, bajados = casa
    assert a.poner() == "2027.1.2" and sorted(set(bajados)) == ["version.json", "web/b.js", "web/c.js"]          # a.js es igual salvo los saltos de línea
    assert (raiz / "web" / "b.js").read_bytes() == b"nuevo" and (raiz / "datos" / "mio.txt").read_text() == "mio" and a.version() == "2027.1.2" and vuelta.estado()["fase"] == "probando"
    assert vuelta.restaura("prueba") and (raiz / "web" / "b.js").read_bytes() == b"viejo" and not (raiz / "web" / "c.js").exists() and a.version() == "2027.1.1"


def test_un_fichero_danado_o_una_ruta_rara_no_cambian_nada(casa):
    raiz, git, mal, _ = casa
    mal.add("web/b.js")
    with pytest.raises(a.NoSePuede):
        a.poner()
    mal.clear(), git.update({"../fuera.txt": b"x"})
    with pytest.raises(a.NoSePuede):
        a.poner()
    assert (raiz / "web" / "b.js").read_bytes() == b"viejo" and a.version() == "2027.1.1" and not (raiz.parent / "fuera.txt").exists()


def test_lo_que_la_casa_tiene_a_su_manera_se_queda(casa):
    raiz = casa[0]
    vuelta.carpeta().mkdir(), (vuelta.carpeta() / "no_tocar.json").write_text('["web/b.js"]')
    a.poner()
    assert (raiz / "web" / "b.js").read_bytes() == b"viejo" and (raiz / "web" / "c.js").exists()


def test_versiones():
    assert a.numero("2027.1.10") > a.numero("2027.1.9") > a.numero("2026.12.31.1") > a.numero("2026.12.31") > a.numero("")


def test_si_no_arranca_vuelve_a_la_de_antes(casa, monkeypatch):
    raiz = casa[0]
    a.poner()
    monkeypatch.setattr(vuelta.threading, "Thread", lambda **k: type("T", (), {"start": lambda s: None})())
    monkeypatch.setattr(vuelta.os, "_exit", lambda n: (_ for _ in ()).throw(SystemExit(n)))
    for _ in range(vuelta.ARRANQUES):
        vuelta.al_arrancar()
    with pytest.raises(SystemExit):
        vuelta.al_arrancar()
    assert a.version() == "2027.1.1" and vuelta.estado()["fase"] == "vuelta" and a.ficha()["anterior"] is None and (raiz / "datos" / "mio.txt").read_text() == "mio"
