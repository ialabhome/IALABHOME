"""Cliente del API móvil de eWeLink (Coolkit) — Sonoff. Portado de
`ewelink_cliente.dart`. Mucho más simple que Tuya: HMAC-SHA256 estándar, sin
librería nativa. Una instancia por cuenta.

SEGURIDAD: el control solo se llama por acción explícita del usuario (los Sonoff
pueden ser de clientes).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import string

import requests

_APPID = "R8Oq3y0eSZSYdKccHlrQzT1ACCOUT9Gv"
_APPSECRET = b"1ve5Qk9GXfUhKAn1svnKwpAlxXkMarru"
_HOSTS = {
    "cn": "https://cn-apia.coolkit.cn",
    "as": "https://as-apia.coolkit.cc",
    "us": "https://us-apia.coolkit.cc",
    "eu": "https://eu-apia.coolkit.cc",
}


class ErrorEwelink(Exception):
    pass


class ClienteEwelink:
    def __init__(self, email: str | None = None, password: str | None = None,
                 country: str = "+34", region: str = "eu"):
        self.email = email
        self.password = password
        self.country = country
        self.region = region
        self.at = ""           # access token
        self.apikey = ""       # apikey del usuario

    @property
    def _host(self) -> str:
        return _HOSTS.get(self.region, _HOSTS["eu"])

    @staticmethod
    def _nonce() -> str:
        al = string.ascii_letters + string.digits
        return "".join(secrets.choice(al) for _ in range(8))

    @staticmethod
    def _sign(body: str) -> str:
        return base64.b64encode(hmac.new(_APPSECRET, body.encode(), hashlib.sha256).digest()).decode()

    def _headers_sign(self, body: str) -> dict:
        return {"Content-Type": "application/json", "Authorization": f"Sign {self._sign(body)}",
                "X-CK-Appid": _APPID, "X-CK-Nonce": self._nonce()}

    def _headers_bearer(self) -> dict:
        return {"Content-Type": "application/json", "Authorization": f"Bearer {self.at}",
                "X-CK-Appid": _APPID, "X-CK-Nonce": self._nonce()}

    def login(self) -> None:
        if not self.email or not self.password:
            raise ErrorEwelink("Falta email o contraseña de eWeLink")
        body = json.dumps({"email": self.email, "password": self.password,
                           "countryCode": self.country}, separators=(",", ":"))
        for _ in range(2):
            r = requests.post(f"{self._host}/v2/user/login",
                             headers=self._headers_sign(body), data=body, timeout=30)
            j = r.json()
            if (j.get("error") or 0) == 0:
                data = j["data"]
                self.at = str(data.get("at") or "")
                self.apikey = str((data.get("user") or {}).get("apikey") or "")
                self.region = str(data.get("region") or self.region)
                return
            nueva = (j.get("data") or {}).get("region")
            if nueva and nueva != self.region:
                self.region = str(nueva)
                continue
            raise ErrorEwelink(f"eWeLink error {j.get('error')}: {j.get('msg', '')}")
        raise ErrorEwelink("No se pudo iniciar sesión en eWeLink")

    def dispositivos(self) -> list:
        r = requests.get(f"{self._host}/v2/device/thing?num=0",
                        headers=self._headers_bearer(), timeout=30)
        j = r.json()
        if (j.get("error") or 0) != 0:
            raise ErrorEwelink(f"eWeLink error {j.get('error')}")
        lista = (j.get("data") or {}).get("thingList") or []
        return [(e.get("itemData") or e) for e in lista]

    def controlar(self, device_id: str, params: dict) -> None:
        body = json.dumps({"type": 1, "id": device_id, "params": params}, separators=(",", ":"))
        r = requests.post(f"{self._host}/v2/device/thing/status",
                         headers=self._headers_bearer(), data=body, timeout=30)
        j = r.json()
        if (j.get("error") or 0) != 0:
            raise ErrorEwelink(f"eWeLink error {j.get('error')}")


# ------------------------------------------------------------- tiempo real
# preguntar a la nube cada 3 s daba 3-5 s entre el
# movimiento y la luz. eWeLink EMPUJA cada cambio por un WebSocket (lo mismo que usa la
# integración SonoffLAN de HA para los Zigbee del gateway): llega en < 1 s. Y mandar por
# ese mismo canal es más rápido que el POST.

import threading
import time

_DISPATCH = {"cn": "https://cn-dispa.coolkit.cn", "as": "https://as-dispa.coolkit.cc",
             "us": "https://us-dispa.coolkit.cc", "eu": "https://eu-dispa.coolkit.cc"}


class TiempoRealEwelink:
    """Conexión permanente a eWeLink. `al_cambiar(deviceid, params)` se llama en cuanto
    un aparato cambia (sensor que detecta, interruptor que se enciende…)."""

    def __init__(self, cliente: ClienteEwelink, al_cambiar, log=None):
        self.cliente = cliente
        self.al_cambiar = al_cambiar
        self.log = log or (lambda m: None)
        self._ws = None
        self._enviar_lock = threading.Lock()
        self._esperas: dict[str, tuple[threading.Event, dict]] = {}
        self._parar = threading.Event()
        self.conectado = threading.Event()
        self._hilo: threading.Thread | None = None

    def arrancar(self) -> None:
        if self._hilo and self._hilo.is_alive():
            return
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, name="ewelink-tiempo-real", daemon=True)
        self._hilo.start()

    def parar(self) -> None:
        self._parar.set()
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:  # noqa: BLE001
            pass

    def _direccion(self) -> str:
        host = _DISPATCH.get(self.cliente.region, _DISPATCH["eu"])
        j = requests.get(f"{host}/dispatch/app", timeout=15).json()
        if (j.get("error") or 0) != 0 or not j.get("domain"):
            raise ErrorEwelink(f"dispatch eWeLink: {j}")
        return f"wss://{j['domain']}:{j.get('port', 443)}/api/ws"

    def _bucle(self) -> None:
        espera = 2.0
        while not self._parar.is_set():
            try:
                self._sesion()
                espera = 2.0
            except Exception as exc:  # noqa: BLE001 - se reconecta solo
                self.log(f"eWeLink tiempo real: {exc}; reconecto en {espera:.0f} s")
            self.conectado.clear()
            if self._parar.wait(espera):
                return
            espera = min(espera * 2, 60.0)

    def _sesion(self) -> None:
        from websockets.sync.client import connect
        if not self.cliente.at:
            self.cliente.login()
        with connect(self._direccion(), open_timeout=15, close_timeout=2) as ws:
            self._ws = ws
            seq = str(int(time.time() * 1000))
            ws.send(json.dumps({"action": "userOnline", "at": self.cliente.at, "apikey": self.cliente.apikey,
                                "appid": _APPID, "nonce": ClienteEwelink._nonce(), "ts": int(time.time()),
                                "userAgent": "app", "sequence": seq, "version": 8}))
            r = json.loads(ws.recv(timeout=15))
            if (r.get("error") or 0) != 0:
                if r.get("error") in (401, 402, 406):
                    self.cliente.at = ""            # token caducado: login nuevo al reconectar
                raise ErrorEwelink(f"userOnline: {r}")
            latido = float(((r.get("config") or {}).get("hbInterval") or 90)) * 0.8
            self.conectado.set()
            self.log("eWeLink tiempo real CONECTADO")
            proximo = time.monotonic() + latido
            while not self._parar.is_set():
                try:
                    texto = ws.recv(timeout=max(0.5, proximo - time.monotonic()))
                except TimeoutError:
                    ws.send("ping")
                    proximo = time.monotonic() + latido
                    continue
                if texto == "pong":
                    continue
                try:
                    m = json.loads(texto)
                except ValueError:
                    continue
                seq = str(m.get("sequence") or "")
                if seq in self._esperas and "error" in m:
                    ev, caja = self._esperas[seq]
                    caja.update(m)
                    ev.set()
                    continue
                if m.get("action") in ("update", "sysmsg") and m.get("deviceid"):
                    params = m.get("params") or {}
                    if m.get("action") == "sysmsg":
                        params = {"online": bool(params.get("online"))}
                    try:
                        self.al_cambiar(str(m["deviceid"]), params)
                    except Exception as exc:  # noqa: BLE001
                        self.log(f"eWeLink tiempo real: al avisar: {exc}")
        self._ws = None

    def mandar(self, deviceid: str, params: dict, apikey_aparato: str = "", espera: float = 3.0) -> bool:
        """Manda por el WebSocket. True si eWeLink contesta OK; False → usar el POST."""
        ws = self._ws
        if ws is None or not self.conectado.is_set():
            return False
        seq = str(int(time.time() * 1000))
        ev, caja = threading.Event(), {}
        self._esperas[seq] = (ev, caja)
        try:
            with self._enviar_lock:
                ws.send(json.dumps({"action": "update", "deviceid": deviceid,
                                    "apikey": apikey_aparato or self.cliente.apikey,
                                    "selfApikey": self.cliente.apikey, "params": params,
                                    "userAgent": "app", "sequence": seq, "ts": 0}))
            return ev.wait(espera) and (caja.get("error") or 0) == 0
        except Exception:  # noqa: BLE001
            return False
        finally:
            self._esperas.pop(seq, None)
