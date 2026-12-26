"""El corazón de IALABHOME: estado de toda la casa, de dónde sale y a quién mandar.

Cada entidad tiene una fuente: «zigbee», «tuya», «iammeter»… (la integración que la lleva),
o «guardado» si de momento solo se sabe su último estado de antes de reiniciar.
"""
from __future__ import annotations

import collections
import json
import queue
import threading
import time
from datetime import datetime
from typing import Callable

from . import config, registro
from .historial import Historial

_HISTORIA_MAX = 24 * 3600

# Quién manda la orden que se está dando en este hilo («la pantalla», «la auto «X»»…): se apunta en
# la historia de la casa y de ahí sale el «¿por qué ha pasado esto?».
_causa = threading.local()


class causa:
    """with causa("la pantalla"): …  — todo lo que se mande dentro lleva esa causa."""
    def __init__(self, texto: str) -> None:
        self.texto = texto

    def __enter__(self):
        self.antes = getattr(_causa, "texto", "")
        _causa.texto = self.texto
        return self

    def __exit__(self, *_):
        _causa.texto = self.antes


def causa_actual() -> str:
    return getattr(_causa, "texto", "")


class Casa:
    def __init__(self, registro: Callable[[str], None] | None = None) -> None:
        self.arranco = time.time()          # para la ITV: lo callado se mide desde aquí
        self.estados: dict[str, dict] = {}
        self.fuente: dict[str, str] = {}
        self.nombres: dict[str, str] = {}
        self.renombres: dict[str, str] = self._leer_renombres()   # nombres que él ha cambiado en la pantalla
        self.ajustes_ent: dict[str, dict] = self._leer_json("entidades.json")   # icono / oculta, como en HASS
        self.borradas: set[str] = self._leer_borradas()           # aparatos que él ha borrado: no vuelven
        self.historia: dict[str, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=5000))
        self.graficadas: set[str] = set()
        self.historial = Historial()
        self.zigbee = None
        self.autos = None
        self.propias: dict[str, str] = {}
        self.locales: list = []            # broker, Zigbee2MQTT y túnel que lanza IALABHOME
        self.alexa = None                  # home.alexa.Alexa si hay sesión de Amazon
        self.telegram = None               # home.avisos.Telegram si está puesto en Ajustes
        self.presencia = None              # home.sabe.Presencia
        self.solar = None                  # home.solar.Solar si las placas están puestas en Ajustes
        self.grabadora = None              # home.grabadora.Grabadora (se crea al primer uso)
        self.apagon = None                 # home.apagon.Apagon si el modo apagón está puesto en Ajustes
        self.red = None                    # home.red_local.RedLocal si está puesto en Ajustes
        self.estacion = None               # home.estacion.Estacion si está puesta en Ajustes
        self.wattseek = None               # home.wattseek.WattSeek si está puesta en Ajustes
        self.sin_respuesta: dict[str, list[dict]] = {}   # aparatos que no hicieron caso a una orden (7 días)
        self.ultima_orden: dict[str, dict] = {}          # la última orden de cada aparato: por dónde fue y si se cumplió
        self.caja = None                                 # caja negra de averías (la pone ialabhome.py)
        self._esperando: dict[str, dict] = {}
        self._comprobador = None
        self.alexa_skill = None            # home.alexa_skill.AlexaSkill: tu skill de Alexa habla con IALABHOME
        self.hue = None                    # home.hue.PuenteHue: Alexa maneja los aparatos por voz
        self.camaras = None                # home.camaras.Camaras si está puesto en Ajustes
        self.motor = None                  # home.motor_hass.Motor: lo que trajo la copia y IALABHOME no lleva de serie
        self.broadlink = None              # home.broadlink_ir.Broadlink si está puesto en Ajustes
        self.escritas = None               # home.escritas.Escritas (motor de frases), al primer uso
        self.servicios_propios: dict = {}   # "telegram_bot.send_message" -> función(datos)
        self.proveedores: list = []   # otros directos que mandan (Broadlink...)
        self.al_cambiar: list = []    # quien quiere enterarse de cada cambio (los calculados): f(eid, previo, nuevo)
        self.lectores: list = []
        self.inversores: list = []
        self.traza: collections.deque = collections.deque(maxlen=300)
        self._oyentes: list[queue.Queue] = []
        self._cerrojo = threading.RLock()
        self._log_externo = registro

    # --- traza
    def log(self, texto: str) -> None:
        linea = f"{datetime.now():%H:%M:%S} {texto}"
        self.traza.append(linea)
        if self._log_externo:
            self._log_externo(linea)
        self._emitir({"tipo": "traza", "linea": linea})

    # --- aparatos borrados por él: se quitan de todo y no vuelven al arrancar
    @staticmethod
    def _leer_borradas() -> set[str]:
        try:
            return set(json.loads((config.DATOS / "borradas.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return set()

    def olvidar(self, eid: str) -> None:
        with self._cerrojo:
            self.estados.pop(eid, None)
            self.fuente.pop(eid, None)
            self.nombres.pop(eid, None)
            self.borradas.add(eid)
            lista = sorted(self.borradas)
        config.DATOS.mkdir(parents=True, exist_ok=True)
        (config.DATOS / "borradas.json").write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
        self.guardar_estados()
        self._emitir({"tipo": "borrada", "id": eid})

    # --- lo que se sabía antes de reiniciar (datos/estados.json): la pantalla no arranca vacía
    def cargar_guardado(self) -> None:
        try:
            guardado = json.loads((config.DATOS / "estados.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        from .hass_registro import es_resto_de_hass

        for eid, s in (guardado or {}).items():
            if not isinstance(s, dict) or eid in self.borradas or es_resto_de_hass(eid) \
                    or "home assistant" in str((s.get("attributes") or {}).get("friendly_name") or s.get("nombre") or "").lower() \
                    or any("home_assistant" in str(a) for a in (s.get("attributes") or {})):
                continue
            self.estados[eid] = {"state": s.get("state"), "attributes": s.get("attributes") or {}, "ts": 0.0}
            self.fuente.setdefault(eid, "guardado")
            if s.get("nombre"):
                self.nombres.setdefault(eid, s["nombre"])

    def guardar_estados(self) -> None:
        """Foto de la casa para el próximo arranque (la llama un hilo cada pocos minutos y al salir)."""
        with self._cerrojo:
            foto = {eid: {"state": e.get("state"), "attributes": e.get("attributes") or {},
                          "nombre": self.nombres.get(eid, "")}
                    for eid, e in self.estados.items() if self.fuente.get(eid) not in (None, "nada")}
        config.DATOS.mkdir(parents=True, exist_ok=True)
        fichero = config.DATOS / "estados.json"
        tmp = fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps(foto, ensure_ascii=False), encoding="utf-8")
        tmp.replace(fichero)

    def id_por_unico(self, plataforma: str = "mqtt") -> dict[str, str]:
        """Los entity_id ya dados a los aparatos de esa integración (ver home/registro.py)."""
        return registro.de(plataforma)

    def asignar_id(self, plataforma: str, unico: str, propuesto: str) -> str:
        return registro.asignar(plataforma, unico, propuesto)

    # --- cambios de estado
    def desde_zigbee(self, eid: str, estado: dict) -> None:
        self._poner(eid, estado, "zigbee")

    def desde_directo(self, eid: str, estado: dict, fuente: str) -> None:
        """Lectores directos (IAMMETER, tiempo...)."""
        self.propias[eid] = fuente
        self._poner(eid, estado, fuente)

    def _poner(self, eid: str, estado: dict, fuente: str) -> None:
        ahora = time.time()
        with self._cerrojo:
            previo = self.estados.get(eid) or {}
            previo_copia = {"state": previo.get("state"), "attributes": dict(previo.get("attributes") or {}), "ts": previo.get("ts", 0)}
            attrs = dict(previo.get("attributes") or {})
            attrs.update(estado.get("attributes") or {})
            nuevo = {"state": estado.get("state"), "attributes": attrs, "ts": ahora,
                     # desde cuándo está en este estado (ts cambia con cada mensaje, aunque siga igual)
                     "desde": previo.get("desde", ahora) if previo and previo.get("state") == estado.get("state") else ahora}
            self.estados[eid] = nuevo
            self.fuente[eid] = fuente
            if eid in self.graficadas:
                try:
                    self.historia[eid].append((ahora, float(nuevo["state"])))
                except (TypeError, ValueError):
                    pass
        self._emitir({"tipo": "estado", "id": eid, **self.vista(eid)})
        if previo_copia["ts"] > 0:
            try:
                self.historial.cambio(eid, previo_copia, nuevo, ahora)
            except Exception as exc:
                self.log(f"HISTORIA · no apunto {eid}: {exc}")
        for f in list(self.al_cambiar):
            try:
                f(eid, previo_copia, nuevo)
            except Exception as exc:
                self.log(f"CALCULADOS · error mirando {eid}: {exc}")
        # las autos solo miran cambios de verdad (no la copia de arranque)
        if self.autos and previo_copia["ts"] > 0:
            try:
                self.autos.al_cambio(eid, previo_copia, nuevo)
            except Exception as exc:
                self.log(f"AUTOS · error mirando {eid}: {exc}")

    # --- nombres puestos a mano (datos/nombres.json): ganan al que traiga el aparato
    @staticmethod
    def _leer_renombres() -> dict:
        try:
            return dict(json.loads((config.DATOS / "nombres.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {}

    @staticmethod
    def _leer_json(nombre: str) -> dict:
        try:
            return dict(json.loads((config.DATOS / nombre).read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {}

    def ajustar(self, eid: str, icono: str | None = None, oculta: bool | None = None,
                unidad: str | None = None, clase: str | None = None) -> None:
        """Lo que él cambia de un aparato sin tocar el aparato, como «personalizar» en HASS: icono
        (mdi:…), si se ve en los paneles, la unidad que enseña y de qué tipo es (temperatura,
        puerta…). Vacío = lo de siempre."""
        if eid not in self.estados and eid not in self.nombres:
            raise KeyError("no existe")
        a = dict(self.ajustes_ent.get(eid) or {})
        if icono is not None:
            icono = icono.strip()
            if icono and not icono.startswith("mdi:"):
                icono = "mdi:" + icono
            if icono:
                a["icono"] = icono[:60]
            else:
                a.pop("icono", None)
        if oculta is not None:
            if oculta:
                a["oculta"] = True
            else:
                a.pop("oculta", None)
        for campo, valor in (("unidad", unidad), ("clase", clase)):
            if valor is not None:
                valor = " ".join(str(valor).split())[:24]
                if valor:
                    a[campo] = valor
                else:
                    a.pop(campo, None)
        if a:
            self.ajustes_ent[eid] = a
        else:
            self.ajustes_ent.pop(eid, None)
        fichero = config.DATOS / "entidades.json"
        tmp = fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.ajustes_ent, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(fichero)
        self.log(f"ENTIDAD · {eid} → {a or '(como siempre)'}")

    def renombrar(self, eid: str, nombre: str) -> None:
        if eid not in self.estados and eid not in self.nombres:
            raise KeyError("no existe")
        nombre = " ".join(nombre.split())[:80]
        if nombre:
            self.renombres[eid] = nombre
        else:
            self.renombres.pop(eid, None)     # vacío = volver al nombre de siempre
        fichero = config.DATOS / "nombres.json"
        tmp = fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.renombres, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(fichero)
        self.log(f"NOMBRE · {eid} → «{nombre or '(el de siempre)'}»")

    def vista(self, eid: str) -> dict:
        e = self.estados.get(eid) or {}
        attrs = e.get("attributes") or {}
        aj = self.ajustes_ent.get(eid) or {}
        propios = {k: aj[c] for c, k in (("icono", "icon"), ("unidad", "unit_of_measurement"), ("clase", "device_class")) if aj.get(c)}
        if propios:
            attrs = {**attrs, **propios}
        return {
            "oculta": bool(aj.get("oculta")),
            "icono_propio": aj.get("icono", ""),
            "unidad_propia": aj.get("unidad", ""),
            "clase_propia": aj.get("clase", ""),
            "estado": e.get("state"),
            "attrs": attrs,
            "nombre": self.renombres.get(eid) or attrs.get("friendly_name") or self.nombres.get(eid) or eid,
            "renombrado": eid in self.renombres,
            "fuente": self.fuente.get(eid, "nada"),
            "ts": e.get("ts", 0),
        }

    def todo(self) -> dict:
        with self._cerrojo:
            return {eid: self.vista(eid) for eid in self.estados}

    def serie(self, eid: str, horas: float = 24, *, muestras: bool = False) -> list[tuple[float, float]]:
        """La gráfica de un sensor. Leerla del disco cuesta, y la pantalla pide muchas a la vez y a menudo:
        la misma gráfica se guarda hecha unos minutos y las lecturas del disco van de una en una."""
        hechas = self.__dict__.setdefault("_series_hechas", {})
        cerrojo = self.__dict__.setdefault("_series_cerrojo", __import__("threading").Lock())
        clave, vale = (eid, round(horas, 2), muestras), (60 if horas <= 6 else 240)
        ya = hechas.get(clave)
        if ya and time.time() - ya[0] < vale:
            return ya[1]
        with cerrojo:
            ya = hechas.get(clave)                           # otra petición igual la hizo mientras esperábamos
            if ya and time.time() - ya[0] < vale:
                return ya[1]
            pts = self._serie(eid, horas, muestras=True) if muestras else self._serie(eid, horas)
            if len(hechas) > 400:
                hechas.clear()
            hechas[clave] = (time.time(), pts)
            return pts

    def _serie(self, eid: str, horas: float = 24, *, muestras: bool = False) -> list[tuple[float, float]]:
        """Lo apuntado en disco (aguanta reinicios y vale para cualquier sensor) y, encima, lo más fino que hay
        en memoria desde que arrancó."""
        limite = time.time() - horas * 3600
        memoria = [p for p in list(self.historia.get(eid, ())) if p[0] >= limite]
        try:
            disco = self.historial.numeros(eid, limite)
        except Exception:  # noqa: BLE001
            disco = []
        if memoria:
            disco = [p for p in disco if p[0] < memoria[0][0]]
        pts = disco + memoria
        if muestras and not pts:
            return []  # Una lectura actual no demuestra un tramo histórico constante.
        if not pts:                                          # no ha cambiado en todo ese rato: una raya recta en su valor
            try:
                v = float((self.estados.get(eid) or {}).get("state"))
                return [(limite, v), (time.time(), v)]
            except (TypeError, ValueError):
                return []
        if len(pts) > 900:                                   # resumida por tramos, guardando el pico y el valle de cada uno
            paso, resumen = len(pts) / 450, []
            for i in range(450):
                tramo = pts[int(i * paso): max(int((i + 1) * paso), int(i * paso) + 1)]
                resumen += sorted({min(tramo, key=lambda q: q[1]), max(tramo, key=lambda q: q[1])})
            if resumen[-1] != pts[-1]:
                resumen.append(pts[-1])
            pts = resumen
        return pts

    # --- órdenes
    def accion(self, eid: str, accion: str, valor=None) -> str:
        try:
            self.historial.orden(eid, accion, valor, causa_actual())
        except Exception:
            pass
        if self.zigbee and self.zigbee.tiene(eid):
            mensajes = self.zigbee.mandar(eid, accion, valor)
            self.log(f"ORDEN · {self.vista(eid)['nombre']} → {accion} (Zigbee directo: {mensajes[0][0]})")
            self._apuntar_orden(eid, accion, valor, "Zigbee")
            self._esperar(eid, accion, valor)
            return "zigbee"
        for prov in self.proveedores:
            if prov.tiene(eid):
                via = prov.mandar(eid, accion, valor)
                self.log(f"ORDEN · {self.vista(eid)['nombre']} → {accion}{'' if valor is None else ' ' + str(valor)} "
                         f"({type(prov).__name__} directo: {via})")
                self._apuntar_orden(eid, accion, valor, "Nube" if str(via).startswith("nube") else "Red de casa")
                self._esperar(eid, accion, valor)
                return type(prov).__name__.lower()
        raise RuntimeError(f"ninguna integración lleva «{self.vista(eid)['nombre']}» ahora mismo "
                           "(¿apagado, sin conexión o integración sin configurar?)")

    def _apuntar_orden(self, eid: str, accion: str, valor, camino: str) -> None:
        with self._cerrojo:
            self.ultima_orden[eid] = {"ts": time.time(), "accion": accion, "valor": valor, "camino": camino,
                                      "resultado": "esperando", "causa": causa_actual()}

    def _resultado_orden(self, eid: str, resultado: str) -> None:
        with self._cerrojo:
            o = self.ultima_orden.get(eid)
            if o and o["resultado"] == "esperando":
                o["resultado"] = resultado

    def conexion(self, eid: str) -> dict:
        """Cómo llega IALABHOME a este aparato AHORA: Zigbee, red de casa o nube (en Tuya cambia aparato por aparato)."""
        if self.zigbee and self.zigbee.tiene(eid):
            return {"camino": "Zigbee", "detalle": "por el pincho Zigbee de la casa"}
        for prov in self.proveedores:
            if prov.tiene(eid):
                f = getattr(prov, "conexion", None)
                return f(eid) if f else {"camino": "Red de casa", "detalle": type(prov).__name__}
        if self.autos is not None and eid in self.autos.reglas:
            return {"camino": "IALABHOME", "detalle": "la lleva el motor de autos de la casa"}
        fuente = self.fuente.get(eid)
        if fuente:
            return {"camino": "Lectura", "detalle": f"solo se lee ({fuente})"}
        return {"camino": "", "detalle": ""}

    # --- ¿el aparato ha hecho caso? La orden salió bien, pero hay que ver que su estado cambia de verdad.
    ESPERA_RESPUESTA = 20.0          # segundos para luces, enchufes, aires…
    ESPERA_PERSIANA = 60.0
    # Un Zigbee que no contesta a «enciende»/«apaga» (el PIR saltó y la luz no se
    # encendió porque el interruptor no contestó) se le repite la orden una vez, sola.
    ESPERA_REINTENTO = 8.0
    SE_REPITEN = ("turn_on", "turn_off")

    def _espera(self, cual: str) -> float:
        """Lo que se espera, en segundos: lo de Ajustes → Avanzado, o lo de fábrica."""
        try:
            v = float((config.leer().get("avanzado") or {}).get("espera_" + cual))
            if v > 0:
                return v
        except (TypeError, ValueError):
            pass
        return float(getattr(self, "ESPERA_" + cual.upper()))

    def _esperado(self, eid: str, accion: str, valor):
        """Función(estado, attrs) -> True si el aparato ya está como se le ha pedido; None si no se puede saber."""
        dom = eid.split(".", 1)[0]
        if dom not in ("light", "switch", "fan", "cover", "climate", "lock", "input_boolean", "humidifier", "siren"):
            return None                                   # Echo, botones, mandos…: su estado no dice si hizo caso
        if accion == "turn_on":
            return (lambda st, a: st not in ("off", "unavailable", "unknown")) if dom == "climate" else (lambda st, a: st == "on")
        if accion == "turn_off":
            return lambda st, a: st == "off"
        if accion == "open_cover":
            return lambda st, a: st in ("open", "opening")
        if accion == "close_cover":
            return lambda st, a: st in ("closed", "closing")
        if accion == "set_hvac_mode" and valor is not None:
            return lambda st, a: st == str(valor)
        if accion == "set_temperature" and valor is not None:
            return lambda st, a: a.get("temperature") is not None and abs(float(a["temperature"]) - float(valor)) < 0.6
        return None

    def _esperar(self, eid: str, accion: str, valor) -> None:
        comprobar = self._esperado(eid, accion, valor)
        if comprobar is None:
            self._resultado_orden(eid, "sin comprobar")
            return
        e = self.estados.get(eid) or {}
        if comprobar(str(e.get("state")), e.get("attributes") or {}):
            self._resultado_orden(eid, "ya estaba así")
            return                                    # ya estaba así: no hay nada que ver
        plazo = self._espera("persiana") if eid.startswith("cover.") else self._espera("respuesta")
        with self._cerrojo:
            self._esperando[eid] = {"accion": accion, "valor": valor, "hasta": time.time() + plazo,
                                    "causa": causa_actual(), "comprobar": comprobar}
            if accion in self.SE_REPITEN and self.zigbee and self.zigbee.tiene(eid):
                self._esperando[eid]["repetir_en"] = time.time() + self._espera("reintento")
            if not self._comprobador:
                self._comprobador = threading.Thread(target=self._comprobar_bucle, name="responde", daemon=True)
                self._comprobador.start()

    def _comprobar_bucle(self) -> None:
        while True:
            time.sleep(2)
            self.comprobar_respuestas()

    def comprobar_respuestas(self, ahora: float | None = None) -> None:
        ahora = ahora or time.time()
        with self._cerrojo:
            pendientes = list(self._esperando.items())
        for eid, p in pendientes:
            e = self.estados.get(eid) or {}
            st, attrs = str(e.get("state")), e.get("attributes") or {}
            if p["comprobar"](st, attrs):
                with self._cerrojo:
                    self._esperando.pop(eid, None)
                self._resultado_orden(eid, "cumplida")
                if self.caja:
                    try:
                        self.caja.orden_cumplida(eid, p["accion"])
                    except Exception:  # noqa: BLE001
                        pass
            elif p.get("repetir_en") and ahora >= p["repetir_en"]:
                with self._cerrojo:
                    if self._esperando.get(eid) is not p:      # ya llegó otra orden para él
                        continue
                    p["repetir_en"] = None
                    p["hasta"] = ahora + self._espera("respuesta")
                try:
                    self.zigbee.mandar(eid, p["accion"], p["valor"])
                    self.log(f"REINTENTO · {self.vista(eid)['nombre']}: no contestó a {p['accion']}, se lo repito")
                except Exception as exc:  # noqa: BLE001
                    self.log(f"REINTENTO · {eid}: no pude repetir la orden: {exc}")
            elif ahora >= p["hasta"]:
                with self._cerrojo:
                    self._esperando.pop(eid, None)
                    fallos = [f for f in self.sin_respuesta.get(eid, []) if ahora - f["ts"] < 7 * 86400][-19:]
                    fallos.append({"ts": ahora, "accion": p["accion"], "valor": p["valor"], "causa": p["causa"], "quedo": st})
                    self.sin_respuesta[eid] = fallos
                self._resultado_orden(eid, f"no respondió (siguió «{st}»)")
                if self.caja:
                    o = self.ultima_orden.get(eid) or {}
                    try:
                        self.caja.orden_fallida(eid, p["accion"], o.get("camino") or "", p["causa"] or "", st, o.get("ts") or ahora)
                    except Exception:  # noqa: BLE001
                        pass
                self.log(f"NO RESPONDE · {self.vista(eid)['nombre']}: se le mandó {p['accion']}"
                         f"{'' if p['valor'] is None else ' ' + str(p['valor'])} y sigue «{st}»"
                         f"{' (' + p['causa'] + ')' if p['causa'] else ''}")

    def es_directa(self, eid: str) -> bool:
        return bool((self.zigbee and self.zigbee.tiene(eid)) or any(p.tiene(eid) for p in self.proveedores))

    def servicio(self, dominio: str, servicio: str, datos: dict) -> str:
        """Servicio (autos, scripts, tarjetas): uno propio de IALABHOME (Telegram, avisos…)
        o una orden a aparatos que lleva alguna integración."""
        propio = self.servicios_propios.get(f"{dominio}.{servicio}")
        if propio:
            propio(dict(datos))
            self.log(f"ORDEN · servicio {dominio}.{servicio} (directo)")
            return "propio"
        ids = datos.get("entity_id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        if ids and servicio in _ACCION_DE_SERVICIO and all(self.es_directa(e) for e in ids):
            accion, campo = _ACCION_DE_SERVICIO[servicio]
            if campo is None or campo in datos:
                for eid in ids:
                    self.accion(eid, accion, None if campo is None else datos[campo])
                return "directo"
        for prov in self.proveedores:                   # el motor de integraciones sabe todos los servicios de lo suyo
            if ids and hasattr(prov, "servicio") and all(prov.tiene(e) for e in ids):
                prov.servicio(dominio, servicio, datos)
                self.log(f"ORDEN · servicio {dominio}.{servicio} ({type(prov).__name__})")
                return type(prov).__name__.lower()
        raise RuntimeError(f"no sé hacer «{dominio}.{servicio}» con esos aparatos")

    # --- avisos a las pantallas abiertas
    def oyente(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=2000)
        with self._cerrojo:
            self._oyentes.append(q)
        return q

    def soltar(self, q: queue.Queue) -> None:
        with self._cerrojo:
            if q in self._oyentes:
                self._oyentes.remove(q)

    def _emitir(self, evento: dict) -> None:
        for q in list(self._oyentes):
            try:
                q.put_nowait(evento)
            except queue.Full:
                self.soltar(q)


# servicio (dominio.servicio de las autos) -> (acción del motor, campo de datos con el valor)
_ACCION_DE_SERVICIO = {
    "turn_on": ("turn_on", None), "turn_off": ("turn_off", None), "toggle": ("toggle", None),
    "open_cover": ("open_cover", None), "close_cover": ("close_cover", None), "stop_cover": ("stop_cover", None),
    "set_cover_position": ("set_cover_position", "position"), "set_temperature": ("set_temperature", "temperature"),
    "set_hvac_mode": ("set_hvac_mode", "hvac_mode"), "set_fan_mode": ("set_fan_mode", "fan_mode"),
    "select_option": ("select_option", "option"), "set_value": ("set_value", "value"), "press": ("press", None),
}
