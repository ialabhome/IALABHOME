"""La voz: lo que no necesita micro ni modelo (cómo reconoce el nombre, números, respuesta)."""
from home import integraciones, voz


def test_formas_del_nombre():
    assert voz.formas_de("ia lab, ya lab", "IALAB") == [["ia", "lab"], ["ya", "lab"], ["ialab"]]   # el nombre, siempre
    assert voz.formas_de("", "Casa") == [["casa"]]


def test_nombre_al_principio():
    f = voz.formas_de("ia lab, y a lab", "IALAB")
    assert voz.nombre_al_principio(["ia", "lab", "apaga", "recibidor"], f) == 2
    assert voz.nombre_al_principio(["Y", "A", "lab"], f) == 3
    assert voz.nombre_al_principio(["apaga", "ia", "lab"], f) == 0


def test_nombre_en_exige_seguridad():
    f = voz.formas_de("ya lab", "IALAB")
    oido = [{"word": "apaga", "conf": 1.0}, {"word": "ya", "conf": 0.9}, {"word": "lab", "conf": 0.9, "start": 1.2}]
    assert voz.nombre_en(oido, f, 0.55)[0] == oido[1:]
    flojo = [{"word": "ya", "conf": 1.0}, {"word": "lab", "conf": 0.3}]
    assert voz.nombre_en(flojo, f, 0.55) == ([], 0.3)
    assert voz.nombre_en([{"word": "casa", "conf": 1}], f, 0.55) == ([], 0.0)


def test_numeros_a_cifras():
    assert voz.con_cifras("pon la persiana al cincuenta por ciento") == "pon la persiana al 50 por ciento"
    assert voz.con_cifras("aire a veintidós grados") == "aire a 22 grados"
    assert voz.con_cifras("treinta y cinco") == "35"


def test_vocabulario_de_los_aparatos():
    p = voz.palabras_de(["Luz del Estudio", "Persiana taller"])
    assert {"estudio", "taller", "enciende", "cincuenta"} <= set(p)


def test_lo_que_contesta():
    assert voz.respuesta({"ok": True, "hecho": ["Apagar «luz mesa»"]}, False) == "Hecho."
    assert voz.respuesta({"ok": True, "hecho": ["Apagar «luz mesa»"]}, True) == "Hecho: Apagar «luz mesa»"
    assert voz.respuesta({"ok": True, "pregunta": "¿Cuál?", "opciones": [{"nombre": "luz mesa"}]}, False) == "¿Cuál? luz mesa"
    assert voz.respuesta({"ok": False, "error": "No te he entendido.\nPrueba…"}, False) == "No te he entendido."


def test_en_ajustes_sin_nada_de_una_casa():
    c = integraciones.CATALOGO["voz"]
    claves = {x["clave"] for x in c["campos"]}
    assert {"nombre", "como_suena", "micro", "altavoz", "respuesta", "pitido"} <= claves
    texto = str(c)
    assert "192.168." not in texto and "plughw:1,0" not in [x.get("defecto") for x in c["campos"]]
