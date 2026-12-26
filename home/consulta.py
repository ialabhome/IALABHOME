"""Preguntas de cómo está algo, por voz, por Telegram o escritas: «¿cómo está el tiempo?», «¿cómo va la solar?»,
«¿cómo está el aire del salón?». Solo mira: no cambia nada. Español, inglés y portugués."""
from __future__ import annotations

import re
import unicodedata


def _plano(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t).lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _palabras(t: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _plano(t))


# lo que hace que una frase sea una pregunta (al principio)
_PREGUNTA = {"como", "que", "cual", "cuanto", "cuanta", "estado", "how", "hows", "what", "whats", "qual", "quanto", "quanta"}
_TIEMPO = {"tiempo", "clima", "weather", "tempo", "prevision", "previsao", "forecast", "lluvia", "llueve", "llovera",
           "rain", "raining", "chuva", "chove", "vai"}
_SOLAR = {"solar", "placas", "paneles", "panels", "paineis", "fotovoltaica", "sol", "sun", "energia", "energy"}
# lo que sobra para buscar el aparato por su nombre
_RELLENO = {"como", "que", "cual", "cuanto", "cuanta", "esta", "estan", "va", "van", "hace", "tiene", "el", "la", "los",
            "las", "lo", "de", "del", "en", "estado", "how", "hows", "is", "are", "the", "of", "what", "whats", "doing",
            "status", "qual", "quanto", "quanta", "o", "a", "os", "as", "do", "da", "dos", "das", "no", "na", "e", "y",
            "esta", "estao", "anda", "andan", "ahora", "now", "agora", "me", "dime", "tell", "diga"}
_DOMINIOS = ("climate", "light", "switch", "cover", "sensor", "binary_sensor", "fan", "lock", "media_player",
             "water_heater", "vacuum", "humidifier", "input_boolean", "select", "number", "weather")

_CIELO = {
    "es": {"sunny": "soleado", "clear-night": "despejado", "cloudy": "nublado", "partlycloudy": "algo nublado",
           "rainy": "lluvioso", "pouring": "lluvia fuerte", "fog": "niebla", "snowy": "nieve", "snowy-rainy": "aguanieve",
           "windy": "viento", "windy-variant": "viento y nubes", "lightning": "tormenta", "lightning-rainy": "tormenta",
           "hail": "granizo", "exceptional": "tiempo raro"},
    "en": {"sunny": "sunny", "clear-night": "clear", "cloudy": "cloudy", "partlycloudy": "partly cloudy", "rainy": "rainy",
           "pouring": "heavy rain", "fog": "fog", "snowy": "snow", "snowy-rainy": "sleet", "windy": "windy",
           "windy-variant": "windy and cloudy", "lightning": "storm", "lightning-rainy": "storm", "hail": "hail",
           "exceptional": "unusual weather"},
    "pt-BR": {"sunny": "ensolarado", "clear-night": "céu limpo", "cloudy": "nublado", "partlycloudy": "parcialmente nublado",
              "rainy": "chuvoso", "pouring": "chuva forte", "fog": "neblina", "snowy": "neve", "snowy-rainy": "chuva com neve",
              "windy": "ventando", "windy-variant": "vento e nuvens", "lightning": "tempestade", "lightning-rainy": "tempestade",
              "hail": "granizo", "exceptional": "tempo estranho"},
}
_ESTADO = {
    "es": {"on": "encendido", "off": "apagado", "open": "abierta", "closed": "cerrada", "opening": "abriéndose",
           "closing": "cerrándose", "unavailable": "sin conexión", "unknown": "sin dato", "locked": "cerrado con llave",
           "unlocked": "abierto", "playing": "sonando", "paused": "en pausa", "idle": "parado",
           "heat": "calor", "cool": "frío", "auto": "automático", "dry": "secar", "fan_only": "solo ventilador",
           "heat_cool": "frío y calor"},
    "en": {"on": "on", "off": "off", "open": "open", "closed": "closed", "opening": "opening", "closing": "closing",
           "unavailable": "offline", "unknown": "no data", "locked": "locked", "unlocked": "unlocked", "playing": "playing",
           "paused": "paused", "idle": "idle", "heat": "heating", "cool": "cooling", "auto": "auto", "dry": "dry",
           "fan_only": "fan only", "heat_cool": "heat and cool"},
    "pt-BR": {"on": "ligado", "off": "desligado", "open": "aberta", "closed": "fechada", "opening": "abrindo",
              "closing": "fechando", "unavailable": "sem conexão", "unknown": "sem dado", "locked": "trancado",
              "unlocked": "destrancado", "playing": "tocando", "paused": "pausado", "idle": "parado",
              "heat": "aquecer", "cool": "resfriar", "auto": "automático", "dry": "desumidificar",
              "fan_only": "só ventilar", "heat_cool": "aquecer e resfriar"},
}
_F = {
    "es": {"tiempo": "El tiempo: {cielo}, {t} grados", "humedad": ", humedad {h} %", "viento": ", viento {v} km/h",
           "sin_tiempo": "No tengo ningún aparato del tiempo. Añade la previsión en Ajustes.",
           "placas": "las placas dan {w}", "casa": "la casa gasta {w}", "bateria": "la batería está al {p} %",
           "carga": "cargando {w}", "descarga": "dando {w}", "compra": "compras {w} de la red", "vende": "sobran {w} a la red",
           "sin_solar": "La solar no está puesta en Ajustes.", "sin_datos_solar": "La solar no manda datos ahora.",
           "aire": "{n}: {modo}", "hace": ", hace {t} grados", "puesto": ", puesto a {t}",
           "no_se": "No encuentro «{q}». Dilo como sale en la pantalla.", "y": " y ", "mas": " y {n} más"},
    "en": {"tiempo": "Weather: {cielo}, {t} degrees", "humedad": ", humidity {h} %", "viento": ", wind {v} km/h",
           "sin_tiempo": "I have no weather device. Add the forecast in Settings.",
           "placas": "the panels give {w}", "casa": "the home uses {w}", "bateria": "the battery is at {p} %",
           "carga": "charging {w}", "descarga": "supplying {w}", "compra": "buying {w} from the grid",
           "vende": "{w} spare to the grid", "sin_solar": "Solar is not set up in Settings.",
           "sin_datos_solar": "Solar is not sending data now.", "aire": "{n}: {modo}", "hace": ", it's {t} degrees",
           "puesto": ", set to {t}", "no_se": "I can't find “{q}”. Say it as it shows on the screen.", "y": " and ",
           "mas": " and {n} more"},
    "pt-BR": {"tiempo": "O tempo: {cielo}, {t} graus", "humedad": ", umidade {h} %", "viento": ", vento {v} km/h",
              "sin_tiempo": "Não tenho nenhum aparelho do tempo. Adicione a previsão em Configurações.",
              "placas": "os painéis dão {w}", "casa": "a casa gasta {w}", "bateria": "a bateria está em {p} %",
              "carga": "carregando {w}", "descarga": "fornecendo {w}", "compra": "você compra {w} da rede",
              "vende": "sobram {w} para a rede", "sin_solar": "A solar não está configurada em Configurações.",
              "sin_datos_solar": "A solar não está mandando dados agora.", "aire": "{n}: {modo}", "hace": ", faz {t} graus",
              "puesto": ", ajustado em {t}", "no_se": "Não encontro “{q}”. Diga como aparece na tela.", "y": " e ",
              "mas": " e mais {n}"},
}
PALABRAS_VOZ = {      # para el oído de la voz (vocabulario cerrado)
    "es": "como cómo esta está estan están va que qué cual cuál cuanto cuánto hace tiempo clima temperatura llueve lluvia solar placas sol bateria batería aire estado tal",
    "en": "how is what whats the weather rain solar panels sun battery air status temperature",
    "pt": "como está esta estão tá vai qual quanto o a tempo clima chuva chove solar placas painéis sol bateria ar estado temperatura",
}


def _idi(idioma: str) -> str:
    return idioma if idioma in _F else ("pt-BR" if str(idioma).startswith("pt") else "es")


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _redondo(x: float) -> str:
    return str(int(round(x))) if abs(x - round(x)) < 0.05 or abs(x) >= 100 else f"{x:.1f}"


def _w(w: float | None) -> str:
    if w is None:
        return "?"
    return f"{_redondo(abs(w) / 1000)} kW" if abs(w) >= 1000 else f"{int(round(abs(w)))} W"


def detectar(frase: str) -> str | None:
    """«tiempo», «solar», «aparato» o None si no es una pregunta de cómo está algo."""
    w = _palabras(frase)
    if not w or len(w) > 9:
        return None
    pregunta = w[0] in _PREGUNTA or "?" in frase or (w[0] in ("y", "and", "e") and len(w) > 1 and w[1] in _PREGUNTA)
    if not pregunta:
        return None
    resto = set(w[1:])
    if resto & (_TIEMPO - {"vai"}) or (w[:2] == ["que", "tempo"]):
        return "tiempo"
    if resto & _SOLAR:
        return "solar"
    return "aparato" if [x for x in w if x not in _RELLENO] else None


def _tiempo(casa, i: str) -> str:
    f = _F[i]
    todo = casa.todo()
    ws = [e for e, v in todo.items() if e.startswith("weather.") and not v.get("oculta")
          and v.get("estado") not in (None, "unavailable", "unknown")]
    if not ws:
        return f["sin_tiempo"]
    v = todo[sorted(ws)[0]]
    a = v.get("attrs") or {}
    t = _num(a.get("temperature"))
    txt = f["tiempo"].format(cielo=_CIELO[i].get(str(v["estado"]), str(v["estado"])), t=_redondo(t) if t is not None else "?")
    if _num(a.get("humidity")) is not None:
        txt += f["humedad"].format(h=int(round(_num(a["humidity"]))))
    if _num(a.get("wind_speed")) is not None and _num(a["wind_speed"]) >= 15:
        txt += f["viento"].format(v=int(round(_num(a["wind_speed"]))))
    return txt + "."


def _solar(casa, i: str) -> str:
    f = _F[i]
    if not getattr(casa, "solar", None):
        return f["sin_solar"]
    a = casa.solar.ahora()
    trozos = []
    if a.get("placas_w") is not None:
        trozos.append(f["placas"].format(w=_w(a["placas_w"])))
    if a.get("casa_w") is not None:
        trozos.append(f["casa"].format(w=_w(a["casa_w"])))
    if a.get("bateria_pct") is not None:
        b = f["bateria"].format(p=int(round(a["bateria_pct"])))
        if a.get("bateria_w") and abs(a["bateria_w"]) >= 20:
            b += ", " + (f["carga"] if a["bateria_w"] > 0 else f["descarga"]).format(w=_w(a["bateria_w"]))
        trozos.append(b)
    if a.get("red_w") is not None and abs(a["red_w"]) >= 20:
        trozos.append((f["compra"] if a["red_w"] > 0 else f["vende"]).format(w=_w(a["red_w"])))
    if not trozos:
        return f["sin_datos_solar"]
    texto = ", ".join(trozos[:-1]) + (f["y"] if len(trozos) > 1 else "") + trozos[-1]
    return texto[0].upper() + texto[1:] + "."


def _como_esta(v: dict, eid: str, i: str) -> str:
    f, est = _F[i], _ESTADO[i]
    a, s = v.get("attrs") or {}, str(v.get("estado"))
    if eid.startswith("climate."):
        txt = f["aire"].format(n=v["nombre"], modo=est.get(s, s))
        if _num(a.get("current_temperature")) is not None:
            txt += f["hace"].format(t=_redondo(_num(a["current_temperature"])))
        if s != "off" and _num(a.get("temperature")) is not None:
            txt += f["puesto"].format(t=_redondo(_num(a["temperature"])))
        return txt
    if eid.startswith("weather."):
        return f"{v['nombre']}: {_CIELO[i].get(s, s)}"
    if eid.startswith("cover.") and _num(a.get("current_position")) is not None and s not in ("unavailable", "unknown"):
        return f"{v['nombre']}: {est.get(s, s)} ({int(_num(a['current_position']))} %)"
    if _num(s) is not None:
        unidad = a.get("unit_of_measurement") or ""
        return f"{v['nombre']}: {_redondo(_num(s))} {unidad}".rstrip()
    return f"{v['nombre']}: {est.get(s, s)}"


def _aparato(casa, frase: str, i: str) -> str:
    buscadas = [w for w in _palabras(frase) if w not in _RELLENO]
    if not buscadas:
        return _F[i]["no_se"].format(q=frase)
    todo = casa.todo()
    try:
        from .areas import de_entidades  # noqa: PLC0415
        habitacion = de_entidades(casa)
    except Exception:  # noqa: BLE001 — sin habitaciones
        habitacion = {}
    # «aire» y «ar» también dicen «climate»; «luz/luces/light» dicen «light»
    por_tipo = {"aire": "climate", "ar": "climate", "air": "climate", "clima": "climate", "luz": "light",
                "luces": "light", "light": "light", "lights": "light", "luzes": "light", "persiana": "cover",
                "persianas": "cover", "blind": "cover", "blinds": "cover"}
    puntos = []
    for eid, v in todo.items():
        dom = eid.split(".", 1)[0]
        if dom not in _DOMINIOS or v.get("oculta"):
            continue
        nombre = set(_palabras(v.get("nombre") or "")) | set(_palabras(habitacion.get(eid, "")))
        p = sum(2 for w in buscadas if w in nombre) + sum(1 for w in buscadas if por_tipo.get(w) == dom)
        if p:
            # preferir el aparato principal (el aire antes que su sensor) y los que tienen dato
            p += 0.5 if dom in ("climate", "light", "cover", "switch") else 0
            p -= 1 if v.get("estado") in ("unavailable", "unknown") else 0
            puntos.append((p, eid))
    if not puntos:
        return _F[i]["no_se"].format(q=" ".join(buscadas))
    puntos.sort(key=lambda x: (-x[0], x[1]))
    mejores = [e for p, e in puntos if p == puntos[0][0]]
    dichos = [_como_esta(todo[e], e, i) for e in mejores[:3]]
    texto = "; ".join(dichos)
    if len(mejores) > 3:
        texto += _F[i]["mas"].format(n=len(mejores) - 3)
    return texto + "."


_EN = {"how", "hows", "what", "whats", "is", "are", "the", "weather", "panels", "air", "light", "doing"}
_PT = {"o", "os", "as", "tempo", "vai", "ar", "estao", "paineis", "qual", "quanto", "quanta", "chuva", "chove", "da",
       "do", "das", "dos", "luz", "esta"}
_ES = {"el", "los", "tiempo", "va", "aire", "estan", "que", "cual", "cuanto", "cuanta", "del", "hace", "llueve"}


def idioma_de(frase: str) -> str | None:
    """El idioma de la pregunta por sus palabras (None si no se sabe): se contesta en el que se pregunta."""
    w = set(_palabras(frase))
    cuenta = {"en": len(w & _EN), "pt-BR": len(w & (_PT - {"esta", "luz"})), "es": len(w & _ES)}
    mejor = max(cuenta, key=cuenta.get)
    return mejor if cuenta[mejor] and list(cuenta.values()).count(cuenta[mejor]) == 1 else None


def contestar(casa, frase: str, idioma: str = "es") -> str | None:
    """La respuesta corta a «¿cómo está…?», o None si la frase no es una pregunta de esas."""
    i = _idi(idioma_de(frase) or idioma)
    propia = _propia(frase)
    if propia:                                          # las que ha escrito el usuario, primero
        todo = casa.todo()
        dichos = [propia["decir"].rstrip(".") ] if propia.get("decir") else []
        for e in propia.get("aparatos") or []:
            if e == "@tiempo":
                dichos.append(_tiempo(casa, i).rstrip("."))
            elif e == "@solar":
                dichos.append(_solar(casa, i).rstrip("."))
            elif e in todo:
                dichos.append(_como_esta(todo[e], e, i))
        return (". ".join(dichos) + ".") if dichos else _F[i]["no_se"].format(q=propia["pregunta"])
    que = detectar(frase)
    if not que:
        return None
    if que == "tiempo":
        return _tiempo(casa, i)
    if que == "solar":
        return _solar(casa, i)
    return _aparato(casa, frase, i)


# --- las preguntas que escribe el usuario (Ajustes → Voz → «Tus preguntas») ----------------------------------

def _fichero():
    from . import config  # noqa: PLC0415
    return config.DATOS / "voz_preguntas.json"


def leer_preguntas() -> list[dict]:
    import json  # noqa: PLC0415
    try:
        d = json.loads(_fichero().read_text(encoding="utf-8"))
        return [p for p in d if isinstance(p, dict) and p.get("pregunta") and (p.get("aparatos") or p.get("decir"))]
    except (OSError, ValueError):
        return []


def guardar_preguntas(lista) -> list[dict]:
    """Cada una, como una rutina de Alexa: {"pregunta": «buenos días», "decir": «Buenos días» (opcional),
    "aparatos": ["climate.x", "@tiempo", "@solar", …]} (hasta 6). Contesta el texto y cómo está cada cosa."""
    import json  # noqa: PLC0415
    if not isinstance(lista, list):
        raise ValueError("hace falta una lista")
    limpias = []
    for p in lista:
        if not isinstance(p, dict):
            raise ValueError("cada pregunta es {pregunta, aparatos}")
        texto = " ".join(str(p.get("pregunta") or "").split())[:120]
        aparatos = [str(a).strip() for a in (p.get("aparatos") or [])
                    if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+|@tiempo|@solar", str(a).strip())][:6]
        decir = " ".join(str(p.get("decir") or "").split())[:200]
        if not texto and not aparatos and not decir:
            continue
        if not texto or not [w for w in _palabras(texto) if w not in _RELLENO]:
            raise ValueError(f"la pregunta «{texto}» no dice nada que buscar")
        if not aparatos and not decir:
            raise ValueError(f"«{texto}»: escribe qué contesta o elige algo que mirar")
        limpias.append({"pregunta": texto, "decir": decir, "aparatos": aparatos})
    f = _fichero()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(limpias, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)
    return limpias


def _propia(frase: str) -> dict | None:
    """La pregunta del usuario que casa con la frase: todas sus palabras con sentido están en lo dicho."""
    dichas = set(_palabras(frase))
    mejor, cuantas = None, 0
    for p in leer_preguntas():
        suyas = {w for w in _palabras(p["pregunta"]) if w not in _RELLENO}
        if suyas and suyas <= dichas and len(suyas) > cuantas:
            mejor, cuantas = p, len(suyas)
    return mejor


def palabras_propias() -> list[str]:
    """Las palabras de las preguntas del usuario, para que la voz las pueda oír."""
    return [p["pregunta"] for p in leer_preguntas()]
