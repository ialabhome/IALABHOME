"""Casa nueva: todas las integraciones del motor se pueden buscar (Tesla…) y el motor se prepara solo."""
import json

from home import anadir, config, motor_hass


def _motor_falso(tmp_path, monkeypatch):
    raiz = tmp_path / "prog"
    (raiz / "motor" / "venv" / "bin").mkdir(parents=True)
    (raiz / "motor" / "venv" / "bin" / "hass").write_text("")
    comp = raiz / "motor" / "venv" / "lib" / "python3.14" / "site-packages" / "homeassistant" / "components"
    for d, nombre, flujo in (("tesla_fleet", "Tesla Fleet", True), ("shelly", "Shelly", True), ("sun", "Sun", False)):
        (comp / d).mkdir(parents=True)
        (comp / d / "manifest.json").write_text(json.dumps({"domain": d, "name": nombre, "config_flow": flujo}))
    puente = raiz / "puente_motor" / "ialabhome_puente"
    puente.mkdir(parents=True)
    (puente / "__init__.py").write_text("")
    monkeypatch.setattr(config, "RAIZ", raiz)
    monkeypatch.setattr(config, "DATOS", tmp_path / "datos")
    monkeypatch.setattr(motor_hass, "_CATALOGO", None)
    monkeypatch.setattr(motor_hass, "_red_del_motor", lambda: None)


def test_catalogo_con_tesla_sin_motor_en_marcha(tmp_path, monkeypatch):
    _motor_falso(tmp_path, monkeypatch)

    class Casa:
        motor = None

    nombres = {i["nombre"] for i in anadir.catalogo(Casa()) if i["de"] == "motor"}
    assert "Tesla Fleet" in nombres and "Shelly" in nombres
    assert "Sun" not in nombres                      # sin formulario no se puede poner desde la pantalla


def test_preparar_vacio_deja_el_motor_listo(tmp_path, monkeypatch):
    _motor_falso(tmp_path, monkeypatch)
    assert not motor_hass.preparado()
    assert motor_hass.preparar_vacio()
    assert motor_hass.preparado()
    yaml = (motor_hass.cfg() / "configuration.yaml").read_text(encoding="utf-8")
    assert "ialabhome_puente" in yaml and "127.0.0.1" in yaml
    assert (motor_hass.cfg() / "custom_components" / "ialabhome_puente" / "__init__.py").is_file()
    assert motor_hass.preparar_vacio()               # la segunda vez no rehace nada


def test_sin_motor_instalado_no_se_inventa_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RAIZ", tmp_path)
    monkeypatch.setattr(config, "DATOS", tmp_path / "datos")
    assert not motor_hass.preparar_vacio()
    assert motor_hass.encender(type("C", (), {"motor": None})()) is None
