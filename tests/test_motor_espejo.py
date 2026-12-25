"""El motor no pisa con «no disponible» lo que no lleva, y recibe lo que mide IALABHOME."""
import threading

from home import motor_hass


class CasaFalsa:
    def __init__(self):
        self.al_cambiar, self.propias, self.fuente, self.estados, self.puestos = [], {}, {}, {}, []

    def desde_directo(self, eid, estado, fuente):
        self.puestos.append((eid, estado["state"], fuente))


def nuevo_motor():
    casa = CasaFalsa()
    m = motor_hass.Motor(casa, lambda *_: None)
    m._parar.set()
    return casa, m


def test_hueco_restaurado_no_pisa():
    casa, m = nuevo_motor()
    m.plataforma = {"sensor.solar_lux": "mqtt", "climate.aire": "midea_ac"}
    assert m._poner("sensor.solar_lux", {"state": "unavailable", "attributes": {"restored": True}}) == 0
    assert casa.puestos == [] and "sensor.solar_lux" not in m.mios
    # lo que el motor lleva de verdad si entra, aunque luego se caiga de verdad
    assert m._poner("climate.aire", {"state": "heat", "attributes": {}}) == 1
    assert m._poner("climate.aire", {"state": "unavailable", "attributes": {"restored": True}}) == 1
    assert [p[1] for p in casa.puestos] == ["heat", "unavailable"]


def test_no_disponible_de_lo_que_no_lleva_no_pisa():
    """Sin la marca «restored» tampoco: MQTT o Telegram no son del motor. Un Broadlink suyo apagado sí vale."""
    casa, m = nuevo_motor()
    m.entradas = [{"domain": "broadlink"}, {"domain": "template"}]
    m.plataforma = {"select.axpert_x": "mqtt", "notify.telegram_x": "telegram_bot", "switch.mando": "broadlink"}
    assert m._poner("select.axpert_x", {"state": "unavailable", "attributes": {}}) == 0
    assert m._poner("notify.telegram_x", {"state": "unavailable", "attributes": {}}) == 0
    assert m._poner("switch.mando", {"state": "unavailable", "attributes": {}}) == 1
    assert casa.puestos == [("switch.mando", "unavailable", "motor")]


def test_espejo_manda_lo_de_ialabhome_y_no_coge_el_eco():
    casa, m = nuevo_motor()
    m.plataforma = {"sensor.axpert_load_power": "mqtt", "sensor.energia": "integration"}
    m.mios.add("sensor.energia")
    casa.fuente["sensor.axpert_load_power"] = "mqtt"
    m._al_cambiar("sensor.axpert_load_power", {}, {"state": "350", "attributes": {}})
    m._al_cambiar("sensor.energia", {}, {"state": "1", "attributes": {}})       # es del motor: no
    casa.fuente["sensor.otro"] = "mqtt"
    m._al_cambiar("sensor.otro", {}, {"state": "1", "attributes": {}})          # el motor no la usa: no
    assert list(m._por_mandar) == ["sensor.axpert_load_power"]
    m._espejo.add("sensor.axpert_load_power")
    assert m._poner("sensor.axpert_load_power", {"state": "350", "attributes": {}}) == 0   # eco
    assert casa.puestos == []


def test_lo_guardado_y_lo_suyo_no_se_le_pasa():
    """Tras reiniciar todo viene «guardado»: no se manda al motor (si no, su dato bueno parecería eco)."""
    casa, m = nuevo_motor()
    m.entradas = [{"domain": "met"}]
    m.plataforma = {"weather.casa": "met", "sensor.lux": "mqtt"}
    casa.fuente = {"weather.casa": "zigbee", "sensor.lux": "guardado"}
    m._al_cambiar("weather.casa", {}, {"state": "rainy"})
    m._al_cambiar("sensor.lux", {}, {"state": "5"})
    assert m._por_mandar == {}
    casa.fuente["sensor.lux"] = "mqtt"
    m._al_cambiar("sensor.lux", {}, {"state": "6"})
    assert list(m._por_mandar) == ["sensor.lux"]


def test_sensor_suyo_aun_sin_oir_se_ensena():
    """Un sensor Bluetooth del motor que todavía no se ha oído (restaurado, sin dato) y que la casa no tiene
    se enseña «no disponible», en vez de faltar; si la casa ya tiene su valor, ese hueco no lo pisa."""
    casa, m = nuevo_motor()
    m.entradas = [{"domain": "xiaomi_ble"}]
    m.plataforma = {"sensor.planta_humedad": "xiaomi_ble", "sensor.planta_luz": "xiaomi_ble"}
    casa.estados = {"sensor.planta_luz": {"state": "120"}}
    hueco = {"state": "unavailable", "attributes": {"restored": True}}
    assert m._poner("sensor.planta_humedad", hueco) == 1
    assert m._poner("sensor.planta_luz", hueco) == 0
    assert casa.puestos == [("sensor.planta_humedad", "unavailable", "motor")]
    assert m._poner("sensor.planta_humedad", {"state": "41", "attributes": {}}) == 1
