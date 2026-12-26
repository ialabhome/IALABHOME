"""Alexa sin Home Assistant: que los Echo hablen (los avisos de las autos).

Usa la misma sesión que tenía Alexa Media Player en el HASS (cookies copiadas a
datos/alexa) con alexapy. Servicios con los nombres del HASS:
  notify.alexa_media            {message, target: "media_player.echo_salon …", data: {type: tts|announce}}
  notify.alexa_media_<echo>     {message}  (habla en ese Echo)
Y media_player.<echo> con su estado (en línea o no) y volumen.
"""
from __future__ import annotations

import asyncio
import re
import threading
import unicodedata
from types import SimpleNamespace


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", t)).strip("_")


def objetivos(datos: dict, por_defecto: list[str]) -> list[str]:
    t = datos.get("target") or por_defecto
    if isinstance(t, str):
        t = t.replace(",", " ").split()
    return [x for x in t if x]


class Alexa:
    def __init__(self, casa, url: str, email: str, clave: str, oauth: dict | None, carpeta: str) -> None:
        self.casa = casa
        self.url, self.email, self.clave, self.oauth, self.carpeta = url, email, clave, oauth or {}, carpeta
        self.ecos: dict[str, dict] = {}     # media_player.x -> aparato de Amazon
        self.login = None
        self._bucle = asyncio.new_event_loop()
        self.listo = threading.Event()
        self.caida = ""          # motivo si la sesión de Amazon se ha perdido y hace falta entrar a mano
        self.al_caer = None      # función(texto): avisar (Telegram)

    # --- hilo con su propio asyncio
    def arrancar(self) -> None:
        threading.Thread(target=self._bucle.run_forever, name="alexa", daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._entrar(), self._bucle)
        asyncio.run_coroutine_threadsafe(self._vigilar(), self._bucle)

    def _hacer(self, coro, espera: float = 60):
        return asyncio.run_coroutine_threadsafe(coro, self._bucle).result(espera)

    async def _entrar(self) -> None:
        from alexapy import AlexaAPI, AlexaLogin

        intento = 0
        while True:
            intento += 1
            try:
                carpeta = self.carpeta
                self.login = AlexaLogin(self.url, self.email, self.clave, lambda n: carpeta + n, oauth=self.oauth)
                await self.login.login(cookies=await self.login.load_cookie())
                if not (self.login.status or {}).get("login_successful"):
                    raise RuntimeError(f"Amazon no acepta la sesión: {self.login.status}")
                for d in await AlexaAPI.get_devices(self.login) or []:
                    eid = self._eid_echo(d)
                    if eid in self.casa.nombres or eid in self.casa.estados:
                        self.ecos[eid] = d
                        self.casa.desde_directo(eid, {"state": "idle" if d.get("online") else "unavailable",
                                                      "attributes": {"friendly_name": d.get("accountName")}}, "alexa")
                await self._listo()
                return
            except Exception as exc:  # noqa: BLE001 - sin internet: se reintenta
                if intento in (1, 5):
                    self.casa.log(f"ALEXA · no pude entrar en Amazon ({exc}); reintento")
                if intento == 8:
                    self._perdida(f"Amazon no acepta la sesión guardada ({exc})")
                await asyncio.sleep(min(600, 15 * intento))

    async def _listo(self) -> None:
        try:
            await self.login.save_cookiefile()   # la sesión renovada queda guardada para el próximo arranque
        except Exception:  # noqa: BLE001
            pass
        vuelve = bool(self.caida)
        self.caida = ""
        self.listo.set()
        self.casa.servicios_propios.update(self.servicios())
        self.casa.log(f"ALEXA · sesión de Amazon lista ({len(self.ecos)} Echo van directos)")
        if vuelve and self.al_caer:
            self.al_caer("✅ Alexa vuelve a funcionar en IALABHOME.")

    def _perdida(self, motivo: str) -> None:
        if self.caida:
            return
        self.caida = motivo
        self.listo.clear()
        for eid in self.ecos:
            self.casa.desde_directo(eid, {"state": "unavailable"}, "alexa")
        self.casa.log(f"ALEXA · sesión perdida: {motivo}. Hay que entrar a mano (botón ALEXA)")
        if self.al_caer:
            self.al_caer("⚠️ Alexa se ha desconectado de Amazon. Los Echo no avisarán hasta que entres: "
                         "abre IALABHOME en casa y pulsa el botón rojo ALEXA.")

    async def _vigilar(self) -> None:
        """Cada 3 h comprueba la sesión; si caduca, la renueva con el token de refresco y, si Amazon
        no la deja, avisa para entrar a mano."""
        while True:
            await asyncio.sleep(3 * 3600)
            if not self.listo.is_set() or self.login is None:
                continue
            try:
                if await self.login.test_loggedin():
                    continue
                if await self.login.refresh_access_token() and await self.login.exchange_token_for_cookies() \
                        and await self.login.test_loggedin():
                    await self._listo()
                    continue
                self._perdida("la sesión ha caducado y Amazon pide entrar de nuevo")
            except Exception as exc:  # noqa: BLE001 - sin internet: se mira en la próxima vuelta
                self.casa.log(f"ALEXA · no pude comprobar la sesión ({exc})")

    # --- entrar a mano (página /alexa): Amazon pide paso a paso contraseña, código, captcha…
    def entrar_a_mano(self, datos: dict) -> dict:
        return self._hacer(self._entrar_a_mano(datos), 90)

    async def _entrar_a_mano(self, datos: dict) -> dict:
        from alexapy import AlexaAPI, AlexaLogin

        if self.login is None or datos.get("empezar"):
            carpeta = self.carpeta
            self.login = AlexaLogin(self.url, self.email, self.clave, lambda n: carpeta + n, oauth=self.oauth)
        campos = {k: str(v).strip() for k, v in datos.items()
                  if k in ("password", "securitycode", "captcha", "claimsoption", "authselectoption",
                           "verificationcode") and str(v).strip()}
        await self.login.login(data=campos)
        estado = dict(self.login.status or {})
        if estado.get("login_successful"):
            await self.login.finalize_login()
            if not self.ecos:
                for d in await AlexaAPI.get_devices(self.login) or []:
                    eid = self._eid_echo(d)
                    if eid in self.casa.nombres or eid in self.casa.estados:
                        self.ecos[eid] = d
            for eid, d in self.ecos.items():
                self.casa.desde_directo(eid, {"state": "idle" if d.get("online") else "unavailable"}, "alexa")
            await self._listo()
        pide = [k for k in ("securitycode", "captcha", "claimspicker", "authselect", "verificationcode",
                            "verification_captcha", "action") if estado.get(f"{k}_required")]
        return {"ok": bool(estado.get("login_successful")), "pide": pide,
                "captcha_url": estado.get("captcha_image_url"), "opciones": estado.get("claimspicker_message")
                or estado.get("authselect_message") or estado.get("message"),
                "error": estado.get("error_message") or estado.get("ap_error") or
                ("Amazon no deja entrar" if estado.get("login_failed") else None)}

    def _eid_echo(self, d: dict) -> str:
        """El entity_id de un Echo: va por su número de serie, así que cambiarle el nombre en la app de
        Alexa no lo cambia (ni rompe las autos que lo usan)."""
        serie = str(d.get("serialNumber") or "")
        ya = self.casa.id_por_unico("alexa").get(serie) if serie else None
        if ya:
            return ya
        eid = f"media_player.{slug(d.get('accountName', ''))}"
        if serie and (eid in self.casa.nombres or eid in self.casa.estados):
            eid = self.casa.asignar_id("alexa", serie, eid)
        return eid

    def _api(self, d: dict):
        from alexapy import AlexaAPI

        aparato = SimpleNamespace(device_serial_number=d["serialNumber"], _device_type=d.get("deviceType"),
                                  _device_family=d.get("deviceFamily"), _locale=d.get("locale") or "es-ES",
                                  _cluster_members=d.get("clusterMembers") or [])
        return AlexaAPI(aparato, self.login)

    def _echo(self, x: str) -> str | None:
        """El Echo que nombra el destino: «media_player.echo_salon», «echo_salon» o «echo salón»."""
        x = str(x).strip()
        if x in self.ecos:
            return x
        corto = slug(x.split(".", 1)[1] if x.startswith("media_player.") else x)
        for eid in self.ecos:
            nom = slug(self.casa.vista(eid)["nombre"]) if eid in self.casa.estados else ""
            if eid == "media_player." + corto or nom == corto:
                return eid
        return None

    # --- servicios
    def hablar(self, datos: dict, por_defecto: list[str] | None = None) -> None:
        if not self.listo.is_set():
            raise RuntimeError("la sesión de Alexa aún no está lista")
        texto = str(datos.get("message", ""))
        tipo = ((datos.get("data") or {}).get("type") or "tts").lower()
        ids = [e for e in (self._echo(x) for x in objetivos(datos, por_defecto or [])) if e]
        if not ids:
            raise RuntimeError("ningún Echo conocido en el destino")
        primero = self._api(self.ecos[ids[0]])
        series = [self.ecos[e]["serialNumber"] for e in ids]
        if tipo == "announce":
            self._hacer(primero.send_announcement(texto, method="speak", targets=series))
        else:
            self._hacer(primero.send_tts(texto, targets=series))

    def servicios(self) -> dict:
        tabla = {"notify.alexa_media": lambda d: self.hablar(d)}
        for eco in self.ecos:
            tabla[f"notify.alexa_media_{eco.split('.', 1)[1]}"] = lambda d, eco=eco: self.hablar(d, [eco])
        return tabla

    # --- media_player (volumen)
    def tiene(self, eid: str) -> bool:
        return eid in self.ecos

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        if accion != "volume_set":
            raise ValueError(f"{eid}: {accion} no se puede")
        self._hacer(self._api(self.ecos[eid]).set_volume(float(valor)))
        self.casa.desde_directo(eid, {"state": "idle", "attributes": {"volume_level": float(valor)}}, "alexa")
        return "Alexa"
