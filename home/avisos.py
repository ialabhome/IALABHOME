"""Avisos por Telegram, directos a la API de Telegram con el bot de cada casa.

Se registran como servicios propios del motor (telegram_bot.send_message, notify.telegram…),
que son los que usan las autos para avisar.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


class Telegram:
    def __init__(self, token: str, chats: list[int], api: str = "https://api.telegram.org",
                 modo: str | None = "markdown", enviar: Callable[[str, dict], dict] | None = None) -> None:
        self.token, self.chats, self.api, self.modo = token, [int(c) for c in chats], api.rstrip("/"), modo
        self._enviar = enviar or self._http

    def _http(self, url: str, campos: dict) -> dict:
        datos = urllib.parse.urlencode(campos).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=datos), timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 400 = Telegram no entiende el formato (p. ej. el «_» de «turn_off» en Markdown): devuelve su
            # respuesta para que mandar() lo reintente en texto plano en vez de perder el aviso
            try:
                return json.loads(exc.read().decode("utf-8"))
            except ValueError:
                return {"ok": False, "description": f"HTTP {exc.code}"}

    def mandar(self, datos: dict) -> int:
        from .idioma import tr

        # los avisos de IALABHOME salen en el idioma de la casa (o en el de la pregunta, si es una respuesta)
        idioma = datos.get("idioma")
        texto = tr(str(datos.get("message", "")), idioma)
        if datos.get("title"):
            texto = f"{tr(str(datos['title']), idioma)}\n{texto}"
        destino = datos.get("target") or datos.get("chat_id") or self.chats
        destino = destino if isinstance(destino, list) else [destino]
        modo = datos.get("parse_mode", self.modo)
        n = 0
        for chat in destino:
            campos = {"chat_id": chat, "text": texto}
            if modo and modo not in ("plain_text", "none"):
                campos["parse_mode"] = "MarkdownV2" if modo == "markdownv2" else ("HTML" if modo == "html" else "Markdown")
            r = self._enviar(f"{self.api}/bot{self.token}/sendMessage", campos)
            if not r.get("ok") and "parse_mode" in campos:      # un * suelto rompe el Markdown: va en texto plano
                campos.pop("parse_mode")
                r = self._enviar(f"{self.api}/bot{self.token}/sendMessage", campos)
            if not r.get("ok"):
                raise RuntimeError(f"Telegram no lo aceptó: {r.get('description')}")
            n += 1
        return n

    def escuchar(self, responder: Callable[[str], str], log: Callable[[str], None] = print) -> None:
        """Contesta en Telegram lo que le pregunten desde los chats de la casa (los demás, ni caso).
        Para que cualquiera de casa pregunte «¿por qué se ha encendido la luz del recibidor?» sin llamar a nadie."""
        import threading
        import time

        def bucle() -> None:
            desde, avisado = 0, False
            while True:
                try:
                    with urllib.request.urlopen(f"{self.api}/bot{self.token}/getUpdates?timeout=50&offset={desde}", timeout=70) as r:
                        j = json.loads(r.read().decode("utf-8"))
                    avisado = False
                except Exception as exc:  # noqa: BLE001
                    if not avisado:
                        log(f"TELEGRAM · no puedo leer los mensajes ({exc}); ¿el mismo bot lo usa otro programa?")
                        avisado = True
                    time.sleep(30)
                    continue
                for u in j.get("result") or []:
                    desde = max(desde, int(u.get("update_id", 0)) + 1)
                    m = u.get("message") or {}
                    chat, texto = (m.get("chat") or {}).get("id"), m.get("text")
                    if chat not in self.chats or not texto:
                        continue
                    from .idioma import de_la_casa, detectar

                    try:
                        respuesta = responder(texto)
                    except Exception as exc:  # noqa: BLE001
                        respuesta = f"No he podido mirarlo: {exc}"
                    try:
                        self.mandar({"message": respuesta, "target": chat, "parse_mode": "plain_text",
                                     "idioma": detectar(texto) or de_la_casa()})
                    except Exception as exc:  # noqa: BLE001
                        log(f"TELEGRAM · no he podido contestar: {exc}")

        threading.Thread(target=bucle, name="telegram-escucha", daemon=True).start()

    def servicios(self, nombres_notify: list[str]) -> dict:
        tabla = {"telegram_bot.send_message": self.mandar}
        for n in nombres_notify:
            tabla[f"notify.{n}"] = self.mandar
        return tabla
