"""Aspecto de la web: los colores, el redondeo y el tamaño que se eligen en «Editar → Colores»."""
import re

CLAVES = ("bg", "surf", "surf2", "borde", "texto", "muted", "acento", "on")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_RANGOS = (("radio", 0, 28), ("tamano", 80, 140))
_ELEGIR = {"agujas": ("clasica", "cristal"), "bordes": ("normal", "doble"),
           "distribucion": ("columnas", "panoramica", "lateral", "lista", "aurora"),
           "fondo": ("manana", "tarde", "noche", "ninguno")}
_PAGINA = re.compile(r"[\w:.\- ]{1,60}")
_MEDIDOR = re.compile(r"todos|[a-z_]{1,30}\.[\w\-]{1,90}")
_MED_RANGOS = (("estilo", 0, 5), ("grosor", 3, 16), ("tamano", 60, 115), ("brillo", 0, 9))
_MAX_MEDIDORES = 80
_MAX_PAGINAS = 60


def _tema(d) -> dict:
    d = d if isinstance(d, dict) else {}
    col = d.get("colores") if isinstance(d.get("colores"), dict) else {}
    return {"tema": " ".join(str(d.get("tema") or "").split())[:30],
            "colores": {k: col[k].lower() for k in CLAVES if isinstance(col.get(k), str) and _HEX.fullmatch(col[k])}}


def _medidores(d) -> dict:
    """«Editar → Medidores»: para «todos» o para cada entidad, estilo, color y medidas dentro de su rango."""
    if not isinstance(d, dict):
        return {}
    r = {}
    for k, v in list(d.items())[:_MAX_MEDIDORES]:
        if not (isinstance(k, str) and _MEDIDOR.fullmatch(k) and isinstance(v, dict)):
            continue
        m = {}
        for c, lo, hi in _MED_RANGOS:
            try:
                m[c] = max(lo, min(hi, int(v[c])))
            except (KeyError, TypeError, ValueError):
                m[c] = {"estilo": 0, "grosor": 9, "tamano": 100, "brillo": 3}[c]
        m["color"] = v["color"].lower() if isinstance(v.get("color"), str) and _HEX.fullmatch(v["color"]) else "#20c9b0"
        m["auto"] = v.get("auto") is not False
        m["marcas"] = v.get("marcas") is not False
        r[k] = m
    return r


def limpiar(d) -> dict:
    """Deja solo lo que vale: nombre del tema, colores «#rrggbb» de las claves conocidas, números dentro de su rango
    y, en «paginas», el tema y los colores propios de cada página que los tenga."""
    d = d if isinstance(d, dict) else {}
    s = _tema(d)
    pags = d.get("paginas") if isinstance(d.get("paginas"), dict) else {}
    pags = {k: _tema(v) for k, v in list(pags.items())[:_MAX_PAGINAS] if isinstance(k, str) and _PAGINA.fullmatch(k)}
    pags = {k: v for k, v in pags.items() if v["tema"] or v["colores"]}
    if pags:
        s["paginas"] = pags
    meds = _medidores(d.get("medidores"))
    if meds:
        s["medidores"] = meds
    for k, valen in _ELEGIR.items():
        if d.get(k) in valen:
            s[k] = d[k]
    for k, lo, hi in _RANGOS:
        try:
            s[k] = max(lo, min(hi, int(d[k])))
        except (KeyError, TypeError, ValueError):
            pass
    return s
