"""La ficha de una entidad, como la ventana de HASS al pulsar una tarjeta:
su valor, su aparato con todas sus entidades (controles, sensores, configuración, diagnóstico)."""
from __future__ import annotations

from . import hass_registro
from .dispositivos import INTEGRACION, _fuente, aparato_de, categoria, registro_hass
from .tuya_lan import TuyaLan

_ES = TuyaLan._ES
_CLASE = {"occupancy": "Movimiento", "motion": "Movimiento", "door": "Puerta", "window": "Ventana", "opening": "Abierto",
          "moisture": "Agua", "gas": "Gas", "smoke": "Humo", "temperature": "Temperatura", "humidity": "Humedad",
          "power": "Potencia", "energy": "Energía", "voltage": "Tensión", "current": "Corriente", "battery": "Batería"}


def linea(casa, eid: str, nombre_ap: str) -> dict:
    v = casa.vista(eid)
    nom = v.get("nombre") or eid
    attrs = v.get("attrs") or {}
    r = registro_hass(casa, eid) or {}
    corto = nom[len(nombre_ap):].strip(" -·:_") if nombre_ap and nom.lower().startswith(nombre_ap.lower()) else nom
    grupo = categoria(eid, corto or nom, attrs)          # antes de traducir: las palabras clave son las del aparato
    if r.get("cat"):
        grupo = {"config": "config", "diagnostic": "diagnostico"}.get(r["cat"], grupo)
    elif r:
        grupo = "sensor" if eid.split(".", 1)[0] in ("sensor", "binary_sensor", "weather", "camera", "event") else "control"
    if r.get("off"):
        grupo = "oculta"                                 # en HASS estaba deshabilitada: «entidades no mostradas»
    if v.get("renombrado"):
        corto = nom
    elif hass_registro.nombre_corto(r):
        corto = hass_registro.nombre_corto(r)
    corto = _ES.get(corto.lower().removeprefix("cur ").strip(), corto)
    if not corto:
        corto = _CLASE.get(attrs.get("device_class", ""), "Estado" if eid.startswith(("sensor.", "binary_sensor.")) else "Encendido")
    return {"id": eid, "nombre": corto[:1].upper() + corto[1:], "nombre_largo": nom, "grupo": grupo,
            "oculta": v.get("oculta", False),
            "estado": v.get("estado"), "unidad": attrs.get("unit_of_measurement", ""),
            "opciones": list(attrs.get("options") or []), "ts": v.get("ts"),
            "min": attrs.get("min"), "max": attrs.get("max"), "paso": attrs.get("step")}


def ficha(casa, eid: str) -> dict:
    if eid not in casa.estados and eid not in casa.nombres:
        raise KeyError("no existe")
    v = casa.vista(eid)
    ap = aparato_de(casa, eid) or {}
    ids = list(ap.get("ids") or [eid])
    lineas = [linea(casa, i, ap.get("nombre", "")) for i in ids]
    attrs = v.get("attrs") or {}
    fuente = str(v.get("fuente") or "")
    if fuente in ("", "guardado"):          # una auto que lleva la casa no es un resto guardado
        fuente = _fuente(casa, eid)
    return {"id": eid, "nombre": v.get("nombre") or eid, "renombrado": bool(v.get("renombrado")),
            "nombre_original": casa.nombres.get(eid, ""), "estado": v.get("estado"), "ts": v.get("ts"),
            "unidad": attrs.get("unit_of_measurement", ""), "icono": attrs.get("icon", ""),
            "icono_propio": v.get("icono_propio", ""), "oculta": v.get("oculta", False),
            "clase": attrs.get("device_class", ""), "integracion": INTEGRACION.get(fuente, fuente),
            "aparato": {"id": ap.get("id", ""), "nombre": ap.get("nombre", "") if len(ids) > 1 else "",
                        "tipo": ap.get("modelo", ""), "conectado": ap.get("conectado")},
            "entidades": lineas}
