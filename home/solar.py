"""Apartado solar: lo que producen los paneles, día a día, y si rinden lo que deberían.

Cada minuto mira la potencia de producción, consumo y red (los sensores que se elijan en
Ajustes → Solar) y la va sumando: kWh de cada día, guardados en datos/solar.json. Así la
historia crece sola desde el primer día.

Lo esperado se calcula de dos formas:
- con la radiación medida (estación Ecowitt u otro sensor en W/m²): lo que deberían dar los
  paneles con la luz que ha habido de verdad. Es la buena para saber si rinden;
- sin sensor de radiación: lo máximo con cielo despejado (aproximado), solo como referencia.

Si varios días seguidos con sol producen bastante menos de lo esperado (suciedad, sombra,
avería), avisa por Telegram una vez.
"""
from __future__ import annotations

import json
import math
import statistics
import threading
import time
from datetime import date, datetime, timedelta, timezone

from . import config

UMBRAL_RENDIMIENTO = 0.70     # por debajo del 70 % de lo esperado, varios días seguidos: aviso
DIAS_PARA_AVISAR = 3
RADIACION_DIA_MINIMA = 1500   # Wh/m² del día: por debajo no se juzga (día muy nublado)
HUECO_MAXIMO = 300            # s: si faltan datos más tiempo, ese tramo no se suma (no se inventa)

# Batería de litio: profundidad de descarga y rendimiento de ida y vuelta. Son las mismas
# cifras que usa IALAB (ialab/fotovoltaica.py), que salieron del motor de SolarLab.
LITIO_PROFUNDIDAD = 0.80
LITIO_RENDIMIENTO = 0.95
DIAS_MINIMOS_COMPARAR = 7     # con menos días medidos hora a hora no se compara nada
# Precios orientativos de mercado residencial, los de SolarLab (expert_sizing_models.dart:
# reportBatteryEurPerKwh y reportPvEurPerKwp). Se pueden cambiar en Ajustes.
PRECIO_BATERIA_KWH = 280
PRECIO_PANELES_KWP = 720
BATERIAS_KWH = (2.5, 5, 10)
PANELES_KWP = (1, 2)


def elevacion_sol(cuando: datetime, lat: float, lon: float) -> float:
    """Altura del sol sobre el horizonte, en grados (fórmula de la NOAA). `cuando` en hora local."""
    utc = cuando.astimezone(timezone.utc)
    n = utc.timetuple().tm_yday
    hora = utc.hour + utc.minute / 60 + utc.second / 3600
    g = 2 * math.pi / 365 * (n - 1 + (hora - 12) / 24)
    ecu = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g)
                    - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
           + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    t_solar = hora * 60 + ecu + 4 * lon
    ha = math.radians(t_solar / 4 - 180)
    la = math.radians(lat)
    cos_z = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)
    return math.degrees(math.asin(max(-1.0, min(1.0, cos_z))))


def radiacion_despejado(elevacion: float) -> float:
    """W/m² sobre horizontal con cielo despejado (modelo de Haurwitz)."""
    if elevacion <= 0:
        return 0.0
    s = math.sin(math.radians(elevacion))
    return 1098 * s * math.exp(-0.057 / s)


def _vatios(estado: dict | None) -> float | None:
    """Potencia en W de un estado (acepta kW)."""
    if not estado:
        return None
    try:
        v = float(estado.get("state"))
    except (TypeError, ValueError):
        return None
    unidad = str((estado.get("attributes") or {}).get("unit_of_measurement") or "").strip().lower()
    return v * 1000 if unidad == "kw" else v



# Con esto o más entrando de la red, el inversor ya saca de las placas todo lo que puede
# (en Solar → Red → Batería la red completa en cuanto falta un poco): no sobra sol.
COMPRA_W = 20

class Solar:
    def __init__(self, casa, ajustes: dict, lugar: tuple[float, float] | None, avisar=None) -> None:
        self.casa = casa
        self.cfg = ajustes
        self.lugar = lugar
        self.avisar = avisar or (lambda _t: None)
        self.kwp = float(ajustes.get("kwp") or 0)
        self.rendimiento_sistema = float(ajustes.get("rendimiento") or 0.8)   # pérdidas: inversor, cables, calor
        self.precio = float(ajustes.get("precio_kwh") or 0)
        self._fichero = config.DATOS / "solar.json"
        self.datos = self._leer()
        self._ultimo: float | None = None
        self.curva: list[tuple] = []          # (cuándo, casa W, placas W) minuto a minuto, 24 h: la gráfica del panel de energía
        self._sobra_desde: float | None = None
        self._cerrojo = threading.Lock()
        self._parar = threading.Event()
        from .sol_manana import SolManana

        self.manana = SolManana(self) if str(ajustes.get("prevision_manana") or "sí").lower().startswith("s") else None
        self._avisado_manana = ""

    # --- guardar / leer
    def _leer(self) -> dict:
        try:
            d = json.loads(self._fichero.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("dias"), dict):
                return d
        except (OSError, ValueError):
            pass
        return {"dias": {}, "avisado": ""}

    def guardar(self) -> None:
        with self._cerrojo:
            texto = json.dumps(self.datos, ensure_ascii=False)
        config.DATOS.mkdir(parents=True, exist_ok=True)
        tmp = self._fichero.with_suffix(".tmp")
        tmp.write_text(texto, encoding="utf-8")
        tmp.replace(self._fichero)

    # --- sumar
    def _estado(self, clave: str) -> dict | None:
        eid = self.cfg.get(clave)
        e = self.casa.estados.get(eid) if eid else None
        if e and (getattr(self.casa, "fuente", None) or {}).get(eid) in ("copia", "guardado"):
            return None   # valor viejo (copiado o de antes de reiniciar): hasta que llegue uno de verdad, no hay dato
        if e and clave == "red" and self.cfg.get("red_signo") == "venta":
            # hay inversores que dan la red al revés (negativo = compras): se le da la vuelta aquí
            try:
                e = {**e, "state": -float(e.get("state"))}
            except (TypeError, ValueError):
                pass
        return e

    def muestra(self, ahora: float | None = None) -> None:
        """Una lectura: suma al día lo que ha pasado desde la anterior."""
        ahora = ahora or time.time()
        previo, self._ultimo = self._ultimo, ahora
        if previo is None:
            return
        dt = ahora - previo
        if dt <= 0 or dt > HUECO_MAXIMO:
            return
        horas = dt / 3600
        cuando = datetime.fromtimestamp(ahora).astimezone()
        dia = cuando.date().isoformat()
        prod = _vatios(self._estado("produccion"))
        cons = _vatios(self._estado("consumo"))
        red = _vatios(self._estado("red"))
        rad = _vatios(self._estado("radiacion"))
        if cons is not None or prod is not None:
            self.curva.append((round(ahora), cons, prod))
            del self.curva[:-1440]
        # un híbrido solo saca de las placas lo que se le pide (la casa + lo que cabe en la batería): el rato
        # que no le falta energía, las placas van frenadas y no valen para juzgarlas. Vale cuando compra a
        # la red, cuando tira de la batería o cuando la batería carga sin estar llena.
        a = self.ahora()
        pct, bat_w = a.get("bateria_pct"), a.get("bateria_w")
        if pct is None and bat_w is None:
            frenado = False                       # sin batería: lo producido es lo que dan
        else:
            libre = ((red or 0) > 50 or (bat_w is not None and bat_w < -50)
                     or (bat_w is not None and bat_w > 50 and (pct is None or pct < 90)))
            frenado = not libre
        with self._cerrojo:
            d = self.datos["dias"].setdefault(dia, {})
            def suma(clave: str, w: float | None) -> None:
                if w is not None and w >= 0:
                    d[clave] = round(d.get(clave, 0.0) + w * horas, 2)
            suma("prod_wh", prod)
            suma("cons_wh", cons)
            if red is not None:   # positivo = se compra a la red; negativo = se vende
                suma("compra_wh", max(red, 0))
                suma("venta_wh", max(-red, 0))
            if rad is not None:
                d["rad_max"] = max(d.get("rad_max", 0), round(rad))
            # lo que dan las placas por cada W/m² que mide el sensor (el sensor está en horizontal y las
            # placas inclinadas: en invierno reciben bastante más). Lo más alto visto es lo que pueden dar.
            if rad is not None and rad >= 100 and prod is not None and prod > 0 and self.kwp:
                d["factor_max"] = round(max(d.get("factor_max", 0), prod / (rad * self.kwp)), 3)
            if rad is not None and self.kwp:
                suma("rad_wh_m2", rad)
                suma("esperado_wh", rad / 1000 * self.kwp * 1000 * self.rendimiento_sistema)
                if not frenado:   # para juzgar si rinden: solo lo que el inversor no frenó
                    suma("esperado_libre_wh", rad / 1000 * self.kwp * 1000 * self.rendimiento_sistema)
                    suma("prod_libre_wh", prod)
            if self.lugar and self.kwp:
                cs = radiacion_despejado(elevacion_sol(cuando, *self.lugar))
                suma("despejado_wh", cs / 1000 * self.kwp * 1000 * self.rendimiento_sistema)
            if prod is not None:
                d["pico_w"] = max(d.get("pico_w", 0), round(prod))
            # hora a hora: [producido, compra, venta] en Wh, para comparar batería y paneles
            if prod is not None and red is not None:
                h = d.setdefault("horas", {}).setdefault(str(cuando.hour), [0.0, 0.0, 0.0])
                h[0] = round(h[0] + max(prod, 0) * horas, 2)
                h[1] = round(h[1] + max(red, 0) * horas, 2)
                h[2] = round(h[2] + max(-red, 0) * horas, 2)

    # --- juzgar
    def rendimientos(self) -> list[tuple[str, float]]:
        """(día, producido / esperado) de los días cerrados con sol suficiente para juzgar."""
        hoy = date.today().isoformat()
        salida = []
        for dia, d in sorted(self.datos["dias"].items()):
            if dia >= hoy or d.get("rad_wh_m2", 0) < RADIACION_DIA_MINIMA or not d.get("esperado_wh"):
                continue
            if "esperado_libre_wh" in d or "prod_libre_wh" in d:
                # solo los ratos sin batería llena; si casi todo el día estuvo frenado, no se juzga
                if d.get("esperado_libre_wh", 0) < 0.5 * d["esperado_wh"]:
                    continue
                salida.append((dia, d.get("prod_libre_wh", 0) / d["esperado_libre_wh"]))
                continue
            salida.append((dia, d.get("prod_wh", 0) / d["esperado_wh"]))
        return salida

    def revisar(self) -> str:
        """Aviso si los últimos días con sol han rendido poco (una vez por racha)."""
        r = self.rendimientos()[-DIAS_PARA_AVISAR:]
        if len(r) < DIAS_PARA_AVISAR or not all(x < UMBRAL_RENDIMIENTO for _d, x in r):
            return ""
        if self.datos.get("avisado") == r[-1][0]:
            return ""
        media = statistics.mean(x for _d, x in r)
        texto = (f"☀️ Los paneles rinden poco: los últimos {len(r)} días con sol han dado el {media:.0%} de lo "
                 "esperado con la luz que ha habido. Puede ser suciedad, una sombra nueva o una avería "
                 "(mira el inversor).")
        self.datos["avisado"] = r[-1][0]
        self.avisar(texto)
        self.casa.log(f"SOLAR · {texto}")
        return texto

    # --- ¿más batería o más paneles?
    def comparar(self) -> dict:
        """Con tus días medidos hora a hora: cuánto dejarías de comprar con más batería o más paneles.

        Más batería: guarda lo que hoy se vende y lo gasta cuando se compra (con su
        rendimiento), hora a hora y arrastrando la carga de un día al siguiente.
        Más paneles: cada kWp extra produce lo mismo que los actuales por kWp; lo que cae
        en horas en que se compra, se ahorra; el resto se vendería.
        Lo que cuestan sale de los precios orientativos de SolarLab, o de los que pongas en Ajustes.
        """
        hoy = date.today().isoformat()
        dias = [(dia, d["horas"]) for dia, d in sorted(self.datos["dias"].items())
                if dia < hoy and len(d.get("horas", {})) >= 20]
        if len(dias) < DIAS_MINIMOS_COMPARAR or not self.kwp:
            return {"listo": False, "dias": len(dias), "faltan": max(0, DIAS_MINIMOS_COMPARAR - len(dias)),
                    "por_que": "" if self.kwp else "falta la potencia de los paneles (kWp) en Ajustes"}
        precio_venta = float(self.cfg.get("precio_venta_kwh") or 0)
        cuesta_bateria = float(self.cfg.get("precio_bateria_kwh") or PRECIO_BATERIA_KWH)
        cuesta_paneles = float(self.cfg.get("precio_paneles_kwp") or PRECIO_PANELES_KWP)
        escala = 365 / len(dias)

        def anios(coste: float, euros_anio: float | None) -> float | None:
            return round(coste / euros_anio, 1) if euros_anio and euros_anio > 0 else None

        def euros(compra_evitada: float, venta_perdida: float) -> float | None:
            if not self.precio:
                return None
            return round((compra_evitada * self.precio - venta_perdida * precio_venta) * escala / 1000, 0)

        baterias = []
        for kwh in BATERIAS_KWH:
            util = kwh * 1000 * LITIO_PROFUNDIDAD
            carga = evitada = guardada = 0.0
            for _dia, horas in dias:
                for hora in range(24):
                    prod, compra, venta = horas.get(str(hora), (0, 0, 0))
                    entra = min(venta, util - carga)          # lo que se iba a vender, a la batería
                    carga += entra
                    guardada += entra
                    sale = min(compra, carga * LITIO_RENDIMIENTO)
                    carga -= sale / LITIO_RENDIMIENTO
                    evitada += sale
            e = euros(evitada, guardada)
            baterias.append({"kwh": kwh, "kwh_anio": round(evitada * escala / 1000), "euros_anio": e,
                             "coste": round(kwh * cuesta_bateria), "anios": anios(kwh * cuesta_bateria, e)})
        paneles = []
        for kwp in PANELES_KWP:
            evitada = vendida = 0.0
            for _dia, horas in dias:
                for hora in range(24):
                    prod, compra, venta = horas.get(str(hora), (0, 0, 0))
                    extra = prod / self.kwp * kwp
                    usa = min(extra, compra)
                    evitada += usa
                    vendida += extra - usa
            e = euros(evitada, 0)
            if e is not None and precio_venta:
                e = round(e + vendida * precio_venta * escala / 1000, 0)
            paneles.append({"kwp": kwp, "kwh_anio": round(evitada * escala / 1000),
                            "vendido_kwh_anio": round(vendida * escala / 1000), "euros_anio": e,
                            "coste": round(kwp * cuesta_paneles), "anios": anios(kwp * cuesta_paneles, e)})
        return {"listo": True, "dias": len(dias), "baterias": baterias, "paneles": paneles,
                "con_precio": bool(self.precio), "con_precio_venta": bool(precio_venta),
                "precios_propios": bool(self.cfg.get("precio_bateria_kwh") or self.cfg.get("precio_paneles_kwp"))}

    # --- para la pantalla
    # --- semáforo: ¿sobra sol ahora mismo?
    def semaforo(self) -> dict:
        """Lo que sobra (o falta) ahora: verde = buen momento para la lavadora, rojo = estás comprando."""
        red = _vatios(self._estado("red"))
        prod = _vatios(self._estado("produccion"))
        cons = _vatios(self._estado("consumo"))
        if red is not None:
            sobra = -red
        elif prod is not None and cons is not None:
            sobra = prod - cons
        else:
            return {"color": None, "texto": "Hace falta el sensor de la red, o el de producción y el de consumo."}
        # lo que entra en la batería cuenta como sol que sobra, salvo si ya compra de la red
        # (entonces solo es la batería manteniéndose llena: lo que falta es lo que pone la red)
        carga = max(self.ahora().get("bateria_w") or 0, 0) if red is not None and red < COMPRA_W else 0
        sobra += carga                   # lo que entra en la batería también es sol que sobra
        # un híbrido solo saca de las placas lo que se le pide: lo que sobra de verdad sale de la radiación
        techo = self.techo_ahora()
        comprando = red is not None and red >= COMPRA_W
        if techo is not None and cons is not None and not comprando and _vatios(self._estado("radiacion")) is not None:
            sobra = max(sobra, techo - cons)
        aires = self._aires(sobra, cons, comprando)
        if aires:
            return aires
        kw = f"{abs(sobra) / 1000:.1f}".replace(".", ",")
        if sobra >= 500:
            color, texto = "verde", (f"Sobran {kw} kW de sol: buen momento para la lavadora, el lavavajillas o cargar algo."
                                     + (" (Ahora va a la batería.)" if carga >= 0.5 * sobra else ""))
        elif sobra <= -300 and self.guarda_bateria():
            g = self.guarda_bateria()
            color = "amarillo"
            texto = (f"El inversor completa con la red ({g['red_w']} W) y guarda la batería "
                     "(Solar → Red → Batería): lo que enciendas ahora saldrá de la red.")
        elif sobra <= -300:
            color, texto = "rojo", f"Estás comprando {kw} kW a la red: mejor esperar para lo que gaste mucho."
        else:
            color, texto = "amarillo", "Vas justo: lo que produces es más o menos lo que gastas."
        return {"color": color, "sobra_w": round(sobra), "texto": texto}

    def factor_placas(self) -> float | None:
        """W que dan las placas por cada W/m² del sensor y kWp, aprendido: lo más alto de los últimos
        14 días (cuando el inversor tiró de ellas). None si aún no lo ha visto."""
        desde = (date.today() - timedelta(days=14)).isoformat()
        vistos = [d.get("factor_max") for k, d in self.datos["dias"].items() if k >= desde and d.get("factor_max")]
        if not vistos:
            return None
        return max(self.rendimiento_sistema, min(2.5, max(vistos)))

    def techo_ahora(self) -> float | None:
        """Lo que darían los paneles ahora (W): con la radiación que mide el sensor si lo hay (lo bueno:
        cuenta las nubes); si no, con cielo despejado. None sin kWp."""
        if not self.kwp:
            return None
        rad = _vatios(self._estado("radiacion"))
        if rad is not None and rad >= 0:
            f = self.factor_placas()
            return rad * self.kwp * f if f else rad / 1000 * self.kwp * 1000 * self.rendimiento_sistema
        if not self.lugar:
            return None
        cs = radiacion_despejado(elevacion_sol(datetime.now().astimezone(), *self.lugar))
        return cs / 1000 * self.kwp * 1000 * self.rendimiento_sistema

    def sol(self) -> dict | None:
        """Cómo está el sol ahora, con la regla de su panel SolarLab: «bueno» con radiación por encima
        de 350 W/m² cinco minutos seguidos (de 7:30 a 19:30) y placas por encima de 350 W; «variable»
        con radiación pero sin llegar; «malo» sin ella. Y el riesgo de descarga por los voltios."""
        rad = _vatios(self._estado("radiacion"))
        if rad is None:
            return None
        umbral = float(self.cfg.get("radiacion_buena") or 350)
        pv = _vatios(self._estado("produccion")) or 0
        ahora = time.time()
        if rad >= umbral:
            self._rad_alta_desde = getattr(self, "_rad_alta_desde", None) or ahora
        else:
            self._rad_alta_desde = None
        hora = datetime.now().strftime("%H:%M")
        en_horas = "07:30" <= hora <= "19:30"
        if en_horas and self._rad_alta_desde and ahora - self._rad_alta_desde >= 300 and pv >= umbral:
            estado = "bueno"
        elif rad >= umbral * 0.5:
            estado = "variable"
        else:
            estado = "malo"
        hoy = self.datos["dias"].get(date.today().isoformat(), {})
        r = {"radiacion": round(rad), "estado": estado, "umbral": umbral, "max_hoy": hoy.get("rad_max")}
        v = _vatios(self._estado("bateria_voltios"))
        if v is not None:
            alto = float(self.cfg.get("bateria_v_alto") or 24.4)
            medio = float(self.cfg.get("bateria_v_medio") or 25.0)
            r["voltios"] = round(v, 1)
            r["riesgo"] = "alto" if v < alto and pv < 300 else "medio" if v < medio else "bajo"
        return r

    def guarda_bateria(self) -> dict | None:
        """El inversor compra de la red con la batería llena y sin tirar de ella: está en un modo que
        completa con la red y guarda la batería (Solar → Red → Batería). La nube no dice el modo:
        se deduce de lo que hace. None si no es el caso."""
        a = self.ahora()
        red, pct, bat = a.get("red_w"), a.get("bateria_pct"), a.get("bateria_w")
        if red is None or pct is None or red < COMPRA_W or pct < 90 or (bat is not None and bat < -100):
            return None
        return {"red_w": round(red), "placas_w": a.get("placas_w")}

    def _texto_guarda(self, g: dict) -> str:
        aire = float(self.cfg.get("aire_w") or 1000)
        if (g.get("placas_w") or 0) < 50:
            return (f"Ahora no hay sol: lo que gasta la casa sale de la red ({g['red_w']} W). "
                    f"Un aire más sumaría unos {round(aire)} W de red.")
        return (f"Mejor no: las placas no llegan y ya coges {g['red_w']} W de la red. "
                f"Un aire más sumaría unos {round(aire)} W de red.")

    def _aires(self, sobra: float, cons: float | None, comprando: bool = False) -> dict | None:
        """Con aires puestos en Ajustes: cuántos más se pueden encender con el sol de ahora.
        Con la batería llena el inversor frena las placas (no tiene dónde meter el sol), así que
        lo producido no dice lo que podrían dar: se usa lo que darían con la radiación de ahora."""
        n = int(float(self.cfg.get("aires") or 0))
        if n <= 0:
            return None
        aire = float(self.cfg.get("aire_w") or 1000)
        pct = self.ahora().get("bateria_pct")
        llena = pct is not None and pct >= 95
        margen, nota = sobra, ""
        techo = self.techo_ahora()
        # el híbrido solo da lo que se le pide: lo que podrían dar las placas sale de la radiación, no de lo producido
        # si ya compra de la red, las placas dan todo lo que pueden: no hay margen que calcular
        if techo is not None and cons is not None and not comprando:
            margen = max(sobra, techo - cons)
            if llena:
                nota = " La batería está llena: si no lo usas, ese sol se pierde."
        red_ahora = self.ahora().get("red_w")
        if comprando and red_ahora is not None:
            # ya coge de la red: otro aire saldría entero de la red, haya el sol que haya
            r = round(red_ahora)
            return {"color": "rojo" if r >= 300 else "amarillo", "sobra_w": round(sobra), "aires_mas": 0,
                    "modo": "solar_red_bateria" if self.guarda_bateria() else None, "texto": self._texto_guarda({"red_w": r, "placas_w": self.ahora().get("placas_w")})}
        if techo is not None and techo < 200:
            # de noche (o antes de salir el sol) las placas no pueden dar nada: no es «ya casi»
            texto = ("Ahora no hay sol: lo que enciendas sale de la batería o de la red." if techo < 20 else
                     "Hay muy poco sol: lo que enciendas ahora sale casi todo de la batería o de la red.")
            return {"color": "rojo" if sobra <= -300 else "amarillo", "sobra_w": round(sobra), "aires_mas": 0,
                    "texto": texto}
        mas = max(0, min(n, int(margen // aire)))
        sol = self.sol()
        if mas and sol and sol["estado"] != "bueno":
            mas = 0
            if sobra > -300:
                return {"color": "amarillo", "sobra_w": round(sobra), "aires_mas": 0,
                        "texto": f"Sol {sol['estado']} ({sol['radiacion']} W/m²): espera a que pase de {round(sol['umbral'])} W/m² unos minutos antes de encender otro aire."}
        kw = f"{abs(sobra) / 1000:.1f}".replace(".", ",")
        g = self.guarda_bateria()
        if g and not mas:
            return {"color": "rojo" if g["red_w"] >= 300 else "amarillo", "sobra_w": round(sobra), "aires_mas": 0, "modo": "solar_red_bateria",
                    "texto": self._texto_guarda(g)}
        if sobra <= -300:
            color, texto = "rojo", f"Estás comprando {kw} kW a la red: no enciendas otro aire; si hay uno puesto, súbele la temperatura o apágalo."
        elif mas >= 1:
            color = "verde"
            texto = ("Puedes encender un aire más." if mas == 1 else f"Puedes encender {mas} aires más.") + nota
        else:
            color, texto = "amarillo", "Vas justo: otro aire ya tiraría de la batería o de la red."
        return {"color": color, "sobra_w": round(sobra), "aires_mas": mas, "texto": texto}

    def _vigilar_compra(self, ahora: float, s: dict) -> None:
        """Con aires puestos: aviso si llevas 10 minutos comprando a la red (como mucho cada 2 horas)."""
        if not int(float(self.cfg.get("aires") or 0)) or not self.cfg.get("red"):
            return
        if s.get("sobra_w", 0) <= -500 and not self.guarda_bateria():   # en Solar → Red → Batería comprar es lo normal
            self._compra_desde = getattr(self, "_compra_desde", None) or ahora
            if ahora - self._compra_desde >= 600 and ahora - float(self.datos.get("avisado_compra") or 0) >= 7200:
                self.datos["avisado_compra"] = ahora
                self.avisar(f"🔌 {s['texto']}")
        else:
            self._compra_desde = None

    def _vigilar_sobra(self, ahora: float) -> None:
        s = self.semaforo()
        if s["color"] is None:
            return
        self.casa.desde_directo("sensor.sol_que_sobra", {"state": s["sobra_w"], "attributes": {
            "friendly_name": "Sol que sobra", "unit_of_measurement": "W", "device_class": "power",
            "icon": "mdi:solar-power"}}, "ialabhome")
        self._vigilar_compra(ahora, s)
        umbral = float(self.cfg.get("avisar_sobra_w") or 0)
        if not umbral:
            return
        if s["sobra_w"] >= umbral:
            self._sobra_desde = self._sobra_desde or ahora
            hoy = date.today().isoformat()
            if ahora - self._sobra_desde >= 600 and self.datos.get("avisado_sobra") != hoy:
                self.datos["avisado_sobra"] = hoy
                self.avisar(f"☀️ {s['texto']}")
        else:
            self._sobra_desde = None

    def resumen(self) -> dict:
        hoy = date.today()
        dias = self.datos["dias"]

        def kwh(d: dict, k: str) -> float:
            return round(d.get(k, 0) / 1000, 2)

        def total(desde: date) -> dict:
            sel = [d for dia, d in dias.items() if dia >= desde.isoformat()]
            prod = sum(d.get("prod_wh", 0) for d in sel)
            cons = sum(d.get("cons_wh", 0) for d in sel)
            compra = sum(d.get("compra_wh", 0) for d in sel)
            venta = sum(d.get("venta_wh", 0) for d in sel)
            # sin sensor de red no se sabe lo vendido: ni autoconsumo ni ahorro (no se inventa un 100 %).
            # Y solo cuentan los días que SÍ tienen datos de la red: los de antes de poner el
            # sensor no traen lo vendido y lo darían todo por autoconsumido.
            con_red = bool(self.cfg.get("red"))
            medidos = [d for d in sel if "compra_wh" in d or "venta_wh" in d]
            p_red = sum(d.get("prod_wh", 0) for d in medidos)
            v_red = sum(d.get("venta_wh", 0) for d in medidos)
            auto = (p_red - v_red) / p_red if con_red and p_red and v_red <= p_red else None
            return {"prod_kwh": round(prod / 1000, 1), "cons_kwh": round(cons / 1000, 1),
                    "compra_kwh": round(compra / 1000, 1) if con_red else None,
                    "venta_kwh": round(venta / 1000, 1) if con_red else None,
                    "autoconsumo": None if auto is None else round(auto, 3),
                    "ahorro": round((p_red - v_red) / 1000 * self.precio, 2) if (self.precio and con_red and medidos) else None,
                    "dias": len(sel), "dias_con_red": len(medidos)}

        ultimos = []
        for i in range(59, -1, -1):
            dia = (hoy - timedelta(days=i)).isoformat()
            d = dias.get(dia, {})
            ultimos.append({"dia": dia, "prod_kwh": kwh(d, "prod_wh"), "cons_kwh": kwh(d, "cons_wh"),
                            "esperado_kwh": kwh(d, "esperado_wh") if d.get("esperado_wh") else None,
                            "despejado_kwh": kwh(d, "despejado_wh") if d.get("despejado_wh") else None,
                            "pico_w": d.get("pico_w")})
        r = self.rendimientos()
        return {
            "configurado": bool(self.cfg.get("produccion")),
            "sol": self.sol(),
            "kwp": self.kwp, "con_radiacion": bool(self.cfg.get("radiacion")),
            "hoy": ultimos[-1], "ahora_w": _vatios(self._estado("produccion")),
            "semana": total(hoy - timedelta(days=6)), "mes": total(hoy.replace(day=1)),
            "anio": total(hoy.replace(month=1, day=1)), "siempre": total(date(2000, 1, 1)),
            "dias": ultimos,
            "rendimiento_ultimos": [{"dia": d, "rendimiento": round(x, 3)} for d, x in r[-14:]],
            "dias_para_avisar": DIAS_PARA_AVISAR, "umbral": UMBRAL_RENDIMIENTO,
            "desde": min(dias) if dias else None,
            "comparar": self.comparar() if self.cfg.get("red") else {"listo": False, "sin_red": True},
            "semaforo": self.semaforo(),
            "ahora": self.ahora(),
            "manana": self.manana.resumen() if self.manana else None,
        }

    def ahora(self) -> dict:
        """El flujo de energía en este momento: placas, casa, red (+ compra) y batería (+ cargando)."""
        def num(clave):
            e = self._estado(clave)
            try:
                return float(e.get("state")) if e else None
            except (TypeError, ValueError):
                return None
        bat_w = _vatios(self._estado("bateria_potencia"))
        if bat_w is not None and (self.cfg.get("bateria_signo") or "descarga") == "descarga":
            bat_w = -bat_w                        # por dentro: positivo = cargando
        return {"placas_w": _vatios(self._estado("produccion")), "casa_w": _vatios(self._estado("consumo")),
                "red_w": _vatios(self._estado("red")), "bateria_w": bat_w, "bateria_pct": num("bateria")}

    def origen(self) -> dict:
        """De dónde sale cada cifra de Solar: qué sensor, cuándo llegó, si es medida o calculada y qué es el signo.
        Para que una cifra que no cuadra se pueda mirar sin abrir nada («energía que no cuadra» en HASS)."""
        ahora = time.time()

        def sensor(clave: str) -> dict:
            eid = self.cfg.get(clave)
            if not eid:
                return {"sensor": None}
            e = self.casa.estados.get(eid) or {}
            a = e.get("attributes") or {}
            f = (getattr(self.casa, "fuente", None) or {}).get(eid)
            return {"sensor": eid, "nombre": a.get("friendly_name") or eid, "crudo": e.get("state"),
                    "unidad": a.get("unit_of_measurement") or "", "fuente": f,
                    "hace_s": round(ahora - e["ts"]) if e.get("ts") else None,
                    "viejo": f in ("copia", "guardado")}

        red_al_reves = self.cfg.get("red_signo") == "venta"
        bat_descarga = (self.cfg.get("bateria_signo") or "descarga") == "descarga"
        o = {
            "placas": {**sensor("produccion"), "tipo": "medida", "signo": "Siempre positivo: lo que dan las placas."},
            "casa": {**sensor("consumo"), "tipo": "medida", "signo": "Siempre positivo: lo que gasta la casa."},
            "red": {**sensor("red"), "tipo": "medida",
                    "signo": "+ = coges de la red (compras) · − = viertes a la red (vendes)."
                             + (" Tu sensor lo da al revés y aquí se le da la vuelta (Ajustes → Solar)." if red_al_reves else "")},
            "bateria": {**sensor("bateria_potencia"), "tipo": "medida",
                        "signo": "+ = cargando · − = descargando."
                                 + (" Tu sensor da + al descargar y aquí se le da la vuelta (Ajustes → Solar)." if bat_descarga else "")},
            "bateria_pct": {**sensor("bateria"), "tipo": "medida", "signo": "Carga de la batería, de 0 a 100 %."},
            "kwh": {"sensor": self.cfg.get("produccion"), "tipo": "calculada",
                    "como": "Se suma lo que dan las placas (W) cada pocos segundos durante el día. Un hueco de más de "
                            f"{round(HUECO_MAXIMO / 60)} min sin datos no se rellena: no se inventa.",
                    "signo": "Siempre positivo."},
            "autoconsumo": {"sensor": self.cfg.get("red"), "tipo": "calculada",
                            "como": "(producido − vendido a la red) ÷ producido, solo con los días en que hay datos de la red.",
                            "signo": "Del 0 al 100 %: lo que aprovechas tú de lo que dan las placas."},
            "ahorro": {"sensor": self.cfg.get("red"), "tipo": "calculada",
                       "como": f"(producido − vendido) × {self.precio or '—'} {config.moneda()}/kWh (precio de Ajustes → Solar).",
                       "signo": "Lo que no has tenido que comprar."},
        }
        if not self.cfg.get("consumo") and self.cfg.get("red"):
            o["casa"] = {**sensor("red"), "tipo": "calculada", "como": "casa = placas + red − batería (no hay sensor de la casa).",
                         "signo": "Siempre positivo: lo que gasta la casa."}
        return o

    # --- marcha
    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name="solar", daemon=True).start()

    def _bucle(self) -> None:
        ultimo_guardado, dia = 0.0, date.today()
        if self.manana:                       # la previsión, ya desde el arranque (sin esperar el primer minuto)
            try:
                self.manana.renovar()
            except Exception as exc:  # noqa: BLE001
                self.casa.log(f"SOLAR · previsión de mañana: {exc}")
        while not self._parar.wait(60):
            try:
                self.muestra()
                self._vigilar_sobra(time.time())
                self._mirar_manana()
                if time.time() - ultimo_guardado > 300:
                    self.guardar()
                    ultimo_guardado = time.time()
                if date.today() != dia:      # día nuevo: se juzga el que acaba de cerrar
                    dia = date.today()
                    self.revisar()
                    self.guardar()
            except Exception as exc:  # noqa: BLE001 - un fallo de un minuto no para la cuenta
                self.casa.log(f"SOLAR · fallo sumando ({exc})")

    def _mirar_manana(self) -> None:
        """Renueva la previsión de mañana y, si se pidió una hora en Ajustes, la manda por Telegram."""
        if not self.manana:
            return
        self.manana.renovar()
        hora = str(self.cfg.get("aviso_manana_hora") or "").strip()[:5]
        hoy = date.today().isoformat()
        if hora and datetime.now().strftime("%H:%M") >= hora and self._avisado_manana != hoy:
            r = self.manana.resumen()
            if r.get("ok"):
                self._avisado_manana = hoy
                self.avisar("☀️ " + r["texto"])

    def parar(self) -> None:
        self._parar.set()
        self.guardar()
