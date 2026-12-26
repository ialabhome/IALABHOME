"""«Revisa tu web / la casa / todo»: lo bueno y lo malo, por voz, Telegram y escrito."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from test_areas import datos  # noqa: E402,F401
from home import autochequeo, integraciones, itv, orden_escrita, repaso, sabe, voz  # noqa: E402
from home.motor import Casa  # noqa: E402


@pytest.mark.parametrize("frase,que", [
    ("revisa tu web", "web"), ("IALABHOME, revisa tu web", "web"), ("revisa la casa", "casa"), ("revisa todo", "todo"),
    ("revisa", "todo"), ("repasa toda la casa", "casa"), ("comprueba el programa", "web"),
    ("check everything", "todo"), ("review your home", "casa"), ("check the website", "web"),
    ("revise tudo", "todo"), ("confira a casa", "casa"), ("verifique o sistema", "web"),
])
def test_entiende_los_repasos(frase, que):
    assert repaso.detectar(frase) == que


@pytest.mark.parametrize("frase", ["revisa la luz del salón", "enciende el aire del comedor", "apaga todo el salón",
                                   "check the kitchen light", "por qué se encendió la luz", ""])
def test_no_confunde_las_ordenes(frase):
    assert repaso.detectar(frase) is None


@pytest.fixture()
def casa_revisada(datos, monkeypatch):
    casa = Casa()
    casa.estados["light.salon"] = {"state": "on", "attributes": {"friendly_name": "Luz salón"}, "ts": 1}
    casa.estados["sensor.terraza"] = {"state": "unavailable", "attributes": {"friendly_name": "Sensor terraza"}, "ts": 1}
    monkeypatch.setattr(autochequeo, "revisar", lambda *a, **k: {
        "puntos": [], "informe": [{"que": "Sitio en el disco", "dato": "12.5 GB libres", "bien": True}]})
    monkeypatch.setattr(itv, "revisar", lambda *a, **k: {"puntos": [
        {"grupo": "Aparatos", "nivel": "mal", "clave": "callado:sensor.terraza", "texto": "Sensor terraza lleva 5 h sin hablar"},
        {"grupo": "Pilas", "nivel": "aviso", "clave": "pila:a", "texto": "Pila baja: mando 12 %"},
        {"grupo": "Pilas", "nivel": "aviso", "clave": "pila:b", "texto": "Pila baja: puerta 14 %"},
        {"grupo": "Pilas", "nivel": "aviso", "clave": "pila:c", "texto": "Pila baja: ventana 15 %"},
        {"grupo": "Panel", "nivel": "info", "clave": "x", "texto": "esto no se dice"}]})
    monkeypatch.setattr(integraciones, "datos", lambda *_: {})
    return casa


def test_la_web_bien(casa_revisada):
    r = repaso.repasar(casa_revisada, "web")
    assert r["malo"] == [] and "a la web no le falta nada" in r["bueno"] and "quedan 12.5 GB en el disco" in r["bueno"]
    assert r["texto"].endswith("Lo malo: nada, está todo bien.")


def test_la_casa_lo_peor_primero_y_corto_por_voz(casa_revisada):
    r = repaso.repasar(casa_revisada, "casa", max_malos=3)
    assert "1 de 2 aparatos contestan" in r["bueno"]
    assert r["malo"][0] == "Sensor terraza lleva 5 h sin hablar" and len(r["malo"]) == 4      # lo «info» no sale
    assert r["texto"].endswith("Lo malo: 4 cosas (3 de pilas, 1 de aparatos). La primera: Sensor terraza lleva 5 h sin hablar."
                               " La lista entera está en Qué Pasa.")
    assert "ventana" in repaso.repasar(casa_revisada, "casa")["texto"]        # escrito: todo


def test_por_la_voz_y_la_caja_de_escribir(casa_revisada):
    r = orden_escrita.hacer(casa_revisada, "revisa todo")
    assert r["ok"] and r["decir"].startswith("Lo bueno:")
    assert any("ventana" in h for h in r["hecho"])                     # escrito: la lista entera
    assert voz.respuesta(r, larga=False) == r["decir"]


def test_por_telegram_en_tres_idiomas(casa_revisada):
    assert sabe.responder(casa_revisada, "revisa la casa").startswith("🔎 Repaso de la casa")
    en = sabe.responder(casa_revisada, "check everything")
    assert en.startswith("🔎 Full check") and "devices respond" in en
    assert sabe.responder(casa_revisada, "revise tudo").startswith("🔎 Revisão completa")


def test_con_la_itv_y_el_autochequeo_de_verdad(datos, monkeypatch):
    casa = Casa()
    casa.estados["light.salon"] = {"state": "on", "attributes": {"friendly_name": "Luz salón"}, "ts": 1}
    monkeypatch.setattr(integraciones, "datos", lambda *_: {})
    for idioma in ("es", "en", "pt-BR"):
        r = repaso.repasar(casa, "todo", idioma, max_malos=3)
        assert r["bueno"] and r["texto"]
    assert "el programa está entero" in repaso.repasar(casa, "web")["bueno"]


@pytest.mark.parametrize("idioma,frase", [("es", "revisa tu web"), ("es", "revisa todo"), ("es", "repasa la casa"),
                                          ("en", "check everything"), ("en", "review your home"),
                                          ("pt", "revise tudo"), ("pt", "confira a casa")])
def test_la_voz_puede_oir_el_repaso(idioma, frase):
    vocab = set(voz.palabras_de(["Luz salón"], idioma))
    assert set(frase.split()) <= vocab, set(frase.split()) - vocab
    assert repaso.detectar(frase)


@pytest.mark.parametrize("frase", ["desliga tudo da sala", "desligue tudo da sala", "baixa as persianas da sala",
                                   "baixe as persianas da sala", "fecha as persianas da sala"])
def test_portugues_por_voz_se_oye_y_se_entiende(datos, monkeypatch, frase):
    from test_areas import _casa_con_salon
    from home import areas
    vocab = set(voz.palabras_de(["Sala", "Persiana"], "pt"))
    assert set(frase.split()) <= vocab, set(frase.split()) - vocab
    casa, hechas, disp, _, falso = _casa_con_salon(datos)
    monkeypatch.setattr(disp, "todo", falso)
    for a in areas.leer()["areas"]:
        areas.renombrar(a["id"], "Sala")
    assert orden_escrita.hacer(casa, frase)["ok"] and hechas


def test_lo_largo_se_dice_corto():
    assert repaso._corto("Auto «x»: «Enchufe» no lo lleva ninguna integración ahora mismo (¿apagado, sin conexión?): la orden no llegará") \
        == "Auto «x»: «Enchufe» no lo lleva ninguna integración ahora mismo: la orden no llegará."


def test_la_voz_tiene_su_idioma_aunque_la_pantalla_cambie(datos, monkeypatch):
    from home import config
    monkeypatch.setattr(config, "leer", lambda: {"idioma": "pt-BR"})
    assert voz.Voz(Casa(), {"idioma": "es"}).idioma == "es"
    assert voz.Voz(Casa(), {"idioma": "casa"}).idioma == "pt"
    assert voz.Voz(Casa(), {}).idioma == "pt"


class _Modelo:
    """Un modelo de voz de mentira: solo conoce estas palabras (como el portugués pequeño, sin «lab» ni «buenacasa»)."""
    PALABRAS = {"ia", "labs", "la", "i", "a", "lapa", "buena", "café", "casa", "revise", "tudo"}

    def vosk_model_find_word(self, w):
        return 1 if w in self.PALABRAS else -1


def _voz_con(nombre, como, idioma="pt"):
    v = voz.Voz.__new__(voz.Voz)
    v.modelo, v.idioma, v.vocab_nombre, v.avisos = _Modelo(), idioma, [], []
    v.casa = type("C", (), {"log": lambda self, t: v.avisos.append(t)})()
    v.formas = voz.formas_de(como, nombre)
    v._nombre_se_oye()
    return v


def test_cualquier_nombre_se_acepta():
    v = _voz_con("BUENACASA", "")
    assert v.formas == [["buena", "casa"]] and "buena" in v.vocab_nombre and "buenacasa" in v.avisos[0]
    assert voz.nombre_al_principio(["buena", "casa", "revise", "tudo"], v.formas) == 2
    c = _voz_con("CAFE", "")
    assert c.formas == [["cafe"]] and c.vocab_nombre == ["café"]           # con la tilde que tiene el modelo
    assert _voz_con("Casa", "").formas == [["casa"]]
    assert ["ia", "labs"] in _voz_con("IALAB", voz.COMO_SUENA["pt"]).formas
    assert "no se puede oír" in _voz_con("Xqzw", "").avisos[0]


def test_el_nombre_propio_no_lo_tapa_el_de_serie(datos, monkeypatch):
    from home import config
    monkeypatch.setattr(config, "leer", lambda: {"idioma": "pt-BR"})
    assert voz.Voz(Casa(), {"nombre": "BUENACASA", "como_suena": voz.COMO_SUENA["es"]}).formas == [["buenacasa"]]
    assert ["ia", "labs"] in voz.Voz(Casa(), {"nombre": "IALAB", "como_suena": voz.COMO_SUENA["es"]}).formas


def test_la_primera_escucha_usa_las_palabras_del_modelo():
    v = _voz_con("CAFE", "")
    assert v.oir_nombre == ["café"]              # «cafe» sin tilde el modelo no lo tiene: se perdía y no oía nunca el nombre
