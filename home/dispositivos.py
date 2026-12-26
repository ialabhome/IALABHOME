"""Dispositivos y entidades, como en HASS: integración → dispositivo → entidades
(Controles, Sensores, Configuración, Diagnóstico).

Zigbee y Tuya saben de qué aparato es cada entidad (aparato_de). Para el resto se agrupan
las entidades de la misma integración por el principio de su entity_id, como hacen sus nombres."""
from __future__ import annotations

import json

from . import aparatos_fijos, hass_registro


INTEGRACION = {"zigbee": "Zigbee", "tuya": "Tuya", "midea": "Midea", "broadlink": "Broadlink", "camaras": "Cámaras",
               "wattseek": "WattSeek", "red": "Aparatos con página propia", "estacion": "Estación meteorológica",
               "alexa": "Alexa", "iammeter": "IAMMETER", "sonoff": "Sonoff", "tiempo": "Previsión del tiempo",
               "ialabhome": "IALABHOME (scripts, autos…)", "guardado": "Sin integración (último dato guardado)",
               "hue": "Hue", "inversor": "Inversores", "solar_assistant": "Solar Assistant", "presencia": "Presencia",
               "tablet": "Tablets de pared", "mqtt": "MQTT"}
UNA_SOLA = {"estacion", "tiempo"}       # integraciones que son un solo aparato

_DIAG = ("battery", "bateria", "batería", "linkquality", "rssi", "signal", "señal", "firmware", "version", "versión",
         "update", "connection", "conexion", "ip ", "uptime", "funcionamiento", "fault", "fallo", "sn_ascii", " sn",
         "voltage coe", "electric coe", "power coe", "electricity coe", "test bit", "update_state")
_CLASE_DIAG = {"battery", "signal_strength", "timestamp", "connectivity", "update", "problem"}


def _fuente(casa, eid: str) -> str:
    """De qué integración es: una auto que lleva el motor de autos es de IALABHOME, no un resto guardado."""
    f = str(casa.fuente.get(eid) or "guardado")
    if f == "zigbee":                     # por el mismo MQTT llega más que Zigbee: las tablets y otros aparatos MQTT
        z = getattr(casa, "zigbee", None)
        ent = getattr(z, "entidades", {}).get(eid) if z is not None else None
        tema = str((ent.d.get("state_topic") if ent is not None else "") or "")
        if tema.startswith("ialabtablet/"):
            return "tablet"
        if tema and not tema.startswith(str(getattr(z, "base", "zigbee2mqtt")) + "/"):
            return "mqtt"
    autos = getattr(casa, "autos", None)
    if f == "guardado" and autos is not None and eid in getattr(autos, "reglas", {}):
        return "ialabhome"
    return f


def _tokens(eid: str) -> list[str]:
    return eid.split(".", 1)[-1].split("_")


def _comun(ids: list[str]) -> str:
    ts = [_tokens(i) for i in ids]
    out = []
    for parte in zip(*ts):
        if len(set(parte)) != 1:
            break
        out.append(parte[0])
    return "_".join(out)


def categoria(eid: str, nombre: str, attrs: dict, sin_traducir: str = "") -> str:
    """control | sensor | config | diagnostico — como entity_category de HASS."""
    from .tuya_lan import TuyaLan

    n = f" {(sin_traducir or nombre).lower()} {eid.lower()} "
    dom = eid.split(".", 1)[0]
    if dom == "update" or attrs.get("device_class") in _CLASE_DIAG and dom in ("sensor", "binary_sensor") \
            or any(p in n for p in _DIAG):
        return "diagnostico"
    if any(p in n for p in TuyaLan._CONFIG) and dom not in ("sensor", "binary_sensor"):
        return "config"
    return "sensor" if dom in ("sensor", "binary_sensor", "weather", "camera", "event") else "control"


def _por_proveedor(casa) -> tuple[list[dict], set[str]]:
    aps, vistos = [], set()
    for p in [getattr(casa, "zigbee", None), *casa.proveedores]:
        f = getattr(p, "aparatos", None)
        if not f:
            continue
        try:
            for a in f():
                ids = [i for i in a.get("ids") or [] if i in casa.estados and i not in vistos]
                if ids:
                    vistos.update(ids)
                    aps.append({**a, "ids": ids})
        except Exception:  # noqa: BLE001 — una integración rota no tumba la página
            continue
    return aps, vistos


def _agrupar(casa, fuente: str, ids: list[str]) -> list[dict]:
    if fuente in UNA_SOLA:
        return [{"id": f"{fuente}", "nombre": INTEGRACION.get(fuente, fuente), "ids": sorted(ids)}]
    grupos: dict[str, list[str]] = {}
    for eid in sorted(ids, key=lambda i: i.split(".", 1)[-1]):
        t = _tokens(eid)
        clave = "_".join(t[:2]) if len(t) >= 2 else t[0]
        grupos.setdefault(clave, []).append(eid)
    out = []
    for clave, g in grupos.items():
        if len(g) == 1:
            nombre = casa.vista(g[0]).get("nombre") or g[0]
        else:
            nombre = (_comun(g) or clave).replace("_", " ")
        out.append({"id": f"{fuente}:{clave}", "nombre": nombre, "ids": g})
    return out


def _nombres_propios() -> dict:
    from . import config

    try:
        d = dict(json.loads((config.DATOS / "aparatos_nombres.json").read_text(encoding="utf-8")))
        return {("ap:" + k[5:] if k.startswith("hass:") else k): v for k, v in d.items()}
    except (OSError, ValueError, TypeError):
        return {}


def renombrar_aparato(ap_id: str, nombre: str) -> None:
    from . import config

    d = _nombres_propios()
    nombre = " ".join(str(nombre).split())[:80]
    if nombre:
        d[ap_id] = nombre
    else:
        d.pop(ap_id, None)
    f = config.DATOS / "aparatos_nombres.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(f)


def registro_hass(casa, eid: str) -> dict | None:
    """Lo que HASS sabía de esta entidad: por su entity_id o, en Tuya, por su unique_id."""
    unico = None
    for p in casa.proveedores:
        f = getattr(p, "unico_hass", None)
        if f and p.tiene(eid):
            unico = f(eid)
            break
    return hass_registro.entidad(eid, unico)


def _por_hass(casa, prov: list[dict]) -> tuple[list[dict], set[str]]:
    grupos: dict[str, list[str]] = {}
    for eid in list(casa.estados):
        r = registro_hass(casa, eid)
        if r and r.get("aparato") and hass_registro.aparato(r["aparato"]):
            grupos.setdefault(r["aparato"], []).append(eid)
    info_prov = {i: a for a in prov for i in a["ids"]}
    out, vistos = [], set()
    for dev, ids in grupos.items():
        h = hass_registro.aparato(dev) or {}
        via = hass_registro.aparato(h.get("via", "")) or {}
        p = next((info_prov[i] for i in ids if i in info_prov), {})
        out.append({"id": "ap:" + dev, "nombre": h.get("nombre") or p.get("nombre") or ids[0],
                    "fabricante": h.get("fabricante") or p.get("fabricante", ""), "modelo": h.get("modelo") or p.get("modelo", ""),
                    "via": via.get("nombre") or p.get("via", ""), "area": h.get("area", ""), "firmware": h.get("firmware", ""),
                    "conectado": p.get("conectado"), "nube": p.get("nube"), "ip": p.get("ip", ""),
                    "id_origen": p.get("id", ""), "ieee": p.get("ieee", ""), "mac": p.get("mac", ""),
                    "integracion": _fuente(casa, ids[0]), "ids": ids})
        vistos.update(ids)
    return out, vistos


def todo(casa) -> dict:
    prov, _ = _por_proveedor(casa)
    aps, vistos = _por_hass(casa, prov)
    grupo_de = {i: g for g in aps for i in g["ids"]}
    for a in prov:                                   # lo que HASS no tenía: como lo agrupa la integración
        ids = [i for i in a["ids"] if i not in vistos]
        if not ids:
            continue
        mismo = next((grupo_de[i] for i in a["ids"] if i in grupo_de), None)
        if mismo:                                    # parte ya estaba en un dispositivo de HASS: todo junto
            mismo["ids"].extend(ids)
        else:
            aps.append({**a, "ids": ids})
        vistos.update(ids)
    resto: dict[str, list[str]] = {}
    for eid in list(casa.estados):
        if eid not in vistos:
            resto.setdefault(_fuente(casa, eid), []).append(eid)
    for fuente, ids in resto.items():
        for a in _agrupar(casa, fuente, ids):
            aps.append({**a, "integracion": fuente})
    for a in aps:
        a.setdefault("integracion", _fuente(casa, a["ids"][0]))
        a.setdefault("id", a["nombre"])
    aparatos_fijos.fijar(aps)                        # el id que no cambia aunque cambie el nombre
    from . import areas

    hab = areas.leer()
    for a in aps:                                    # su habitación (la puesta en IALABHOME manda)
        a["area_id"] = areas.de_aparato(a, hab)
        if a["area_id"]:
            a["area"] = next((x["nombre"] for x in hab["areas"] if x["id"] == a["area_id"]), a.get("area", ""))
        elif a.get("id") in hab["de"]:
            a["area"] = ""
    propios = _nombres_propios()
    for a in aps:
        if propios.get(a["id"]):
            a["nombre_original"], a["nombre"] = a["nombre"], propios[a["id"]]
    cuenta: dict[str, list[int]] = {}
    for a in aps:
        c = cuenta.setdefault(a["integracion"], [0, 0])
        c[0] += 1
        c[1] += len(a["ids"])
    integ = [{"id": k, "nombre": INTEGRACION.get(k, k), "aparatos": v[0], "entidades": v[1]}
             for k, v in sorted(cuenta.items(), key=lambda x: (x[0] == "guardado", INTEGRACION.get(x[0], x[0]).lower()))]
    return {"integraciones": integ,
            "aparatos": [{k: v for k, v in a.items() if k != "ids"} | {"entidades": len(a["ids"]), "ids": a["ids"]}
                         for a in sorted(aps, key=lambda a: a["nombre"].lower())]}


def aparato(casa, ap_id: str) -> dict | None:
    from .ficha import linea

    for a in todo(casa)["aparatos"]:
        if a["id"] == ap_id:
            lineas = [linea(casa, i, a["nombre"]) for i in a["ids"]]
            return {**a, "integracion_nombre": INTEGRACION.get(a["integracion"], a["integracion"]), "lineas": lineas,
                    "actividad": actividad(casa, a["ids"], {x["id"]: x["nombre"] for x in lineas})}
    return None


def actividad(casa, ids: list[str], nombres: dict, horas: float = 24) -> list[dict]:
    """Como «Actividad» de HASS: los cambios de estado (no los números que varían solos) de hoy."""
    import time

    out = []
    try:
        for ev in casa.historial.leer(time.time() - horas * 3600, eids=set(ids), tipos={"c", "o"}):
            eid = ev.get("e")
            if ev.get("k") == "c":
                v = str(ev.get("v"))
                try:
                    float(v)
                    continue                        # los valores numéricos no son actividad
                except ValueError:
                    pass
                out.append({"t": ev["t"], "id": eid, "nombre": nombres.get(eid, eid), "valor": v})
            else:
                out.append({"t": ev["t"], "id": eid, "nombre": nombres.get(eid, eid), "valor": "orden: " + str(ev.get("acc")),
                            "causa": ev.get("c", "")})
    except Exception:  # noqa: BLE001
        return []
    return out[::-1][:20]


def aparato_de(casa, eid: str) -> dict | None:
    for a in todo(casa)["aparatos"]:
        if eid in a["ids"]:
            return a
    return None


def entidades(casa) -> list[dict]:
    dueño = {}
    for a in todo(casa)["aparatos"]:
        for i in a["ids"]:
            dueño[i] = a
    out = []
    for eid in casa.estados:
        v = casa.vista(eid)
        a = dueño.get(eid) or {}
        out.append({"id": eid, "nombre": v.get("nombre") or eid, "estado": v.get("estado"),
                    "unidad": (v.get("attrs") or {}).get("unit_of_measurement", ""),
                    "aparato": a.get("nombre", ""), "aparato_id": a.get("id", ""),
                    "integracion": INTEGRACION.get(a.get("integracion", ""), a.get("integracion", ""))})
    return sorted(out, key=lambda x: x["nombre"].lower())
