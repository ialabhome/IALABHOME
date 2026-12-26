"""Preguntas de cómo está algo (voz, Telegram, escritas) y las frases propias del usuario, como las rutinas de Alexa."""
import pytest

from home import config, consulta, orden_escrita, sabe, voz


class Solar:
    def ahora(self):
        return {"placas_w": 2400, "casa_w": 600, "red_w": -1500, "bateria_w": 300, "bateria_pct": 81}


class Casa:
    solar = Solar()

    def __init__(self):
        self.t = {
            "weather.casa": {"nombre": "Previsión", "estado": "sunny", "attrs": {"temperature": 18.1, "humidity": 42, "wind_speed": 5}},
            "climate.salon": {"nombre": "Aire salón", "estado": "heat", "attrs": {"current_temperature": 21.4, "temperature": 24}},
            "sensor.salon_t": {"nombre": "Temperatura salón", "estado": "21.4", "attrs": {"unit_of_measurement": "°C"}},
            "light.cocina": {"nombre": "Luz cocina", "estado": "on", "attrs": {}},
            "switch.secreto": {"nombre": "Enchufe secreto", "estado": "on", "attrs": {}, "oculta": True},
        }

    def todo(self):
        return self.t

    def log(self, _):
        pass


@pytest.fixture
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATOS", tmp_path)
    return tmp_path


@pytest.mark.parametrize("frase,que", [
    ("¿cómo está el tiempo?", "tiempo"), ("qué tiempo hace", "tiempo"), ("how is the weather", "tiempo"),
    ("como está o tempo", "tiempo"), ("cómo va la solar", "solar"), ("how are the solar panels", "solar"),
    ("como estão as placas", "solar"), ("cómo está el aire del salón", "aparato"), ("how is the kitchen light", "aparato"),
    ("enciende la luz de la cocina", None), ("apaga todo", None), ("revisa todo", None),
])
def test_detecta_las_preguntas(frase, que):
    assert consulta.detectar(frase) == que


def test_contesta_en_los_tres_idiomas(datos):
    c = Casa()
    assert consulta.contestar(c, "¿cómo está el tiempo?", "es") == "El tiempo: soleado, 18.1 grados, humedad 42 %."
    assert consulta.contestar(c, "how is the weather", "en").startswith("Weather: sunny, 18.1 degrees")
    assert consulta.contestar(c, "como está o tempo", "pt-BR").startswith("O tempo: ensolarado, 18.1 graus")
    s = consulta.contestar(c, "cómo va la solar", "es")
    assert s == "Las placas dan 2.4 kW, la casa gasta 600 W, la batería está al 81 %, cargando 300 W y sobran 1.5 kW a la red."
    assert consulta.contestar(c, "cómo está el aire del salón", "es") == "Aire salón: calor, hace 21.4 grados, puesto a 24."
    assert consulta.contestar(c, "como está o ar da sala", "pt-BR").startswith("Aire salón: aquecer")
    assert consulta.contestar(c, "cómo está la luz de la cocina", "es") == "Luz cocina: encendido."
    assert "No encuentro" in consulta.contestar(c, "cómo está el enchufe secreto", "es")   # oculto: no se dice


def test_frases_propias_como_alexa(datos):
    consulta.guardar_preguntas([
        {"pregunta": "buenos días", "decir": "Buenos días, jefe", "aparatos": ["@tiempo", "@solar"]},
        {"pregunta": "qué tal el salón", "aparatos": ["climate.salon", "sensor.salon_t"]},
    ])
    c = Casa()
    r = consulta.contestar(c, "buenos días", "es")
    assert r.startswith("Buenos días, jefe. El tiempo: soleado") and "Las placas dan 2.4 kW" in r
    assert consulta.contestar(c, "oye qué tal el salón", "es") == "Aire salón: calor, hace 21.4 grados, puesto a 24. Temperatura salón: 21.4 °C."
    assert "buenos días" in consulta.palabras_propias()
    with pytest.raises(ValueError):
        consulta.guardar_preguntas([{"pregunta": "hola", "aparatos": []}])
    with pytest.raises(ValueError):
        consulta.guardar_preguntas([{"pregunta": "el de", "decir": "x"}])


def test_entra_por_la_voz_por_telegram_y_escrita(datos, monkeypatch):
    monkeypatch.setattr(config, "leer", lambda: {"idioma": "es"})
    c = Casa()
    r = orden_escrita.hacer(c, "cómo está el aire del salón")
    assert r["ok"] and r["decir"].startswith("Aire salón: calor")
    assert voz.respuesta(r, False) == r["decir"]
    assert sabe.responder(c, "¿cómo está el tiempo?").startswith("El tiempo: soleado")


def test_la_voz_oye_las_palabras_de_las_preguntas(datos):
    consulta.guardar_preguntas([{"pregunta": "qué tal el huerto", "decir": "Bien regado"}])
    for idioma, w in (("es", "tiempo"), ("en", "weather"), ("pt", "tempo")):
        assert w in voz.palabras_de([], idioma)
    assert "huerto" in voz.palabras_de(consulta.palabras_propias(), "es")


def test_contesta_en_el_idioma_en_que_se_pregunta(datos):
    c = Casa()
    assert consulta.contestar(c, "como está o tempo", "es").startswith("O tempo: ensolarado")
    assert consulta.contestar(c, "how is the weather", "pt-BR").startswith("Weather: sunny")
    assert consulta.contestar(c, "cómo está el tiempo", "en").startswith("El tiempo: soleado")
    assert consulta.contestar(c, "cómo va la solar", "pt-BR").startswith("Las placas")
    assert consulta.contestar(c, "como vai a solar", "es").startswith("Os painéis")
