"""Cliente del protocolo MÓVIL de Tuya (el que reverseamos), portado a Python
dentro de IALAB. Equivale a `tuya_cliente.dart` de MultiTuya: una instancia por
cuenta de cliente (email+contraseña -> sid), guarda el sid para no re-loguear.

La FIRMA y la clave AES del cuerpo las da el motor nativo emulado
(`motor.tuya_native.FirmadorNativo`, el .so real corriendo en Unicorn). El resto
de la cripto (AES-GCM, md5Tuya, RSA del login) es Python puro en
`motor.tuya_crypto`. Todo verificado contra `a1.tuyaeu.com`.

El FirmadorNativo es caro de arrancar (carga el .so) pero sign/genKey NO dependen
de la cuenta (solo de requestId/sid), así que se comparte UNO para todas las
cuentas Tuya. Lo crea el facade (`casa.py`) y se pasa aquí.
"""
from __future__ import annotations

import json
import secrets
import time
import uuid

import requests

from .motor import tuya_crypto as cripto

APPID = "3cxxt3au9x33ytvq3h9j"
HOST = "https://a1.tuyaeu.com/api.json"


def nuevo_device_id() -> str:
    """44 hex del terminal. El servidor no lo valida para login/lista; se genera
    una vez por cuenta y se persiste para que sea estable."""
    return secrets.token_hex(22)


class ErrorTuya(Exception):
    pass


def _tcorto(t: str) -> str:
    x = (t or "").lower()
    if x in ("bool", "boolean"):
        return "bool"
    if x == "enum":
        return "enum"
    if x in ("value", "int", "integer", "number"):
        return "value"
    if x in ("string", "str"):
        return "str"
    if x in ("bitmap", "fault"):
        return "bitmap"
    return "raw" if not x else x


def _parse_schema(p: dict) -> dict:
    """De un ProductBean de ref.info.list saca {dp_id: {code,mode,type,unit,...}}."""
    si = p.get("schemaInfo") if isinstance(p.get("schemaInfo"), dict) else {}
    sch = None
    for v in (p.get("schema"), p.get("schemaExt"), p.get("schemaArray"),
              si.get("schema"), si.get("schemaExt")):
        if isinstance(v, str) and v.strip().startswith("["):
            sch = v
            break
    if not sch:
        return {}
    try:
        arr = json.loads(sch)
    except ValueError:
        return {}
    out: dict[str, dict] = {}
    for s in arr:
        if not isinstance(s, dict):
            continue
        dp = str(s.get("id") or "")
        if not dp:
            continue
        prop = s.get("property")
        if isinstance(prop, str) and prop.strip().startswith("{"):
            try:
                prop = json.loads(prop)
            except ValueError:
                prop = {}
        if not isinstance(prop, dict):
            prop = {}
        tipo = _tcorto(str(s.get("schemaType") or prop.get("type") or s.get("type") or ""))
        d = {"code": str(s.get("code") or ""), "mode": str(s.get("mode") or "rw"),
             "type": tipo, "name": str(s.get("name") or "")}
        if isinstance(prop.get("range"), list):
            d["range"] = [str(x) for x in prop["range"]]
        for k in ("min", "max", "scale", "step", "unit", "maxlen"):
            if prop.get(k) is not None:
                d[k] = prop[k]
        out[dp] = d
    return out


class ClienteTuya:
    def __init__(self, firmador, device_id: str | None = None):
        self.fn = firmador                       # FirmadorNativo compartido
        self.device_id = device_id or nuevo_device_id()
        self.ch_key = self.fn.ch_key()
        self.sid = ""
        self.uid = ""
        self.home_id = ""
        self.email: str | None = None
        self.password: str | None = None
        self.country = "34"
        self._cat_cache: dict[str, str] = {}      # productId -> category (de ref.info.list)
        self._sch_cache: dict[str, dict] = {}     # productId -> {dp: {code,mode,type,...}}

    # ---- núcleo: arma, FIRMA, envía y descifra una petición api.json ----
    def _pedir_una(self, api: str, version: str, negocio: dict | None = None) -> dict:
        rid = str(uuid.uuid4())
        t = str(int(time.time()))
        post_data = None
        post_md5 = None
        if negocio is not None:
            key = self.fn.gen_key(rid, self.sid).encode()
            post_data = cripto.gcm_cifrar(key, json.dumps(negocio, separators=(",", ":")).encode())
            post_md5 = cripto.md5_tuya(post_data)
        firmados = {
            "a": api, "appVersion": "7.10.6", "chKey": self.ch_key, "clientId": APPID,
            "deviceId": self.device_id, "et": "3", "lang": "es_ES", "os": "Android",
            "requestId": rid, "time": t, "ttid": "international", "v": version,
        }
        if post_md5 is not None:
            firmados["postData"] = post_md5
        if self.sid:
            firmados["sid"] = self.sid
        sign_string = "||".join(f"{k}={firmados[k]}" for k in sorted(firmados))
        sign = self.fn.sign(sign_string)
        cuerpo = dict(firmados)
        cuerpo.update({
            "sign": sign, "appRnVersion": "7.8", "channel": "oem", "osSystem": "10",
            "nd": "1", "sdkVersion": "7.10.0", "deviceCoreVersion": "7.10.0",
            "platform": "IALABHOME", "timeZoneId": "Europe/Madrid", "cp": "gzip",
            "bizData": json.dumps({"brand": "IALABHOME", "nd": "1", "sdkInt": "29"}, separators=(",", ":")),
        })
        if post_data is not None:
            cuerpo["postData"] = post_data
        r = requests.post(HOST, headers={
            "User-Agent": "Thing-UA=APP/Android/7.10.6/SDK/7.10.0",
            "x-client-trace-id": rid,
            "Content-Type": "application/x-www-form-urlencoded",
        }, data=cuerpo, timeout=30)
        j = r.json()
        if j.get("success") is False:
            raise ErrorTuya(f"{j.get('errorCode')} {j.get('errorMsg')}")
        if isinstance(j.get("result"), str):
            key = self.fn.gen_key(rid, self.sid).encode()
            dec = json.loads(cripto.gcm_descifrar(key, j["result"]).decode())
            if isinstance(dec, dict) and dec.get("success") is False:
                raise ErrorTuya(f"{dec.get('errorCode')} {dec.get('errorMsg')}")
            payload = dec["result"] if isinstance(dec, dict) and "result" in dec else dec
            return {"result": payload, "t": j.get("t")}
        return j

    def _pedir(self, api: str, version: str, negocio: dict | None = None) -> dict:
        """Con reconexión: si el sid caducó y hay credenciales, re-loguea y
        reintenta una vez (igual que la app: el usuario no vuelve a pulsar Conectar)."""
        try:
            return self._pedir_una(api, version, negocio)
        except ErrorTuya as e:
            msg = str(e)
            caducada = any(x in msg for x in ("USER_SESSION", "SESSION", "206001", "50502"))
            if caducada and self.email and self.password:
                self.login(self.email, self.password, self.country)
                return self._pedir_una(api, version, negocio)
            raise

    # ---- login (2 pasos) ----
    def login(self, email: str, password: str, country: str = "34") -> None:
        self.email, self.password, self.country = email, password, country
        t = self._pedir_una("smartlife.m.user.username.token.get", "2.0",
                            {"countryCode": country, "username": email, "isUid": False})
        tok = t["result"]
        pub = str(tok["publicKey"])
        exp = str(tok.get("exponent", 65537))
        token = str(tok["token"])
        passwd = cripto.rsa_cifrar_hex(cripto.md5_hex(password), pub, exp)
        r = self._pedir_una("smartlife.m.user.email.password.login", "3.0", {
            "countryCode": country, "email": email, "ifencrypt": 1,
            "options": '{"group":1,"mfaCode":""}', "passwd": passwd, "token": token,
        })
        res = r["result"]
        self.sid = str(res.get("sid") or res.get("sessionId") or "")
        self.uid = str(res.get("uid") or "")
        if not self.sid:
            raise ErrorTuya("login sin sid")

    # ---- lectura / control ----
    def _asegurar_home(self) -> None:
        if self.home_id:
            return
        h = self._pedir("m.life.home.space.list", "1.0")
        casas = h.get("result") or []
        if casas:
            c0 = casas[0]
            self.home_id = str(c0.get("gid") or c0.get("groupId") or c0.get("id") or "")

    def dispositivos(self) -> list:
        self._asegurar_home()
        r = self._pedir("m.life.my.group.device.list", "2.2", {"gid": self.home_id})
        res = r.get("result")
        if isinstance(res, list):
            return res
        if isinstance(res, dict):
            for k in ("deviceList", "devices", "list", "datas"):
                if isinstance(res.get(k), list):
                    return res[k]
        return []

    def _ref_info(self, faltan: list[str]) -> None:
        """Rellena cat/esquema de los productos que falten, vía
        thing.m.device.ref.info.list v5.1 (el mismo endpoint que la app oficial)."""
        if not faltan:
            return
        try:
            r = self._pedir("thing.m.device.ref.info.list", "5.1",
                           {"productIds": sorted(set(faltan)), "zigbeeGroup": True})
            res = r.get("result")
            prods = res if isinstance(res, list) else []
            if isinstance(res, dict):
                for k in ("productRefBeans", "products", "productList", "list", "datas"):
                    if isinstance(res.get(k), list):
                        prods = res[k]
                        break
                else:
                    prods = [v for v in res.values() if isinstance(v, dict)]
            for p in prods:
                if not isinstance(p, dict):
                    continue
                pid = str(p.get("productId") or p.get("id") or "")
                if not pid:
                    continue
                self._cat_cache[pid] = str(p.get("category") or p.get("categoryCode") or "")
                self._sch_cache[pid] = _parse_schema(p)
        except Exception:  # noqa: BLE001
            pass

    def categorias(self, product_ids: list[str]) -> dict:
        """{productId: category}. device.list NO trae la categoría; esto sí. Cacheado."""
        self._ref_info([p for p in product_ids if p and p not in self._cat_cache])
        return {p: self._cat_cache.get(p, "") for p in product_ids}

    def esquema(self, product_id: str) -> dict:
        """{dp: {code,mode,type,unit,min,max,scale,step,range,name}} del producto."""
        if product_id and product_id not in self._sch_cache:
            self._ref_info([product_id])
        return self._sch_cache.get(product_id, {})

    def controlar(self, dev_id: str, dps: dict) -> None:
        self._pedir("thing.m.device.dp.publish", "1.0",
                   {"devId": dev_id, "dps": json.dumps(dps, separators=(",", ":")), "gwId": dev_id})

    def escenas(self) -> list:
        self._asegurar_home()
        r = self._pedir("m.scene.rule.simple.query", "1.0",
                       {"params": {"filterNewGeofence": False, "filterStruct": False, "gid": self.home_id}})
        res = r.get("result")
        if isinstance(res, list):
            return res
        if isinstance(res, dict):
            for k in ("list", "datas", "rules"):
                if isinstance(res.get(k), list):
                    return res[k]
        return []

    def ejecutar_escena(self, rule_id: str) -> None:
        self._pedir("smartlife.m.linkage.rule.trigger", "1.0", {"gwId": "", "ruleId": rule_id})
