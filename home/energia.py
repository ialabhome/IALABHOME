"""El panel de energía de la pestaña Solar: lo que gasta la casa ahora, cuánto sale de su sol, la curva del día
y los aparatos que más gastan en este momento. Todo con lo que la casa ya mide; nada inventado."""
from __future__ import annotations

from . import config

CLAVE = "energia_aparatos"           # los medidores que la persona ha elegido enseñar (si no elige, los escoge la casa)
_PUNTOS = 240                        # la curva se manda resumida: no hace falta un punto por minuto en la pantalla


def _vatios(v: dict) -> float | None:
    try:
        x = float(v.get("estado"))
    except (TypeError, ValueError):
        return None
    return x * 1000 if (v.get("attrs") or {}).get("unit_of_measurement") == "kW" else x


def _medidores(casa, quitar: set[str]) -> list[dict]:
    """Todo lo que mide vatios en la casa, menos los sensores generales de Solar (placas, casa, red, batería)."""
    sal = []
    for eid, v in casa.todo().items():
        a = v.get("attrs") or {}
        if eid in quitar or v.get("oculta") or not eid.startswith("sensor."):
            continue
        if a.get("device_class") != "power" and a.get("unit_of_measurement") not in ("W", "kW"):
            continue
        sal.append({"id": eid, "nombre": v.get("nombre") or eid, "w": _vatios(v)})
    return sal


def _para_elegir(medidores: list[dict], elegidos: set[str]) -> list[dict]:
    """La lista para marcar: solo lo que mide de verdad (o lo ya marcado), un medidor por nombre."""
    por_nombre: dict[str, dict] = {}
    for m in medidores:
        if m["w"] is None and m["id"] not in elegidos:
            continue                      # no da dato: es un resto que ya no mide nada
        k = m["nombre"].strip().lower()
        v = por_nombre.get(k)
        mejor = lambda x: (x["id"] in elegidos, x["w"] is not None)
        if v is None or mejor(m) > mejor(v):
            por_nombre[k] = m
    return sorted(por_nombre.values(), key=lambda m: (m["w"] is None, m["nombre"].lower()))


def cubre(a: dict) -> int | None:
    """Qué parte de lo que gasta la casa ahora NO viene de la red (placas y batería).

    La resta casa − red arrastra el desajuste entre dos medidores y lo que se queda el inversor: de noche,
    sin placas y con la batería quieta, daba un 5–8 % «de tu sol». Si se sabe lo que dan las placas, lo
    propio no puede ser más que eso y lo que esté soltando la batería."""
    casa_w, red = a.get("casa_w"), a.get("red_w")
    if not casa_w or casa_w <= 0 or red is None:
        return None
    propio = casa_w - max(red, 0)
    placas = a.get("placas_w")
    if placas is not None:
        propio = min(propio, max(placas, 0) + max(-(a.get("bateria_w") or 0), 0))
    return max(0, min(100, round(100 * propio / casa_w)))


def entidades_solares(casa) -> set[str]:
    """Lo que en esta casa tiene que ver con el sol: los sensores puestos en Solar, todo lo que da
    y admite el inversor (sus medidas y sus ajustes) y los medidores de radiación."""
    ids: set[str] = set()
    cfg = getattr(getattr(casa, "solar", None), "cfg", None) or {}
    ids.update(v for v in cfg.values() if isinstance(v, str) and "." in v and " " not in v)
    for p in list(getattr(casa, "proveedores", None) or []):
        if hasattr(p, "para_solar"):
            ids.update((getattr(p, "ids", None) or {}).values())
            ids.update(getattr(p, "ajustes", None) or {})
    for eid, e in list((getattr(casa, "estados", None) or {}).items()):
        if ((e or {}).get("attributes") or {}).get("device_class") == "irradiance":
            ids.add(eid)
    return ids


def autos_de_solar(casa) -> list[dict]:
    """Las autos que miran o mandan algo del sol (placas, inversor, batería, radiación), para tenerlas
    juntas en la pestaña Solar."""
    from .diagnostico import ids_de

    autos = getattr(casa, "autos", None)
    if not autos:
        return []
    solares = entidades_solares(casa)
    salida = []
    for a in autos.lista():
        r = autos.reglas[a["id"]]
        # la original y la traducida: las hechas «por aparato» solo nombran la entidad una vez traducidas
        usa = [e for e in dict.fromkeys(ids_de(r.get("original")) + ids_de(r.get("traducida"))) if e in solares]
        if usa:
            salida.append({**a, "usa": [str(casa.vista(e)["nombre"]) for e in usa]})
    return sorted(salida, key=lambda a: (not a["activa"], a["nombre"].lower()))


def _resumir(curva: list) -> list:
    if len(curva) <= _PUNTOS:
        return [list(p) for p in curva]
    paso = len(curva) / _PUNTOS
    sal = []
    for n in range(_PUNTOS):
        trozo = curva[int(n * paso): max(int((n + 1) * paso), int(n * paso) + 1)]
        media = lambda k: (lambda xs: round(sum(xs) / len(xs), 1) if xs else None)([p[k] for p in trozo if p[k] is not None])
        sal.append([trozo[-1][0], media(1), media(2)])
    return sal


def panel(casa) -> dict:
    s = getattr(casa, "solar", None)
    ahora = s.ahora() if s else {}
    generales = {str(s.cfg.get(k)) for k in ("produccion", "consumo", "red", "bateria_potencia") if s and s.cfg.get(k)}
    medidores = _medidores(casa, generales)
    elegidos = [str(x) for x in (config.leer().get(CLAVE) or [])]
    if elegidos:
        por_id = {m["id"]: m for m in medidores}
        aparatos = [por_id[e] for e in elegidos if e in por_id]
    else:
        # sin elegir: los que más gastan ahora, quitando los que parecen el contador de toda la casa
        tope = (ahora.get("casa_w") or 0) * 0.9
        vistos, aparatos = set(), []
        for m in sorted((m for m in medidores if m["w"] and m["w"] > 5 and (not tope or m["w"] < tope)), key=lambda m: -m["w"]):
            if m["nombre"].lower() not in vistos:
                vistos.add(m["nombre"].lower())
                aparatos.append(m)
        aparatos = aparatos[:4]
    return {"ahora": ahora, "cubre_pct": cubre(ahora), "curva": _resumir(list(getattr(s, "curva", ()) or ())),
            "aparatos": aparatos, "elegidos": bool(elegidos),
            "medidores": _para_elegir(medidores, set(elegidos))}


def elegir(ids: list) -> list[str]:
    ids = list(dict.fromkeys(str(x) for x in ids if isinstance(x, str) and x.startswith("sensor.")))[:8]
    aj = config.leer()
    if ids:
        aj[CLAVE] = ids
    else:
        aj.pop(CLAVE, None)
    config.guardar(aj)
    return ids


def modos_del_inversor(casa) -> list[dict]:
    """El modo de cada inversor (de dónde tira primero la casa): el que tiene puesto y los que se le pueden poner."""
    salida = []
    for p in list(getattr(casa, "proveedores", None) or []):
        if not hasattr(p, "modo_del_inversor"):
            continue
        for m in p.modo_del_inversor():
            v = casa.vista(m["id"])
            at = v.get("attrs") or {}
            salida.append({"id": m["id"], "nombre": v["nombre"], "estado": v["estado"], "ts": v.get("ts"),
                           "confirmado": not at.get("assumed_state"),
                           "ultima_orden": (casa.vista(m["ultima_orden"]) or {}).get("estado") if m.get("ultima_orden") else None,
                           "opciones": [{"valor": o, "texto": m["etiquetas"].get(o, o)} for o in at.get("options") or []]})
    return salida


CLAVE_TARJETAS = "solar_tarjetas"       # las tarjetas que la persona tiene en Solar (se editan desde la pantalla)


def tarjetas_de_solar(casa) -> list[dict]:
    """Las tarjetas de Solar. Mientras la persona no las toque: una por inversor, con su modo y su última orden."""
    guardadas = config.leer().get(CLAVE_TARJETAS)
    if isinstance(guardadas, list):
        return guardadas
    salida = []
    for p in list(getattr(casa, "proveedores", None) or []):
        if hasattr(p, "modo_del_inversor"):
            for m in p.modo_del_inversor():
                salida.append({"type": "entities", "title": "Modo híbrido",
                               "entities": [e for e in (m["id"], m.get("ultima_orden")) if e]})
    return salida


def guardar_tarjetas_de_solar(tarjetas) -> list[dict]:
    if not isinstance(tarjetas, list) or len(tarjetas) > 40:
        raise ValueError("tarjetas mal hechas")
    for c in tarjetas:
        if not isinstance(c, dict) or not isinstance(c.get("type"), str):
            raise ValueError("hay una tarjeta sin tipo")
    aj = config.leer()
    aj[CLAVE_TARJETAS] = tarjetas
    config.guardar(aj)
    return tarjetas
