"""Aspecto de la web: los colores, el redondeo y el tamaño que se eligen en «Editar → Colores»."""
import re

CLAVES = ("bg", "surf", "surf2", "borde", "texto", "muted", "acento", "on")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_RANGOS = (("radio", 0, 28), ("tamano", 80, 140))
_ELEGIR = {"agujas": ("clasica", "cristal"), "bordes": ("normal", "doble")}
_PAGINA = re.compile(r"[\w:.\- ]{1,60}")
_MAX_PAGINAS = 60


def _tema(d) -> dict:
    d = d if isinstance(d, dict) else {}
    col = d.get("colores") if isinstance(d.get("colores"), dict) else {}
    return {"tema": " ".join(str(d.get("tema") or "").split())[:30],
            "colores": {k: col[k].lower() for k in CLAVES if isinstance(col.get(k), str) and _HEX.fullmatch(col[k])}}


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
    for k, valen in _ELEGIR.items():
        if d.get(k) in valen:
            s[k] = d[k]
    for k, lo, hi in _RANGOS:
        try:
            s[k] = max(lo, min(hi, int(d[k])))
        except (KeyError, TypeError, ValueError):
            pass
    return s
