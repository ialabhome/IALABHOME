"""ITV de la casa: un repaso de todo lo que puede estar fallando sin que nadie lo vea.

Solo dice lo que puede comprobar:
- comunicación: Zigbee (servidor MQTT y Zigbee2MQTT) y cada servicio que manda medidas
  (inversor, medidor, estación…) que lleve horas sin mandar nada;
- aparatos Zigbee que Zigbee2MQTT da por desconectados o que llevan mucho sin hablar
  (los de pilas hablan al menos cada pocas horas; los de corriente, más a menudo);
- pilas bajas o que se acaban pronto (por lo que bajan cada día);
- aparatos que no hicieron caso a una orden hoy;
- autos que no se entienden, que mandan a aparatos que ya no existen, que se contradicen, que pueden
  entrar en bucle o que llevan días sin saltar (lo que ya ve el Diagnóstico de autos);
- tarjetas del panel con aparatos que ya no existen.

Cada punto lleva cómo arreglarlo. Lo que él marca como «no revisar» no vuelve a salir.
Nada se cambia solo: la ITV solo mira.
"""
from __future__ import annotations

import json
import re
import time

from . import config

HORA = 3600
FUENTES_SIN_MEDIDAS = {"guardado", "nada", "ialabhome", "broadlink", "tiempo", "alexa", "hue"}


def _ignorados() -> set[str]:
    try:
        return set(json.loads((config.DATOS / "itv_ignorar.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _aparte() -> dict:
    """Avisos que él ha visto (no vuelven hasta que se arreglen y salgan otra vez) o pospuesto (hasta una hora)."""
    try:
        d = json.loads((config.DATOS / "itv_aparte.json").read_text(encoding="utf-8"))
        return {"vistos": dict(d.get("vistos") or {}), "pospuestos": dict(d.get("pospuestos") or {})}
    except (OSError, ValueError, AttributeError):
        return {"vistos": {}, "pospuestos": {}}


def _guardar_aparte(d: dict) -> None:
    config.DATOS.mkdir(parents=True, exist_ok=True)
    (config.DATOS / "itv_aparte.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def visto(clave: str) -> None:
    d = _aparte()
    d["vistos"][clave] = time.time()
    d["pospuestos"].pop(clave, None)
    _guardar_aparte(d)


def posponer(clave: str, horas: float = 24) -> None:
    d = _aparte()
    d["pospuestos"][clave] = time.time() + horas * HORA
    d["vistos"].pop(clave, None)
    _guardar_aparte(d)


def ignorar(clave: str, si: bool = True) -> None:
    d = _ignorados()
    (d.add if si else d.discard)(clave)
    (config.DATOS / "itv_ignorar.json").write_text(json.dumps(sorted(d), ensure_ascii=False), encoding="utf-8")


def _hace(seg: float) -> str:
    if seg < 2 * HORA:
        return f"{max(1, round(seg / 60))} min"
    if seg < 48 * HORA:
        return f"{round(seg / HORA)} h"
    return f"{round(seg / 86400)} días"


_DIAGNOSTICO = ("_linkquality", "_identify", "_update_state", "_update_available", "_update", "_power_on_behavior",
                "_indicator_mode", "_device_temperature", "_power_outage_count", "_voltage", "_battery",
                "_backlight_mode", "_permit_join", "_motor_reversal", "_calibration", "_child_lock", "_transmit_power")


ACTUADORES = ("light.", "switch.", "cover.", "climate.", "fan.", "lock.", "valve.", "siren.")


def _ultimo_visto_zigbee() -> dict[str, float]:
    """Cuándo habló de verdad cada aparato (lo guarda Zigbee2MQTT en su base de datos): ieee → segundos.
    No lo engaña el dato guardado que repite el broker al arrancar."""
    out: dict[str, float] = {}
    try:
        for linea in (config.RAIZ / "zigbee" / "data" / "database.db").read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(linea)
            except ValueError:
                continue
            if d.get("ieeeAddr") and d.get("lastSeen"):
                out[d["ieeeAddr"]] = float(d["lastSeen"]) / 1000
    except OSError:
        pass
    return out


def _es_diagnostico(eid: str) -> bool:
    return eid.startswith(("button.", "update.")) or eid.endswith(_DIAGNOSTICO)


def _es_temperatura(casa, eid: str) -> bool:
    if not eid.startswith("sensor.") or eid.endswith("_device_temperature"):
        return False
    a = (casa.estados.get(eid) or {}).get("attributes") or {}
    return a.get("device_class") == "temperature" or eid.endswith("_temperature")


def _ajuste(aj: dict, clave: str, defecto: float) -> float:
    try:
        return float(aj.get(clave) or defecto)
    except (TypeError, ValueError):
        return defecto


def _ids_panel(panel) -> set[str]:
    ids: set[str] = set()

    def ver(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "entity" and isinstance(v, str):
                    ids.add(v)
                elif k == "entities" and isinstance(v, list):
                    for x in v:
                        if isinstance(x, str):
                            ids.add(x)
                        elif isinstance(x, dict) and isinstance(x.get("entity"), str):
                            ids.add(x["entity"])
                    ver(v)
                else:
                    ver(v)
        elif isinstance(o, list):
            for v in o:
                ver(v)

    ver(panel)
    return {i for i in ids if "." in i}


_MOVIMIENTO = ("motion", "occupancy", "presence")
_PALABRA_MOVIMIENTO = re.compile(r"\b(pir|movimiento|presencia|ocupacion|motion|occupancy|presence)\b")


def _habitacion(nombre: str) -> set[str]:
    """Las palabras de la habitación en el nombre de una luz: «luz salón» → {"salón"}."""
    from .salir import PALABRAS_LUZ, _clave_nombre

    sobran = {w for p in PALABRAS_LUZ for w in p.split()} | {"de", "del", "la", "el", "los", "las", "y"}
    return {w for w in re.split(r"[^a-z0-9]+", _clave_nombre(nombre)) if len(w) > 2 and w not in sobran}


def _movimiento_cerca(casa, eid: str, nombre: str, ahora: float, rato: float) -> bool:
    """¿Alguien se ha movido en la habitación de esta luz en el último `rato`? (la luz está encendida porque hay gente).
    La habitación sale del nombre; sin sensor de movimiento en ella, False (se avisa como siempre)."""
    from .salir import _clave_nombre

    sala = _habitacion(nombre) | _habitacion(eid.split(".", 1)[-1].replace("_", " "))
    if not sala:
        return False
    for sid, st in list(casa.estados.items()):
        if not sid.startswith("binary_sensor."):
            continue
        attrs = st.get("attributes") or {}
        texto = _clave_nombre(f"{sid.split('.', 1)[1].replace('_', ' ')} {attrs.get('friendly_name') or ''}")
        if attrs.get("device_class") not in _MOVIMIENTO and not _PALABRA_MOVIMIENTO.search(texto):
            continue
        if not sala & set(re.split(r"[^a-z0-9]+", texto)):
            continue
        if st.get("state") == "on" or ahora - (st.get("desde") or 0) < rato:
            return True
    return False


def revisar(casa, panel=None, ajustes: dict | None = None, ahora: float | None = None) -> dict:
    ahora = ahora or time.time()
    aj = ajustes or {}
    callado_pilas = _ajuste(aj, "horas_pilas", 25) * HORA
    callado_temp = _ajuste(aj, "horas_temperatura", 2) * HORA
    callado_congelada = _ajuste(aj, "horas_congelada", 6) * HORA
    luz_max = _ajuste(aj, "minutos_luz", 180) * 60
    callado_servicio = _ajuste(aj, "horas_servicio", 2) * HORA
    pila_baja = _ajuste(aj, "pila_baja", 20)
    dias_pila = _ajuste(aj, "dias_pila", 14)
    ign = _ignorados()
    arranco = getattr(casa, "arranco", ahora)
    puntos: list[dict] = []

    def apunta(grupo: str, nivel: str, clave: str, texto: str, como: str = "", eid: str | None = None,
               arreglo: str = ""):
        if clave in ign:
            return
        puntos.append({"grupo": grupo, "nivel": nivel, "clave": clave, "texto": texto, "como": como, "eid": eid,
                       "arreglo": arreglo})

    def nombre(eid: str) -> str:
        return casa.vista(eid)["nombre"] if eid in casa.estados else eid

    # --- comunicación: Zigbee
    z = getattr(casa, "zigbee", None)
    if z is not None:
        if not z.conectado:
            apunta("Comunicación", "mal", "zigbee:mqtt", "IALABHOME no llega al servidor MQTT: los aparatos Zigbee no funcionan",
                   "Mira que el servidor MQTT (mosquitto) esté arrancado en el PC de la casa; reiniciar IALABHOME suele bastar.")
        elif z.puente and z.puente != "online":
            apunta("Comunicación", "mal", "zigbee:puente", f"Zigbee2MQTT está «{z.puente}»: los aparatos Zigbee no funcionan",
                   "Mira que el pincho Zigbee (USB) esté puesto; desenchúfalo y vuelve a enchufarlo, y reinicia IALABHOME.")

    # --- comunicación: servicios que mandan medidas (inversor, medidor, estación…)
    por_fuente: dict[str, list[str]] = {}
    for eid, f in list(casa.fuente.items()):
        if f in FUENTES_SIN_MEDIDAS or f == "zigbee" or not eid.startswith("sensor."):
            continue
        attrs = (casa.estados.get(eid) or {}).get("attributes") or {}
        if attrs.get("state_class") == "measurement" or attrs.get("unit_of_measurement") in ("W", "kW", "V", "A", "°C", "%"):
            por_fuente.setdefault(f, []).append(eid)
    try:
        from .integraciones import CATALOGO
    except ImportError:  # pragma: no cover
        CATALOGO = {}
    for f_interna, eids in sorted(por_fuente.items()):
        f = (CATALOGO.get(f_interna) or {}).get("nombre") or f_interna
        ultimo = max(((casa.estados.get(e) or {}).get("ts") or 0) for e in eids)
        vivos = [e for e in eids if (casa.estados.get(e) or {}).get("state") not in ("unavailable", "unknown", None)]
        if not vivos:
            apunta("Comunicación", "mal", f"servicio:{f_interna}", f"«{f}» no da ningún dato ({len(eids)} medidas sin valor)",
                   f"Mira en Ajustes que «{f}» siga activo y con sus datos bien; si es un aparato, que tenga corriente y red.")
        elif ahora - arranco > callado_servicio and ultimo and ahora - ultimo > callado_servicio:
            apunta("Comunicación", "mal", f"servicio:{f_interna}", f"«{f}» no manda datos desde hace {_hace(ahora - ultimo)}",
                   f"Mira que «{f}» tenga corriente y red (o internet, si va por la nube). Si sigue, reinicia IALABHOME.")

    # --- aparatos Zigbee (20-30 avisos al día de «lleva 3 h sin decir nada» eran basura)
    #   · persianas, luces, enchufes, movimiento, contactos…: solo si DESAPARECEN de Zigbee
    #   · repetidores (sin nada que mandar ni mandar): nunca
    #   · sensores de temperatura: si no mandan datos en X horas
    #   · luces: además, si llevan encendidas más de X minutos (abajo, en «luces encendidas»)
    if z is not None and z.conectado and hasattr(z, "aparatos_zigbee"):
        ultimo_visto = _ultimo_visto_zigbee()
        for a in z.aparatos_zigbee():
            clave = f"zigbee:{a['nombre']}"
            utiles = [e for e in a.get("entidades") or [] if not _es_diagnostico(e)]
            if not utiles:
                continue                                  # repetidor o aparato sin nada útil: no se avisa
            if a.get("tipo") == "Router" and not any(e.startswith(ACTUADORES) for e in utiles):
                continue                                  # repetidor Zigbee (sin luz, enchufe ni persiana): nunca
            if a["disponible"] == "offline":
                visto = ultimo_visto.get(a.get("ieee") or "")
                cuando = (f"desde hace {_hace(ahora - visto)}" if visto else "más de "
                          + (f"{round(callado_pilas / HORA)} h" if a["pilas"] else f"{round(_ajuste(aj, 'minutos_enchufados', 30))} min"))
                antes = len(puntos)
                apunta("Aparatos", "mal", clave, f"«{a['nombre']}» sin comunicación {cuando}",
                       "Cámbiale las pilas o pulsa su botón para despertarlo. Si sigue, acércalo a un aparato Zigbee "
                       "enchufado o vuelve a emparejarlo." if a["pilas"] else
                       "Mira que esté enchufado y con corriente. Si lo está, quítale la corriente 10 s y vuelve a dársela. "
                       "Si sigue, vuelve a emparejarlo.")
                if len(puntos) > antes:
                    puntos[-1]["eids"] = utiles
                    if visto:
                        puntos[-1]["desde_ts"] = visto
                continue
            if not any(_es_temperatura(casa, e) for e in utiles):
                continue
            hablo = a["hablo"] or arranco
            if ahora - hablo > callado_temp and ahora - arranco > callado_temp:
                apunta("Aparatos", "aviso", clave, f"«{a['nombre']}» no manda la temperatura desde hace {_hace(ahora - hablo)}",
                       "Puede que se haya quedado sin pilas o fuera de alcance. Pulsa su botón para despertarlo; "
                       "si no contesta, cambia las pilas.")
                continue
            # dato CONGELADO: el aparato sigue hablando (batería, señal…) pero la temperatura no cambia.
            # El aviso sigue abierto hasta que llegue una temperatura distinta.
            for t in utiles:
                if not _es_temperatura(casa, t):
                    continue
                desde = (casa.estados.get(t) or {}).get("desde") or ahora
                if ahora - desde > callado_congelada:
                    apunta("Aparatos", "aviso", "congelada:" + t,
                           f"«{a['nombre']}» sigue conectado (último mensaje hace {_hace(ahora - hablo)}), pero la "
                           f"temperatura no cambia desde hace {_hace(ahora - desde)} ({(casa.estados.get(t) or {}).get('state')})",
                           "El sensor puede estar atascado: quítale la pila 10 s y vuelve a ponerla. Si sigue igual, cámbialo.", t)

    # --- luces encendidas más de X minutos
    from .salir import es_luz_de_verdad
    for eid, st in list(casa.estados.items()):
        if not eid.startswith(("light.", "switch.")) or st.get("state") != "on":
            continue
        n = str((st.get("attributes") or {}).get("friendly_name") or eid)
        if not es_luz_de_verdad(eid, n):
            continue
        lleva = ahora - (st.get("desde") or ahora)
        if lleva > luz_max and not _movimiento_cerca(casa, eid, n, ahora, luz_max):
            apunta("Aparatos", "aviso", "encendida:" + eid, f"«{n}» lleva {_hace(lleva)} encendida",
                   "Si no hay nadie, apágala.", eid)

    # --- pilas
    try:
        from . import sabe

        for p in sabe.pilas(casa):
            clave = f"pila:{p['eid']}"
            if p["pila"] <= sabe.PILA_MUERTA:
                apunta("Pilas", "mal", clave, f"«{p['nombre']}»: pila al {round(p['pila'])} % (ya puede fallar)",
                       "Cambia la pila.", p["eid"])
            elif p["pila"] <= pila_baja:
                apunta("Pilas", "aviso", clave, f"«{p['nombre']}»: pila al {round(p['pila'])} %",
                       "Cámbiala pronto.", p["eid"])
            elif p["quedan_dias"] is not None and p["quedan_dias"] <= dias_pila:
                apunta("Pilas", "aviso", clave, f"«{p['nombre']}»: al ritmo que baja, le quedan unos {p['quedan_dias']} días "
                       f"(ahora {round(p['pila'])} %)", "Ten una pila a mano.", p["eid"])
    except Exception as exc:  # noqa: BLE001  — la ITV sigue aunque falle una parte
        apunta("Pilas", "info", "pilas:error", f"no pude mirar las pilas ({exc})")

    # --- aparatos que no hicieron caso hoy
    from . import diagnostico

    # «no respondió a una orden» NO se avisa: lo que recibe órdenes es de corriente (luces, persianas, enchufes)
    # y de eso solo se avisa si desaparece del Zigbee o una luz se queda encendida (regla de la casa).

    # --- autos
    if getattr(casa, "autos", None):
        try:
            for a in diagnostico.revisar(casa.autos, casa, ahora):
                if a.get("aparatos"):
                    continue          # «no hacen caso»: ya contado arriba
                for nivel_auto, nivel_itv in (("error", "mal"), ("aviso", "aviso")):
                    ps = [p for p in a["problemas"] if p["nivel"] == nivel_auto]
                    if not ps:
                        continue
                    if a.get("activa", True):
                        extra = f" (y {len(ps) - 1} más)" if len(ps) > 1 else ""
                        arr = next((p["arreglo"] for p in ps if p.get("arreglo")), None)
                        apunta("Autos", nivel_itv, f"auto:{a['id']}:{nivel_auto}", f"Auto «{a['nombre']}»: {ps[0]['texto']}{extra}",
                               ps[0].get("como") or "Ábrela en Autos → Diagnóstico.", None,
                               _texto_auto(casa, arr) if arr else "")
                    elif nivel_auto == "error":
                        apunta("Autos", "info", f"auto:{a['id']}:error", f"Auto apagada «{a['nombre']}»: {ps[0]['texto']}",
                               "Está apagada: no hace nada mientras no la enciendas. Arréglala antes de encenderla.")
                    break
        except Exception as exc:  # noqa: BLE001
            apunta("Autos", "info", "autos:error", f"no pude repasar las autos ({exc})")

    # --- panel
    if panel is not None:
        for eid in sorted(_ids_panel(panel)):
            if eid in casa.borradas:
                continue
            e = casa.estados.get(eid)
            if e is None:
                apunta("Panel", "aviso", f"panel:{eid}", f"El panel enseña «{eid}», que ya no existe",
                       "", eid, texto_arreglo(casa, eid))
            elif e.get("state") == "unavailable" and casa.fuente.get(eid) == "guardado":
                apunta("Panel", "info", f"panel:{eid}", f"El panel enseña «{nombre(eid)}», que no tiene datos en vivo",
                       "", eid, texto_arreglo(casa, eid))

    # lo visto se aparta hasta que se arregla (si vuelve a pasar, sale otra vez); lo pospuesto, hasta su hora
    ap = _aparte()
    presentes = {p["clave"] for p in puntos}
    cambio = False
    for c in [c for c in ap["vistos"] if c not in presentes]:
        ap["vistos"].pop(c); cambio = True
    for c in [c for c, hasta in ap["pospuestos"].items() if hasta <= ahora]:
        ap["pospuestos"].pop(c); cambio = True
    if cambio:
        _guardar_aparte(ap)
    apartados = [p for p in puntos if p["clave"] in ap["vistos"] or p["clave"] in ap["pospuestos"]]
    for p in apartados:
        p["apartado"] = "visto" if p["clave"] in ap["vistos"] else "pospuesto"
        p["hasta"] = ap["pospuestos"].get(p["clave"])
    puntos = [p for p in puntos if "apartado" not in p]
    orden = {"mal": 0, "aviso": 1, "info": 2}
    puntos.sort(key=lambda p: (orden[p["nivel"]], p["grupo"], p["texto"].lower()))
    cuenta = {n: sum(1 for p in puntos if p["nivel"] == n) for n in orden}
    return {"hora": ahora, "puntos": puntos, "cuenta": cuenta, "ignorados": len(ign), "apartados": apartados,
            "nota": "" if ahora - arranco > callado_pilas else
            f"IALABHOME arrancó hace {_hace(ahora - arranco)}: los aparatos de pilas callados se miran pasadas "
            f"{round(callado_pilas / HORA)} h."}


def avisos_al_momento(r: dict, avisados: dict, nombre_casa: str = "") -> list[str]:
    """Lo NUEVO que se ha estropeado (comunicación y aparatos) y lo que se ha arreglado desde la última vez.
    «avisados» (clave → texto) se actualiza: cada cosa se avisa una sola vez. Lo de Zigbee entero lo avisa el vigía."""
    casa_n = nombre_casa or "IALABHOME"
    ahora = {p["clave"]: p for p in r["puntos"]
             if p["grupo"] in ("Comunicación", "Aparatos") and p["nivel"] in ("mal", "aviso")
             and not p["clave"].startswith(("zigbee:mqtt", "zigbee:puente"))}
    msgs = []
    for clave, p in ahora.items():
        if clave not in avisados:
            msgs.append(f"⚠️ {casa_n}: {p['texto']}" + (f"\nQué hacer: {p['como']}" if p.get("como") else ""))
            avisados[clave] = p["texto"]
    for p in r.get("apartados") or []:
        if p["apartado"] == "pospuesto":
            avisados.pop(p["clave"], None)        # al acabar el plazo, si sigue, se avisa otra vez
        else:
            avisados.setdefault(p["clave"], p["texto"])
    apartados = {p["clave"] for p in r.get("apartados") or []}
    for clave in [c for c in avisados if c not in ahora and c not in apartados]:
        if " sin decir nada" in avisados[clave] or clave.startswith("encendida:"):
            # avisos viejos, y luces: que se apague una luz no hace falta avisarlo (y al reiniciar la casa
            # vuelve a contar el tiempo encendida desde cero: el «ya está bien» sería falso)
            avisados.pop(clave)
            continue
        msgs.append(f"✅ {casa_n}: ya está bien — {avisados.pop(clave)}")
    return msgs


def texto_aviso(r: dict, nombre_casa: str = "") -> str:
    """El resumen para Telegram: solo lo que está mal o en aviso."""
    malos = [p for p in r["puntos"] if p["nivel"] in ("mal", "aviso")]
    if not malos:
        return ""
    cab = f"🔧 ITV de {nombre_casa or 'la casa'}: {len(malos)} {'cosa' if len(malos) == 1 else 'cosas'} por mirar"
    lineas = [("🔴 " if p["nivel"] == "mal" else "🟡 ") + p["texto"] for p in malos[:15]]
    if len(malos) > 15:
        lineas.append(f"… y {len(malos) - 15} más (míralo en IALABHOME → Qué pasa → ITV).")
    return cab + "\n" + "\n".join(lineas)


# --- arreglos que hace IALABHOME sola (botón «Arreglar»)
SIN_VIVO = ("copia", "guardado", "nada")


def _palabras(t: str) -> list[str]:
    import re
    import unicodedata

    t = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()
    return [p for p in re.split(r"[^a-z0-9]+", t) if p]


def sustituto(casa, eid: str) -> str | None:
    """El aparato vivo que hace lo mismo que uno que ya no da datos: mismo tipo y el mismo nombre."""
    from .dispositivos import categoria

    dominio, _, obj = eid.partition(".")
    viejo = casa.vista(eid)["nombre"] if eid in casa.estados else None
    claves = _palabras(viejo or obj)
    if not claves:
        return None
    mejores = []
    for otro, f in list(casa.fuente.items()):
        if otro == eid or not otro.startswith(dominio + ".") or f in SIN_VIVO:
            continue
        e = casa.estados.get(otro) or {}
        if e.get("state") in ("unavailable", None):
            continue
        nom = casa.vista(otro)["nombre"]
        texto = _palabras(nom) + _palabras(otro.partition(".")[2])
        if all(c in texto for c in claves):
            # primero el control principal (no «bloqueo infantil», «sobrecarga»…), luego el nombre más corto
            principal = categoria(otro, nom, e.get("attributes") or {}) in ("control", "sensor")
            mejores.append((0 if principal else 1, len(texto), otro))
    mejores.sort()
    return mejores[0][-1] if mejores else None


def texto_arreglo(casa, eid: str) -> str:
    otro = sustituto(casa, eid)
    if otro:
        return f"Cambiarlo por «{casa.vista(otro)['nombre']}» ({otro}), que sí da datos"
    return "Quitarlo del panel"


def _cambiar_en_panel(o, viejo: str, nuevo: str | None):
    """Pone «nuevo» donde el panel tenía «viejo» (o lo quita si nuevo es None). Devuelve el panel cambiado."""
    if isinstance(o, list):
        out = []
        for x in o:
            if x == viejo or (isinstance(x, dict) and x.get("entity") == viejo and "type" not in x):
                if nuevo:
                    out.append(nuevo if isinstance(x, str) else {**x, "entity": nuevo})
                continue
            if isinstance(x, dict) and x.get("entity") == viejo and "type" in x and not nuevo:
                continue                     # una tarjeta de un solo aparato: fuera entera
            out.append(_cambiar_en_panel(x, viejo, nuevo))
        return out
    if isinstance(o, dict):
        d = {}
        for k, v in o.items():
            if k == "entity" and v == viejo and nuevo:
                d[k] = nuevo
            else:
                d[k] = _cambiar_en_panel(v, viejo, nuevo)
        return d
    return o


def _texto_auto(casa, arr: dict) -> str:
    por = arr["por"]
    nom = casa.vista(por)["nombre"] if por in casa.estados else por
    return f"En la auto, cambiar «{arr['cambiar']}» por «{nom}» ({por})"


def arreglar(casa, clave: str, panel: dict) -> tuple[str, dict | None]:
    """Hace el arreglo de ese aviso. Devuelve (qué ha hecho, panel nuevo si cambia el panel)."""
    if clave.startswith("panel:"):
        eid = clave[6:]
        otro = sustituto(casa, eid)
        nuevo = _cambiar_en_panel(panel, eid, otro)
        if otro:
            return f"Cambiado en el panel «{eid}» por «{otro}»", nuevo
        return f"Quitado del panel «{eid}»", nuevo
    if clave.startswith("auto:"):
        from . import diagnostico

        rid = clave.split(":")[1]
        for a in diagnostico.revisar(casa.autos, casa):
            if a["id"] != rid:
                continue
            arr = next((p["arreglo"] for p in a["problemas"] if p.get("arreglo")), None)
            if arr:
                casa.autos.arreglar(rid, arr["cambiar"], arr["por"])
                return f"Auto «{a['nombre']}»: cambiado «{arr['cambiar']}» por «{arr['por']}»", None
        raise ValueError("esa auto ya no tiene nada que arreglar solo")
    raise ValueError("este aviso no se puede arreglar solo")
