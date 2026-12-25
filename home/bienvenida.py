"""Casa nueva: «¿busco lo que tienes?». Mira a la vez todo lo que IALABHOME sabe encontrar solo y, lo que
se puede dejar puesto sin preguntar nada (el coordinador Zigbee, los aires Midea, los aparatos con página
propia, las cámaras), lo deja activado. Lo que necesita una cuenta (Tuya) se dice, con cuántos hay.
Cada buscador va por su lado: si uno falla o tarda, los demás contestan igual."""
from __future__ import annotations

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, integraciones

_LIMITE = 60.0


def _zigbee(casa) -> dict:
    from . import buscar_zigbee

    hallados = buscar_zigbee.buscar()
    g = {"id": "zigbee", "nombre": "Zigbee", "cuantos": len(hallados), "detalle": [c["nombre"] for c in hallados],
         "opciones": hallados}
    if len(hallados) == 1:       # uno solo: se deja puesto; con varios elige él cuál es el suyo
        c = hallados[0]
        integraciones.guardar("zigbee", True, {"coordinador": c["coordinador"], "adaptador": c["adaptador"]})
        g["activada"] = True
    return g


def _red(casa) -> dict:
    from . import anadir

    hallados = anadir._por_la_red(casa)
    g = {"id": "red", "nombre": "Aparatos con página propia (Shelly, Tasmota, WLED…)", "cuantos": len(hallados),
         "detalle": [h["detalle"] for h in hallados]}
    if hallados and not integraciones.activa("red"):
        integraciones.guardar("red", True, {})
        g["activada"] = True
    return g


def _camaras(casa) -> dict:
    from . import anadir

    hallados = anadir._camaras(casa)
    g = {"id": "camaras", "nombre": "Cámaras", "cuantos": len(hallados), "detalle": [h["detalle"] for h in hallados]}
    if hallados and not integraciones.activa("camaras"):
        integraciones.guardar("camaras", True, {})
        g["activada"] = True
    return g


def _tuya(casa) -> dict:
    from . import tuya_cuenta

    hallados = tuya_cuenta.buscar_ips(6)
    return {"id": "tuya", "nombre": "Tuya", "cuantos": len(hallados), "detalle": sorted(d["ip"] for d in hallados.values()),
            "falta": "pon el correo y la contraseña de la app Smart Life / Tuya Smart para traer sus claves" if hallados else ""}


def _midea(casa) -> dict:
    from msmart.discover import Discover

    async def mirar(con_nube: bool):
        return await Discover.discover(timeout=5, auto_connect=con_nube)

    try:
        aires = asyncio.run(mirar(True)) or []          # con su nube saca el token y la clave de los modernos
    except Exception:  # noqa: BLE001 - si la nube de Midea falla, al menos se apuntan los aires que hay
        aires = asyncio.run(mirar(False)) or []
    ya = {str(a.get("ip")) for a in integraciones.datos("midea").get("aparatos") or []}
    nuevos = []
    for i, a in enumerate(aires, 1):
        if str(a.ip) in ya or not getattr(a, "id", None):
            continue
        nuevos.append({"nombre": getattr(a, "name", "") or f"Aire {i}", "ip": str(a.ip), "id": a.id,
                       "puerto": getattr(a, "port", 6444), "token": getattr(a, "token", "") or "", "clave": getattr(a, "key", "") or ""})
    version = {str(x.ip): getattr(x, "version", 3) for x in aires}
    listos = [a for a in nuevos if a["token"] or version.get(a["ip"]) != 3]   # los V3 sin token no se pueden manejar
    sin_clave = len(nuevos) - len(listos)
    g = {"id": "midea", "nombre": "Aires Midea", "cuantos": len(nuevos), "detalle": [f"{a['nombre']} · {a['ip']}" for a in nuevos],
         "falta": f"la nube de Midea no ha dado la clave de {sin_clave}: busca otra vez en un rato" if sin_clave else ""}
    if listos:
        lista = list(integraciones.datos("midea").get("aparatos") or []) + listos
        integraciones.guardar("midea", True, {"aparatos": lista})
        g["activada"] = True
    return g


def _inversores(casa) -> dict:
    from . import inversor

    hallados = [h for h in inversor.buscar(puertos=tuple(config.avanzado("puertos_inversor")),
                                           espera=config.avanzado("busqueda_espera"), limite=40.0) if h.get("propuestas")]
    return {"id": "inversores", "nombre": "Inversores", "cuantos": len(hallados),
            "detalle": [f"{h['ip']}:{h['puerto']} · {h['propuestas'][0].get('nombre') or ''}".rstrip(" ·") for h in hallados],
            "falta": "elígelo en Ajustes → Inversores" if hallados else ""}


def _voz(casa) -> dict:
    """Un altavoz con micrófono por USB enchufado a este equipo: la voz queda activada (baja sola su modelo)."""
    from pathlib import Path

    tarjetas = {}
    for pcm in Path("/proc/asound").glob("card*/pcm*c"):          # los que tienen micrófono
        tarjeta = pcm.parent
        if (tarjeta / "usbid").exists():
            nombre = ""
            try:
                nombre = (tarjeta / "id").read_text(encoding="utf-8").strip()
            except OSError:
                pass
            tarjetas[tarjeta.name] = nombre or tarjeta.name
    g = {"id": "voz", "nombre": "Voz (altavoz con micrófono USB)", "cuantos": len(tarjetas), "detalle": sorted(tarjetas.values())}
    if tarjetas and not integraciones.activa("voz"):
        integraciones.guardar("voz", True, dict(integraciones.datos("voz")))
        g["activada"] = True
    return g


BUSCADORES = {"zigbee": _zigbee, "red": _red, "camaras": _camaras, "tuya": _tuya, "midea": _midea, "inversores": _inversores, "voz": _voz}


def buscar_todo(casa) -> dict:
    grupos, fallos = [], []
    ex = ThreadPoolExecutor(len(BUSCADORES))
    try:
        futuros = {n: ex.submit(f, casa) for n, f in BUSCADORES.items()}
        fin = time.time() + _LIMITE
        for n, f in futuros.items():
            try:
                grupos.append(f.result(max(0.1, fin - time.time())))
            except Exception as exc:  # noqa: BLE001 - un buscador roto no deja sin respuesta a los demás
                fallos.append(n)
                casa.log(f"BIENVENIDA · el buscador «{n}» no contestó: {exc or exc.__class__.__name__}")
    finally:
        ex.shutdown(wait=False)
    casa.log("BIENVENIDA · búsqueda: " + ", ".join(f"{g['id']} {g['cuantos']}" for g in grupos))
    return {"ok": True, "grupos": grupos, "fallos": fallos}
