"""Pasa una casa de la IALABHOME anterior a esta, con todos sus aparatos y los mismos nombres.

    python herramientas/migrar_anterior.py --vieja /opt/ialabhome --datos /opt/ialabhome_nueva/datos [--prueba]

Lee la carpeta datos/ de la instalación anterior (no la cambia) y escribe en --datos:
  - anterior/: lo que la otra sabía (aparatos, autos, ayudantes, mandos, valores);
  - registro.json: el mismo nombre interno para cada aparato (Zigbee, Tuya, WattSeek, estación);
  - integraciones.json y sus claves: las cuentas y aparatos que ya funcionaban;
  - panel, nombres, contraseña de entrada, autos encendidas, historia solar, sesión de Alexa.

Con --prueba deja la nueva lista para probarla al lado de la vieja sin estorbar: usa el servidor
MQTT de la vieja, no arranca Zigbee ni el túnel, no manda Telegram ni habla por Alexa, no se
conecta a lo que solo admite una conexión (Tuya, Sonoff, WattSeek), todas las autos apagadas,
sin tablet, y en el puerto 8126.

No escribe ninguna clave en pantalla.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

MARCA = "@secreto"


def _json(p: Path, defecto):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def entradas_completas(vieja_datos: Path, secretos_viejos: dict) -> list[dict]:
    """Las cuentas de la instalación anterior con sus claves puestas (en memoria)."""
    datos = _json(vieja_datos / "importado" / "ha_config_entries.json", {})

    def poner(nodo, ruta):
        if isinstance(nodo, dict):
            for k in list(nodo):
                if nodo[k] == MARCA:
                    v = secretos_viejos.get(f"ha{ruta}/{k}".casefold())   # el almacén guarda los nombres en minúsculas
                    nodo[k] = json.loads(v) if v else None
                else:
                    poner(nodo[k], f"{ruta}/{k}")
        elif isinstance(nodo, list):
            for i, v in enumerate(nodo):
                poner(v, f"{ruta}/{i}")

    entradas = (datos.get("data") or {}).get("entries") or []
    for e in entradas:
        poner(e, f"/{e.get('entry_id')}")
    return entradas


def entrada(entradas: list[dict], dominio: str) -> dict | None:
    return next((e for e in entradas if e.get("domain") == dominio and not e.get("disabled_by")), None)


def registro(entidades: list[dict]) -> dict[str, dict[str, str]]:
    """{plataforma nueva: {único: entity_id}} a partir de los aparatos de la anterior."""
    r: dict[str, dict[str, str]] = {"zigbee": {}, "wattseek": {}, "tuya": {}, "ecowitt": {}}
    for e in entidades:
        u, eid, plat = str(e.get("unique_id") or ""), e.get("entity_id"), e.get("platform")
        if not u or not eid:
            continue
        if plat == "mqtt":
            r["zigbee"][u] = eid
        elif plat == "wattseek":
            r["wattseek"][u] = eid
        elif plat == "localtuya" and u.startswith("local_"):
            r["tuya"][u[len("local_"):]] = eid
        elif plat == "ecowitt" and "-" in u:
            r["ecowitt"][u.split("-", 1)[1]] = eid
    return r


def solar(entidades: list[dict], ajustes_viejos: dict) -> dict:
    """Las placas como las llevaba la anterior: el flujo de la WattSeek y sus ajustes."""
    ids = {e["unique_id"]: e["entity_id"] for e in entidades if e.get("platform") == "wattseek" and e.get("unique_id")}
    cual = {"produccion": "generationpower", "consumo": "usepower", "red": "gridpower",
            "bateria": "realtimesoc", "bateria_potencia": "batterypower"}
    cfg: dict = {k: eid for k, c in cual.items() for u, eid in ids.items() if u.endswith("_flow_" + c)}
    cfg.update({"bateria_voltios": eid for u, eid in ids.items() if u.endswith("_battery_information_battery_voltage")})
    if cfg:
        cfg.update({"red_signo": "venta", "bateria_signo": "descarga"})
    for clave in ("kwp", "aires", "aire_w", "radiacion", "radiacion_buena", "bateria_v_alto", "bateria_v_medio"):
        if ajustes_viejos.get("solar_" + clave) not in (None, ""):
            cfg[clave] = ajustes_viejos["solar_" + clave]
    return cfg


def tuya(ent: dict | None) -> list[dict]:
    if not ent:
        return []
    salida = []
    for dev_id, ap in ((ent.get("data") or {}).get("devices") or {}).items():
        salida.append({"id": dev_id, "ip": ap.get("host", ""), "clave": ap.get("local_key") or "",
                       "version": str(ap.get("protocol_version") or "3.3"),
                       "nombre": ap.get("friendly_name") or dev_id, "entities": ap.get("entities") or []})
    return salida


def poner_integraciones(ent: list[dict], entidades: list[dict], aparatos: list[dict], destino: Path, ajv: dict,
                        poner, secretos=None, prueba: bool = False) -> None:
    """Las cuentas de la instalación de antes (Tuya, Broadlink, placas, IAMMETER, Telegram, eWeLink, Alexa,
    WattSeek). Lo usan este paso y el de traer una copia de Home Assistant (home/importar_hass.py)."""
    lt = entrada(ent, "localtuya")
    if lt:
        poner("tuya", not prueba, {"aparatos": tuya(lt)})   # un Tuya solo admite una conexión: no a la vez que la vieja
    # mandos Broadlink: solo si la casa de antes los tenía (integración o mandos por infrarrojos de SmartIR)
    if entrada(ent, "broadlink") or any((destino / "smartir").glob("*.json")):
        poner("broadlink", True, {})
    cfg_solar = solar(entidades, ajv)
    if cfg_solar.get("produccion"):
        poner("solar", True, cfg_solar)
    ip_iam = next((a.get("configuration_url", "").split("//", 1)[-1].strip("/") for a in aparatos
                   if a.get("manufacturer") == "IAMMETER" and a.get("configuration_url")), "")
    if ip_iam:
        poner("iammeter", True, {"ip": ip_iam})
    tg = entrada(ent, "telegram_bot")
    if tg:
        chats = [str((s.get("data") or {}).get("chat_id")) for s in tg.get("subentries") or []
                 if s.get("subentry_type") == "allowed_chat_ids" and (s.get("data") or {}).get("chat_id")]
        poner("telegram", True, {"token": (tg.get("data") or {}).get("api_key") or "", "chats": ",".join(chats)})
    so = entrada(ent, "sonoff")
    if so:
        d = so.get("data") or {}
        poner("ewelink", True, {"usuario": d.get("username") or "", "clave": d.get("password") or "",
                                "pais": d.get("country_code") or "+34"})
    al = entrada(ent, "alexa_media")
    if al:
        d = al.get("data") or {}
        dominio = d.get("url") or "amazon.es"
        poner("alexa", True, {"dominio": dominio if dominio in ("amazon.es", "amazon.com", "amazon.de", "amazon.fr",
                                                                          "amazon.it", "amazon.co.uk") else "amazon.es",
                                         "correo": d.get("email") or "", "clave": d.get("password") or ""})
        if d.get("oauth") and secretos is not None:
            secretos.set("integ.alexa.oauth", json.dumps(d["oauth"]))
    ws = entrada(ent, "wattseek")
    if ws:
        d = ws.get("data") or {}
        poner("wattseek", True, {"usuario": d.get("username") or "", "clave": d.get("password") or "",
                                 "region": d.get("region") if d.get("region") in ("eu", "global") else "eu"})


def coordinador(raiz_vieja: Path) -> str:
    try:
        import yaml

        cfg = yaml.safe_load((raiz_vieja / "zigbee" / "data" / "configuration.yaml").read_text(encoding="utf-8")) or {}
        return str((cfg.get("serial") or {}).get("port") or "")
    except Exception:  # noqa: BLE001
        return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vieja", required=True, help="carpeta de la IALABHOME anterior (la que tiene datos/)")
    ap.add_argument("--datos", required=True, help="carpeta datos/ de esta IALABHOME (se crea)")
    ap.add_argument("--prueba", action="store_true", help="para probarla al lado de la vieja sin estorbar")
    ap.add_argument("--direccion", default="", help="dirección de fuera (túnel), p. ej. https://micasa.ejemplo.es")
    args = ap.parse_args()

    vieja = Path(args.vieja)
    vd = vieja / "datos"
    nd = Path(args.datos)
    if not (vd / "importado" / "entidades.json").is_file():
        print(f"No encuentro una instalación anterior en {vieja}")
        return 1
    nd.mkdir(parents=True, exist_ok=True)
    os.environ["IALABHOME_DATOS"] = str(nd)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from home import integraciones
    from home.secreto import SecureSecretStore

    # 1. lo que la anterior sabía
    destino = nd / "anterior"
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(vd / "importado", destino)
    for nombre in ("acceso.json", "panel.json", "nombres.json", "autos_editadas.json", "autos_historial.json",
                   "broadlink_estados.json", "solar.json"):
        if (vd / nombre).is_file():
            shutil.copy2(vd / nombre, nd / nombre)
    for carpeta in ("local", "alexa", "panel_copias"):
        if (vd / carpeta).is_dir():
            if (nd / carpeta).exists():
                shutil.rmtree(nd / carpeta)
            shutil.copytree(vd / carpeta, nd / carpeta)
    activas = _json(vd / "autos_ialabhome.json", {"activas": {}})
    (nd / "autos_ialabhome.json").write_text(json.dumps({"activas": {}} if args.prueba else activas,
                                                       ensure_ascii=False, indent=1), encoding="utf-8")

    # 2. claves: las de antes tal cual (la tablet, el túnel…) y las de cada integración
    secretos_viejos = _json(vd / "secretos.json", {})
    fichero_secretos = nd / "secretos.json"
    fichero_secretos.write_text(json.dumps(secretos_viejos, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(fichero_secretos, 0o600)
    except OSError:
        pass
    secretos = SecureSecretStore()

    # 3. el mismo nombre interno para cada aparato
    entidades = _json(vd / "importado" / "entidades.json", [])
    reg = registro(entidades)
    (nd / "registro.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")

    # 4. integraciones
    ajv = _json(vd / "config.json", {})
    ent = entradas_completas(vd, secretos_viejos)
    hecho: list[str] = []

    def poner(nombre: str, activa: bool, valores: dict) -> None:
        integraciones.guardar(nombre, activa, valores, secretos)
        hecho.append(f"{nombre}{'' if activa else ' (apagada)'}")

    poner("mqtt", True, {"usuario": ajv.get("mqtt_usuario") or "mqtt", "clave": secretos_viejos.get("mqtt_clave") or "",
                         "externo": f"127.0.0.1:{int(ajv.get('mqtt_puerto') or 1883)}" if args.prueba else ""})
    poner("zigbee", not args.prueba, {"coordinador": coordinador(vieja), "adaptador": "auto"})
    poner_integraciones(ent, entidades, _json(vd / "importado" / "aparatos.json", []), destino, ajv, poner,
                        secretos, args.prueba)
    if reg["ecowitt"]:
        poner("estacion", True, {"tipo": "ecowitt", "ip": ajv.get("ecowitt_ip") or ""})
    poner("tiempo", True, {})
    if secretos_viejos.get("cloudflare_tunel_token"):
        poner("tunel", not args.prueba and bool(ajv.get("tunel_propio")),
              {"token": secretos_viejos["cloudflare_tunel_token"], "direccion": args.direccion})

    # 5. ajustes generales
    cfg_ha = _json(destino / "config.json", {})
    nuevo = {"puerto": 8126 if args.prueba else int(ajv.get("puerto") or 8123),
             "escuchar_en": ajv.get("escuchar_en") or "0.0.0.0",
             "mqtt_puerto": int(ajv.get("mqtt_puerto") or 1883), "z2m_base": ajv.get("z2m_base") or "zigbee2mqtt",
             "appdaemon_propio": bool(ajv.get("appdaemon_propio")) and not args.prueba,
             "panel_tablet": ajv.get("panel_tablet") or "piso", "configurada": True}
    if cfg_ha.get("latitude") is not None:
        nuevo["ubicacion"] = {"lat": cfg_ha["latitude"], "lon": cfg_ha["longitude"]}
        if cfg_ha.get("location_name"):
            nuevo["nombre_casa"] = cfg_ha["location_name"]
    viejo_nuevo = _json(nd / "config.json", {})
    (nd / "config.json").write_text(json.dumps({**viejo_nuevo, **nuevo}, ensure_ascii=False, indent=1), encoding="utf-8")

    print("Hecho" + (" (para probar al lado de la vieja)" if args.prueba else "") + ":")
    print("  aparatos con su nombre de siempre: " + ", ".join(f"{k} {len(v)}" for k, v in reg.items()))
    print("  integraciones: " + ", ".join(hecho))
    print(f"  autos de antes: {len(_json(destino / 'autos_scripts.json', {}).get('autos') or [])}"
          f" (+{len(_json(destino / 'autos_extra.json', {}).get('autos') or [])} aparte)")
    print(f"  pantalla en el puerto {nuevo['puerto']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
