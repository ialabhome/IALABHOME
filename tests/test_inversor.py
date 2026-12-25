"""Inversores: Modbus, palito Solarman, mapas, SunSpec y la búsqueda, todo contra inversores de mentira."""
from __future__ import annotations

import struct

import pytest

from home import inversor, mapas_inversor, modbus
from tests.simulador_inversor import AvisoUDPFalso, ModbusTCPFalso, PalitoFalso


def _deye() -> dict:
    """Un Deye híbrido monofásico de mentira: 700 W de placas, 450 W de casa, compra 120 W, batería al 87 %."""
    r = {(3, i): 0 for i in range(0x0000, 0x0100)}
    r[(3, 0x0000)] = 0x0003                                  # tipo: híbrido monofásico
    texto = b"2401010101"                                    # número de serie, 5 registros de texto
    for i in range(5):
        r[(3, 0x0003 + i)] = (texto[2 * i] << 8) | texto[2 * i + 1]
    r[(3, 0x00BA)], r[(3, 0x00BB)] = 400, 300                # PV1 y PV2
    r[(3, 0x00B2)] = 450                                     # casa
    r[(3, 0x00A9)] = 120                                     # red
    r[(3, 0x00B8)] = 87                                      # batería %
    r[(3, 0x00BE)] = (-250) & 0xFFFF                         # batería: con signo
    r[(3, 0x004F)] = 5001                                    # 50,01 Hz
    r[(3, 0x0096)] = 2312                                    # 231,2 V
    r[(3, 0x005B)] = 1000 + 385                              # 38,5 °C (con desplazamiento de 1000)
    return r


def test_crc_y_trama_rtu_de_la_especificacion():
    # el ejemplo clásico: leer 1 registro desde el 0 de la unidad 1 → 01 03 00 00 00 01 84 0A
    assert modbus.rtu_peticion(1, 3, 0, 1).hex() == "010300000001840a"
    with pytest.raises(ValueError):
        modbus.rtu_peticion(1, 6, 0, 1)                      # escribir no: solo se lee


def test_modbus_tcp_lee_trocea_y_avisa_de_registros_que_no_existen():
    regs = {(3, i): i for i in range(0, 300)}
    srv = ModbusTCPFalso({1: regs})
    con = modbus.ModbusTCP("127.0.0.1", srv.puerto, 1)
    try:
        assert con.leer(3, 10, 3) == [10, 11, 12]
        assert con.leer(3, 0, 260) == list(range(260))      # más de 125: se pide en tres trozos
        with pytest.raises(modbus.ErrorModbus, match="registro"):
            con.leer(3, 299, 2)
    finally:
        con.cerrar()
        srv.cerrar()


@pytest.mark.parametrize("doble_crc", [False, True])
def test_palito_solarman_aprende_la_serie_salta_latidos_y_lee_el_deye(doble_crc):
    palito = PalitoFalso(2712345678, _deye(), doble_crc=doble_crc)
    con = modbus.SolarmanV5("127.0.0.1", 0, palito.puerto)    # sin serie: la aprende
    try:
        vals = mapas_inversor.Mapa("deye_hybrid", mppt=2, fases=1).leer(con)
        assert con.serie == 2712345678
    finally:
        con.cerrar()
        palito.cerrar()
    assert vals["pv_power"]["valor"] == 700 and vals["pv_power"]["unidad"] == "W"
    assert vals["load_power"]["valor"] == 450
    assert vals["grid_power"]["valor"] == 120
    assert vals["battery"]["valor"] == 87
    assert vals["battery_power"]["valor"] == -250
    assert vals["grid_frequency"]["valor"] == pytest.approx(50.01)
    assert vals["grid_l1_voltage"]["valor"] == pytest.approx(231.2)
    assert vals["temperature"]["valor"] == pytest.approx(38.5)
    assert vals["device"]["valor"] == "Single-Phase Hybrid Inverter"
    assert mapas_inversor.puntuar(vals) > 5


def test_los_30_mapas_abiertos_y_los_propios_cargan():
    lista = mapas_inversor.listar()
    ids = {m["id"] for m in lista}
    assert {"deye_hybrid", "sofar_g3hyd", "solis_hybrid", "huawei_sun2000", "victron_gx"} <= ids
    assert len(lista) >= 32
    for m in lista:
        mapa = mapas_inversor.Mapa(m["id"])
        assert mapa.items and mapa.peticiones(), m["id"]
        assert all(n <= 125 for _c, _a, n in mapa.peticiones())
    huawei = next(m for m in lista if m["id"] == "huawei_sun2000")
    assert huawei["conexion"] == "tcp" and huawei["probado"] is False


def test_huawei_por_modbus_tcp_con_palabra_alta_primero_y_red_al_reves():
    modelo = b"SUN2000-5KTL-L1".ljust(30, b"\x00")
    r = {(3, 30000 + i): (modelo[2 * i] << 8) | modelo[2 * i + 1] for i in range(15)}
    def i32(reg, v):
        v &= 0xFFFFFFFF
        r[(3, reg)], r[(3, reg + 1)] = v >> 16, v & 0xFFFF
    for reg in range(32064, 32116):
        r.setdefault((3, reg), 0)
    i32(32064, 3200)            # placas 3200 W
    i32(32114, 1234)            # 12,34 kWh hoy
    i32(37113, -400)            # Huawei: negativo = compra 400 W
    for reg in range(37760, 37767):
        r.setdefault((3, reg), 0)
    r[(3, 37760)] = 655         # 65,5 %
    i32(37765, -1500)           # batería descargando 1500 W
    srv = ModbusTCPFalso({1: r})
    try:
        vals = inversor.probar({"mapa": "huawei_sun2000", "ip": "127.0.0.1", "puerto": srv.puerto, "pausa": 0})
    finally:
        srv.cerrar()
    texto = " | ".join(vals["valores"])
    assert "Model: SUN2000-5KTL-L1" in texto
    assert "PV Power: 3200 W" in texto
    assert "Grid Power: 400 W" in texto          # IALABHOME: positivo = compras
    assert "Battery: 65.5 %" in texto
    assert "Battery Power: -1500 W" in texto
    assert "Today Production: 12.34 kWh" in texto


def _sunspec() -> dict:
    r = {}
    def pon(reg, vals):
        for i, v in enumerate(vals):
            r[(3, reg + i)] = v & 0xFFFF
    def txt(s, n):
        b = s.encode().ljust(2 * n, b"\x00")
        return [(b[2 * i] << 8) | b[2 * i + 1] for i in range(n)]
    pon(40000, [0x5375, 0x6E53])
    pon(40002, [1, 66] + txt("Fronius", 16) + txt("Primo 5.0-1", 16) + [0] * 16 + txt("12345678", 16) + [1, 0])
    m = [0] * 50
    m[8], m[11] = 2305, -1            # 230,5 V
    m[12], m[13] = 3150, 0            # 3150 W de salida
    m[14], m[15] = 5000, -2           # 50,00 Hz
    m[22], m[23], m[24] = 0, 54321, 3  # 54321 × 10³ Wh = 54321 kWh
    m[29], m[30] = 3300, 0            # 3300 W de continua (placas)
    m[31], m[35] = 412, -1            # 41,2 °C
    m[36] = 4                         # produciendo
    pon(40070, [103, 50] + m)
    pon(40122, [0xFFFF, 0])
    return r


def test_sunspec_reconoce_fronius_y_lee_lo_basico():
    srv = ModbusTCPFalso({1: _sunspec()})
    try:
        props = inversor.reconocer("127.0.0.1", srv.puerto, limite=20)
    finally:
        srv.cerrar()
    assert props[0]["mapa"] == "sunspec" and props[0]["unidad"] == 1
    m = " | ".join(props[0]["muestra"])
    assert "PV Power: 3300" in m and "Grid Voltage: 230.5 V" in m and "Grid Frequency: 50.0 Hz" in m
    assert "Temperature: 41.2 °C" in m


def test_buscar_encuentra_el_palito_por_udp_y_propone_deye():
    palito = PalitoFalso(2712345678, _deye())
    aviso = AvisoUDPFalso("127.0.0.1", 2712345678)
    try:
        vistos = inversor.palitos_udp(1.0, ["127.0.0.1"], aviso.puerto)
        assert vistos == {"127.0.0.1": 2712345678}
        props = inversor.reconocer("127.0.0.1", palito.puerto, vistos["127.0.0.1"], limite=60)
    finally:
        aviso.cerrar()
        palito.cerrar()
    assert props and props[0]["mapa"] == "deye_hybrid" and props[0]["serie"] == 2712345678
    assert any("PV Power: 700 W" in x for x in props[0]["muestra"])


def test_lector_publica_sensores_con_nombre_y_propone_las_placas():
    palito = PalitoFalso(99, _deye())
    puestos = {}
    nombres = {}
    lec = inversor.Inversor({"nombre": "Deye garaje", "mapa": "deye_hybrid", "ip": "127.0.0.1",
                             "puerto": palito.puerto, "serie": 99, "mppt": 2, "fases": 1},
                            lambda e, s, o: puestos.__setitem__(e, s), lambda *_: None, nombres=nombres)
    try:
        for eid, est in lec.leer().items():
            puestos[eid] = est
    finally:
        lec.con.cerrar()
        palito.cerrar()
    assert puestos["sensor.deye_garaje_pv_power"]["state"] == "700"
    assert puestos["sensor.deye_garaje_pv_power"]["attributes"]["unit_of_measurement"] == "W"
    assert nombres["sensor.deye_garaje_battery"] == "Deye garaje Battery"
    assert lec.para_solar() == {"produccion": "sensor.deye_garaje_pv_power", "consumo": "sensor.deye_garaje_load_power",
                                "red": "sensor.deye_garaje_grid_power", "bateria": "sensor.deye_garaje_battery",
                                "bateria_potencia": "sensor.deye_garaje_battery_power"}


def test_un_aparato_que_no_contesta_no_eterniza_la_busqueda():
    import time

    srv = ModbusTCPFalso({})            # acepta la conexión pero no contesta en ninguna unidad
    t = time.monotonic()
    try:
        props = inversor.reconocer("127.0.0.1", srv.puerto, limite=90)
    finally:
        srv.cerrar()
    assert props == []
    assert time.monotonic() - t < 25


def test_mapa_del_js_solar_wattseek_lee_lo_de_la_casa():
    """El híbrido WattSeek / JS Solar J4000E con los valores reales vistos en vivo: % sin escala, con signo."""
    r = {80: 2312, 82: 5001, 83: (-480) & 0xFFFF, 128: 528, 129: (-35) & 0xFFFF, 132: 100, 133: (-185) & 0xFFFF,
         150: 3105, 151: 702, 152: 2180, 540: 1850, 93: 17}

    class Con:
        def leer(self, funcion, inicio, cantidad):
            return [r.get(i, 0) for i in range(inicio, inicio + cantidad)]

    vals = mapas_inversor.Mapa("wattseek_j4000e").leer(Con())
    v = {k: x["valor"] for k, x in vals.items()}
    assert v["pv_power"] == 2180 and v["load_power"] == 1850 and v["grid_power"] == -480
    assert v["battery"] == 100 and v["battery_power"] == -185 and v["grid_voltage"] == 231.2
    assert mapas_inversor.para_solar({k: "sensor." + k for k in vals}) == {
        "produccion": "sensor.pv_power", "consumo": "sensor.load_power", "red": "sensor.grid_power",
        "bateria": "sensor.battery", "bateria_potencia": "sensor.battery_power"}


def test_js_solar_por_cable_cambia_las_prioridades(monkeypatch):
    regs = {0x4102: 2, 0x4104: 0, 132: 87}
    escritos = []

    class Con:
        def leer(self, funcion, inicio, cantidad):
            return [regs.get(i, 0) for i in range(inicio, inicio + cantidad)]

        def escribir(self, registro, valor):
            escritos.append((registro, valor))
            regs[registro] = valor

        def cerrar(self):
            pass

    monkeypatch.setattr(modbus, "conexion", lambda cfg: Con())
    lec = inversor.Inversor({"nombre": "JS Solar", "mapa": "wattseek_j4000e", "conexion": "rtu", "cable": "/dev/ttyUSB0"},
                            lambda e, s, f: None, lambda t: None)
    est = lec.leer()
    assert est["select.js_solar_prioridad_salida"]["state"] == "Placas y batería primero"
    assert lec.tiene("select.js_solar_prioridad_salida") and not lec.tiene("sensor.js_solar_battery")
    lec.mandar("select.js_solar_prioridad_salida", "select_option", "Red primero")
    assert escritos == [(0x4102, 0)]
    with pytest.raises(ValueError):
        lec.mandar("select.js_solar_prioridad_carga", "select_option", "Inventada")


def test_trama_de_escritura_fc06():
    assert modbus.rtu_escribir(1, 0x4102, 1).hex()[:12] == "010641020001"


def test_cable_que_no_conozco_da_pistas():
    r = {0x10: 2305, 0x11: 5002, 0x90: 5240}

    class Con:
        def leer(self, funcion, inicio, cantidad):
            return [r.get(i, 0) for i in range(inicio, inicio + cantidad)]

    pistas = inversor.explorar(Con())
    assert any("230.5 V" in p for p in pistas) and any("50.02 Hz" in p for p in pistas) and any("52.4 V" in p for p in pistas)
