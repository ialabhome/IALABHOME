"""SolarAssistant (de pago, en su propia Raspberry) publica sus datos por MQTT con el mismo
anuncio que usa Home Assistant. IALABHOME ya escucha ese anuncio en su servidor MQTT: aquí solo
se reconocen sus sensores para proponer la configuración de las placas. No se usa nada de su
programa: solo lo que publica, como ellos lo ofrecen.

Temas que publica: solar_assistant/<grupo>/<dato>/state, con <grupo> = total, inverter_1,
battery_1…  Ejemplo: solar_assistant/inverter_1/pv_power/state → «266».
"""
from __future__ import annotations

PREFIJO = "solar_assistant/"

# para cada ajuste de Placas solares, los datos de SolarAssistant que valen, del mejor al peor
BUSCAR = {
    "produccion": ("total/pv_power", "inverter_1/pv_power"),
    "consumo": ("total/load_power", "inverter_1/load_power"),
    "red": ("total/grid_power", "inverter_1/grid_power"),
    "bateria": ("total/battery_state_of_charge", "battery_1/state_of_charge", "inverter_1/battery_state_of_charge"),
    "bateria_potencia": ("total/battery_power", "battery_1/power", "inverter_1/battery_power"),
}


def _dato(tema: str) -> str | None:
    """solar_assistant/inverter_1/pv_power/state → inverter_1/pv_power"""
    if not tema or not tema.startswith(PREFIJO) or not tema.endswith("/state"):
        return None
    partes = tema[len(PREFIJO):-len("/state")].split("/")
    return "/".join(partes) if len(partes) == 2 else None


def encontrar(entidades: dict) -> dict:
    """entidades: entity_id → objeto con .d (la descripción MQTT). Devuelve lo encontrado."""
    por_dato: dict[str, str] = {}
    aparato = ""
    for eid, ent in list(entidades.items()):
        d = getattr(ent, "d", None) or {}
        dato = _dato(d.get("state_topic") or "")
        if not dato:
            continue
        por_dato.setdefault(dato, eid)
        aparato = aparato or (d.get("device") or {}).get("name") or ""
    propuesta = {}
    for clave, opciones in BUSCAR.items():
        for o in opciones:
            if o in por_dato:
                propuesta[clave] = por_dato[o]
                break
    return {"hay": bool(por_dato), "aparato": aparato, "datos": len(por_dato), "propuesta": propuesta}
