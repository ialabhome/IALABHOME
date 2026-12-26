"""«Revisa tu web», «revisa la casa», «revisa todo»: IALABHOME se repasa y dice lo bueno y lo malo.

Junta las dos revisiones que ya tiene:
  - el autochequeo (su programa, su web, sus ficheros y el disco), para «revisa tu web»;
  - la ITV (comunicación, aparatos callados, pilas, órdenes sin hacer, autos y panel), para «revisa la casa».
Solo mira: no cambia nada. Por voz dice lo más importante; por escrito, la lista entera.
"""
from __future__ import annotations

import re
import unicodedata

_VERBOS = {"revisa", "revisar", "revise", "repasa", "repasar", "comprueba", "comprobar", "chequea",
           "review", "check", "verifica", "verificar", "verifique", "confere", "confira", "conferir"}
_WEB = {"web", "programa", "sistema", "pagina", "paginas", "software", "system", "website", "site"}
_CASA = {"casa", "house", "home", "hogar", "aparatos", "devices", "dispositivos", "aparelhos"}
_TODO = {"todo", "toda", "everything", "all", "tudo", "entero", "entera", "completo"}
_RELLENO = {"tu", "la", "el", "los", "las", "de", "del", "your", "the", "a", "o", "os", "sua", "seu", "da", "do",
            "me", "please", "por", "favor", "ialabhome", "it", "up", "toda", "toda"}

FRASES = {
    "es": {"bueno": "Lo bueno: {}.", "malo": "Lo malo: {}.", "nada_malo": "Lo malo: nada, está todo bien.",
           "mas": "y {} cosas más (míralo en Qué Pasa)", "mas1": "y 1 cosa más (míralo en Qué Pasa)", "contestan": "{} de {} aparatos contestan",
           "autos": "{} autos sin fallos", "programa": "el programa está entero", "web": "a la web no le falta nada",
           "datos": "los datos se leen bien", "disco": "quedan {} GB en el disco", "titulo_web": "Repaso de la web",
           "titulo_casa": "Repaso de la casa", "titulo_todo": "Repaso de todo",
           "cuenta": "Lo malo: {} cosas ({}). La primera: {}", "cuenta1": "Lo malo: {}",
           "grupos": {"Programa": "{} del programa", "Comunicación": "{} de comunicación", "Aparatos": "{} de aparatos",
                      "Pilas": "{} de pilas", "Autos": "{} de autos", "Panel": "{} del panel", "Otros": "{} más"},
           "fin": "La lista entera está en Qué Pasa."},
    "en": {"bueno": "The good: {}.", "malo": "The bad: {}.", "nada_malo": "The bad: nothing, everything is fine.",
           "mas": "and {} more things (see What's Happening)", "mas1": "and 1 more thing (see What's Happening)", "contestan": "{} of {} devices respond",
           "autos": "{} autos without faults", "programa": "the program is intact", "web": "the web is complete",
           "datos": "the data reads fine", "disco": "{} GB left on the disk", "titulo_web": "Web check",
           "titulo_casa": "Home check", "titulo_todo": "Full check",
           "cuenta": "The bad: {} things ({}). The first one: {}", "cuenta1": "The bad: {}",
           "grupos": {"Programa": "{} in the program", "Comunicación": "{} in communication", "Aparatos": "{} in devices",
                      "Pilas": "{} in batteries", "Autos": "{} in autos", "Panel": "{} in the dashboard", "Otros": "{} other"},
           "fin": "The full list is in What's Happening."},
    "pt-BR": {"bueno": "O bom: {}.", "malo": "O ruim: {}.", "nada_malo": "O ruim: nada, está tudo bem.",
              "mas": "e mais {} coisas (veja em O Que Acontece)", "mas1": "e mais 1 coisa (veja em O Que Acontece)", "contestan": "{} de {} aparelhos respondem",
              "autos": "{} automações sem falhas", "programa": "o programa está inteiro", "web": "não falta nada na web",
              "datos": "os dados são lidos sem erro", "disco": "restam {} GB no disco", "titulo_web": "Revisão da web",
              "titulo_casa": "Revisão da casa", "titulo_todo": "Revisão completa",
              "cuenta": "O ruim: {} coisas ({}). A primeira: {}", "cuenta1": "O ruim: {}",
              "grupos": {"Programa": "{} do programa", "Comunicación": "{} de comunicação", "Aparatos": "{} de aparelhos",
                         "Pilas": "{} de pilhas", "Autos": "{} de automações", "Panel": "{} do painel", "Otros": "{} outras"},
              "fin": "A lista inteira está em O Que Acontece."},
}


def _palabras(frase: str) -> list[str]:
    t = unicodedata.normalize("NFD", frase.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z0-9]+", t)


def detectar(frase: str) -> str | None:
    """«web», «casa» o «todo» si la frase pide un repaso; None si es otra cosa (una orden, una pregunta…).

    Solo frases cortas que empiezan por el verbo: «revisa la luz del salón» no es un repaso."""
    w = [x for x in _palabras(frase) if x != "ialabhome"]
    if not w or w[0] not in _VERBOS or len(w) > 5:
        return None
    resto = set(w[1:]) - _RELLENO
    if not resto or resto <= _TODO:
        return "todo"
    if resto <= _WEB:
        return "web"
    if resto <= _CASA:
        return "casa"
    if resto <= _WEB | _CASA | _TODO:
        return "todo"
    return None


def idioma_de(frase: str) -> str | None:
    """El idioma de la frase de repaso, por sus palabras (None si no se sabe)."""
    w = set(_palabras(frase))
    if w & {"review", "check", "everything", "your", "house", "home", "website", "devices", "system"}:
        return "en"
    if w & {"verifique", "confere", "confira", "conferir", "tudo", "sua", "seu", "aparelhos"}:
        return "pt-BR"
    if w & {"revisa", "repasa", "comprueba", "chequea", "todo", "tu", "casa", "programa"}:
        return "es"
    return None


def _idioma(idioma: str) -> str:
    return {"pt": "pt-BR"}.get(idioma, idioma) if idioma in ("es", "en", "pt", "pt-BR") else "es"


def repasar(casa, que: str, idioma: str = "es", max_malos: int | None = None) -> dict:
    """Hace el repaso y lo cuenta. Devuelve {"bueno": [...], "malo": [...], "texto": ...}."""
    from . import autochequeo, integraciones, itv
    from .idioma import tr

    idioma = _idioma(idioma)
    F = FRASES[idioma]
    try:
        from .web import _panel
        panel = _panel()
    except Exception:  # noqa: BLE001 — sin panel también se puede repasar
        panel = None
    n_autos = len(casa.autos.reglas) if getattr(casa, "autos", None) else 0
    bueno: list[str] = []
    malo: list[tuple[int, str]] = []          # (gravedad, texto): 0 lo peor
    if que in ("web", "todo"):
        r = autochequeo.revisar(casa, panel, n_autos, guardar=False)
        titulos = " ".join(p["titulo"] for p in r["puntos"])
        if "pieza del programa" not in titulos:
            bueno.append(F["programa"])
        if "página" not in titulos:
            bueno.append(F["web"])
        if "estropeado" not in titulos:
            bueno.append(F["datos"])
        for fila in r.get("informe") or []:
            if fila["que"] == "Sitio en el disco" and fila["bien"]:
                gb = fila["dato"].split()[0]
                bueno.append(F["disco"].format(gb[:-2] if gb.endswith(".0") else gb))
        for p in r["puntos"]:
            malo.append((0 if p["nivel"] == "grave" else 1, tr(p["titulo"], idioma), "Programa"))
    if que in ("casa", "todo"):
        r = itv.revisar(casa, panel, integraciones.datos("itv"))
        puntos = [p for p in r["puntos"] if p["nivel"] in ("mal", "aviso")]
        total = vivas = 0
        for v in casa.todo().values():
            total += 1
            vivas += v.get("estado") not in (None, "unavailable", "unknown")
        if total:
            bueno.append(F["contestan"].format(vivas, total))
        con_fallo = {p["clave"].split(":")[1] for p in puntos if p["grupo"] == "Autos" and ":" in p["clave"]}
        if n_autos:
            bueno.append(F["autos"].format(n_autos - len(con_fallo)))
        for p in puntos:
            malo.append((0 if p["nivel"] == "mal" else 1, tr(p["texto"], idioma), p.get("grupo") or "Otros"))
    malo.sort(key=lambda x: x[0])
    textos_malos = [t for _, t, _ in malo]
    partes = [F["bueno"].format(", ".join(bueno))] if bueno else []
    if not textos_malos:
        partes.append(F["nada_malo"])
    elif max_malos is None or len(textos_malos) <= max_malos:
        partes.append(F["malo"].format("; ".join(textos_malos)))
    else:                                       # por voz: cuántas de cada clase y la primera, en corto
        cuenta: dict[str, int] = {}
        for _, _, g in malo:
            g = g if g in F["grupos"] else "Otros"
            cuenta[g] = cuenta.get(g, 0) + 1
        clases = ", ".join(F["grupos"][g].format(n) for g, n in sorted(cuenta.items(), key=lambda x: -x[1]))
        partes.append(F["cuenta"].format(len(textos_malos), clases, _corto(textos_malos[0])) + " " + F["fin"])
    return {"que": que, "bueno": bueno, "malo": textos_malos, "titulo": F["titulo_" + que], "texto": " ".join(partes)}


def _corto(texto: str, maximo: int = 110) -> str:
    """Una frase para decir en voz alta: sin lo de entre paréntesis y sin pasarse de largo."""
    t = re.sub(r"\s*\([^)]*\)", "", texto).strip()
    if len(t) > maximo:
        t = t[:maximo].rsplit(" ", 1)[0] + "…"
    return t.rstrip(".:;") + "."


def para_escribir(casa, que: str, idioma: str = "es") -> str:
    """La lista entera, para Telegram o la caja de escribir."""
    r = repasar(casa, que, idioma)
    F = FRASES[_idioma(idioma)]
    lineas = [f"🔎 {r['titulo']}"]
    lineas += ["✅ " + b for b in r["bueno"]]
    lineas += ["⚠️ " + m for m in r["malo"]] or ["✅ " + F["nada_malo"]]
    return "\n".join(lineas)
