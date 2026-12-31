"""El Floorplan de la otra casa: el original viene siempre; el 3D es una opción y, si no se ve claro, no inventa."""
import io
import json
import tarfile

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")
pytest.importorskip("shapely")

from home import config, importar_hass, plano3d  # noqa: E402


def _dibujo(claro=True) -> bytes:
    img = np.full((800, 1200, 3), 235, np.uint8)
    if claro:
        for a, b in (((100, 100), (1100, 100)), ((100, 700), (1100, 700)), ((100, 100), (100, 700)), ((1100, 100), (1100, 700)),
                     ((600, 100), (600, 700)), ((100, 400), (300, 400)), ((380, 400), (820, 400)), ((900, 400), (1100, 400))):
            cv2.rectangle(img, (a[0] - 8, a[1] - 8), (b[0] + 8, b[1] + 8), (40, 40, 40), -1)
    else:
        img = np.random.default_rng(1).integers(0, 255, img.shape, dtype=np.uint8)
    return cv2.imencode(".png", img)[1].tobytes()


def _copia(claro=True) -> bytes:
    luces = {"cocina": (.25, .3), "salon": (.7, .3), "bano": (.25, .7), "dormitorio": (.7, .7)}
    tarjeta = {"type": "picture-elements", "image": "/local/floorplan/casa.png",
               "elements": [{"type": "state-icon", "entity": f"light.luz_{n}", "style": {"left": f"{x * 100}%", "top": f"{y * 100}%"}} for n, (x, y) in luces.items()]}
    reg = lambda **d: json.dumps({"version": 1, "data": d}).encode()
    dentro = {"data/.storage/core.entity_registry": reg(entities=[{"entity_id": f"light.luz_{n}", "platform": "hue", "name": f"Luz {n}", "id": n, "unique_id": n} for n in luces]),
              "data/.storage/core.device_registry": reg(devices=[]), "data/.storage/core.config_entries": reg(entries=[]),
              "data/.storage/core.area_registry": reg(areas=[]), "data/.storage/core.config": reg(),
              "data/.storage/lovelace": reg(config={"views": [{"title": "Casa", "cards": [{"type": "vertical-stack", "cards": [tarjeta]}]}]}),
              "data/www/floorplan/casa.png": _dibujo(claro), "data/www/privado.png": b"no", "data/www/community/x/y.png": b"no"}

    def tar(fich, modo):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode=modo) as t:
            for n, d in fich.items():
                m = tarfile.TarInfo(n)
                m.size = len(d)
                t.addfile(m, io.BytesIO(d))
        return b.getvalue()
    return tar({"backup.json": b'{"name": "prueba", "protected": false}', "homeassistant.tar.gz": tar(dentro, "w:gz")}, "w")


def _traer(tmp_path, monkeypatch, claro=True, **k):
    monkeypatch.setattr(config, "DATOS", tmp_path)
    importar_hass.carpeta().mkdir(parents=True, exist_ok=True)
    importar_hass.subida().write_bytes(_copia(claro))
    assert importar_hass.abrir()["floorplans"] == 1
    hecho = importar_hass.importar(prueba=True, **k)
    return hecho, json.loads((tmp_path / "panel.json").read_text(encoding="utf-8"))["views"][0]["cards"][0]["cards"][0]


def test_el_original_viene_siempre_y_sin_pedirlo_no_hay_3d(tmp_path, monkeypatch):
    _, t = _traer(tmp_path, monkeypatch)
    assert "ver3d" not in t and len(t["elements"]) == 4
    assert (tmp_path / "local/floorplan/casa.png").read_bytes() == _dibujo()
    assert not (tmp_path / "local/privado.png").exists()              # solo lo que nombra el panel


def test_pasa_a_3d_con_sus_cuartos(tmp_path, monkeypatch):
    _, t = _traer(tmp_path, monkeypatch)
    antes = json.dumps(t)
    r = plano3d.crear(t)
    assert r["ok"] and json.dumps(t) == antes                         # la tarjeta original no se toca
    plano = json.loads((tmp_path / "local/plano3d" / (r["url"].split("p=")[1] + ".json")).read_text(encoding="utf-8"))
    cuartos = [e for e in plano["elementos"] if e["grupo"] == "estancias"]
    assert sorted(e["tipo"] for e in cuartos) == ["bano", "cocina", "dormitorio", "salon"]
    for l in plano["luces_propuestas"]:
        assert cuartos[l["estancia"]]["tipo"] in l["id"]
    assert sum(e["tipo"] == "puerta" for e in plano["elementos"]) == 2


def test_si_no_se_ve_claro_no_inventa_y_lo_dice(tmp_path, monkeypatch):
    _, t = _traer(tmp_path, monkeypatch, claro=False)
    r = plano3d.crear(t)
    assert not r["ok"] and r["error"] and not (tmp_path / "local/plano3d").exists()


def test_una_zona_general_no_da_nombre_a_los_cuartos(monkeypatch):
    from home import plano3d
    datos = {"zonas.json": [{"id": "z", "name": "MI CASA"}, {"id": "c", "name": "Cocina"}],
             "entidades.json": [{"entity_id": "light.luz_bano", "area_id": "z"}, {"entity_id": "light.luz_despacho", "area_id": "z"}, {"entity_id": "light.fogones", "area_id": "c"}]}
    monkeypatch.setattr(plano3d, "_anterior", lambda n: datos.get(n, []))
    els = [{"type": "state-icon", "entity": e["entity_id"], "style": {"left": "50%", "top": "50%"}} for e in datos["entidades.json"]]
    assert [o["zona"] for o in plano3d._aparatos({"elements": els})] == ["", "", "Cocina"]
