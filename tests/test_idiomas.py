"""Idiomas de la pantalla: diccionarios bien hechos y todas las páginas con el traductor."""
import json
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def _dic(nombre):
    return json.loads((WEB / "idiomas" / nombre).read_text(encoding="utf-8"))


def test_diccionarios_con_los_mismos_huecos():
    for nombre in ("en.json", "pt-BR.json"):
        d = _dic(nombre)
        assert len(d) > 2000, nombre
        for es, otro in d.items():
            if es.startswith("_"):
                continue
            assert isinstance(otro, str) and otro.strip(), (nombre, es)
            assert otro.count("{}") == es.count("{}"), (nombre, es)


def test_los_dos_idiomas_tienen_lo_mismo():
    assert set(_dic("en.json")) == set(_dic("pt-BR.json"))


def test_todas_las_paginas_cargan_el_traductor():
    for html in WEB.glob("*.html"):
        assert "/idioma.js" in html.read_text(encoding="utf-8"), html.name


def test_ningun_formato_de_fecha_clavado_en_espanol():
    for f in list(WEB.glob("*.js")) + list(WEB.glob("*.html")):
        if f.name == "idioma.js":
            continue
        t = f.read_text(encoding="utf-8")
        assert '"es-ES"' not in t, f.name


def test_el_servidor_acepta_los_tres_idiomas():
    web = (WEB.parent / "home" / "web.py").read_text(encoding="utf-8")
    assert '"/api/idioma"' in web and '("es", "en", "pt-BR")' in web
