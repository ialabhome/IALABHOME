"""La API de Home Assistant que usan los de fuera (AppDaemon y su HADashboard), servida por IALABHOME.

Solo lo que AppDaemon 4.5 necesita para funcionar como en la instalación anterior:
  websocket /api/websocket: auth, subscribe_events (state_changed), get_states, get_config,
  get_services, call_service, fire_event, ping.
  REST: GET /api/states, GET /api/states/<entidad>, GET /api/config, GET /api/.

Escucha en 127.0.0.1 (AppDaemon vive en el mismo PC). Pide un token propio (datos: secreto
«ha_api_token»), que es el que lleva el appdaemon.yaml.
"""
from __future__ import annotations

import asyncio
import hmac
import itertools
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from http import HTTPStatus

from . import config

VERSION_HA = "2026.12.0"


def _iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts or time.time(), timezone.utc).isoformat()


def estado_ha(eid: str, e: dict | None, nombre: str | None = None) -> dict:
    """Un estado de IALABHOME con la forma de Home Assistant (nombre: el que él ha puesto en la pantalla)."""
    e = e or {}
    cuando = _iso(e.get("ts") or None)
    estado = e.get("state")
    return {"entity_id": eid, "state": "unknown" if estado is None else str(estado),
            "attributes": {**(e.get("attributes") or {}), **({"friendly_name": nombre} if nombre else {})}, "last_changed": cuando, "last_reported": cuando,
            "last_updated": cuando, "context": {"id": uuid.uuid4().hex[:26].upper(), "parent_id": None, "user_id": None}}


class ApiHA:
    def __init__(self, casa, token: str, lat: float | None = None, lon: float | None = None,
                 host: str = "127.0.0.1", puerto: int = 8125) -> None:
        self.casa, self.token, self.host, self.puerto = casa, token, host, puerto
        self.lat, self.lon = lat or 0.0, lon or 0.0
        self._conectados: list[dict] = []   # {conexion, subs}
        self._bucle: asyncio.AbstractEventLoop | None = None
        self._ultimos: dict[str, dict] = {}

    # --- lo que contesta
    def config(self) -> dict:
        return {"latitude": self.lat, "longitude": self.lon, "elevation": 0, "time_zone": config.zona(),
                "unit_system": {"length": "km", "mass": "g", "temperature": "°C", "volume": "L", "pressure": "Pa",
                                "wind_speed": "km/h", "accumulated_precipitation": "mm"},
                "location_name": "Casa", "version": VERSION_HA, "state": "RUNNING", "safe_mode": False,
                "components": sorted({eid.split(".", 1)[0] for eid in self.casa.estados}),
                "config_dir": "/config", "allowlist_external_dirs": [], "allowlist_external_urls": [],
                "whitelist_external_dirs": [], "currency": "EUR", "country": "ES", "language": "es",
                "internal_url": None, "external_url": None, "recovery_mode": False, "config_source": "storage"}

    def estados(self) -> list[dict]:
        return [estado_ha(eid, e, self.casa.renombres.get(eid)) for eid, e in list(self.casa.estados.items())]

    def servicios(self) -> dict:
        dominios = {eid.split(".", 1)[0] for eid in self.casa.estados}
        base = ["turn_on", "turn_off", "toggle"]
        extra = {"cover": ["open_cover", "close_cover", "stop_cover", "set_cover_position", "toggle"],
                 "climate": ["set_temperature", "set_hvac_mode", "set_fan_mode", "turn_on", "turn_off"],
                 "input_number": ["set_value"], "number": ["set_value"], "select": ["select_option"],
                 "input_select": ["select_option"], "button": ["press"], "input_button": ["press"],
                 "script": ["turn_on", "turn_off", "toggle"], "scene": ["turn_on"],
                 "media_player": ["volume_set", "media_play", "media_pause", "turn_on", "turn_off"]}
        res = {d: {s: {"name": s, "description": "", "fields": {}} for s in extra.get(d, base)} for d in dominios}
        for nombre in self.casa.servicios_propios:
            d, _, s = nombre.partition(".")
            res.setdefault(d, {})[s] = {"name": s, "description": "", "fields": {}}
        return res

    def llamar(self, dominio: str, servicio: str, datos: dict, objetivo: dict | None) -> None:
        cuerpo = dict(datos or {})
        ids = (objetivo or {}).get("entity_id") or cuerpo.get("entity_id")
        if ids:
            cuerpo["entity_id"] = ids
        if dominio == "homeassistant":  # homeassistant.turn_on/off/toggle sobre cualquier dominio
            for eid in ([ids] if isinstance(ids, str) else list(ids or [])):
                self.casa.servicio(eid.split(".", 1)[0], servicio, {**cuerpo, "entity_id": eid})
            return
        self.casa.servicio(dominio, servicio, cuerpo)

    def _vale(self, clave: str) -> bool:
        """La clave propia de AppDaemon o uno de los tokens de Ajustes (apps que hablan como Home Assistant)."""
        if self.token and hmac.compare_digest(clave, self.token):
            return True
        from . import acceso
        return acceso.valida_token(clave)

    # --- lo que piden las apps de panel (panel, habitaciones, aparatos, entidades e integraciones)
    def _registro(self, tipo: str, m: dict):
        if tipo == "lovelace/config":
            ruta = m.get("url_path")
            if ruta not in (None, "", "lovelace"):
                raise LookupError(f"No config found for {ruta}")
            from .web import _panel
            return _panel()
        if tipo in ("lovelace/dashboards/list", "lovelace/resources"):
            return []
        if tipo == "get_panels":
            return {"lovelace": {"component_name": "lovelace", "icon": None, "title": None, "config": {"mode": "storage"},
                                 "url_path": "lovelace", "require_admin": False, "config_panel_domain": None}}
        if tipo == "config/area_registry/list":
            from . import areas
            return [{"area_id": a["id"], "name": a.get("nombre") or a["id"], "aliases": [], "floor_id": None, "icon": None,
                     "labels": [], "picture": None} for a in areas.lista()]
        from . import dispositivos
        d = dispositivos.todo(self.casa)
        if tipo == "config/device_registry/list":
            return [{"id": a["id"], "name": a["nombre"], "name_by_user": None, "area_id": a.get("area_id") or None,
                     "manufacturer": a.get("marca"), "model": a.get("modelo"), "config_entries": [a.get("integracion")],
                     "identifiers": [[a.get("integracion"), a["id"]]], "disabled_by": None, "entry_type": None,
                     "via_device_id": None, "sw_version": None, "hw_version": None, "labels": []} for a in d["aparatos"]]
        if tipo == "config/entity_registry/list":
            de = {eid: a for a in d["aparatos"] for eid in a.get("ids") or []}
            return [{"entity_id": eid, "id": eid, "unique_id": eid, "device_id": de[eid]["id"] if eid in de else None,
                     "area_id": None, "name": self.casa.renombres.get(eid), "original_name": None, "icon": None,
                     "platform": de[eid].get("integracion") if eid in de else eid.split(".", 1)[0],
                     "hidden_by": None, "disabled_by": None, "entity_category": None, "labels": [],
                     "has_entity_name": False, "options": {}, "translation_key": None} for eid in list(self.casa.estados)]
        return [{"entry_id": i["id"], "domain": i["id"], "title": i.get("nombre") or i["id"], "source": "user",
                 "state": "loaded", "disabled_by": None, "supports_options": False, "supports_remove_device": False,
                 "supports_unload": False, "pref_disable_new_entities": False, "pref_disable_polling": False,
                 "reason": None, "error_reason_translation_key": None} for i in d["integraciones"]]

    # --- websocket
    async def _ws(self, conexion) -> None:
        await conexion.send(json.dumps({"type": "auth_required", "ha_version": VERSION_HA}))
        try:
            msg = json.loads(await asyncio.wait_for(conexion.recv(), 10))
        except Exception:  # noqa: BLE001
            return
        clave = str(msg.get("access_token") or "")
        if msg.get("type") != "auth" or not self._vale(clave):
            await conexion.send(json.dumps({"type": "auth_invalid", "message": "Invalid access token or password"}))
            return
        await conexion.send(json.dumps({"type": "auth_ok", "ha_version": VERSION_HA}))
        cliente = {"conexion": conexion, "subs": set()}
        self._conectados.append(cliente)
        try:
            async for crudo in conexion:
                try:
                    m = json.loads(crudo)
                except ValueError:
                    continue
                await self._mensaje(cliente, m)
        except Exception:  # noqa: BLE001  (AppDaemon se ha ido: nada que hacer)
            pass
        finally:
            self._conectados.remove(cliente)

    async def _mensaje(self, cliente: dict, m: dict) -> None:
        conexion, mid, tipo = cliente["conexion"], m.get("id"), m.get("type")

        async def ok(resultado=None) -> None:
            await conexion.send(json.dumps({"id": mid, "type": "result", "success": True, "result": resultado}))

        async def mal(codigo: str, texto: str) -> None:
            await conexion.send(json.dumps({"id": mid, "type": "result", "success": False,
                                            "error": {"code": codigo, "message": texto}}))

        if tipo == "ping":
            await conexion.send(json.dumps({"id": mid, "type": "pong"}))
        elif tipo == "subscribe_events":
            cliente["subs"].add((mid, m.get("event_type")))
            await ok()
        elif tipo == "unsubscribe_events":
            cliente["subs"] = {s for s in cliente["subs"] if s[0] != m.get("subscription")}
            await ok()
        elif tipo == "get_states":
            await ok(self.estados())
        elif tipo == "get_config":
            await ok(self.config())
        elif tipo == "get_services":
            await ok(self.servicios())
        elif tipo == "call_service":
            try:
                await asyncio.to_thread(self.llamar, m.get("domain", ""), m.get("service", ""),
                                        m.get("service_data") or {}, m.get("target"))
                await ok({"context": {"id": uuid.uuid4().hex[:26].upper(), "parent_id": None, "user_id": None}})
            except Exception as exc:  # noqa: BLE001
                await mal("home_assistant_error", str(exc))
        elif tipo in ("lovelace/config", "lovelace/dashboards/list", "lovelace/resources", "get_panels",
                      "config/area_registry/list", "config/device_registry/list", "config/entity_registry/list",
                      "config_entries/get", "config_entries/list"):
            try:
                await ok(await asyncio.to_thread(self._registro, tipo, m))
            except LookupError as exc:
                await mal("config_not_found", str(exc))
            except Exception as exc:  # noqa: BLE001
                await mal("home_assistant_error", str(exc))
        elif tipo == "fire_event":
            await ok({"context": {"id": uuid.uuid4().hex[:26].upper(), "parent_id": None, "user_id": None}})
        else:
            await mal("unknown_command", f"Unknown command: {tipo}")

    async def _avisar(self, eid: str) -> None:
        nuevo = estado_ha(eid, self.casa.estados.get(eid), self.casa.renombres.get(eid))
        viejo = self._ultimos.get(eid) or nuevo
        self._ultimos[eid] = nuevo
        evento = {"event_type": "state_changed", "data": {"entity_id": eid, "old_state": viejo, "new_state": nuevo},
                  "origin": "LOCAL", "time_fired": _iso(), "context": nuevo["context"]}
        for cliente in list(self._conectados):
            for sid, filtro in list(cliente["subs"]):
                if filtro in (None, "state_changed"):
                    try:
                        await cliente["conexion"].send(json.dumps({"id": sid, "type": "event", "event": evento}))
                    except Exception:  # noqa: BLE001
                        pass

    # --- REST (lo poco que se pide por HTTP)
    def _http(self, conexion, peticion):
        ruta = peticion.path.split("?", 1)[0]
        if ruta == "/api/websocket":
            return None
        clave = (peticion.headers.get("Authorization") or "").removeprefix("Bearer ").strip()
        if not self._vale(clave):
            return conexion.respond(HTTPStatus.UNAUTHORIZED, "401: Unauthorized\n")
        if ruta == "/api/":
            cuerpo = {"message": "API running."}
        elif ruta == "/api/config":
            cuerpo = self.config()
        elif ruta == "/api/states":
            cuerpo = self.estados()
        elif ruta.startswith("/api/states/"):
            eid = ruta.rsplit("/", 1)[-1]
            if eid not in self.casa.estados:
                return conexion.respond(HTTPStatus.NOT_FOUND, '{"message": "Entity not found."}')
            cuerpo = estado_ha(eid, self.casa.estados[eid], self.casa.renombres.get(eid))
        else:
            return conexion.respond(HTTPStatus.NOT_FOUND, "404: Not Found\n")
        r = conexion.respond(HTTPStatus.OK, json.dumps(cuerpo, ensure_ascii=False))
        r.headers["Content-Type"] = "application/json"
        return r

    # --- marcha
    def arrancar(self) -> None:
        threading.Thread(target=self._correr, name="api_ha", daemon=True).start()
        threading.Thread(target=self._escuchar_casa, name="api_ha_eventos", daemon=True).start()

    def _correr(self) -> None:
        from websockets.asyncio.server import serve

        async def principal() -> None:
            self._bucle = asyncio.get_running_loop()
            async with serve(self._ws, self.host, self.puerto, process_request=self._http, max_size=8 * 1024 * 1024):
                self.casa.log(f"API HA · AppDaemon puede entrar por http://{self.host}:{self.puerto}")
                await asyncio.Future()

        asyncio.run(principal())

    def _escuchar_casa(self) -> None:
        q = self.casa.oyente()
        for _ in itertools.count():
            ev = q.get()
            if ev.get("tipo") == "estado" and self._bucle and self._conectados:
                asyncio.run_coroutine_threadsafe(self._avisar(ev["id"]), self._bucle)
