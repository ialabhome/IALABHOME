"""El sol de mañana: cuánto pueden dar las placas mañana.

1. La previsión de radiación hora a hora (Open-Meteo, gratis y sin cuenta; solo se le manda el
   lugar de la casa, como al tiempo de met.no).
2. Corregida con lo que pasó de verdad: los últimos días, lo que midió el sensor de radiación de
   la casa frente a lo que decía la previsión para esos mismos días (cada sitio tiene su sesgo:
   sombras, calima, la orientación del sensor…).
3. Pasada a producción con el rendimiento real de las placas que ya mide Solar (lo producido
   frente a lo esperado, en los ratos en que el inversor no frenaba).

Sin sensor de radiación, o sin días suficientes, usa la previsión tal cual y lo dice.
Es lo que PUEDEN dar: un híbrido con la batería llena y poco consumo dará menos.
"""
from __future__ import annotations

import json
import statistics
import time
import urllib.request
from datetime import date, datetime, timedelta

URL = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
       "&hourly=shortwave_radiation,cloud_cover&past_days={pasados}&forecast_days=3&timezone=auto")
AGENTE = "IALABHOME/1.0"
DIAS_MIN_CORRECCION = 3
HORAS_DIA_ENTERO = 20      # un día con menos horas contadas es un día a medias (empezó a contar tarde)
CADA = 3 * 3600


def bajar(lat: float, lon: float, pasados: int = 14) -> dict:
    req = urllib.request.Request(URL.format(lat=round(lat, 3), lon=round(lon, 3), pasados=pasados), headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def por_dia(api: dict) -> dict[str, dict]:
    """{día: {"rad_wh_m2": suma de la previsión, "horas": {h: W/m²}, "nubes": media de nubes de 8 a 18 h}}."""
    h = api.get("hourly") or {}
    dias: dict[str, dict] = {}
    for t, rad, nub in zip(h.get("time") or [], h.get("shortwave_radiation") or [], h.get("cloud_cover") or []):
        dia, hora = t[:10], int(t[11:13])
        d = dias.setdefault(dia, {"rad_wh_m2": 0.0, "horas": {}, "_nubes": []})
        if rad is not None:
            d["rad_wh_m2"] += float(rad)        # media de cada hora × 1 h
            d["horas"][hora] = float(rad)
        if nub is not None and 8 <= hora <= 18:
            d["_nubes"].append(float(nub))
    for d in dias.values():
        n = d.pop("_nubes")
        d["nubes"] = round(statistics.fmean(n)) if n else None
        d["rad_wh_m2"] = round(d["rad_wh_m2"])
    return dias


def calcular(api: dict, dias_casa: dict, kwp: float, rend_sistema: float, rendimiento_real: float | None,
             hoy: date | None = None, hora: float | None = None, sol: tuple[float, float] | None = None) -> dict:
    """La previsión del próximo día de sol, con la corrección de la casa. dias_casa = Solar.datos["dias"].
    De día habla de hoy; de noche, del próximo día de sol (antes del amanecer, ese día es hoy)."""
    hoy = hoy or date.today()
    if hora is None:
        n = datetime.now()
        hora = n.hour + n.minute / 60
    prev = por_dia(api)
    # el texto cambia con el sol: del amanecer al anochecer habla de HOY (lo que queda); de noche, del día que viene
    # (antes del amanecer ese día es hoy; después del anochecer, mañana). sol = (amanecer, anochecer) en horas;
    # sin ubicación, la primera y la última hora con sol de la previsión de hoy.
    if sol is None:
        con_sol = sorted(int(h) for h, w in ((prev.get(hoy.isoformat()) or {}).get("horas") or {}).items() if w > 0)
        sol = (con_sol[0], con_sol[-1] + 1) if con_sol else (8.0, 18.0)
    amanece, anochece = sol
    es_hoy = amanece <= hora < anochece
    manana = (hoy if hora < anochece else hoy + timedelta(days=1)).isoformat()
    if manana not in prev:
        return {"ok": False, "error": "la previsión no trae ese día"}
    # sesgo del sitio: medido / previsto, en días pasados con sol de verdad
    cocientes = []
    for dia, p in prev.items():
        if dia >= hoy.isoformat():
            continue
        medido = (dias_casa.get(dia) or {}).get("rad_wh_m2")
        if medido and p["rad_wh_m2"] >= 500 and medido >= 300:
            cocientes.append(medido / p["rad_wh_m2"])
    correccion = statistics.median(cocientes) if len(cocientes) >= DIAS_MIN_CORRECCION else 1.0
    correccion = min(max(correccion, 0.4), 1.6)          # un sensor sucio o roto no puede disparar el número
    rend = rendimiento_real if rendimiento_real else 1.0
    m = prev[manana]
    horas_rad = dict(m["horas"])
    if es_hoy:                                            # de hoy solo cuenta lo que queda
        horas_rad = {h: (w if int(h) >= int(hora) else 0) for h, w in horas_rad.items()}
    rad = sum(horas_rad.values()) * correccion
    kwh = rad / 1000 * kwp * rend_sistema * rend
    horas = {h: round(w * correccion / 1000 * kwp * 1000 * rend_sistema * rend) for h, w in sorted(horas_rad.items())}
    pico = max(horas.values(), default=0)
    buenas = [h for h, w in horas.items() if pico and w >= 0.6 * pico and w >= 100]
    # comparar con lo producido los últimos días (lo que el inversor dio de verdad)
    # solo días medidos enteros: un día que empezó a contar a mediodía daría una media falsa
    enteros = [(dia, d.get("prod_wh", 0) / 1000) for dia, d in sorted(dias_casa.items())
               if dia < hoy.isoformat() and len(d.get("horas") or {}) >= HORAS_DIA_ENTERO][-7:]
    hechos = [x for _d, x in enteros]
    media = round(statistics.fmean(hechos), 1) if hechos else None
    r = {"ok": True, "dia": manana, "es_hoy": es_hoy, "kwh": round(kwh, 1), "rad_kwh_m2": round(rad / 1000, 2), "nubes": m["nubes"],
         "horas_w": horas, "pico_w": pico, "mejores": [min(buenas), max(buenas) + 1] if buenas else None,
         "correccion": round(correccion, 2), "dias_correccion": len(cocientes),
         "rendimiento": round(rend, 2) if rendimiento_real else None, "media_7_kwh": media, "dias_media": len(hechos),
         "ultimo_medido": enteros[-1][0] if enteros else None, "hoy": hoy.isoformat()}
    r["texto"] = texto(r)
    return r


def _cielo(nubes: int | None) -> str:
    if nubes is None:
        return ""
    if nubes < 20:
        return "despejado"
    if nubes < 50:
        return "con algunas nubes"
    if nubes < 80:
        return "bastante nublado"
    return "cubierto"


def texto(r: dict) -> str:
    kwh = f"{r['kwh']:.1f}".replace(".", ",")
    if r.get("es_hoy"):
        t = f"Hoy quedan hasta unos {kwh} kWh de las placas"
    elif r.get("dia") == (r.get("hoy") or date.today().isoformat()):       # de madrugada, antes del amanecer: el día es hoy
        t = f"Hoy las placas pueden dar hasta unos {kwh} kWh"
    else:
        t = f"Mañana las placas pueden dar hasta unos {kwh} kWh"
    if r.get("nubes") is not None:
        t += f" (día {_cielo(r['nubes'])})"
    t += "."
    if r.get("mejores"):
        a, b = r["mejores"]
        t += f" Lo mejor, de {a} a {b} h: buen momento para lavadora, termo o aires."
    elif r["kwh"] < 0.5:
        t += " Apenas habrá sol: cuenta con la batería y la red."
    if r.get("media_7_kwh"):
        m = f"{r['media_7_kwh']:.1f}".replace(".", ",")
        if r.get("dias_media") == 1:
            hoy_ = date.fromisoformat(r.get("hoy") or date.today().isoformat())
            u = r.get("ultimo_medido")
            if u == (hoy_ - timedelta(days=1)).isoformat():
                t += f" Ayer dieron {m} kWh."
            else:
                t += f" El día {int(u[8:])} dieron {m} kWh."
        else:
            t += f" Estos días han dado de media {m} kWh."
    if r["dias_correccion"] < DIAS_MIN_CORRECCION:
        t += (f" (Es la previsión tal cual: se afina a tu casa cuando tenga {DIAS_MIN_CORRECCION} días de sol"
              " medidos con tu estación.)")
    return t


class SolManana:
    """Guarda la última previsión y la renueva cada pocas horas (la llama Solar desde su bucle)."""

    def __init__(self, solar) -> None:
        self.solar = solar
        self.ultima: dict | None = None
        self.api: dict | None = None
        self._cuando = 0.0
        self.error = ""

    def renovar(self, ahora: float | None = None, bajador=bajar) -> None:
        ahora = ahora or time.time()
        if ahora - self._cuando < CADA and self.api:
            return
        if not self.solar.lugar:
            self.error = "falta la ubicación de la casa (Ajustes)"
            return
        try:
            self.api = bajador(*self.solar.lugar)
            self._cuando = ahora
            self.error = ""
        except Exception as exc:  # noqa: BLE001 — sin internet: se queda con la última
            self.error = f"no pude bajar la previsión ({exc})"
            self._cuando = ahora - CADA + 900        # reintenta en 15 min

    def resumen(self) -> dict:
        if not self.api:
            return {"ok": False, "error": self.error or "aún no hay previsión"}
        r = self.solar.rendimientos()[-14:]
        real = statistics.median([x for _d, x in r]) if len(r) >= 3 else None
        sol = None
        if self.solar.lugar:
            from .autos import hora_del_sol

            n = datetime.now()
            a, b = (hora_del_sol(n, e, *self.solar.lugar) for e in ("sunrise", "sunset"))
            if a and b:
                sol = (a.hour + a.minute / 60, b.hour + b.minute / 60)
        try:
            out = calcular(self.api, self.solar.datos["dias"], self.solar.kwp, self.solar.rendimiento_sistema, real, sol=sol)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        out["actualizada"] = datetime.fromtimestamp(self._cuando).strftime("%H:%M") if self._cuando else ""
        return out
