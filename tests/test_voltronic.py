"""IALABSOLAR · Voltronic (PI30): tramas, lectura y las dos órdenes, con un inversor simulado."""
import pytest

from home import voltronic as V

QPIGS = "230.0 49.9 230.0 49.9 0920 0850 018 380 52.40 012 089 0035 0007 310.5 52.41 00000 00110110 00 00 02170 010"
QPIRI = ("230.0 21.7 230.0 50.0 21.7 5000 4000 48.0 46.0 42.0 56.4 54.0 2 30 060 0 2 3 9 01 0 0 54.0 0 1")


class CableFalso:
    ruta = "/dev/hidraw0"

    def __init__(self):
        self.ordenes = []

    def preguntar(self, orden):
        self.ordenes.append(orden)
        return {"QPIGS": QPIGS, "QMOD": "B", "QPIRI": QPIRI, "QPI": "PI30"}.get(orden, "ACK")

    def cerrar(self):
        pass


def test_crc_y_trama_como_el_inversor():
    assert V.trama("QPIGS") == b"QPIGS\xb7\xa9\r"          # la de siempre, la que mandan todos los programas
    t = V.trama("QMOD")
    assert V.respuesta(b"(" + b"B" + V.crc(b"(B") + b"\r") == "B"
    assert t.endswith(b"\r")
    with pytest.raises(ValueError):
        V.respuesta(b"(B\x00\x00\r")                        # CRC mal: no se cree


def test_lee_placas_bateria_casa_y_prioridades():
    poner = []
    v = V.Voltronic({"nombre": "Inversor"}, lambda e, s, f: poner.append((e, s)), lambda t: None, cable=CableFalso())
    est = v.leer()
    val = {k.split(".", 1)[1]: x["state"] for k, x in est.items()}
    assert val["inversor_pv_power"] == "2170" and val["inversor_load_power"] == "850"
    assert val["inversor_battery"] == "89" and val["inversor_battery_power"] == str(round(12 * 52.4))
    assert val["inversor_modo"] == "Batería"
    assert val["inversor_prioridad_salida"] == "Solar, batería y red (SBU)"
    assert val["inversor_prioridad_carga"] == "Solo solar"
    assert v.para_solar() == {"produccion": "sensor.inversor_pv_power", "consumo": "sensor.inversor_load_power",
                              "bateria": "sensor.inversor_battery", "bateria_potencia": "sensor.inversor_battery_power"}


def test_manda_las_prioridades_y_nada_mas():
    c = CableFalso()
    v = V.Voltronic({"nombre": "Inversor"}, lambda e, s, f: None, lambda t: None, cable=c)
    v.leer()
    eid = "select.inversor_prioridad_salida"
    assert v.tiene(eid) and not v.tiene("sensor.inversor_battery")
    v.mandar(eid, "select_option", "Solar primero")
    assert c.ordenes[-1] == "POP01"
    v.mandar("select.inversor_prioridad_carga", "select_option", "Solar y red a la vez")
    assert c.ordenes[-1] == "PCP02"
    with pytest.raises(ValueError):
        v.mandar(eid, "select_option", "Inventado")
