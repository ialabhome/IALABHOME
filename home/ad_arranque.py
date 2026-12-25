"""Arranca el AppDaemon de la tablet, pero con la raíz (http://…:5050/) llevando directamente
al panel oficial en vez de a la lista de paneles. La lista sigue en /list.

Se lanza con el Python del venv de AppDaemon: python ad_arranque.py -c <conf>.
El panel sale de la variable IALABHOME_PANEL_TABLET (por defecto «piso»).
"""
import os
import sys

from aiohttp import web
import appdaemon.http as _http

PANEL = os.environ.get("IALABHOME_PANEL_TABLET", "piso").strip("/") or "piso"
_lista = _http.HTTP._list_dash


async def _list_dash(self, request):
    if request.path == "/":
        raise web.HTTPFound("/" + PANEL)
    return await _lista(self, request)


_http.HTTP._list_dash = _list_dash

from appdaemon.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
