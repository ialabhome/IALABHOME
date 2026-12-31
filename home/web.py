"""Servidor de la pantalla de IALABHOME (PC, tablet o móvil de casa).

Solo biblioteca estándar. Los cambios llegan a la pantalla al momento por
«eventos del servidor» (/eventos), sin recargar.
"""
from __future__ import annotations

import json
import mimetypes
import os
import queue
import threading
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from . import satelite          # pieza aparte: solo en las casas que la tienen puesta
except ImportError:
    satelite = None
from . import acceso, config, ensenar
from .motor import Casa

LIBRES = {"/entrar", "/entrar.html", "/estilo.css", "/tema.js", "/api/aspecto", "/api/entrar", "/api/hola", "/app/IALABHOME.apk", "/app/IALABTABLET.apk",
          "/api/alexa/smart_home", "/auth/token"}   # las dos de la skill de Alexa llevan su propio permiso
# donde la estación meteorológica manda sus datos («servidor personalizado»): sin sesión, pero solo desde casa
RUTAS_ESTACION = {"/estacion/ecowitt", "/estacion/wu", "/data/report", "/data/report/", "/weatherstation/updateweatherstation.php"}


_CASA = None   # la casa en marcha (para el panel automático mientras no haya uno guardado)


def _panel() -> dict:
    """El panel de la casa: el guardado con el editor o, si aún no hay, uno hecho solo con los aparatos."""
    try:
        return json.loads((config.DATOS / "panel.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        from .panel_auto import panel_automatico

        return panel_automatico(_CASA)


COPIAS_PANEL = 30   # copias del panel que se guardan (para «Deshacer»)


def _copias_panel():
    return config.DATOS / "panel_copias"


def validar_panel(panel) -> dict:
    """Comprueba que lo que manda el editor es un panel que se puede pintar (si no, ValueError)."""
    if not isinstance(panel, dict) or not isinstance(panel.get("views"), list) or not panel["views"]:
        raise ValueError("el panel tiene que tener al menos una pestaña")
    for i, v in enumerate(panel["views"]):
        if not isinstance(v, dict):
            raise ValueError(f"la pestaña {i + 1} está rota")
        for c in v.get("cards") or []:
            if not isinstance(c, dict) or not isinstance(c.get("type"), str):
                raise ValueError(f"en la pestaña «{v.get('title') or i + 1}» hay una tarjeta sin tipo")
    if len(json.dumps(panel)) > 2_000_000:
        raise ValueError("el panel es demasiado grande")
    return panel


def guardar_panel(panel) -> int:
    """Guarda el panel del editor. Antes, copia el que había (para poder deshacer). Devuelve cuántas copias hay."""
    validar_panel(panel)
    copias = _copias_panel()
    copias.mkdir(exist_ok=True)
    actual = json.dumps(_panel(), ensure_ascii=False, indent=1)
    (copias / f"panel_{time.strftime('%Y%m%d_%H%M%S')}_{time.time_ns() % 1_000_000:06d}.json").write_text(actual, encoding="utf-8")
    viejas = sorted(copias.glob("panel_*.json"))
    for f in viejas[:-COPIAS_PANEL]:
        f.unlink(missing_ok=True)
    fichero = config.DATOS / "panel.json"
    tmp = fichero.with_suffix(".tmp")
    tmp.write_text(json.dumps(panel, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(fichero)
    return len(sorted(copias.glob("panel_*.json")))


def deshacer_panel() -> int:
    """Vuelve al panel de antes del último guardado. Devuelve cuántas copias quedan (ValueError si no hay)."""
    copias = sorted(_copias_panel().glob("panel_*.json")) if _copias_panel().is_dir() else []
    if not copias:
        raise ValueError("no hay nada que deshacer")
    ultima = copias[-1]
    panel = validar_panel(json.loads(ultima.read_text(encoding="utf-8")))
    fichero = config.DATOS / "panel.json"
    tmp = fichero.with_suffix(".tmp")
    tmp.write_text(json.dumps(panel, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(fichero)
    ultima.unlink()
    return len(copias) - 1


def servidor(casa: Casa, host: str, puerto: int) -> ThreadingHTTPServer:
    global _CASA
    _CASA = casa
    class Manejador(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_a) -> None:  # sin ruido en consola
            pass

        def log_request(self, code="-", size="-") -> None:
            # Las páginas (no la API ni los eventos) se apuntan en datos/web.log con el navegador:
            # sirve para ver qué pide la tablet del salón y desde dónde.
            ruta = self.path.split("?", 1)[0]
            if ruta.startswith(("/api/", "/eventos")) and str(code).startswith("2"):
                return
            try:
                with open(config.DATOS / "web.log", "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%d-%m %H:%M:%S')} {self.client_address[0]} {code} {self.command} "
                            f"{self.path[:200]} | {self.headers.get('User-Agent', '')[:160]}\n")
            except OSError:
                pass

        def _html(self, texto: str) -> None:
            cuerpo = texto.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _json(self, datos, codigo: int = 200) -> None:
            cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _fichero(self, nombre: str) -> None:
            ruta = (config.WEB / nombre).resolve()
            if config.WEB.resolve() not in ruta.parents or not ruta.is_file():
                self.send_error(404)
                return
            cuerpo = ruta.read_bytes()
            tipo = mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
            if tipo.startswith("text/") or tipo in ("application/javascript",):
                tipo += "; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _ir(self, destino: str) -> None:
            self.send_response(302)
            self.send_header("Location", destino)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _estacion_recibe(self, campos: dict) -> None:
            """Datos que manda la propia estación (protocolo Ecowitt o Wunderground)."""
            from . import estacion

            def texto(cod: int, t: str) -> None:
                b = t.encode()
                self.send_response(cod)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            if not acceso.de_casa(self.client_address[0], self.headers):
                return texto(403, "solo desde la red de casa")
            e = getattr(casa, "estacion", None)
            if not e or e.tipo != "recibir":
                return texto(409, "IALABHOME: en Ajustes, la estacion no esta puesta como «recibir»")
            plano = {k: (v[0] if isinstance(v, list) else v) for k, v in campos.items()}
            valores = estacion.de_imperial(plano)
            if not valores:
                return texto(400, "sin datos")
            e.nuevos(valores, plano.get("model") or plano.get("stationtype") or plano.get("softwaretype") or "")
            return texto(200, "success")

        def _puerta(self, ruta: str) -> bool:
            """True si puede pasar. Si no, contesta (401 o a la página de entrar)."""
            if ruta in LIBRES or acceso.permitido(self.client_address[0], self.headers):
                return True
            if ruta.startswith("/api/") or ruta == "/eventos":
                self._json({"ok": False, "error": "hay que entrar con usuario y contraseña"}, 401)
            else:
                self.send_response(303)
                self.send_header("Location", "/entrar")
                self.send_header("Content-Length", "0")
                self.end_headers()
            return False

        def _cookie(self, testigo: str, segundos: int) -> str:
            seguro = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" or self.headers.get("Cf-Connecting-Ip") else ""
            return f"{acceso.COOKIE}={testigo}; Max-Age={segundos}; Path=/; HttpOnly; SameSite=Lax{seguro}"

        def _tunel_ws(self) -> None:
            """/api/websocket: pasa la conexión tal cual al websocket de tipo Home Assistant de dentro (127.0.0.1)."""
            import select
            import socket
            api = getattr(casa, "api_ha", None)
            if api is None:
                return self._json({"message": "websocket no disponible"}, 404)
            try:
                dentro = socket.create_connection((api.host, api.puerto), timeout=10)
            except OSError as exc:
                return self._json({"message": f"websocket no disponible: {exc}"}, 502)
            cab = "".join(f"{k}: {v}\r\n" for k, v in self.headers.items() if k.lower() != "host")
            dentro.sendall(f"GET /api/websocket HTTP/1.1\r\nHost: {api.host}:{api.puerto}\r\n{cab}\r\n".encode("latin-1"))
            fuera = self.connection
            self.close_connection = True
            dentro.settimeout(None); fuera.settimeout(None)
            try:
                while True:
                    listos, _, _ = select.select([fuera, dentro], [], [], 600)
                    if not listos:
                        break
                    for s in listos:
                        trozo = s.recv(65536)
                        if not trozo:
                            return
                        (dentro if s is fuera else fuera).sendall(trozo)
            except OSError:
                return
            finally:
                dentro.close()

        def do_GET(self) -> None:
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/websocket" and "websocket" in (self.headers.get("Upgrade") or "").lower():
                return self._tunel_ws()       # la clave va dentro del websocket (token de Ajustes)
            if u.path in RUTAS_ESTACION:
                return self._estacion_recibe(q)
            if not self._puerta(u.path):
                return
            if u.path in ("/entrar", "/entrar.html"):
                return self._fichero("entrar.html")
            if u.path in ("/", "/index.html"):
                if not config.leer().get("configurada"):
                    return self._ir("/bienvenida")
                return self._fichero("index.html")
            if u.path == "/alexa":
                return self._fichero("alexa.html")
            if u.path in ("/tablet", "/tablet/"):        # el panel de pared: se monta solo con los aparatos de la casa
                if not config.leer().get("configurada"):
                    return self._ir("/bienvenida")
                return self._fichero("tablet.html")
            if u.path == "/api/tablet/vista":
                return self._json({"vista": config.leer().get("tablet_vista") or {}})
            if u.path in ("/ajustes", "/bienvenida"):
                return self._fichero("ajustes.html")
            if u.path == "/api/solar/ahora":           # lo que pide la pestaña Pulso cada pocos segundos
                s = getattr(casa, "solar", None)
                return self._json(s.ahora() if s else {})
            if u.path == "/api/solar/autos":
                from . import energia as _energia

                return self._json({"autos": _energia.autos_de_solar(casa), "modos": _energia.modos_del_inversor(casa),
                                   "tarjetas": _energia.tarjetas_de_solar(casa)})
            if u.path == "/api/solar/origen":
                s = getattr(casa, "solar", None)
                return self._json(s.origen() if s else {})
            if u.path == "/api/solar":
                s = getattr(casa, "solar", None)
                if s:
                    return self._json(s.resumen())
                from . import integraciones                 # sin placas puestas: ¿tiene esta casa algo de energía?
                energia = any(integraciones.activa(x) for x in ("solar", "inversores", "consumo", "iammeter", "wattseek"))
                return self._json({"configurado": False, "con_solar": bool(config.leer().get("con_solar")) or energia})
            if u.path == "/api/grabadora":
                g = getattr(casa, "grabadora", None)
                return self._json(g.estado() if g else {"grabando": False})
            if u.path == "/api/copias":
                from . import copias

                return self._json({"copias": copias.lista()})
            if u.path == "/api/copias/bajar":
                from . import copias

                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                try:
                    f = copias.ruta((q.get("nombre") or [""])[0])
                except ValueError:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", "application/gzip")
                self.send_header("Content-Disposition", f'attachment; filename="{f.name}"')
                self.send_header("Content-Length", str(f.stat().st_size))
                self.end_headers()
                with f.open("rb") as fh:
                    while trozo := fh.read(1 << 20):
                        self.wfile.write(trozo)
                return None
            if u.path == "/api/tuya/aparatos":
                t, cu = getattr(casa, "tuya", None), getattr(casa, "tuya_cuenta", None)
                return self._json({"activo": t is not None, "leyendo": bool(cu and cu.leyendo),
                                   "error": (cu.error if cu else ""), "aparatos": t.lista() if t else []})
            if u.path == "/api/apagon/lista":
                from .apagon import candidatos

                return self._json({"lista": candidatos(casa)})
            if u.path == "/api/apagon":
                a = getattr(casa, "apagon", None)
                return self._json({"activo": True, **a.resumen()} if a else {"activo": False})
            if u.path == "/api/pulso/reciente":       # lo último de cada canal, para «Neuronas»
                from . import pulso as _pulso

                return self._json({"sucesos": _pulso.reciente(casa)})
            if u.path == "/api/entidad/ruta":
                eid = (q.get("id") or [""])[0]
                o = dict(casa.ultima_orden.get(eid) or {})
                st = casa.estados.get(eid) or {}
                ahora_ = time.time()
                sens = bool(eid.startswith("sensor.") and st.get("ts"))
                ultimo = st.get("ts")
                z = getattr(casa, "zigbee", None)
                perdido = False
                if sens and z is not None and z.tiene(eid):
                    # en Zigbee, cuándo habló DE VERDAD (lo guarda Zigbee2MQTT; el broker repite el último dato al arrancar)
                    from . import itv

                    ent = z.entidades.get(eid)
                    tema = str(ent.d.get("state_topic") or "") if ent else ""
                    ieee = next((a.get("ieee") for a in z.aparatos_zigbee() if a["tema"] == tema), "")
                    ultimo = max(itv._ultimo_visto_zigbee().get(ieee or "") or 0, z.hablo.get(tema, 0)) or None
                    perdido = (z.disponible.get(tema) == "offline")
                auto = None
                regla = casa.autos.reglas.get(eid) if casa.autos else None
                if regla:                     # es una auto de la casa: qué hace y cuándo saltó
                    from . import autos as _autos

                    h = casa.autos.historial.get(eid) or {}
                    auto = {"activa": bool(regla["activa"]), "entiende": bool(regla["traducida"]),
                            "resumen": _autos.resumen(regla["original"], casa, getattr(casa.autos, "tr", None)),
                            "veces": h.get("veces", 0), "ultima": h.get("ultima"), "motivo": h.get("motivo", ""),
                            "error": h.get("error", ""),
                            "desde": (casa.autos.historial.get("_desde") or {}).get("ts")}
                return self._json({"id": eid, "conexion": casa.conexion(eid), "ultima_orden": o or None, "sensor": sens,
                                   "auto": auto,
                                   "sin_comunicacion": perdido,
                                   "ultimo_mensaje_s": round(ahora_ - ultimo) if sens and ultimo else None,
                                   "sin_cambiar_s": round(ahora_ - (st.get("desde") or st["ts"])) if sens else None})
            if u.path == "/api/mevoy":
                from . import salir

                return self._json(salir.revisar(casa, _panel()))
            if u.path == "/api/hass/estado":
                from . import importar_hass

                return self._json({"ok": True, "preparada": importar_hass.preparada(), "usb": importar_hass.buscar_usb()})
            if u.path == "/api/caja_negra":
                caja = getattr(casa, "caja", None)
                return self._json({"incidentes": caja.lista(_panel()) if caja else []})
            if u.path == "/api/itv":
                from . import integraciones as _integ, itv

                return self._json({**itv.revisar(casa, _panel(), _integ.datos("itv")), "aviso_diario": _integ.activa("itv")})
            if u.path.startswith("/api/sabe/"):
                from . import sabe

                q = parse_qs(u.query)
                que = u.path[len("/api/sabe/"):]
                if que == "ultimos":
                    return self._json({"ultimos": sabe.ultimos(casa)})
                if que == "registro":
                    def uno(k, d=""):
                        return (q.get(k) or [d])[0]
                    try:
                        horas = min(max(float(uno("horas", "24")), 1), 24 * 35)
                    except ValueError:
                        horas = 24
                    return self._json({"registro": sabe.registro(casa, uno("texto"), uno("clase", "todo"), 150, horas, uno("id"))})
                if que == "porque":
                    return self._json(sabe.porque(casa, (q.get("id") or [""])[0]))
                if que == "costumbres":
                    return self._json({"costumbres": sabe.costumbres(casa.autos) if casa.autos else []})
                if que == "pilas":
                    return self._json({"pilas": sabe.pilas(casa), "muerta": sabe.PILA_MUERTA})
                if que == "consumo":
                    eid = sabe.sensor_consumo()
                    r = sabe.consumo(casa, eid) if eid else {"listo": False, "sin_sensor": True}
                    return self._json({**r, "sensor": eid, "sensor_nombre": casa.nombres.get(eid) or eid if eid else ""})
                if que == "presencia":
                    p = casa.presencia
                    return self._json({"activa": bool(p and p.ajustes.get("activa")),
                                       "persianas": bool(p and p.ajustes.get("persianas")),
                                       "dias": casa.historial.dias_con_datos()[:1]})
                return self._json({"ok": False, "error": "no existe"}, 404)
            if u.path == "/api/hola":            # la app del móvil busca la casa en la red con esto
                return self._json({"ialabhome": 1, "nombre": config.leer().get("nombre_casa") or "IALABHOME"})
            if u.path == "/app/IALABHOME.apk":
                from . import movil

                f = movil.apk()
                if not f.is_file():
                    return self.send_error(404)
                cuerpo = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", 'attachment; filename="IALABHOME.apk"')
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return None
            if u.path == "/api/inversor/mapas":
                from . import mapas_inversor

                return self._json(mapas_inversor.listar() + [{"id": "sunspec", "fabricante": "SunSpec",
                                  "modelo": "SMA, Fronius, SolarEdge, Kostal…", "conexion": "tcp", "puerto": 502, "unidad": 1,
                                  "probado": False, "fuente": "estándar abierto SunSpec"}])
            if u.path == "/api/solar/propuesta":
                from . import solar_assistant

                z = getattr(_CASA, "zigbee", None)
                sa = solar_assistant.encontrar(z.entidades if z else {})
                fuentes = []
                if sa["hay"]:
                    fuentes.append({"nombre": "SolarAssistant" + (f" ({sa['aparato']})" if sa["aparato"] else ""),
                                    "propuesta": sa["propuesta"], "datos": sa["datos"]})
                w = getattr(_CASA, "wattseek", None)
                if w and w.para_solar():
                    fuentes.append({"nombre": "WattSeek", "propuesta": w.para_solar(), "datos": len(w.flujo)})
                for lec in getattr(_CASA, "inversores", None) or []:
                    p = lec.para_solar()
                    if p:
                        fuentes.append({"nombre": lec.titulo, "propuesta": p, "datos": len(lec.ids)})
                return self._json({"fuentes": fuentes, "solar_assistant": sa["hay"]})
            if u.path == "/api/solar/solar_assistant":
                from . import solar_assistant

                z = getattr(_CASA, "zigbee", None)
                return self._json(solar_assistant.encontrar(z.entidades if z else {}))
            if u.path == "/app/IALABTABLET.apk":
                from . import tablet

                f = tablet.apk()
                if not f.is_file():
                    return self.send_error(404)
                cuerpo = f.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", 'attachment; filename="IALABTABLET.apk"')
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            if u.path == "/api/tablet":
                from . import tablet

                return self._json({"tablets": tablet.tablets(), "hay_apk": tablet.apk().is_file(), "panel": tablet.panel()})
            if u.path == "/api/actualizar":
                from . import actualizar

                return self._json(actualizar.ficha())
            if u.path == "/api/movil":
                from . import integraciones, movil

                fuera = integraciones.direccion_de_fuera()
                return self._json({"moviles": movil.moviles(), "hay_apk": movil.apk().is_file(), "fuera": fuera})
            if u.path == "/api/movil/avisos":
                from . import movil

                return self._json(movil.avisos(int((q.get("desde") or ["0"])[0] or 0)))
            if u.path.startswith("/api/voz/satelite") and satelite is not None:
                return satelite.pide(self, casa, u.path)
            if u.path == "/api/voz/preguntas":
                from . import consulta
                return self._json({"ok": True, "preguntas": consulta.leer_preguntas()})
            if u.path in ("/api/", "/api/config", "/api/states", "/api/services") or u.path.startswith("/api/states/"):
                # Las preguntas de tipo Home Assistant, para las apps que hablan así (con un token de Ajustes)
                from .ha_api import ApiHA, estado_ha
                api = ApiHA(casa, "")
                if u.path == "/api/":
                    return self._json({"message": "API running."})
                if u.path == "/api/config":
                    return self._json(api.config())
                if u.path == "/api/states":
                    return self._json(api.estados())
                if u.path == "/api/services":
                    return self._json([{"domain": d, "services": s} for d, s in api.servicios().items()])
                eid = u.path.rsplit("/", 1)[-1]
                if eid not in casa.estados:
                    return self._json({"message": "Entity not found."}, 404)
                return self._json(estado_ha(eid, casa.estados[eid], casa.renombres.get(eid)))
            if u.path == "/api/tokens":
                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                return self._json({"ok": True, "tokens": acceso.lista_tokens()})
            if u.path == "/api/integraciones":
                from . import integraciones

                return self._json(integraciones.para_pantalla())
            if u.path == "/api/almacen":
                from . import almacen

                return self._json({"ok": True, "paquetes": almacen.catalogo()})
            if u.path == "/api/ajustes":
                aj = config.leer()
                return self._json({k: aj.get(k) for k in ("nombre_casa", "ubicacion", "configurada", "casa_sin_clave")}
                                  | {"zona": config.zona(), "moneda": config.moneda(),
                                     "avanzado": {k: config.avanzado(k) for k in config.AVANZADO}, "avanzado_fabrica": config.AVANZADO}
                                  | {"hay_clave": acceso.hay_clave(), "de_casa": acceso.de_casa(self.client_address[0], self.headers)})
            if u.path == "/api/energia":
                from . import energia

                return self._json(energia.panel(casa))
            if u.path == "/api/anadir/novedades":
                return self._json({"nuevos": [{k: x.get(k) for k in ("id", "nombre", "detalle")} for x in getattr(casa, "novedades", [])]})
            if u.path == "/api/anadir/zigbee":
                from . import anadir

                return self._json(anadir.zigbee_estado(casa))
            if u.path == "/api/anadir/catalogo":
                from . import anadir

                return self._json({"lista": anadir.catalogo(casa)})
            if u.path == "/api/autochequeo":
                from . import autochequeo

                return self._json(autochequeo.revisar(casa, _panel(), len(casa.autos.reglas) if casa.autos else 0, guardar=False))
            if u.path == "/api/aspecto":
                from . import aspecto

                return self._json(aspecto.limpiar(config.leer().get("aspecto")))
            if u.path == "/api/panel":
                return self._json(_panel())
            if u.path == "/api/panel/copias":
                d = _copias_panel()
                return self._json({"copias": len(list(d.glob("panel_*.json"))) if d.is_dir() else 0})
            if u.path == "/api/estados":
                return self._json(casa.todo())
            if u.path == "/api/habitaciones":
                from . import areas

                return self._json({"habitaciones": areas.panel(casa)})
            if u.path == "/api/areas":
                from . import areas, dispositivos

                cuantos: dict[str, int] = {}
                for a in dispositivos.todo(casa)["aparatos"]:
                    if a.get("area_id"):
                        cuantos[a["area_id"]] = cuantos.get(a["area_id"], 0) + 1
                return self._json({"areas": [{**x, "aparatos": cuantos.get(x["id"], 0)} for x in areas.lista()]})
            if u.path == "/api/dispositivos":
                from . import dispositivos

                return self._json(dispositivos.todo(casa))
            if u.path == "/api/dispositivo":
                from . import dispositivos

                a = dispositivos.aparato(casa, (q.get("id") or [""])[0])
                return self._json(a or {"error": "no existe"}, 200 if a else 404)
            if u.path == "/api/entidades":
                from . import dispositivos

                return self._json(dispositivos.entidades(casa))
            if u.path == "/api/ficha":
                from .ficha import ficha

                try:
                    return self._json(ficha(casa, (q.get("id") or [""])[0]))
                except KeyError:
                    return self._json({"error": "no existe"}, 404)
            if u.path == "/api/serie":
                eid = (q.get("id") or [""])[0]
                horas = float((q.get("horas") or ["24"])[0])
                if q.get("muestras") == ["1"]:
                    if not 0 < horas <= 840:
                        return self._json({"error": "Periodo no válido"}, 400)
                    return self._json(casa.serie(eid, horas, muestras=True))
                return self._json(casa.serie(eid, horas))
            if u.path == "/api/sistema":
                cuenta: dict[str, int] = {}
                for f in casa.fuente.values():
                    cuenta[f] = cuenta.get(f, 0) + 1
                return self._json({
                    # verde = conectada al MQTT y Zigbee2MQTT en línea (al reiniciarlo dice «offline»: rojo hasta que vuelve)
                    "zigbee": bool(casa.zigbee and casa.zigbee.conectado and getattr(casa.zigbee, "puente", "") != "offline"),
                    "alexa": bool(casa.alexa),
                    "solar": bool(getattr(casa, "solar", None)),
                    "alexa_caida": (casa.alexa.caida if casa.alexa else ""),
                    "zigbee_activo": __import__("home.integraciones", fromlist=["x"]).activa("zigbee"),
                    "zigbee_directas": len(casa.zigbee.entidades) if casa.zigbee else 0,
                    "moneda": config.moneda(),
                    "directas": (len(casa.zigbee.entidades) if casa.zigbee else 0) + len(casa.propias),
                    "fuentes": cuenta,
                    "traza": list(casa.traza)[-80:],
                })
            if u.path == "/api/autos/diagnostico":
                from home.diagnostico import resumen, revisar

                diag = revisar(casa.autos, casa) if casa.autos else []
                return self._json({"resumen": resumen(diag), "autos": diag})
            if u.path == "/api/autos/texto":
                rid = (parse_qs(u.query).get("id") or [""])[0]
                if not casa.autos or rid not in casa.autos.reglas:
                    return self._json({"error": "no existe"}, 404)
                return self._json({"id": rid, "texto": casa.autos.texto(rid)})
            if u.path == "/api/estacion":
                from . import estacion as est

                e = getattr(casa, "estacion", None)
                if not e:
                    return self._json({"activa": False})
                return self._json({"activa": True, "tipo": e.tipo, "ok": e.ok, "hace": round(time.time() - e.ts) if e.ts else None,
                                   "datos": {est.NOMBRES[k][0]: f"{v} {est.NOMBRES[k][1] or ''}".strip() for k, v in e.ultimo.items() if k in est.NOMBRES},
                                   "servicios": [{"id": s, "nombre": est.SERVICIOS[s], **(e.envios.get(s) or {}),
                                                  "hace": round(time.time() - e.envios[s]["ts"]) if s in e.envios else None}
                                                 for s in e.puestos()]})
            if u.path == "/api/red":
                r = casa.red
                if not r:
                    return self._json({"activo": False})
                vista = lambda eid: {"id": eid, "nombre": casa.vista(eid)["nombre"] if eid in casa.estados else eid,
                                     "estado": (casa.estados.get(eid) or {}).get("state")}
                return self._json({"activo": True,
                                   "aparatos": [{**{k: a[k] for k in ("id", "ip", "familia", "nombre", "modelo")},
                                                 "ok": r.ok.get(a["id"], False),
                                                 "entidades": [vista(e) for e, (x, _) in r.entidad.items() if x == a["id"]]}
                                                for a in r.aparatos.values()],
                                   "botones": [{**{k: b[k] for k in ("id", "tipo", "nombre")}, **vista(b["id"])}
                                               for b in r.botones.values()]})
            if u.path == "/api/red/aprender":
                r = casa.red
                g = r.grabadoras.get((parse_qs(u.query).get("id") or [""])[0]) if r else None
                if not g:
                    return self._json({"error": "esa grabación ya no existe (duran 15 minutos)"}, 404)
                cand = {paso: [g.peticion_completa(p) for p in lista] for paso, lista in g.candidatas().items()}
                return self._json({"vistas": len(g.peticiones), "pasos": [p for _, p in g.marcas], "candidatas": cand,
                                   "respuestas": len(g.respuestas()), "protegido": g.protegido})
            if u.path == "/api/alexa/skill":
                sk = getattr(casa, "alexa_skill", None)
                base = "https://" + (self.headers.get("Host") or "tu-casa")
                return self._json({**(sk.estado() if sk else {"vinculada": False, "aparatos": 0}),
                                   "activo": bool(sk), "url_smart_home": base + "/api/alexa/smart_home",
                                   "url_authorize": base + "/auth/authorize", "url_token": base + "/auth/token"})
            if u.path == "/auth/authorize":
                sk = getattr(casa, "alexa_skill", None)
                cid, ruri, est = ((q.get(k) or [""])[0] for k in ("client_id", "redirect_uri", "state"))
                if not sk or not sk.redireccion_valida(cid, ruri):
                    return self._json({"error": "solo Amazon puede vincular"}, 400)
                if (q.get("si") or [""])[0] == "1":
                    return self._ir(sk.dar_codigo(cid, ruri, est))
                from html import escape
                cuerpo = (f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                          f'<link rel="stylesheet" href="/estilo.css"><title>Vincular Alexa</title></head><body><main style="max-width:520px;margin:40px auto;padding:0 16px">'
                          f'<div class="tarjeta"><h2>Vincular Alexa con IALABHOME</h2><p>Tu skill de Alexa pide manejar los aparatos de esta casa.</p>'
                          f'<a class="btn" href="/auth/authorize?{escape(u.query)}&amp;si=1">Sí, vincular</a></div></main></body></html>').encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                return
            if u.path == "/api/alexa/voz":
                h = getattr(casa, "hue", None)
                if not h:
                    return self._json({"activo": False, "error": "el puente no está en marcha", "aparatos": []})
                return self._json({**h.estado(), "aparatos": h.candidatos()})
            if u.path == "/api/motor/catalogo":
                from . import motor_hass

                return self._json({"integraciones": motor_hass.catalogo() if motor_hass.instalado() else []})
            if u.path == "/api/motor/pendientes":
                mo = getattr(casa, "motor", None)
                return self._json({"pendientes": mo.pendientes() if mo else []})
            if u.path == "/api/motor":
                mo = getattr(casa, "motor", None)
                from . import motor_hass

                return self._json({"activo": bool(mo), "conectado": bool(mo and mo.conectado), "version": motor_hass.version(),
                                   "integraciones": mo.integraciones() if mo else []})
            if u.path == "/api/camaras":
                k = getattr(casa, "camaras", None)
                return self._json({"activo": bool(k), "camaras": k.publica() if k else []})
            if u.path == "/api/camara":
                from . import camaras as _cam

                k = getattr(casa, "camaras", None)
                cid = (parse_qs(u.query).get("id") or [""])[0]
                mo = getattr(casa, "motor", None)
                try:
                    if mo and mo.tiene(cid):                 # cámara que lleva el motor de integraciones
                        try:
                            jpg = mo.foto(cid)
                        except Exception as exc:  # noqa: BLE001
                            raise _cam.ErrorCamara(f"la cámara no da imagen: {exc}") from exc
                    elif not k:
                        raise _cam.ErrorCamara("las cámaras no están puestas en Ajustes → Cámaras")
                    else:
                        jpg = k.foto_de(cid)
                except _cam.ErrorCamara as exc:
                    return self._json({"error": str(exc)}, 503)
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(jpg)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(jpg)
                return None
            if u.path == "/api/broadlink":
                b = casa.broadlink
                if not b:
                    return self._json({"activo": False})
                return self._json({"activo": True, "mandos": b.mandos.lista(),
                                   "aparatos": [{**a, "estado": (casa.estados.get(a["id"]) or {}).get("state")}
                                                for a in b.propios.values()]})
            if u.path == "/api/broadlink/aprender":
                b = casa.broadlink
                t = (b.aprendiendo.get((parse_qs(u.query).get("id") or [""])[0]) if b else None)
                if not t:
                    return self._json({"error": "no existe"}, 404)
                return self._json({"fase": t["fase"], "codigo": t["codigo"], "error": t["error"]})
            if u.path == "/api/scripts":
                a = casa.autos
                return self._json({"scripts": [
                    {"id": sid, "nombre": s["nombre"], "entiende": bool(s["traducida"]), "faltas": s["faltas"],
                     "corriendo": (casa.estados.get(sid) or {}).get("state") == "on", "texto": a.texto_script(sid),
                     "error": s.get("error", "")}
                    for sid, s in sorted((a.scripts if a else {}).items(), key=lambda x: x[1]["nombre"].lower())]})
            if u.path == "/api/autos":
                return self._json({"autos": casa.autos.lista() if casa.autos else [],
                                   "scripts": len(casa.autos.scripts) if casa.autos else 0})
            if u.path.startswith("/local/"):
                return self._local(u.path, u.query)
            if u.path == "/eventos":
                return self._eventos()
            return self._fichero(u.path.lstrip("/"))

        def _local(self, ruta: str, consulta: str = "") -> None:
            from urllib.parse import unquote

            base = (config.DATOS / "local").resolve()
            fichero = (base / unquote(ruta[len("/local/"):])).resolve()
            if base not in fichero.parents or not fichero.is_file():
                self.send_error(404)
                return
            tipo = mimetypes.guess_type(fichero.name)[0] or "application/octet-stream"
            ancho = (parse_qs(consulta).get("png") or [""])[0]
            if ancho.isdigit() and fichero.suffix.lower() == ".svg":
                # el móvil pide el dibujo ya convertido a imagen (un SVG con fotos dentro pesa demasiado para él)
                cache = config.DATOS / "cache_imagenes" / f"{fichero.stem}_{int(fichero.stat().st_mtime)}_{min(int(ancho), 2000)}.png"
                if not cache.is_file():
                    try:
                        import cairosvg

                        cache.parent.mkdir(parents=True, exist_ok=True)
                        cairosvg.svg2png(url=str(fichero), write_to=str(cache), output_width=min(int(ancho), 2000))
                    except Exception as exc:  # noqa: BLE001
                        casa.log(f"WEB · no puedo convertir {fichero.name} a imagen: {exc}")
                        self.send_error(415)
                        return
                fichero, tipo = cache, "image/png"
            cuerpo = fichero.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "max-age=3600")
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_POST(self) -> None:
            u = urlparse(self.path)
            if u.path in RUTAS_ESTACION:
                largo = int(self.headers.get("Content-Length") or 0)
                if largo > 100_000:
                    return self._json({"ok": False, "error": "demasiado grande"}, 413)
                return self._estacion_recibe(parse_qs(self.rfile.read(largo).decode("utf-8", "replace")))
            if u.path == "/auth/token":
                sk = getattr(casa, "alexa_skill", None)
                largo = int(self.headers.get("Content-Length") or 0)
                if not sk or largo > 10_000:
                    return self._json({"error": "invalid_request"}, 400)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(largo).decode("utf-8", "replace")).items()}
                codigo, resp = sk.token(form)
                return self._json(resp, codigo)
            if u.path == "/api/hass/subir":
                # la copia de HASS llega tal cual. Con «application/x-tar» el navegador pide permiso antes de
                # mandarla desde otra web, así que ninguna web ajena puede subir nada aquí.
                if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/x-tar":
                    return self._json({"ok": False, "error": "hay que mandar el .tar"}, 415)
                if not self._puerta(u.path):
                    return
                largo = int(self.headers.get("Content-Length") or 0)
                if not 0 < largo <= 30 * 1024 ** 3:
                    return self._json({"ok": False, "error": "tamaño de la copia no válido"}, 413)
                from . import importar_hass

                try:
                    importar_hass.guardar_subida(self.rfile.read, largo)
                except (ValueError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                casa.log(f"HASS · copia de Home Assistant subida ({largo // (1024 * 1024)} MB)")
                return self._json({"ok": True})
            # Solo JSON: así otra web abierta en un navegador de la casa no puede mandar órdenes
            # (el navegador no deja a una web ajena mandar JSON sin permiso del servidor).
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json({"ok": False, "error": "solo JSON"}, 415)
            largo = int(self.headers.get("Content-Length") or 0)
            if largo > 1_000_000:
                return self._json({"ok": False, "error": "demasiado grande"}, 413)
            try:
                datos = json.loads(self.rfile.read(largo) or b"{}")
            except ValueError:
                return self._json({"ok": False, "error": "JSON roto"}, 400)
            if not self._puerta(u.path):
                return
            if u.path.startswith("/api/services/") and u.path.count("/") == 4:
                # Una orden de tipo Home Assistant: /api/services/<dominio>/<servicio> con {"entity_id": …}
                from .ha_api import ApiHA, estado_ha
                _, _, _, dominio, servicio = u.path.split("/")
                ids = (datos or {}).get("entity_id")
                try:
                    ApiHA(casa, "").llamar(dominio, servicio, dict(datos or {}), None)
                except Exception as exc:  # noqa: BLE001
                    casa.log(f"API · {dominio}.{servicio} no se pudo: {exc}")
                    return self._json({"message": str(exc)}, 400)
                lista = [ids] if isinstance(ids, str) else list(ids or [])
                return self._json([estado_ha(e, casa.estados.get(e), casa.renombres.get(e)) for e in lista if e in casa.estados])
            if u.path == "/api/entrar":
                try:
                    testigo = acceso.entrar(self.client_address[0] if acceso.de_casa(self.client_address[0], self.headers)
                                            else (self.headers.get("Cf-Connecting-Ip") or self.client_address[0]),
                                            str(datos.get("usuario", "")), str(datos.get("clave", "")))
                except PermissionError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 429)
                if not testigo:
                    casa.log("ACCESO · usuario o contraseña mal")
                    return self._json({"ok": False, "error": "usuario o contraseña mal"}, 401)
                cuerpo = json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("Set-Cookie", self._cookie(testigo, acceso.DURA))
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)
                casa.log("ACCESO · alguien ha entrado con usuario y contraseña")
                return
            if u.path == "/api/alexa/smart_home":
                sk = getattr(casa, "alexa_skill", None)
                if not sk:
                    return self._json({"error": "la integración Alexa no está activa"}, 503)
                bearer = (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
                return self._json(sk.atender(datos, bearer))
            if u.path == "/api/alexa/voz":
                h = getattr(casa, "hue", None)
                if not h:
                    return self._json({"ok": False, "error": "el puente no está en marcha"}, 503)
                ids = datos.get("ids")
                h.elegir(None if datos.get("por_defecto") else [str(x) for x in (ids or [])])
                casa.log(f"ALEXA (voz) · lista cambiada: {len(h.lista())} aparatos")
                return self._json({"ok": True, **h.estado()})
            if u.path == "/api/alexa":
                if not casa.alexa:
                    return self._json({"error": "Alexa no está configurada"}, 404)
                try:
                    return self._json(casa.alexa.entrar_a_mano(datos))
                except Exception as exc:  # noqa: BLE001
                    return self._json({"ok": False, "pide": [], "error": str(exc)})
            if u.path == "/api/salir":
                acceso.salir(acceso.testigo_de(self.headers.get("Cookie")))
                self.send_response(200)
                self.send_header("Set-Cookie", self._cookie("", 0))
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if u.path == "/api/clave":
                if not acceso.de_casa(self.client_address[0], self.headers):
                    return self._json({"ok": False, "error": "la contraseña solo se cambia desde casa"}, 403)
                try:
                    acceso.poner_clave(str(datos.get("usuario", "")), str(datos.get("clave", "")))
                    casa.log("ACCESO · contraseña nueva puesta")
                    return self._json({"ok": True})
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/mevoy/arreglar":
                from . import salir
                from .motor import causa

                ids = datos.get("ids")
                with causa("Me voy de casa"):
                    hecho = salir.arreglar(casa, _panel(), [str(i) for i in ids] if isinstance(ids, list) else None)
                return self._json({"ok": all(h["ok"] for h in hecho), "hecho": hecho})
            if u.path == "/api/mevoy/ignorar":
                from . import salir

                salir.ignorar(str(datos.get("id", "")), bool(datos.get("ignorar", True)))
                return self._json({"ok": True})
            if u.path == "/api/motor/actualizar":
                from . import motor_hass

                mo = getattr(casa, "motor", None)
                if not mo:
                    return self._json({"ok": False, "error": "El motor no está puesto"}, 400)
                return self._json(motor_hass.actualizar(mo, casa.log))
            if u.path == "/api/motor/formulario":
                from . import motor_hass

                mo = motor_hass.encender(casa) if datos.get("dominio") else getattr(casa, "motor", None)
                if not mo or not mo.conectado:
                    return self._json({"ok": False, "error": "El motor de integraciones no está en marcha"}, 400)
                try:
                    paso = mo.formulario(flujo=str(datos.get("flujo") or "") or None, dominio=str(datos.get("dominio") or "") or None,
                                         datos=datos.get("datos") if isinstance(datos.get("datos"), dict) else None)
                except (ValueError, RuntimeError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                return self._json({"ok": True, **paso})
            if u.path in ("/api/itv/visto", "/api/itv/posponer"):
                from . import itv

                clave = str(datos.get("clave", ""))
                if u.path.endswith("visto"):
                    itv.visto(clave)
                else:
                    itv.posponer(clave, float(datos.get("horas") or 24))
                return self._json({"ok": True})
            if u.path == "/api/zigbee/reiniciar":
                # solo Zigbee2MQTT (el coordinador se vuelve a abrir); IALABHOME y lo demás siguen
                z = next((p for p in casa.locales if getattr(p, "nombre", "") == "zigbee2mqtt"), None)
                if not z:
                    return self._json({"ok": False, "error": "Zigbee no lo arranca IALABHOME en este PC."}, 400)
                if not z.reiniciar():
                    return self._json({"ok": False, "error": "Zigbee no está en marcha ahora mismo; se está volviendo a lanzar solo."}, 400)
                casa.log("AJUSTES · reinicio de Zigbee pedido desde la pantalla")
                return self._json({"ok": True})
            if u.path == "/api/zigbee/borrar":
                from .caja_negra import afecta

                z = getattr(casa, "zigbee", None)
                nombre = str(datos.get("nombre", ""))
                a = next((x for x in (z.aparatos_zigbee() if z else []) if x["nombre"] == nombre), None)
                if a is None:
                    return self._json({"ok": False, "error": "Ese aparato ya no está en Zigbee"}, 404)
                if not datos.get("confirmar"):
                    return self._json({"ok": True, "afecta": afecta(casa, a["entidades"], _panel())})
                for e in z.borrar_aparato(nombre):
                    casa.olvidar(e)
                if getattr(casa, "caja", None):
                    casa.caja.borrado("itv:zigbee:" + nombre)
                return self._json({"ok": True})
            if u.path == "/api/itv/ignorar":
                from . import itv

                itv.ignorar(str(datos.get("clave", "")), bool(datos.get("ignorar", True)))
                return self._json({"ok": True})
            if u.path in ("/api/cambiar/ver", "/api/cambiar/hacer"):
                from . import cambiar

                viejo, nuevo = str(datos.get("viejo", "")), str(datos.get("nuevo", ""))
                try:
                    if u.path.endswith("ver"):
                        pares, sin = cambiar.emparejar(casa, viejo, nuevo)
                        return self._json({"ok": True, **cambiar.usos(casa, _panel(), pares),
                                           "sin_pareja": [{"id": e, "nombre": casa.vista(e)["nombre"]} for e in sin]})
                    hecho, panel_nuevo = cambiar.hacer(casa, _panel(), viejo, nuevo)
                    if panel_nuevo is not None:
                        guardar_panel(panel_nuevo)
                    return self._json({"ok": True, "hecho": hecho})
                except (ValueError, KeyError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path in ("/api/plano3d/obra", "/api/plano3d/guardar", "/api/plano3d/volver"):      # Ajustes del Floorplan en 3D
                try:
                    from . import plano3d_ajustes as pa
                except ImportError:
                    return self._json({"ok": False, "error": "a este equipo le faltan las librerías para el 3D"}, 400)
                try:
                    if u.path.endswith("obra"):
                        return self._json(pa.obra(datos.get("plano"), datos.get("op")))
                    if u.path.endswith("guardar"):
                        return self._json(pa.guardar(datos.get("id"), datos.get("plano")))
                    return self._json(pa.volver(datos.get("id"), datos.get("cual")))
                except pa.NoSePuede as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/plano3d":                            # un Floorplan a 3D; no guarda el panel
                try:
                    from . import plano3d
                except ImportError:
                    return self._json({"ok": False, "error": "a este equipo le faltan las librerías para el 3D"}, 400)
                t = datos.get("tarjeta")
                if not isinstance(t, dict) or t.get("type") != "picture-elements":
                    return self._json({"ok": False, "error": "esa tarjeta no es un Floorplan"}, 400)
                r = plano3d.crear(t, casa.todo())
                return self._json(r, 200 if r["ok"] else 400)
            if u.path in ("/api/hass/abrir", "/api/hass/importar", "/api/hass/usb"):
                from . import importar_hass

                try:
                    if u.path.endswith("usb"):
                        importar_hass.usar_usb(str(datos.get("ruta", "")))
                        return self._json({"ok": True})
                    if u.path.endswith("abrir"):
                        return self._json(importar_hass.abrir(str(datos.get("clave", ""))))
                    hecho = importar_hass.importar(bool(datos.get("encender_autos", True)), bool(datos.get("prueba")),
                                                   datos.get("tuya") if isinstance(datos.get("tuya"), dict) else None)
                    casa.log("HASS · casa traída de la copia de Home Assistant: " + "; ".join(hecho))
                    return self._json({"ok": True, "hecho": hecho})
                except (ValueError, OSError, KeyError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path in ("/api/copias/hacer", "/api/copias/restaurar"):
                from . import copias

                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                try:
                    if u.path.endswith("hacer"):
                        c = copias.hacer("a_mano")
                        casa.log(f"COPIAS · copia hecha a mano ({c['mb']} MB)")
                        return self._json({"ok": True, "copia": c})
                    nombre = str(datos.get("nombre", ""))
                    copias.pedir_restaurar(nombre)
                    casa.log(f"COPIAS · pedido volver a la copia {nombre}: se pone al reiniciar")
                    return self._json({"ok": True})
                except (ValueError, OSError, EOFError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/itv/arreglar":
                from . import itv
                try:
                    hecho, nuevo = itv.arreglar(casa, str(datos.get("clave", "")), _panel())
                    if nuevo is not None:
                        guardar_panel(nuevo)
                    casa.log("ITV · " + hecho)
                    return self._json({"ok": True, "hecho": hecho})
                except (ValueError, TypeError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/itv/ignorar_nada":
                from . import itv

                for c in list(itv._ignorados()):
                    itv.ignorar(c, False)
                return self._json({"ok": True})
            if u.path.startswith("/api/sabe/"):
                from . import sabe

                que = u.path[len("/api/sabe/"):]
                try:
                    if que == "pregunta":
                        return self._json({"ok": True, "texto": sabe.pregunta(casa, str(datos.get("texto", "")))})
                    if que == "simular":
                        if datos.get("texto"):
                            import yaml

                            from .autos import traducir

                            cfg = yaml.safe_load(str(datos["texto"]))
                            trad, faltas = traducir(cfg, casa.autos.tr) if isinstance(cfg, dict) else (None, ["no es una auto"])
                            if not trad:
                                raise ValueError("IALABHOME no entiende la auto: " + "; ".join(faltas))
                        else:
                            r = casa.autos.reglas[str(datos["id"])]
                            trad = r["traducida"]
                            if not trad:
                                raise ValueError("IALABHOME no entiende esta auto: mira el Diagnóstico")
                        return self._json({"ok": True, **sabe.simular(casa.autos, trad, int(datos.get("dias") or 7))})
                    if que == "costumbre/crear":
                        c = next(x for x in sabe.costumbres(casa.autos) if x["clave"] == datos.get("clave"))
                        rid = casa.autos.guardar_texto(None, c["yaml"], activa=False)
                        sabe.descartar_costumbre(c["clave"])
                        return self._json({"ok": True, "id": rid})
                    if que == "costumbre/descartar":
                        sabe.descartar_costumbre(str(datos["clave"]))
                        return self._json({"ok": True})
                    if que == "consumo/nombre":
                        sabe.nombrar_consumo(str(datos["clave"]), str(datos.get("nombre", "")))
                        return self._json({"ok": True})
                    if que == "presencia":
                        casa.presencia.poner(bool(datos.get("activa")), datos.get("persianas"))
                        return self._json({"ok": True})
                except StopIteration:
                    return self._json({"ok": False, "error": "esa costumbre ya no está"}, 400)
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                return self._json({"ok": False, "error": "no existe"}, 404)
            if u.path == "/api/accion":
                try:
                    from .motor import causa

                    with causa("la pantalla"):
                        via = casa.accion(str(datos["id"]), str(datos["accion"]), datos.get("valor"))
                    return self._json({"ok": True, "via": via})
                except Exception as exc:
                    casa.log(f"ORDEN · fallo con {datos.get('id')}: {exc}")
                    return self._json({"ok": False, "error": str(exc)}, 500)
            if u.path == "/api/movil/emparejar":
                from . import integraciones, movil

                testigo = movil.emparejar(str(datos.get("nombre", "")))
                casa.log(f"MÓVIL · emparejado «{str(datos.get('nombre', ''))[:40]}»")
                return self._json({"ok": True, "testigo": testigo, "cookie": acceso.COOKIE,
                                   "nombre": config.leer().get("nombre_casa") or "IALABHOME",
                                   "fuera": integraciones.direccion_de_fuera()})
            if u.path == "/api/inversor/buscar":
                from . import inversor

                ip = str(datos.get("ip") or "").strip()
                if ip:      # uno concreto: se prueba en los dos puertos de siempre (o el que digan)
                    puertos = [int(datos["puerto"])] if datos.get("puerto") else config.avanzado("puertos_inversor")
                    serie = int(datos["serie"]) if str(datos.get("serie") or "").isdigit() else None
                    salida = []
                    for p in puertos:
                        props = inversor.reconocer(ip, p, serie, limite=60)
                        buenas = [x for x in props if x["puntos"] >= inversor.MINIMO]
                        if props:
                            salida.append({"ip": ip, "puerto": p, "serie": serie, "propuestas": buenas[:3],
                                           "nota": "" if buenas else "Contesta, pero ningún mapa da datos creíbles (casi todo ceros)."})
                    return self._json({"encontrados": salida})
                from . import voltronic

                por_cable = [{"ip": "cable " + v["ruta"], "puerto": "", "serie": v.get("serie"), "nota": "",
                              "propuestas": [{"mapa": "voltronic", "conexion": "cable", "cable": v["ruta"], "puntos": 10, "n": 0,
                                              "muestra": [f"Voltronic {v.get('modelo') or ''} ({v['protocolo']})".replace("  ", " ")]}]}
                             for v in voltronic.buscar()]
                for ruta in voltronic.cables():       # los cables que no son Voltronic: Modbus RTU a todas las velocidades
                    if any(x["ip"] == "cable " + ruta for x in por_cable):
                        continue
                    props = inversor.reconocer_cable(ruta, limite=60)
                    if not props:
                        continue
                    buenas = [p for p in props if p["mapa"]]
                    nota = "" if buenas else ("Contesta por Modbus a " + str(props[0]["baudios"]) + " baudios, pero no lo conozco. "
                                              "Pistas: " + "; ".join(props[0]["pistas"] or ["ningún valor con pinta clara"]))
                    por_cable.append({"ip": "cable " + ruta, "puerto": "", "serie": None, "nota": nota, "propuestas": buenas[:3]})
                return self._json({"encontrados": por_cable + inversor.buscar(puertos=tuple(config.avanzado("puertos_inversor")), espera=config.avanzado("busqueda_espera"))})
            if u.path == "/api/inversor/probar":
                from . import inversor

                try:
                    cfg = dict(datos.get("cfg") or {})
                    if cfg.get("mapa") == "voltronic":
                        from . import voltronic

                        c = voltronic.Cable(cfg.get("cable") or "/dev/hidraw0", int(cfg.get("baudios") or 2400))
                        try:
                            v = voltronic.leer_qpigs(c.preguntar("QPIGS"))
                        finally:
                            c.cerrar()
                        return self._json({"ok": True, "puntos": 10, "n": len(v), "valores": [f"{k}: {x}" for k, x in v.items()]})
                    return self._json({"ok": True, **inversor.probar(cfg)})
                except Exception as exc:
                    return self._json({"ok": False, "error": str(exc) or exc.__class__.__name__})
            if u.path == "/api/tablet/emparejar":
                from . import tablet

                por_token = acceso.valida_token(acceso.bearer_de(self.headers))
                if not por_token and not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa, con sesión o con un token"}, 403)
                r = tablet.emparejar(casa, str(datos.get("nombre", "")), str(datos.get("id", "")))
                if por_token:           # con token: la tablet se queda su propia sesión para enseñar la página
                    r["testigo"] = acceso.nueva_sesion()
                if not r.get("panel") and self.headers.get("Host"):     # sin página puesta: el panel de pared de la casa
                    r["panel"] = f"http://{self.headers['Host']}/tablet"
                casa.log(f"TABLET · emparejada «{str(datos.get('nombre', ''))[:40]}»")
                return self._json({"ok": True, **r})
            if u.path == "/api/tablet/quitar":
                from . import tablet

                return self._json({"ok": tablet.quitar(str(datos.get("id", "")))})
            if u.path == "/api/tablet/vista":
                # lo que se quita o se mueve desde la propia tablet (vale para todas las tablets de la casa)
                v = datos if isinstance(datos, dict) else {}
                ids = lambda x: [str(i)[:200] for i in x][:2000] if isinstance(x, list) else []
                url = str(v.get("tiempo_url") or "").strip()[:500]
                if url and not url.lower().startswith(("http://", "https://")):
                    return self._json({"ok": False, "error": "la web tiene que empezar por http:// o https://"}, 400)
                aj = config.leer()
                aj["tablet_vista"] = {"ocultos": ids(v.get("ocultos")), "orden": ids(v.get("orden")), "tiempo_url": url}
                config.guardar(aj)
                return self._json({"ok": True})
            if u.path == "/api/tablet/panel":
                from . import tablet

                tablet.poner_panel(str(datos.get("url", "")))
                return self._json({"ok": True, "panel": tablet.panel()})
            if u.path == "/api/tablet/orden":
                from . import tablet

                try:
                    tablet.mandar(casa, str(datos.get("id", "")), str(datos.get("orden", "")))
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)})
                return self._json({"ok": True})
            if u.path == "/api/movil/quitar":
                from . import movil

                return self._json({"ok": movil.quitar(str(datos.get("id", "")))})
            if u.path == "/api/voz/preguntas/guardar":
                from . import consulta
                try:
                    l = consulta.guardar_preguntas(datos.get("preguntas"))
                    casa.log(f"VOZ · tus preguntas guardadas ({len(l)})")
                    return self._json({"ok": True, "preguntas": l})
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path in ("/api/tokens/crear", "/api/tokens/borrar"):
                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                try:
                    if u.path.endswith("crear"):
                        r = acceso.crear_token(str(datos.get("nombre") or ""))
                        casa.log(f"ACCESO · token nuevo «{r['nombre']}»")
                        return self._json({"ok": True, **r})
                    ok = acceso.borrar_token(str(datos.get("id") or ""))
                    casa.log(f"ACCESO · token borrado ({datos.get('id')})")
                    return self._json({"ok": ok})
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/bienvenida/buscar":
                from . import bienvenida

                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                return self._json(bienvenida.buscar_todo(casa))
            if u.path == "/api/integraciones/guardar":
                from . import integraciones

                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                try:
                    integraciones.guardar(str(datos["id"]), bool(datos.get("activa")), dict(datos.get("valores") or {}))
                    casa.log(f"AJUSTES · integración «{datos['id']}» guardada")
                    return self._json({"ok": True, "reiniciar": True})
                except (KeyError, ValueError, TypeError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path in ("/api/almacen/instalar", "/api/almacen/quitar"):
                from . import almacen

                if not acceso.de_casa(self.client_address[0], self.headers) and not acceso.valida(acceso.testigo_de(self.headers.get("Cookie"))):
                    return self._json({"ok": False, "error": "solo desde casa o con sesión"}, 403)
                pid = str(datos.get("id") or "")
                try:
                    if u.path.endswith("instalar"):
                        p = almacen.instalar(pid)
                        casa.log(f"ALMACÉN · instalado «{p.get('nombre') or pid}» {p.get('version') or ''}")
                    else:
                        almacen.quitar(pid)
                        casa.log(f"ALMACÉN · quitado «{pid}»")
                    return self._json({"ok": True, "reiniciar": True})
                except Exception as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path.startswith("/api/anadir/"):
                from . import anadir, camaras as _camx, onvif as _onvx, red_local as _redx

                que = u.path[len("/api/anadir/"):]
                try:
                    if que == "buscar":
                        return self._json(anadir.buscar(casa, todos=bool(datos.get("todos"))))
                    if que == "ignorar":
                        anadir.ignorar(casa, str(datos["id"]), bool(datos.get("ignorar", True)))
                        return self._json({"ok": True})
                    if que == "red":
                        return self._json({"ok": True, **anadir.anadir_red(casa, datos)})
                    if que == "camara":
                        return self._json({"ok": True, **anadir.anadir_camara(casa, datos)})
                    if que in ("zigbee", "zigbee/nombre"):
                        z = getattr(casa, "zigbee", None)
                        if not z or z.puente != "online":
                            return self._json({"ok": False, "error": "El Zigbee de la casa no está en marcha"}, 400)
                        if que == "zigbee/nombre":
                            return self._json({"ok": True, "nombre": z.renombrar(str(datos.get("ieee") or ""), str(datos.get("nombre") or ""))})
                        z.emparejar(0 if datos.get("parar") else int(datos.get("segundos") or 240))
                        return self._json({"ok": True, **anadir.zigbee_estado(casa)})
                    return self._json({"ok": False, "error": "no existe"}, 404)
                except (KeyError, ValueError, OSError, _redx.ErrorAparato, _onvx.ErrorOnvif, _camx.ErrorCamara) as exc:
                    return self._json({"ok": False, "error": str(exc) or exc.__class__.__name__}, 400)
            if u.path == "/api/energia/aparatos":
                from . import energia

                return self._json({"ok": True, "ids": energia.elegir(datos.get("ids") if isinstance(datos.get("ids"), list) else [])})
            if u.path == "/api/aspecto/guardar":
                from . import aspecto

                aj = config.leer()
                aj["aspecto"] = aspecto.limpiar(datos)
                config.guardar(aj)
                casa.log("AJUSTES · colores de la web guardados")
                return self._json({"ok": True, "aspecto": aj["aspecto"]})
            if u.path == "/api/idioma":
                # el idioma de la casa (el de la pantalla lo guarda cada aparato): lo usan lo que dice y entiende
                i = str(datos.get("idioma") or "")
                if i not in ("es", "en", "pt-BR"):
                    return self._json({"ok": False, "error": "idioma no válido"}, 400)
                aj = config.leer()
                aj["idioma"] = i
                config.guardar(aj)
                casa.log(f"AJUSTES · idioma {i}")
                return self._json({"ok": True, "idioma": i})
            if u.path == "/api/ajustes/guardar":
                try:
                    aj = config.leer()
                    if "nombre_casa" in datos:
                        aj["nombre_casa"] = " ".join(str(datos["nombre_casa"]).split())[:60] or "Mi casa"
                    if "con_solar" in datos:                 # bienvenida: «Crear mi casa con placas solares»
                        aj["con_solar"] = bool(datos["con_solar"])
                    if "ubicacion" in datos:
                        ub = datos["ubicacion"] or {}
                        aj["ubicacion"] = {"lat": float(ub["lat"]), "lon": float(ub["lon"]), "zona": str(ub.get("zona") or "")}
                    if "zona" in datos:                      # la zona horaria sola, sin tocar el sitio de la casa
                        zona = str(datos["zona"] or "").strip()
                        if zona:
                            import re as _re
                            import zoneinfo
                            conocidas = zoneinfo.available_timezones()      # vacío si el PC no trae la lista de zonas
                            vale = zona in conocidas if conocidas else bool(_re.fullmatch(r"[A-Za-z_+\-]+(/[A-Za-z0-9_+\-]+){0,2}", zona))
                            if not vale:
                                return self._json({"ok": False, "error": f"No conozco la zona horaria «{zona}» (ejemplos: Europe/Lisbon, America/Bogota)"}, 400)
                        aj["ubicacion"] = {**(aj.get("ubicacion") or {}), "zona": zona}
                    if "moneda" in datos:
                        aj["moneda"] = str(datos["moneda"] or "").strip()[:6] or "€"
                    if "avanzado" in datos:
                        puesto = {}
                        for k, fabrica in config.AVANZADO.items():
                            v = (datos["avanzado"] or {}).get(k)
                            if v in (None, "", []):
                                continue
                            if isinstance(fabrica, list):
                                v = [int(x) for x in (v if isinstance(v, list) else str(v).replace(",", " ").split())]
                                if not v or any(not 0 < x < 65536 for x in v):
                                    return self._json({"ok": False, "error": "Los puertos van de 1 a 65535"}, 400)
                            else:
                                v = float(v)
                                if not 0 < v <= 3600:
                                    return self._json({"ok": False, "error": "Las esperas van de más de 0 a 3600 segundos"}, 400)
                            if v != fabrica:
                                puesto[k] = v
                        aj["avanzado"] = puesto
                    if datos.get("configurada"):
                        aj["configurada"] = True
                    config.guardar(aj)
                    casa.log("AJUSTES · ajustes de la casa guardados")
                    return self._json({"ok": True})
                except (KeyError, ValueError, TypeError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/apagar":
                # apagar o reiniciar el PC entero (no solo IALABHOME)
                que = "reiniciar" if datos.get("que") == "reiniciar" else "apagar"
                from pathlib import Path as _Ruta
                try:
                    if os.name == "nt":
                        import subprocess
                        subprocess.Popen(["shutdown", "/r" if que == "reiniciar" else "/s", "/t", "8"])
                    else:
                        buzon = _Ruta("/run/ialabhome")
                        if not buzon.is_dir():
                            return self._json({"ok": False, "error": "Esta instalación aún no puede apagar el PC "
                                               "desde aquí: hay que actualizarla."}, 400)
                        casa.guardar_estados()
                        if getattr(casa, "solar", None):
                            casa.solar.guardar()
                        (buzon / "apagar").write_text(que, encoding="utf-8")
                except OSError as exc:
                    return self._json({"ok": False, "error": f"No he podido: {exc}"}, 400)
                casa.log(f"AJUSTES · pedido desde la pantalla: {que} el PC")
                return self._json({"ok": True})
            if u.path == "/api/reiniciar":
                # el servicio (systemd / instalador de Windows) la vuelve a arrancar sola
                casa.log("AJUSTES · reinicio pedido desde la pantalla")
                self._json({"ok": True})
                def salir() -> None:
                    casa.guardar_estados()
                    if getattr(casa, "solar", None):
                        casa.solar.guardar()
                    for proc in casa.locales:   # broker, Zigbee2MQTT y túnel: que suelten sus puertos
                        proc.parar()
                    time.sleep(1.5)
                    os._exit(3)

                threading.Timer(1.0, salir).start()
                return None
            if u.path == "/api/actualizar":
                from . import actualizar, config as _cfg

                que = datos.get("que")
                try:
                    if que == "buscar":
                        return self._json(actualizar.buscar())
                    if que in ("poner", "volver"):
                        return self._json({"ok": True} if actualizar.en_marcha(casa, que) else {"ok": False, "error": "ya hay una actualización en marcha"})
                    if que == "ajustes" and datos.get("modo") in actualizar.MODOS:
                        c = _cfg.leer()
                        c["actualizaciones"], c["actualizar_hora"] = datos["modo"], min(23, max(0, int(datos.get("hora", 4))))
                        _cfg.guardar(c)
                        return self._json(actualizar.ficha())
                except (actualizar.NoSePuede, TypeError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                return self._json({"ok": False, "error": "no sé hacer eso"}, 400)
            if u.path == "/api/plano/imagen":
                # el creador de planos manda el dibujo ya hecho (y la luz de cada habitación) como PNG
                import base64
                import re as _re

                nombre = str(datos.get("nombre", ""))
                if not _re.fullmatch(r"[a-z0-9_-]{1,60}", nombre):
                    return self._json({"ok": False, "error": "nombre de imagen no válido"}, 400)
                try:
                    png = base64.b64decode(str(datos.get("png", "")), validate=True)
                except ValueError:
                    return self._json({"ok": False, "error": "imagen rota"}, 400)
                if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                    return self._json({"ok": False, "error": "solo PNG"}, 400)
                carpeta = config.DATOS / "local" / "planos"
                carpeta.mkdir(parents=True, exist_ok=True)
                (carpeta / f"{nombre}.png").write_bytes(png)
                return self._json({"ok": True, "url": f"/local/planos/{nombre}.png?v={int(time.time())}"})
            if u.path == "/api/panel/guardar":
                try:
                    n = guardar_panel(datos.get("panel"))
                    casa.log("PANEL · guardado desde el editor")
                    return self._json({"ok": True, "copias": n})
                except (ValueError, TypeError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/panel/deshacer":
                try:
                    n = deshacer_panel()
                    casa.log("PANEL · deshecho el último guardado del editor")
                    return self._json({"ok": True, "copias": n})
                except (ValueError, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/panel/titulo":
                # cambiar o quitar (vacío) el título de una tarjeta; se guarda en datos/panel.json, el original no se toca
                try:
                    vista, antes = int(datos["vista"]), str(datos["antes"])
                    nuevo = " ".join(str(datos.get("titulo", "")).split())[:80]
                    panel = _panel()
                    cambiadas = 0

                    def recorrer(c):
                        nonlocal cambiadas
                        if isinstance(c, dict):
                            for k in ("title", "name"):
                                if c.get("type") and c.get(k) == antes:
                                    if nuevo:
                                        c[k] = nuevo
                                    else:
                                        c.pop(k)
                                    cambiadas += 1
                                    break
                            for k in ("cards", "sections"):
                                for x in c.get(k) or []:
                                    recorrer(x)

                    for x in panel["views"][vista].get("cards") or []:
                        recorrer(x)
                    for x in panel["views"][vista].get("sections") or []:
                        recorrer(x)
                    if not cambiadas:
                        return self._json({"ok": False, "error": "no encuentro esa tarjeta"}, 404)
                    fichero = config.DATOS / "panel.json"
                    tmp = fichero.with_suffix(".tmp")
                    tmp.write_text(json.dumps(panel, ensure_ascii=False, indent=1), encoding="utf-8")
                    tmp.replace(fichero)
                    casa.log(f"PANEL · título «{antes}» → «{nuevo or '(sin título)'}»")
                    return self._json({"ok": True})
                except (KeyError, ValueError, IndexError, TypeError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/entidad/ajustar":
                try:
                    eid = str(datos["id"])
                    if "nombre" in datos:
                        casa.renombrar(eid, str(datos.get("nombre") or ""))
                    casa.ajustar(eid, icono=datos.get("icono"), oculta=datos.get("oculta"),
                                 unidad=datos.get("unidad"), clase=datos.get("clase"))
                    return self._json({"ok": True})
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/dispositivo/area":
                from . import areas

                try:
                    areas.poner(str(datos.get("id") or ""), str(datos.get("area") or ""))
                    return self._json({"ok": True})
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/areas":
                from . import areas

                try:
                    acc = str(datos.get("accion") or "")
                    if acc == "crear":
                        return self._json({"ok": True, "id": areas.crear(str(datos.get("nombre") or ""))})
                    if acc == "renombrar":
                        areas.renombrar(str(datos.get("id") or ""), str(datos.get("nombre") or ""))
                    elif acc == "borrar":
                        areas.borrar(str(datos.get("id") or ""))
                    else:
                        raise ValueError("¿crear, renombrar o borrar?")
                    return self._json({"ok": True})
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/dispositivo/nombre":
                from . import dispositivos

                dispositivos.renombrar_aparato(str(datos.get("id") or ""), str(datos.get("nombre") or ""))
                return self._json({"ok": True})
            if u.path == "/api/nombre":
                try:
                    casa.renombrar(str(datos["id"]), str(datos.get("nombre", "")))
                    return self._json({"ok": True})
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/escrita":
                from .escritas import Escritas

                try:
                    if getattr(casa, "escritas", None) is None:
                        casa.escritas = Escritas(casa)
                    r = casa.escritas.traducir(str(datos.get("frase", "")), str(datos.get("idioma") or {"pt-BR": "pt"}.get(config.leer().get("idioma") or "es", config.leer().get("idioma") or "es")))
                    casa.log(f"AUTOS · escrita: «{datos.get('frase')}» → {'entendida' if r.get('completa') else 'a medias'}")
                    return self._json(r)
                except (ValueError, RuntimeError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/a_cfg":        # texto → lo que pintan los menús
                import yaml
                try:
                    cfg = yaml.safe_load(str(datos.get("texto", "")))
                    if not isinstance(cfg, dict):
                        raise ValueError("no es una auto")
                    tr = getattr(casa.autos, "tr", None) if casa.autos else None
                    for clave in ("actions", "action", "sequence"):     # «aparato» por número → sus aparatos con nombre
                        for a in (cfg.get(clave) if isinstance(cfg.get(clave), list) else []):
                            obj = a.get("target") if isinstance(a, dict) else None
                            srv = (a.get("action") or a.get("service") or "") if isinstance(a, dict) else ""
                            if tr and isinstance(obj, dict) and obj.get("device_id") and not obj.get("area_id") and "." in srv:
                                devs = obj["device_id"] if isinstance(obj["device_id"], list) else [obj["device_id"]]
                                try:
                                    ids = [e for d in devs for e in tr.entidades_de(d, srv.split(".")[0])]
                                except Exception:  # noqa: BLE001 — si alguno no se sabe, se queda tal cual
                                    ids = []
                                if ids:
                                    viejos = obj.get("entity_id") or []
                                    obj.pop("device_id")
                                    obj["entity_id"] = (viejos if isinstance(viejos, list) else [viejos]) + ids
                    return self._json({"ok": True, "cfg": json.loads(json.dumps(cfg, default=str))})
                except (yaml.YAMLError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/a_texto":      # menús → texto
                import yaml
                return self._json({"ok": True, "texto": yaml.safe_dump(datos.get("cfg") or {}, allow_unicode=True,
                                                                       sort_keys=False)})
            if u.path == "/api/autos/guardar":
                try:
                    activa = datos.get("activa")
                    if isinstance(datos.get("cfg"), dict):
                        import yaml
                        datos["texto"] = yaml.safe_dump(datos["cfg"], allow_unicode=True, sort_keys=False)
                    rid = casa.autos.guardar_texto(datos.get("id") or None, str(datos.get("texto", "")),
                                                   None if activa is None else bool(activa))
                    return self._json({"ok": True, "id": rid})
                except (ValueError, KeyError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/estacion/enviar":
                e = getattr(casa, "estacion", None)
                if not e:
                    return self._json({"ok": False, "error": "la estación no está puesta (Ajustes → Estación y reiniciar)"}, 400)
                if not e.ultimo:
                    return self._json({"ok": False, "error": "aún no hay datos de la estación"}, 400)
                return self._json({"ok": True, "envios": e.enviar_todo(forzar=True)})
            if u.path.startswith("/api/red/"):
                from . import red_local

                r = casa.red
                que = u.path[len("/api/red/"):]
                try:
                    if que == "buscar":
                        ip = str(datos.get("ip") or "").strip()
                        if ip:
                            h = red_local.identificar(ip, {"usuario": str(datos.get("usuario") or ""), "clave": str(datos.get("clave") or "")})
                            hallados = [h] if h["familia"] else []
                            if not hallados:
                                return self._json({"ok": True, "encontrados": [], "nota": h.get("nota") or "no contesta"})
                        else:
                            hallados = red_local.buscar(espera=config.avanzado("busqueda_espera"))
                        from concurrent.futures import ThreadPoolExecutor

                        from . import onvif as _onvif

                        try:
                            con_onvif = {c["ip"] for c in _onvif.descubrir(3.0)}
                        except OSError:
                            con_onvif = set()
                        ya = {(a.get("mac") or a["ip"]) for a in (r.aparatos.values() if r else [])} | {a["ip"] for a in (r.aparatos.values() if r else [])}
                        ya |= red_local.ips_conocidas()
                        with ThreadPoolExecutor(16) as ex:
                            camaras = dict(zip([h["ip"] for h in hallados], ex.map(lambda h: red_local.es_camara(h["ip"], con_onvif, f"{h.get('nombre', '')} {h.get('modelo', '')}"), hallados)))
                        for h in hallados:
                            h["ya"] = bool(h["ip"].split(":")[0] in ya or (h.get("mac") and h["mac"] in ya))
                            h["camara"] = camaras.get(h["ip"], False)
                            h["familia_nombre"] = red_local.FAMILIAS.get(h["familia"], h["familia"])
                            h["sabe"] = h["familia"] in red_local.CLASES
                        quitados = 0
                        if not ip:          # buscando por toda la red: solo lo nuevo, y sin cámaras (van en Cámaras)
                            antes = len(hallados)
                            hallados = [h for h in hallados if not h["ya"] and not h["camara"]]
                            quitados = antes - len(hallados)
                        return self._json({"ok": True, "encontrados": hallados, "ocultos": quitados})
                    if not r:
                        return self._json({"ok": False, "error": "Activa «Aparatos con página propia», guarda y reinicia IALABHOME"}, 400)
                    if que == "anadir":
                        return self._json({"ok": True, **r.anadir(str(datos["ip"]), str(datos.get("nombre") or ""),
                                                                  str(datos.get("usuario") or ""), str(datos.get("clave") or ""))})
                    if que == "quitar":
                        r.quitar(str(datos["id"]))
                        return self._json({"ok": True})
                    if que == "aprender/empezar":
                        g = r.empezar_grabar(str(datos["ip"]), int(datos.get("puerto") or 80))
                        return self._json({"ok": True, "id": g.id, "puerto": g.puerto_local})
                    if que in ("aprender/marcar", "aprender/parar"):
                        g = r.grabadoras.get(str(datos.get("id")))
                        if not g:
                            raise ValueError("esa grabación ya no existe (duran 15 minutos)")
                        if que == "aprender/parar":
                            g.parar()
                            r.grabadoras.pop(g.id, None)
                        else:
                            paso = str(datos.get("paso"))
                            if not re.fullmatch(r"on|off|press|valor:[^\n]{1,20}|opcion:[^\n]{1,40}", paso):
                                raise ValueError("paso: on, off, press, valor:… u opcion:…")
                            g.marcar(paso)
                        return self._json({"ok": True})
                    if que in ("aprender/plantilla", "aprender/dato"):
                        g = r.grabadoras.get(str(datos.get("id")))
                        if not g:
                            raise ValueError("esa grabación ya no existe (duran 15 minutos)")
                        if que == "aprender/dato":       # dónde sale lo que se ve en la página
                            return self._json({"ok": True, "fuentes": ensenar.buscar_dato(g.respuestas(), str(datos.get("visto") or ""))})
                        a, b = [str(x) for x in datos["pasos"]]
                        cand = g.candidatas()
                        va, vb = a.split(":", 1)[1], b.split(":", 1)[1]
                        t = ensenar.plantilla_de_candidatas([g.peticion_completa(p) for p in cand.get(a, [])], va,
                                                            [g.peticion_completa(p) for p in cand.get(b, [])], vb)
                        if not t:
                            raise ValueError("no encuentro el valor en lo que mandó la página: prueba con dos valores más distintos")
                        return self._json({"ok": True, "plantilla": t})
                    if que == "aprender/leer":           # leer el dato 3 veces para ver que sale bien
                        f = dict(datos["fuente"])
                        valores = []
                        for n in range(3):
                            valores.append(red_local.leer_fuente(f))
                            if n < 2:
                                time.sleep(1.0)
                        return self._json({"ok": any(v is not None for v in valores), "valores": valores})
                    if que == "aprender/probar":
                        return self._json({"ok": True, **r.probar(dict(datos["peticion"]), datos.get("valor"))})
                    if que == "aprender/guardar":
                        return self._json({"ok": True, "id": r.guardar_boton(dict(datos))})
                    if que == "probar":
                        aid = str(datos["id"])
                        return self._json({"ok": r.leer_uno(aid)})
                    return self._json({"ok": False, "error": "no existe"}, 404)
                except (KeyError, ValueError, red_local.ErrorAparato, OSError) as exc:
                    return self._json({"ok": False, "error": str(exc) or exc.__class__.__name__}, 400)
            if u.path.startswith("/api/camaras/"):
                import base64

                from . import camaras as _cam

                k = getattr(casa, "camaras", None)
                que = u.path.rsplit("/", 1)[1]
                try:
                    if que == "probar":
                        url, usuario, clave = str(datos.get("url") or ""), str(datos.get("usuario") or ""), str(datos.get("clave") or "")
                        if not clave and k and datos.get("id"):   # probar una ya guardada sin volver a escribir la clave
                            vieja = next((c for c in k.lista if c["id"] == datos["id"]), {})
                            clave = vieja.get("clave", "")
                        jpg = _cam.foto(url, usuario, clave)
                        return self._json({"ok": True, "foto": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()})
                    if que == "buscar":         # las cámaras y grabadores ONVIF de la red que aún no están
                        from . import onvif as _onvif

                        ya = {urlparse(c["url"]).hostname for c in (k.lista if k else [])}
                        halladas = []
                        for c in _onvif.descubrir(4.0):
                            if c["ip"] in ya:
                                continue
                            c["onvif"] = c["url"]
                            try:
                                c.update(_onvif.ficha(c["onvif"]))
                                c["pide_clave"] = False
                            except _onvif.ErrorOnvif as exc:
                                c["pide_clave"] = "clave" in str(exc) or "permiso" in str(exc)
                                c["error"] = str(exc)
                            c.pop("canales", None)
                            for x in ("url", "url_foto", "url_video"):
                                if c.get(x):
                                    c[x] = _cam._sin_clave(c[x])
                            halladas.append(c)
                        return self._json({"ok": True, "camaras": halladas, "ya": len(ya)})
                    if que == "onvif":          # con usuario y clave: la foto, y guardarla si se pide
                        from . import onvif as _onvif

                        usuario, clave = str(datos.get("usuario") or ""), str(datos.get("clave") or "")
                        try:
                            f = _onvif.ficha(str(datos["onvif"]), usuario, clave)
                        except _onvif.ErrorOnvif as exc:
                            return self._json({"ok": False, "error": str(exc)}, 400)
                        if not f["url"]:
                            return self._json({"ok": False, "error": "la cámara no da dirección de foto ni de vídeo"}, 400)
                        jpg = _cam.foto(f["url"], usuario, clave)
                        cid = None
                        if datos.get("guardar"):      # la dirección (puede llevar la clave dentro) no sale de aquí
                            if not k:
                                return self._json({"ok": False, "error": "activa Cámaras en Ajustes y reinicia IALABHOME"}, 400)
                            cid = k.guardar({"nombre": str(datos.get("nombre") or "").strip(), "url": f["url"],
                                             "usuario": usuario, "clave": clave})
                        return self._json({"ok": True, "id": cid, "url": _cam._sin_clave(f["url"]), "marca": f["marca"],
                                           "modelo": f["modelo"], "ptz": f["ptz"], "dia_noche": f["dia_noche"],
                                           "foto": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()})
                    if not k:
                        return self._json({"ok": False, "error": "activa Cámaras en Ajustes y reinicia IALABHOME"}, 400)
                    if que == "guardar":
                        return self._json({"ok": True, "id": k.guardar(datos)})
                    if que == "borrar":
                        return self._json({"ok": k.borrar(str(datos.get("id") or ""))})
                except _cam.ErrorCamara as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
                return self._json({"ok": False, "error": "no existe"}, 404)
            if u.path.startswith("/api/broadlink/"):
                b = casa.broadlink
                if not b:
                    return self._json({"ok": False, "error": "Broadlink no está puesto en Ajustes"}, 400)
                try:
                    que = u.path.rsplit("/", 1)[1]
                    if que == "buscar":
                        b.mandos.buscar()
                        return self._json({"ok": True, "mandos": b.mandos.lista()})
                    if que == "aprender":
                        return self._json({"ok": True, "id": b.empezar_aprender(str(datos["mac"]), bool(datos.get("rf")))})
                    if que == "cancelar":
                        t = b.aprendiendo.get(str(datos.get("id")))
                        if t:
                            t["parar"].set()
                        return self._json({"ok": True})
                    if que == "probar":
                        b.probar(str(datos["mac"]), str(datos["codigo"]))
                        return self._json({"ok": True})
                    if que == "guardar":
                        return self._json({"ok": True, "id": b.guardar_aparato(dict(datos))})
                    if que == "borrar":
                        b.borrar_aparato(str(datos["id"]))
                        return self._json({"ok": True})
                    return self._json({"ok": False, "error": "no existe"}, 404)
                except (KeyError, ValueError, RuntimeError, TimeoutError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path.startswith("/api/grabadora/"):
                from .grabadora import Grabadora

                if casa.grabadora is None:
                    casa.grabadora = Grabadora(casa)
                g, que = casa.grabadora, u.path.rsplit("/", 1)[1]
                if que == "empezar":
                    return self._json({"ok": True, **g.empezar()})
                if que == "cancelar":
                    g.cancelar()
                    return self._json({"ok": True})
                if que == "guardar":
                    if not g.grabando:
                        return self._json({"ok": False, "error": "no se está grabando"}, 400)
                    try:
                        sid = g.guardar(casa.autos, str(datos.get("nombre") or "").strip(), bool(datos.get("esperas")))
                        return self._json({"ok": True, "id": sid})
                    except ValueError as exc:
                        return self._json({"ok": False, "error": str(exc)}, 400)
                return self._json({"ok": False, "error": "no existe"}, 404)
            if u.path == "/api/scripts/guardar":
                try:
                    if isinstance(datos.get("cfg"), dict):
                        import yaml
                        datos["texto"] = yaml.safe_dump(datos["cfg"], allow_unicode=True, sort_keys=False)
                    sid = casa.autos.guardar_script(datos.get("id") or None, str(datos.get("texto", "")))
                    return self._json({"ok": True, "id": sid})
                except (ValueError, KeyError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/scripts/borrar":
                try:
                    casa.autos.borrar_script(str(datos["id"]))
                    return self._json({"ok": True})
                except KeyError:
                    return self._json({"ok": False, "error": "no existe"}, 404)
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/arreglar":
                try:
                    casa.autos.arreglar(str(datos["id"]), str(datos["cambiar"]), str(datos["por"]))
                    return self._json({"ok": True})
                except (KeyError, ValueError) as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/borrar":
                try:
                    casa.autos.borrar(str(datos["id"]))
                    return self._json({"ok": True})
                except KeyError:
                    return self._json({"ok": False, "error": "no existe"}, 404)
            if u.path == "/api/solar/tarjetas":
                from . import energia as _energia

                try:
                    return self._json({"ok": True, "tarjetas": _energia.guardar_tarjetas_de_solar(datos.get("tarjetas"))})
                except ValueError as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/autos/activar":
                try:
                    rid, si = str(datos["id"]), bool(datos["activa"])
                    casa.autos.activar(rid, si)
                    return self._json({"ok": True})
                except Exception as exc:
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path.startswith("/api/voz/satelite") and satelite is not None:
                return satelite.manda(self, casa, u.path, datos)
            if u.path == "/api/orden":              # «enciende la luz del salón», escrito o dictado en la app
                from . import orden_escrita
                try:
                    return self._json(orden_escrita.hacer(casa, str(datos.get("frase", "")), str(datos.get("elegido") or "")))
                except Exception as exc:  # noqa: BLE001
                    return self._json({"ok": False, "error": str(exc)}, 400)
            if u.path == "/api/servicio":
                try:
                    from .motor import causa

                    with causa("la pantalla"):
                        via = casa.servicio(str(datos["dominio"]), str(datos["servicio"]), dict(datos.get("datos") or {}))
                    return self._json({"ok": True, "via": via})
                except Exception as exc:
                    casa.log(f"ORDEN · fallo en servicio {datos.get('dominio')}.{datos.get('servicio')}: {exc}")
                    return self._json({"ok": False, "error": str(exc)}, 500)
            self.send_error(404)

        def _eventos(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = casa.oyente()
            try:
                self.wfile.write(b"retry: 2000\n\n")
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                        linea = "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
                    except queue.Empty:
                        linea = ": sigo\n\n"
                    self.wfile.write(linea.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                casa.soltar(q)
                self.close_connection = True

    srv = ThreadingHTTPServer((host, puerto), Manejador)
    srv.daemon_threads = True
    return srv


def arrancar_en_hilo(srv: ThreadingHTTPServer) -> threading.Thread:
    h = threading.Thread(target=srv.serve_forever, name="web", daemon=True)
    h.start()
    return h
