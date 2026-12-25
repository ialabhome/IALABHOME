"""La estación meteorológica: leerla (de muchas marcas) y mandar sus datos a los servicios de siempre.

Cómo se lee, según la estación:
- «ecowitt»: Ecowitt / Fine Offset por la red (GW1000, GW1100, GW2000, WH2650, WN19…): su API local (puerto 45000).
- «recibir»: la estación manda ella sus datos a IALABHOME («servidor personalizado» de Ecowitt, Ambient, Froggit,
  Bresser, Sainlogic, Misol…; protocolo Ecowitt o Wunderground). IALABHOME escucha en /estacion/ecowitt y /estacion/wu.
- «weatherlink_live»: Davis WeatherLink Live, su API local documentada (/v1/current_conditions).
- «davis_vantage»: Davis Vantage Pro2 / Vue por WeatherLinkIP (puerto 22222) o por cable (consola en serie/USB): paquete LOOP.
- «tempest»: WeatherFlow Tempest, sus avisos por la red (UDP 50222).
- «weather_display»: lo que escribe Weather Display en clientraw.txt (fichero o dirección web). Así vale cualquier
  estación que lea Weather Display (Oregon, La Crosse, Peet Bros, Hideki…) mientras siga funcionando.

A dónde se manda: Wunderground, PWSWeather, WOW (Met Office), AWEKAS, CWOP, Windy, Weathercloud,
OpenWeatherMap y Meteotemplate. Todo con unidades del sistema métrico por dentro.
"""
from __future__ import annotations

import hashlib
import json
import math
import socket
import threading
import time
import urllib.parse
import urllib.request
from typing import Callable

from .directos import ECO_NOMBRES, ecowitt_decodificar

AGENTE = "IALABHOME/1.0"
TIPOS = ["ecowitt", "recibir", "weatherlink_live", "davis_vantage", "tempest", "weather_display"]

NOMBRES = {**ECO_NOMBRES,
           "dewpointc": ("Punto de rocío", "°C", "temperature"),
           "eventrainmm": ("Lluvia del episodio", "mm", "precipitation"),
           "lightning_km": ("Distancia del último rayo", "km", "distance"),
           "lightning_num": ("Rayos hoy", None, None)}

SERVICIOS = {
    "wu": "Wunderground", "pws": "PWSWeather", "wow": "WOW (Met Office)", "awekas": "AWEKAS", "cwop": "CWOP",
    "windy": "Windy", "weathercloud": "Weathercloud", "owm": "OpenWeatherMap", "meteotemplate": "Meteotemplate",
}
CADA = {"cwop": 600, "weathercloud": 600}     # segundos entre envíos; el resto, cada 5 minutos
CADA_DEFECTO = 300


# --- unidades ---------------------------------------------------------------------------------------

def f_a_c(f): return (float(f) - 32) * 5 / 9
def c_a_f(c): return float(c) * 9 / 5 + 32
def in_a_mm(x): return float(x) * 25.4
def mm_a_in(x): return float(x) / 25.4
def mph_a_kmh(x): return float(x) * 1.609344
def kmh_a_mph(x): return float(x) / 1.609344
def kmh_a_ms(x): return float(x) / 3.6
def inhg_a_hpa(x): return float(x) * 33.8638866
def hpa_a_inhg(x): return float(x) / 33.8638866
def kts_a_kmh(x): return float(x) * 1.852


def rocio(t: float, h: float) -> float:
    """Punto de rocío (fórmula de Magnus)."""
    a, b = 17.62, 243.12
    g = math.log(max(h, 1) / 100) + a * t / (b + t)
    return b * g / (a - g)


def redondear(d: dict) -> dict:
    salida = {}
    for k, v in d.items():
        if v is None:
            continue
        try:
            salida[k] = round(float(v), 1)
        except (TypeError, ValueError):
            continue
    if "tempc" in salida and "humidity" in salida and "dewpointc" not in salida:
        salida["dewpointc"] = round(rocio(salida["tempc"], salida["humidity"]), 1)
    return salida


# --- leer: cada tipo devuelve {clave: valor en métrico} ------------------------------------------------

def de_imperial(d: dict) -> dict:
    """Lo que manda una estación «servidor personalizado» (protocolo Ecowitt o Wunderground) → métrico."""
    g = lambda *ks: next((d[k] for k in ks if d.get(k) not in (None, "", "-9999")), None)
    v = {}
    conv = [("tempc", ("tempf",), f_a_c), ("tempinc", ("tempinf", "indoortempf"), f_a_c),
            ("dewpointc", ("dewptf",), f_a_c),
            ("humidity", ("humidity",), float), ("humidityin", ("humidityin", "indoorhumidity"), float),
            ("baromrelhpa", ("baromrelin", "baromin"), inhg_a_hpa), ("baromabshpa", ("baromabsin",), inhg_a_hpa),
            ("winddir", ("winddir",), float), ("windspeedkmh", ("windspeedmph",), mph_a_kmh),
            ("windgustkmh", ("windgustmph",), mph_a_kmh), ("maxdailygustkmh", ("maxdailygust",), mph_a_kmh),
            ("rainratemm", ("rainratein", "rainin"), in_a_mm), ("eventrainmm", ("eventrainin",), in_a_mm),
            ("dailyrainmm", ("dailyrainin",), in_a_mm), ("weeklyrainmm", ("weeklyrainin",), in_a_mm),
            ("monthlyrainmm", ("monthlyrainin",), in_a_mm), ("yearlyrainmm", ("yearlyrainin",), in_a_mm),
            ("solarradiation", ("solarradiation",), float), ("uv", ("uv", "UV"), float),
            ("lightning_km", ("lightning",), float), ("lightning_num", ("lightning_num",), float)]
    for clave, nombres, f in conv:
        x = g(*nombres)
        if x is not None:
            try:
                v[clave] = f(x)
            except (TypeError, ValueError):
                pass
    return redondear(v)


def leer_ecowitt(ip: str) -> dict:
    with socket.create_connection((ip, 45000), 5) as s:
        s.sendall(bytes([0xFF, 0xFF, 0x27, 0x03, 0x2A]))
        resp = s.recv(2048)
    return redondear(ecowitt_decodificar(resp))


_WLL_CUBETA = {1: 0.254, 2: 0.2, 3: 0.1, 4: 0.0254}     # mm por golpe de cubeta, según rain_size


def de_weatherlink_live(j: dict) -> dict:
    v = {}
    for c in (j.get("data") or {}).get("conditions") or []:
        t = c.get("data_structure_type")
        if t == 1 and c.get("temp") is not None and "tempc" not in v:
            cub = _WLL_CUBETA.get(c.get("rain_size") or 1, 0.254)
            v.update({"tempc": f_a_c(c["temp"]), "humidity": c.get("hum"),
                      "dewpointc": f_a_c(c["dew_point"]) if c.get("dew_point") is not None else None,
                      "windspeedkmh": mph_a_kmh(c["wind_speed_last"]) if c.get("wind_speed_last") is not None else None,
                      "winddir": c.get("wind_dir_last"),
                      "windgustkmh": mph_a_kmh(c["wind_speed_hi_last_10_min"]) if c.get("wind_speed_hi_last_10_min") is not None else None,
                      "rainratemm": (c.get("rain_rate_last") or 0) * cub, "dailyrainmm": (c.get("rainfall_daily") or 0) * cub,
                      "monthlyrainmm": (c.get("rainfall_monthly") or 0) * cub, "yearlyrainmm": (c.get("rainfall_year") or 0) * cub,
                      "solarradiation": c.get("solar_rad"), "uv": c.get("uv_index")})
        elif t == 3:
            if c.get("bar_sea_level") is not None:
                v["baromrelhpa"] = inhg_a_hpa(c["bar_sea_level"])
            if c.get("bar_absolute") is not None:
                v["baromabshpa"] = inhg_a_hpa(c["bar_absolute"])
        elif t == 4 and c.get("temp_in") is not None:
            v["tempinc"], v["humidityin"] = f_a_c(c["temp_in"]), c.get("hum_in")
    if not v:
        raise ValueError("la WeatherLink Live no da datos de ninguna estación")
    return redondear(v)


def leer_weatherlink_live(ip: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(f"http://{ip}/v1/current_conditions", headers={"User-Agent": AGENTE}), timeout=8) as r:
        return de_weatherlink_live(json.loads(r.read()))


def crc_davis(datos: bytes) -> int:
    """CRC-CCITT de Davis (polinomio 0x1021, empieza en 0): sobre un paquete entero con su CRC da 0."""
    crc = 0
    for b in datos:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def de_loop(p: bytes, cubeta_mm: float = 0.254) -> dict:
    """Paquete LOOP de la consola Davis Vantage (99 bytes, documentado por Davis en su protocolo de serie)."""
    if len(p) < 99 or p[:3] != b"LOO":
        raise ValueError("no es un paquete LOOP")
    if crc_davis(p[:99]) != 0:
        raise ValueError("CRC malo")
    u16 = lambda i: int.from_bytes(p[i:i + 2], "little")
    s16 = lambda i: int.from_bytes(p[i:i + 2], "little", signed=True)
    v = {}
    if u16(7):
        v["baromrelhpa"] = inhg_a_hpa(u16(7) / 1000)
    if s16(9) != 32767:
        v["tempinc"] = f_a_c(s16(9) / 10)
    if p[11] != 255:
        v["humidityin"] = p[11]
    if s16(12) != 32767:
        v["tempc"] = f_a_c(s16(12) / 10)
    if p[14] != 255:
        v["windspeedkmh"] = mph_a_kmh(p[14])
    if u16(16) not in (0, 32767):
        v["winddir"] = u16(16) % 360
    if p[33] != 255:
        v["humidity"] = p[33]
    v["rainratemm"] = u16(41) * cubeta_mm
    if p[43] != 255:
        v["uv"] = p[43] / 10
    if u16(44) != 32767:
        v["solarradiation"] = u16(44)
    v["dailyrainmm"] = u16(50) * cubeta_mm
    v["monthlyrainmm"] = u16(52) * cubeta_mm
    v["yearlyrainmm"] = u16(54) * cubeta_mm
    return redondear(v)


def _conectar_davis(destino: str):
    """«192.168.1.40» (WeatherLinkIP, puerto 22222) o «COM3» / «/dev/ttyUSB0» (cable, 19200 baudios)."""
    if destino.upper().startswith("COM") or destino.startswith("/dev/"):
        import serial  # noqa: PLC0415 - solo hace falta con cable

        s = serial.Serial(destino, 19200, timeout=2)
        return s.write, lambda n: s.read(n), s.close
    host, _, pto = destino.partition(":")
    so = socket.create_connection((host, int(pto or 22222)), 5)
    so.settimeout(3)

    def leer(n: int) -> bytes:
        b = b""
        while len(b) < n:
            try:
                x = so.recv(n - len(b))
            except socket.timeout:
                break
            if not x:
                break
            b += x
        return b

    return so.sendall, leer, so.close


def leer_davis(destino: str, cubeta_mm: float = 0.254) -> dict:
    escribir, leer, cerrar = _conectar_davis(destino)
    try:
        for _ in range(3):                      # despertar la consola: «\n» → «\n\r»
            escribir(b"\n")
            if leer(2) == b"\n\r":
                break
        else:
            raise TimeoutError("la consola Davis no despierta")
        escribir(b"LOOP 1\n")
        ack = leer(1)
        if ack != b"\x06":
            raise ValueError("la consola no acepta LOOP")
        return de_loop(leer(99), cubeta_mm)
    finally:
        cerrar()


def de_clientraw(texto: str) -> dict:
    """clientraw.txt de Weather Display (formato publicado por Weather Display en clientrawdescription.txt)."""
    c = texto.split()
    if len(c) < 14 or c[0] != "12345":
        raise ValueError("no es un clientraw.txt de Weather Display")
    n = lambda i: float(c[i]) if i < len(c) and c[i] not in ("", "-", "---") else None
    v = {"windspeedkmh": kts_a_kmh(n(1)), "windgustkmh": kts_a_kmh(n(2)), "winddir": n(3), "tempc": n(4),
         "humidity": n(5), "baromrelhpa": n(6), "dailyrainmm": n(7), "monthlyrainmm": n(8), "yearlyrainmm": n(9),
         "rainratemm": n(10) * 60 if n(10) is not None else None, "tempinc": n(12), "humidityin": n(13) or None}
    if n(71) is not None:
        v["maxdailygustkmh"] = kts_a_kmh(n(71))
    if n(72) is not None:
        v["dewpointc"] = n(72)
    if n(79) is not None:
        v["uv"] = n(79)
    if n(127) is not None:
        v["solarradiation"] = n(127)
    return redondear(v)


def leer_clientraw(fuente: str) -> dict:
    if fuente.startswith(("http://", "https://")):
        with urllib.request.urlopen(urllib.request.Request(fuente, headers={"User-Agent": AGENTE}), timeout=8) as r:
            return de_clientraw(r.read().decode("latin-1"))
    with open(fuente, encoding="latin-1") as f:
        return de_clientraw(f.read())


def presion_mar(abs_hpa: float, altitud_m: float, temp_c: float = 15.0) -> float:
    """Presión al nivel del mar desde la de la estación (fórmula hipsométrica)."""
    return abs_hpa * (1 - 0.0065 * altitud_m / (temp_c + 0.0065 * altitud_m + 273.15)) ** -5.257


# --- la estación en marcha --------------------------------------------------------------------------------

class Estacion:
    """Lee (o recibe) la estación, publica sus sensores y manda los datos a los servicios puestos."""

    def __init__(self, cfg: dict, poner: Callable[[str, dict, str], None], log: Callable[[str], None],
                 asignar: Callable[[str, str, str], str] | None = None, nombres: dict | None = None,
                 lugar: tuple[float, float] | None = None) -> None:
        self.cfg, self.poner, self.log, self.lugar = cfg, poner, log, lugar
        self.tipo = cfg.get("tipo") or "ecowitt"
        if self.tipo not in TIPOS:
            raise ValueError(f"tipo de estación desconocido: {self.tipo}")
        self.ultimo: dict = {}
        self.ts = 0.0
        self.ok = False
        self.envios: dict[str, dict] = {}         # servicio -> {ts, ok, texto}
        self._parar = False
        self._lluvia_dia = (time.strftime("%Y-%m-%d"), 0.0)    # Tempest: la lluvia del día la cuenta IALABHOME
        self.eid: dict[str, str] = {}
        for clave, (nombre, _u, _c) in NOMBRES.items():
            eid = asignar("ecowitt", clave, f"sensor.estacion_{clave}") if asignar else f"sensor.estacion_{clave}"
            self.eid[clave] = eid
            if nombres is not None:
                nombres.setdefault(eid, nombre)

    # --- datos nuevos (de leer o de recibir)
    def nuevos(self, valores: dict, fuente: str = "") -> None:
        if not valores:
            return
        alt = float(self.cfg.get("altitud") or 0)
        if "baromrelhpa" not in valores and "baromabshpa" in valores:
            valores["baromrelhpa"] = round(presion_mar(valores["baromabshpa"], alt, valores.get("tempc", 15.0)), 1)
        self.ultimo = {**self.ultimo, **valores}
        self.ts = time.time()
        if not self.ok:
            self.log(f"ESTACIÓN · recibiendo datos ({self.tipo}{', ' + fuente if fuente else ''}: {len(valores)} valores)")
        self.ok = True
        for k, v in valores.items():
            if k in self.eid:
                _n, unidad, clase = NOMBRES[k]
                attrs = {k2: v2 for k2, v2 in (("unit_of_measurement", unidad), ("device_class", clase)) if v2}
                self.poner(self.eid[k], {"state": str(v), "attributes": attrs}, "estacion")

    def leer_ahora(self) -> dict:
        c = self.cfg
        if self.tipo == "ecowitt":
            return leer_ecowitt(c["ip"])
        if self.tipo == "weatherlink_live":
            return leer_weatherlink_live(c["ip"])
        if self.tipo == "davis_vantage":
            return leer_davis(c["ip"], 0.2 if str(c.get("cubeta")) == "0.2mm" else 0.254)
        if self.tipo == "weather_display":
            return leer_clientraw(c.get("fichero") or "")
        raise ValueError("esta estación no se lee: manda ella sus datos")

    def tempest(self, mensaje: dict) -> None:
        """Un aviso UDP de la Tempest (obs_st cada minuto, rapid_wind cada 3 s)."""
        if mensaje.get("type") == "rapid_wind":
            _t, ms, dire = mensaje["ob"][:3]
            self.nuevos({"windspeedkmh": round(ms * 3.6, 1), "winddir": dire}, "Tempest")
        elif mensaje.get("type") == "obs_st":
            o = mensaje["obs"][0]
            hoy = time.strftime("%Y-%m-%d")
            dia, acum = self._lluvia_dia
            acum = (acum if dia == hoy else 0.0) + float(o[12] or 0)
            self._lluvia_dia = (hoy, acum)
            v = {"windspeedkmh": (o[2] or 0) * 3.6, "windgustkmh": (o[3] or 0) * 3.6, "winddir": o[4],
                 "baromabshpa": o[6], "tempc": o[7], "humidity": o[8], "solarradiation_lux": o[9], "uv": o[10],
                 "solarradiation": o[11], "rainratemm": float(o[12] or 0) * 60, "dailyrainmm": acum}
            if o[15]:
                v["lightning_num"], v["lightning_km"] = o[15], o[14]
            self.nuevos(redondear(v), "Tempest")

    def arrancar(self) -> None:
        if self.tipo == "tempest":
            threading.Thread(target=self._escuchar_tempest, name="estacion-tempest", daemon=True).start()
        elif self.tipo != "recibir":
            threading.Thread(target=self._bucle, name="estacion", daemon=True).start()
        threading.Thread(target=self._bucle_envios, name="estacion-envios", daemon=True).start()

    def _bucle(self) -> None:
        cada, fallos = (30.0 if self.tipo == "weather_display" else 16.0), 0
        while not self._parar:
            try:
                self.nuevos(self.leer_ahora())
                fallos = 0
            except Exception as exc:  # noqa: BLE001 - la estación se va y vuelve
                fallos += 1
                if self.ok or fallos == 1:
                    self.log(f"ESTACIÓN · no contesta ({exc})")
                self.ok = False
            time.sleep(cada)

    def _escuchar_tempest(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", int(self.cfg.get("puerto") or 50222)))
        while not self._parar:
            try:
                datos, _ = s.recvfrom(4096)
                self.tempest(json.loads(datos))
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            except OSError:
                time.sleep(5)

    # --- mandar a los servicios
    def puestos(self) -> list[str]:
        c = self.cfg
        req = {"wu": ("wu_id", "wu_clave"), "pws": ("pws_id", "pws_clave"), "wow": ("wow_id", "wow_clave"),
               "awekas": ("awekas_usuario", "awekas_clave"), "cwop": ("cwop_indicativo",), "windy": ("windy_clave",),
               "weathercloud": ("weathercloud_id", "weathercloud_clave"), "owm": ("owm_clave", "owm_estacion"),
               "meteotemplate": ("meteotemplate_url", "meteotemplate_clave")}
        return [s for s, ks in req.items() if all(str(c.get(k) or "").strip() for k in ks)]

    def _bucle_envios(self) -> None:
        time.sleep(60)
        while not self._parar:
            self.enviar_todo()
            time.sleep(30)

    def enviar_todo(self, forzar: bool = False) -> dict:
        hechos = {}
        if not self.ultimo or time.time() - self.ts > 600:
            return hechos                           # datos viejos: no se mandan
        for s in self.puestos():
            previo = self.envios.get(s) or {}
            if not forzar and time.time() - previo.get("ts", 0) < CADA.get(s, CADA_DEFECTO):
                continue
            try:
                texto = enviar(s, self.cfg, self.ultimo, self.lugar)
                self.envios[s] = {"ts": time.time(), "ok": True, "texto": texto[:120]}
                if not previo.get("ok", False):
                    self.log(f"ESTACIÓN · enviando a {SERVICIOS[s]}")
            except Exception as exc:  # noqa: BLE001 - un servicio caído no para a los demás
                self.envios[s] = {"ts": time.time(), "ok": False, "texto": str(exc)[:160]}
                if previo.get("ok", True):
                    self.log(f"ESTACIÓN · {SERVICIOS[s]} no acepta los datos: {exc}")
            hechos[s] = self.envios[s]
        return hechos


# --- los servicios: cada uno con su formato público --------------------------------------------------------

def _wu_parametros(v: dict) -> dict:
    """Los parámetros de siempre del protocolo de Wunderground (también los usan PWSWeather y WOW)."""
    p = {"dateutc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())}
    pares = [("tempf", "tempc", c_a_f), ("humidity", "humidity", int), ("dewptf", "dewpointc", c_a_f),
             ("baromin", "baromrelhpa", hpa_a_inhg), ("winddir", "winddir", int), ("windspeedmph", "windspeedkmh", kmh_a_mph),
             ("windgustmph", "windgustkmh", kmh_a_mph), ("rainin", "rainratemm", mm_a_in), ("dailyrainin", "dailyrainmm", mm_a_in),
             ("monthlyrainin", "monthlyrainmm", mm_a_in), ("yearlyrainin", "yearlyrainmm", mm_a_in),
             ("solarradiation", "solarradiation", float), ("UV", "uv", float),
             ("indoortempf", "tempinc", c_a_f), ("indoorhumidity", "humidityin", int)]
    for nombre, clave, f in pares:
        if clave in v:
            x = f(v[clave])
            p[nombre] = x if isinstance(x, int) else round(x, 3 if "in" in nombre and "rain" in nombre or nombre == "baromin" else 1)
    p["softwaretype"] = "IALABHOME"
    return p


def _get(url: str, espera: float = 15.0) -> str:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENTE}), timeout=espera) as r:
        return r.read(2000).decode("utf-8", "replace").strip()


def url_envio(servicio: str, c: dict, v: dict) -> str:
    """La dirección a la que se manda (sin abrirla): así se puede comprobar sin red."""
    q = urllib.parse.urlencode
    if servicio == "wu":
        return "https://weatherstation.wunderground.com/weatherstation/updateweatherstation.php?" + q(
            {"ID": c["wu_id"], "PASSWORD": c["wu_clave"], **_wu_parametros(v), "action": "updateraw"})
    if servicio == "pws":
        return "https://pwsupdate.pwsweather.com/api/v1/submitwx?" + q(
            {"ID": c["pws_id"], "PASSWORD": c["pws_clave"], **_wu_parametros(v)})
    if servicio == "wow":
        return "https://wow.metoffice.gov.uk/automaticreading?" + q(
            {"siteid": c["wow_id"], "siteAuthenticationKey": c["wow_clave"], **_wu_parametros(v)})
    if servicio == "awekas":
        ahora = time.localtime()
        g = lambda k: "" if k not in v else str(v[k])
        campos = [c["awekas_usuario"], hashlib.md5(str(c["awekas_clave"]).encode()).hexdigest(),
                  time.strftime("%d.%m.%Y", ahora), time.strftime("%H:%M", ahora), g("tempc"), g("humidity"),
                  g("baromrelhpa"), g("dailyrainmm"), g("windspeedkmh"), g("winddir"), "", "", "", "es", "",
                  g("windgustkmh"), g("solarradiation"), g("uv"), "", "", "", g("rainratemm"), "IALABHOME"]
        return "http://data.awekas.at/eingabe_pruefung.php?val=" + urllib.parse.quote(";".join(campos), safe=";:.-")
    if servicio == "windy":
        p = {"station": int(c.get("windy_estacion") or 0)}
        for nombre, clave, f in (("temp", "tempc", float), ("humidity", "humidity", float), ("dewpoint", "dewpointc", float),
                                 ("pressure", "baromrelhpa", lambda x: float(x) * 100), ("wind", "windspeedkmh", kmh_a_ms),
                                 ("gust", "windgustkmh", kmh_a_ms), ("winddir", "winddir", float), ("uv", "uv", float),
                                 ("solarradiation", "solarradiation", float), ("precip", "rainratemm", float)):
            if clave in v:
                p[nombre] = round(f(v[clave]), 1)
        return f"https://stations.windy.com/pws/update/{urllib.parse.quote(str(c['windy_clave']))}?" + q(p)
    if servicio == "weathercloud":
        p = {"wid": c["weathercloud_id"], "key": c["weathercloud_clave"], "ver": "1.0", "type": "IALABHOME"}
        for nombre, clave, f in (("temp", "tempc", lambda x: x * 10), ("hum", "humidity", float), ("dew", "dewpointc", lambda x: x * 10),
                                 ("bar", "baromrelhpa", lambda x: x * 10), ("wspd", "windspeedkmh", lambda x: kmh_a_ms(x) * 10),
                                 ("wspdhi", "windgustkmh", lambda x: kmh_a_ms(x) * 10), ("wdir", "winddir", float),
                                 ("rain", "dailyrainmm", lambda x: x * 10), ("rainrate", "rainratemm", lambda x: x * 10),
                                 ("solarrad", "solarradiation", lambda x: x * 10), ("uvi", "uv", lambda x: x * 10),
                                 ("tempin", "tempinc", lambda x: x * 10), ("humin", "humidityin", float)):
            if clave in v:
                p[nombre] = int(round(f(float(v[clave]))))
        return "https://api.weathercloud.net/v01/set?" + q(p)
    if servicio == "meteotemplate":
        p = {"U": int(time.time()), "PASS": c["meteotemplate_clave"], "SW": "IALABHOME"}
        for nombre, clave in (("T", "tempc"), ("H", "humidity"), ("P", "baromrelhpa"), ("W", "windspeedkmh"),
                              ("G", "windgustkmh"), ("B", "winddir"), ("R", "dailyrainmm"), ("RR", "rainratemm"),
                              ("S", "solarradiation"), ("UV", "uv"), ("TIN", "tempinc"), ("HIN", "humidityin"), ("D", "dewpointc")):
            if clave in v:
                p[nombre] = v[clave]
        base = str(c["meteotemplate_url"]).rstrip("?")
        return base + ("&" if "?" in base else "?") + q(p)
    raise ValueError(f"servicio desconocido: {servicio}")


def _grados_aprs(valor: float, lat: bool) -> str:
    h = ("N" if valor >= 0 else "S") if lat else ("E" if valor >= 0 else "W")
    a = abs(valor)
    g, m = int(a), (a - int(a)) * 60
    return f"{g:02d}{m:05.2f}{h}" if lat else f"{g:03d}{m:05.2f}{h}"


def paquete_cwop(indicativo: str, v: dict, lugar: tuple[float, float], ahora: float | None = None) -> str:
    """Una línea APRS de tiempo para CWOP (formato de la guía de CWOP / APRS: «...» = sin dato)."""
    t = time.gmtime(ahora or time.time())

    def n3(clave, f=float):
        return f"{int(round(f(v[clave]))):03d}" if clave in v else "..."

    if "tempc" in v:
        tf = int(round(c_a_f(v["tempc"])))
        temp = f"{tf:03d}" if tf >= 0 else f"-{abs(tf):02d}"
    else:
        temp = "..."
    hum = ".." if "humidity" not in v else ("00" if int(v["humidity"]) >= 100 else f"{int(v['humidity']):02d}")
    baro = f"{int(round(v['baromrelhpa'] * 10)):05d}" if "baromrelhpa" in v else "....."
    s = (f"{indicativo.upper()}>APRS,TCPIP*:@{time.strftime('%d%H%M', t)}z"
         f"{_grados_aprs(lugar[0], True)}/{_grados_aprs(lugar[1], False)}"
         f"_{n3('winddir')}/{n3('windspeedkmh', kmh_a_mph)}g{n3('windgustkmh', kmh_a_mph)}t{temp}"
         f"r{n3('rainratemm', lambda x: mm_a_in(x) * 100)}P{n3('dailyrainmm', lambda x: mm_a_in(x) * 100)}"
         f"h{hum}b{baro}")
    if "solarradiation" in v:
        sr = int(round(v["solarradiation"]))
        s += f"L{sr:03d}" if sr < 1000 else f"l{sr - 1000:03d}"
    return s + "IALABHOME"


def enviar(servicio: str, c: dict, v: dict, lugar: tuple[float, float] | None) -> str:
    if servicio == "cwop":
        if not lugar:
            raise ValueError("CWOP necesita la ubicación de la casa (Ajustes → Casa)")
        linea = paquete_cwop(str(c["cwop_indicativo"]), v, lugar)
        with socket.create_connection(("cwop.aprs.net", 14580), 15) as s:
            s.settimeout(10)
            s.recv(512)
            s.sendall(f"user {c['cwop_indicativo'].upper()} pass {c.get('cwop_clave') or -1} vers IALABHOME 1.0\r\n".encode())
            s.recv(512)
            s.sendall((linea + "\r\n").encode())
        return linea
    if servicio == "owm":
        cuerpo = {"station_id": c["owm_estacion"], "dt": int(time.time())}
        for nombre, clave, f in (("temperature", "tempc", float), ("humidity", "humidity", float), ("pressure", "baromrelhpa", float),
                                 ("wind_speed", "windspeedkmh", kmh_a_ms), ("wind_gust", "windgustkmh", kmh_a_ms),
                                 ("wind_deg", "winddir", float), ("dew_point", "dewpointc", float), ("rain_1h", "rainratemm", float)):
            if clave in v:
                cuerpo[nombre] = round(f(v[clave]), 2)
        req = urllib.request.Request(f"https://api.openweathermap.org/data/3.0/measurements?appid={urllib.parse.quote(str(c['owm_clave']))}",
                                     data=json.dumps([cuerpo]).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": AGENTE})
        with urllib.request.urlopen(req, timeout=15) as r:
            return f"{r.status}"
    texto = _get(url_envio(servicio, c, v))
    malo = texto.lower()
    if servicio in ("wu", "wow", "pws") and ("fail" in malo or "error" in malo or "unauthorized" in malo):
        raise ValueError(texto[:120])
    if servicio == "awekas" and not texto.upper().startswith("OK"):
        raise ValueError(texto[:120] or "sin respuesta")
    return texto or "ok"
