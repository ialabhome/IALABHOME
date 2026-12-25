"""Integración Alexa de IALABHOME: tu propia skill de Alexa (Smart Home) habla con IALABHOME.

Es el mismo camino que usaba Home Assistant con «alexa: smart_home», sin pagar a nadie:
  Echo → Amazon → tu skill (función Lambda en AWS) → https://tu-casa/api/alexa/smart_home → IALABHOME.

- Los aparatos llevan el mismo identificador que en Home Assistant (entity_id con «#» en vez de «.»), así que
  los que ya tienes en la app de Alexa siguen funcionando sin volver a descubrir.
- La vinculación de la cuenta (OAuth) la hace IALABHOME: /auth/authorize y /auth/token, como Home Assistant.
  El permiso que Amazon ya tenía del Home Assistant se trae de la instalación anterior, así no hay que volver a vincular.
- Los permisos se guardan resumidos (sha256) en datos/alexa_skill.json, nunca tal cual.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlparse

from .config import DATOS

FICHERO = DATOS / "alexa_skill.json"
DURA_ACCESO = 1800
DURA_CODIGO = 600
AMAZON = {"pitangui.amazon.com", "layla.amazon.com", "alexa.amazon.co.jp"}
DOMINIOS = ("light", "switch", "fan", "cover", "climate", "script", "scene", "input_boolean", "sensor", "binary_sensor", "lock")


def _h(texto: str) -> str:
    return hashlib.sha256(texto.encode()).hexdigest()


def endpoint_id(eid: str) -> str:
    return eid.replace(".", "#")


def entidad(endpoint: str) -> str:
    return endpoint.replace("#", ".", 1)


class ErrorAlexa(Exception):
    def __init__(self, tipo: str, mensaje: str) -> None:
        super().__init__(mensaje)
        self.tipo = tipo


class AlexaSkill:
    def __init__(self, casa, fichero: Path = FICHERO) -> None:
        self.casa, self.fichero = casa, fichero
        self._cerrojo = threading.Lock()
        d = self._leer()
        self.refrescos: dict[str, str] = d.get("refrescos", {})        # sha256(refresh) -> client_id
        self.accesos: dict[str, float] = d.get("accesos", {})          # sha256(access) -> caduca
        self.codigos: dict[str, list] = {}                              # sha256(code) -> [client_id, caduca]
        self.ultima: dict = d.get("ultima", {})

    # ---------- guardar
    def _leer(self) -> dict:
        try:
            d = json.loads(self.fichero.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _guardar(self) -> None:
        ahora = time.time()
        self.accesos = {k: v for k, v in self.accesos.items() if v > ahora}
        self.fichero.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps({"refrescos": self.refrescos, "accesos": self.accesos, "ultima": self.ultima}, indent=1),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.fichero)

    def importar_refresco(self, token: str, client_id: str) -> None:
        """El permiso que Amazon ya tenía (del Home Assistant): sigue valiendo sin volver a vincular."""
        with self._cerrojo:
            self.refrescos[_h(token)] = client_id
            self._guardar()

    # ---------- OAuth (como Home Assistant)
    @staticmethod
    def redireccion_valida(client_id: str, redirect_uri: str) -> bool:
        c, r = urlparse(client_id or ""), urlparse(redirect_uri or "")
        return c.scheme == "https" and c.hostname in AMAZON and r.scheme == "https" and r.hostname in AMAZON

    def dar_codigo(self, client_id: str, redirect_uri: str, state: str) -> str:
        if not self.redireccion_valida(client_id, redirect_uri):
            raise ErrorAlexa("INVALID_REQUEST", "solo Amazon puede vincular")
        codigo = secrets.token_hex(20)
        with self._cerrojo:
            self.codigos[_h(codigo)] = [client_id, time.time() + DURA_CODIGO]
        self.casa.log("ALEXA · vinculación de la skill aceptada")
        sep = "&" if "?" in redirect_uri else "?"
        return redirect_uri + sep + urlencode({"code": codigo, "state": state})

    def token(self, form: dict) -> tuple[int, dict]:
        """POST /auth/token. Devuelve (código HTTP, JSON)."""
        tipo = form.get("grant_type", "")
        client_id = form.get("client_id", "")
        with self._cerrojo:
            if tipo == "authorization_code":
                c = self.codigos.pop(_h(form.get("code", "")), None)
                if not c or c[1] < time.time() or (client_id and client_id != c[0]):
                    return 400, {"error": "invalid_grant"}
                refresco = secrets.token_hex(40)
                self.refrescos[_h(refresco)] = c[0]
                acceso = self._nuevo_acceso()
                self._guardar()
                return 200, {"access_token": acceso, "token_type": "Bearer", "expires_in": DURA_ACCESO, "refresh_token": refresco}
            if tipo == "refresh_token":
                due = self.refrescos.get(_h(form.get("refresh_token", "")))
                if not due or (client_id and client_id != due):
                    self.casa.log("ALEXA · Amazon pidió permiso con un token que no conozco")
                    return 400, {"error": "invalid_grant"}
                acceso = self._nuevo_acceso()
                self._guardar()
                return 200, {"access_token": acceso, "token_type": "Bearer", "expires_in": DURA_ACCESO}
        return 400, {"error": "unsupported_grant_type"}

    def _nuevo_acceso(self) -> str:
        a = secrets.token_hex(32)
        self.accesos[_h(a)] = time.time() + DURA_ACCESO
        return a

    def acceso_valido(self, token: str) -> bool:
        return bool(token) and self.accesos.get(_h(token), 0) > time.time()

    # ---------- qué se enseña
    def _vista(self, eid: str) -> dict:
        return self.casa.vista(eid)

    def expuestos(self) -> list[str]:
        sal = []
        for eid in sorted(self.casa.estados):
            dom = eid.split(".", 1)[0]
            if dom not in DOMINIOS:
                continue
            v = self._vista(eid)
            a = v["attrs"] or {}
            if v["fuente"] in ("copia", "guardado", "nada"):
                continue
            if dom == "sensor" and a.get("device_class") != "temperature":
                continue
            if dom == "binary_sensor" and a.get("device_class") not in ("door", "window", "opening", "garage_door", "motion", "occupancy", "presence"):
                continue
            sal.append(eid)
        return sal

    def _capacidades(self, eid: str) -> tuple[list[str], list[dict]]:
        dom = eid.split(".", 1)[0]
        a = self._vista(eid)["attrs"] or {}
        dc = a.get("device_class")

        def cap(interfaz, props=None, **extra):
            c = {"type": "AlexaInterface", "interface": interfaz, "version": "3"}
            if props is not None:
                c["properties"] = {"supported": [{"name": p} for p in props], "proactivelyReported": False, "retrievable": True}
            c.update(extra)
            return c

        caps = [cap("Alexa"), cap("Alexa.EndpointHealth", ["connectivity"])]
        if dom == "light":
            return ["LIGHT"], caps + [cap("Alexa.PowerController", ["powerState"])]
        if dom in ("switch", "input_boolean"):
            return ["SMARTPLUG" if dc == "outlet" else "SWITCH"], caps + [cap("Alexa.PowerController", ["powerState"])]
        if dom == "fan":
            return ["FAN"], caps + [cap("Alexa.PowerController", ["powerState"])]
        if dom == "lock":
            return ["SMARTLOCK"], caps + [cap("Alexa.LockController", ["lockState"])]
        if dom in ("script", "scene"):
            return ["SCENE_TRIGGER" if dom == "scene" else "ACTIVITY_TRIGGER"], [
                cap("Alexa"), cap("Alexa.SceneController", supportsDeactivation=False)]
        if dom == "cover":
            cat = "GARAGE_DOOR" if dc == "garage" else "INTERIOR_BLIND"
            if a.get("current_position") is not None:
                c = cap("Alexa.RangeController", ["rangeValue"], instance="cover.position")
                c["capabilityResources"] = {"friendlyNames": [{"@type": "asset", "value": {"assetId": "Alexa.Setting.Opening"}}]}
                c["configuration"] = {"supportedRange": {"minimumValue": 0, "maximumValue": 100, "precision": 1},
                                      "unitOfMeasure": "Alexa.Unit.Percent"}
                c["semantics"] = {
                    "actionMappings": [
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Close"], "directive": {"name": "SetRangeValue", "payload": {"rangeValue": 0}}},
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Open"], "directive": {"name": "SetRangeValue", "payload": {"rangeValue": 100}}},
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Lower"], "directive": {"name": "AdjustRangeValue", "payload": {"rangeValueDelta": -15, "rangeValueDeltaDefault": False}}},
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Raise"], "directive": {"name": "AdjustRangeValue", "payload": {"rangeValueDelta": 15, "rangeValueDeltaDefault": False}}}],
                    "stateMappings": [
                        {"@type": "StatesToValue", "states": ["Alexa.States.Closed"], "value": 0},
                        {"@type": "StatesToRange", "states": ["Alexa.States.Open"], "range": {"minimumValue": 1, "maximumValue": 100}}]}
            else:
                c = cap("Alexa.ModeController", ["mode"], instance="cover.position")
                c["capabilityResources"] = {"friendlyNames": [{"@type": "asset", "value": {"assetId": "Alexa.Setting.Opening"}}]}
                c["configuration"] = {"ordered": False, "supportedModes": [
                    {"value": "position.open", "modeResources": {"friendlyNames": [{"@type": "asset", "value": {"assetId": "Alexa.Value.Open"}}]}},
                    {"value": "position.closed", "modeResources": {"friendlyNames": [{"@type": "asset", "value": {"assetId": "Alexa.Value.Close"}}]}}]}
                c["semantics"] = {
                    "actionMappings": [
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Close", "Alexa.Actions.Lower"], "directive": {"name": "SetMode", "payload": {"mode": "position.closed"}}},
                        {"@type": "ActionsToDirective", "actions": ["Alexa.Actions.Open", "Alexa.Actions.Raise"], "directive": {"name": "SetMode", "payload": {"mode": "position.open"}}}],
                    "stateMappings": [
                        {"@type": "StatesToValue", "states": ["Alexa.States.Closed"], "value": "position.closed"},
                        {"@type": "StatesToValue", "states": ["Alexa.States.Open"], "value": "position.open"}]}
            return [cat], caps + [c]
        if dom == "climate":
            modos = [m for m in (a.get("hvac_modes") or []) if m in _MODO_A_ALEXA]
            t = cap("Alexa.ThermostatController", ["targetSetpoint", "thermostatMode"])
            t["configuration"] = {"supportedModes": sorted({_MODO_A_ALEXA[m] for m in modos} or {"COOL", "HEAT", "AUTO", "OFF"}),
                                  "supportsScheduling": False}
            return ["THERMOSTAT", "TEMPERATURE_SENSOR"], caps + [t, cap("Alexa.TemperatureSensor", ["temperature"]),
                                                                  cap("Alexa.PowerController", ["powerState"])]
        if dom == "sensor":
            return ["TEMPERATURE_SENSOR"], caps + [cap("Alexa.TemperatureSensor", ["temperature"])]
        if dom == "binary_sensor":
            if dc in ("motion", "occupancy", "presence"):
                return ["MOTION_SENSOR"], caps + [cap("Alexa.MotionSensor", ["detectionState"])]
            return ["CONTACT_SENSOR"], caps + [cap("Alexa.ContactSensor", ["detectionState"])]
        return ["OTHER"], caps

    def descubrir(self) -> list[dict]:
        sal = []
        for eid in self.expuestos():
            cats, caps = self._capacidades(eid)
            nombre = str(self._vista(eid)["nombre"])[:128]
            sal.append({"endpointId": endpoint_id(eid), "friendlyName": nombre, "description": f"{nombre} por IALABHOME"[:128],
                        "manufacturerName": "IALABHOME", "displayCategories": cats, "cookie": {}, "capabilities": caps})
        return sal

    # ---------- estado para Alexa
    def propiedades(self, eid: str) -> list[dict]:
        v = self._vista(eid)
        st, a = str(v["estado"]), v["attrs"] or {}
        dom = eid.split(".", 1)[0]
        hora = time.strftime("%Y-%m-%dT%H:%M:%S.00Z", time.gmtime())

        def p(ns, nombre, valor, instancia=None):
            d = {"namespace": ns, "name": nombre, "value": valor, "timeOfSample": hora, "uncertaintyInMilliseconds": 500}
            if instancia:
                d["instance"] = instancia
            return d

        props = [p("Alexa.EndpointHealth", "connectivity", {"value": "UNREACHABLE" if st in ("unavailable", "None") else "OK"})]
        if dom in ("light", "switch", "input_boolean", "fan"):
            props.append(p("Alexa.PowerController", "powerState", "ON" if st == "on" else "OFF"))
        elif dom == "lock":
            props.append(p("Alexa.LockController", "lockState", "LOCKED" if st == "locked" else "UNLOCKED"))
        elif dom == "cover":
            if a.get("current_position") is not None:
                props.append(p("Alexa.RangeController", "rangeValue", int(float(a["current_position"])), "cover.position"))
            else:
                props.append(p("Alexa.ModeController", "mode", "position.closed" if st == "closed" else "position.open", "cover.position"))
        elif dom == "climate":
            props.append(p("Alexa.ThermostatController", "thermostatMode", _MODO_A_ALEXA.get(st, "OFF" if st == "off" else "AUTO")))
            if a.get("temperature") is not None:
                props.append(p("Alexa.ThermostatController", "targetSetpoint", {"value": float(a["temperature"]), "scale": "CELSIUS"}))
            if a.get("current_temperature") is not None:
                props.append(p("Alexa.TemperatureSensor", "temperature", {"value": float(a["current_temperature"]), "scale": "CELSIUS"}))
            props.append(p("Alexa.PowerController", "powerState", "OFF" if st in ("off", "unavailable") else "ON"))
        elif dom == "sensor":
            try:
                props.append(p("Alexa.TemperatureSensor", "temperature", {"value": float(st), "scale": "CELSIUS"}))
            except ValueError:
                pass
        elif dom == "binary_sensor":
            ns = "Alexa.MotionSensor" if a.get("device_class") in ("motion", "occupancy", "presence") else "Alexa.ContactSensor"
            props.append(p(ns, "detectionState", "DETECTED" if st == "on" else "NOT_DETECTED"))
        return props

    # ---------- órdenes
    def _mandar(self, dominio: str, servicio: str, eid: str, **datos) -> None:
        self.casa.servicio(dominio, servicio, {"entity_id": eid, **datos})

    def _hacer(self, ns: str, nombre: str, eid: str, carga: dict) -> str:
        """Hace la orden. Devuelve el texto para el registro."""
        dom = eid.split(".", 1)[0]
        v = self._vista(eid)
        a = v["attrs"] or {}
        if ns == "Alexa.PowerController":
            on = nombre == "TurnOn"
            if dom == "climate" and on:
                self._mandar("climate", "turn_on", eid)
            else:
                self._mandar(dom if dom != "input_boolean" else "input_boolean", "turn_on" if on else "turn_off", eid)
            return "encender" if on else "apagar"
        if ns == "Alexa.SceneController" and nombre == "Activate":
            if dom == "script" and getattr(self.casa, "autos", None):
                threading.Thread(target=self.casa.autos._servicio,
                                 args=({"servicio": "script.turn_on", "entity_id": [eid]}, threading.Event(), "alexa"), daemon=True).start()
            else:
                self._mandar(dom, "turn_on", eid)
            return "lanzar"
        if ns == "Alexa.RangeController" and dom == "cover":
            if nombre == "SetRangeValue":
                pos = int(float(carga.get("rangeValue", 0)))
            else:
                pos = int(float(a.get("current_position") or 0)) + int(float(carga.get("rangeValueDelta", 0)))
            pos = max(0, min(100, pos))
            if pos == 0:
                self._mandar("cover", "close_cover", eid)
            elif pos == 100:
                self._mandar("cover", "open_cover", eid)
            else:
                self._mandar("cover", "set_cover_position", eid, position=pos)
            return f"poner al {pos} %"
        if ns == "Alexa.ModeController" and dom == "cover":
            abrir = carga.get("mode") == "position.open"
            self._mandar("cover", "open_cover" if abrir else "close_cover", eid)
            return "abrir" if abrir else "cerrar"
        if ns == "Alexa.LockController":
            self._mandar("lock", "lock" if nombre == "Lock" else "unlock", eid)
            return "cerrar" if nombre == "Lock" else "abrir"
        if ns == "Alexa.ThermostatController" and dom == "climate":
            if nombre == "SetTargetTemperature":
                t = float((carga.get("targetSetpoint") or {}).get("value"))
                self._mandar("climate", "set_temperature", eid, temperature=t)
                return f"poner a {t:g} °C"
            if nombre == "AdjustTargetTemperature":
                t = float(a.get("temperature") or 24) + float((carga.get("targetSetpointDelta") or {}).get("value", 0))
                self._mandar("climate", "set_temperature", eid, temperature=t)
                return f"poner a {t:g} °C"
            if nombre == "SetThermostatMode":
                m = carga.get("thermostatMode") or {}
                modo = _ALEXA_A_MODO.get(m.get("value"), None) or _ALEXA_A_MODO.get(m.get("customName"), None)
                if not modo:
                    raise ErrorAlexa("UNSUPPORTED_THERMOSTAT_MODE", "ese modo no lo tiene")
                self._mandar("climate", "set_hvac_mode", eid, hvac_mode=modo)
                return f"modo {modo}"
        raise ErrorAlexa("INVALID_DIRECTIVE", f"no sé hacer {ns}.{nombre}")

    # ---------- la puerta de la skill
    def atender(self, evento: dict, bearer: str) -> dict:
        d = evento.get("directive") or {}
        cab = d.get("header") or {}
        ns, nombre = cab.get("namespace", ""), cab.get("name", "")
        ep = d.get("endpoint") or {}
        token = bearer or ((ep.get("scope") or {}).get("token")) or (((d.get("payload") or {}).get("scope") or {}).get("token")) \
            or (((d.get("payload") or {}).get("grantee") or {}).get("token"))
        self.ultima = {"hora": time.time(), "orden": f"{ns}.{nombre}"}
        if ns == "Alexa.Authorization" and nombre == "AcceptGrant":
            return self._evento("Alexa.Authorization", "AcceptGrant.Response", cab, None, {})
        if not self.acceso_valido(token):
            self.casa.log(f"ALEXA · orden {ns}.{nombre} sin permiso válido")
            return self._error(cab, ep, "INVALID_AUTHORIZATION_CREDENTIAL", "permiso caducado o desconocido")
        if ns == "Alexa.Discovery" and nombre == "Discover":
            aparatos = self.descubrir()
            self.casa.log(f"ALEXA · Alexa descubre: {len(aparatos)} aparatos")
            self.ultima["aparatos"] = len(aparatos)
            self._guardar_ultima()
            return {"event": {"header": {"namespace": "Alexa.Discovery", "name": "Discover.Response", "payloadVersion": "3",
                                         "messageId": str(uuid.uuid4())}, "payload": {"endpoints": aparatos}}}
        eid = entidad(ep.get("endpointId", ""))
        if eid not in self.casa.estados:
            return self._error(cab, ep, "NO_SUCH_ENDPOINT", "ese aparato ya no está en IALABHOME")
        if nombre == "ReportState":
            return self._evento("Alexa", "StateReport", cab, ep, {}, self.propiedades(eid))
        if str(self._vista(eid)["estado"]) == "unavailable":
            return self._error(cab, ep, "ENDPOINT_UNREACHABLE", "el aparato no responde")
        try:
            que = self._hacer(ns, nombre, eid, d.get("payload") or {})
        except ErrorAlexa as exc:
            return self._error(cab, ep, exc.tipo, str(exc))
        except Exception as exc:  # noqa: BLE001 - Alexa recibe el fallo, IALABHOME sigue
            self.casa.log(f"ALEXA · no pude con {self._vista(eid)['nombre']}: {exc}")
            return self._error(cab, ep, "ENDPOINT_UNREACHABLE", str(exc))
        self.casa.log(f"ALEXA · {self._vista(eid)['nombre']}: {que} (por voz)")
        self._guardar_ultima()
        if ns == "Alexa.SceneController":
            return self._evento("Alexa.SceneController", "ActivationStarted", cab, ep,
                                {"cause": {"type": "VOICE_INTERACTION"}, "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.00Z", time.gmtime())})
        return self._evento("Alexa", "Response", cab, ep, {}, self.propiedades(eid))

    def _guardar_ultima(self) -> None:
        with self._cerrojo:
            self._guardar()

    @staticmethod
    def _evento(ns, nombre, cab, ep, carga, props=None) -> dict:
        h = {"namespace": ns, "name": nombre, "payloadVersion": "3", "messageId": str(uuid.uuid4())}
        if cab.get("correlationToken"):
            h["correlationToken"] = cab["correlationToken"]
        e = {"header": h, "payload": carga}
        if ep:
            e["endpoint"] = {"endpointId": ep.get("endpointId"), **({"scope": ep["scope"]} if ep.get("scope") else {})}
        sal = {"event": e}
        if props is not None:
            sal["context"] = {"properties": props}
        return sal

    def _error(self, cab, ep, tipo, mensaje) -> dict:
        return self._evento("Alexa", "ErrorResponse", cab, ep, {"type": tipo, "message": mensaje})

    def estado(self) -> dict:
        return {"vinculada": bool(self.refrescos), "ultima": self.ultima, "aparatos": len(self.expuestos())}


_MODO_A_ALEXA = {"cool": "COOL", "heat": "HEAT", "auto": "AUTO", "heat_cool": "AUTO", "off": "OFF", "dry": "CUSTOM", "fan_only": "CUSTOM"}
_ALEXA_A_MODO = {"COOL": "cool", "HEAT": "heat", "AUTO": "auto", "OFF": "off", "ECO": "auto",
                 "DEHUMIDIFY": "dry", "FAN": "fan_only"}
