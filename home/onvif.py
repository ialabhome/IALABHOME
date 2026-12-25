"""ONVIF: el idioma estándar de las cámaras y grabadores IP. Todo local, sin librerías de fuera.

Para el menú Cámaras: encontrar las cámaras de la red (WS-Discovery) y sacar de cada una quién es,
sus canales y la dirección de foto y de vídeo, para añadirla sin buscar en manuales.
Usuario y clave con WS-Security (digest con nonce y hora, corrigiendo la hora si la cámara va mal).
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

NS = {
    "s": "http://www.w3.org/2003/05/soap-envelope",
    "tds": "http://www.onvif.org/ver10/device/wsdl",
    "trt": "http://www.onvif.org/ver10/media/wsdl",
    "timg": "http://www.onvif.org/ver20/imaging/wsdl",
    "tt": "http://www.onvif.org/ver10/schema",
}


class ErrorOnvif(Exception):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _buscar(nodo, nombre: str):
    for x in nodo.iter():
        if _local(x.tag) == nombre:
            return x
    return None


def _todos(nodo, nombre: str):
    return [x for x in nodo.iter() if _local(x.tag) == nombre]


def _texto(nodo, nombre: str, defecto: str = "") -> str:
    x = _buscar(nodo, nombre)
    return (x.text or "").strip() if x is not None and x.text else defecto


def _xml(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def descubrir(espera: float = 4.0, ip_local: str | None = None) -> list[dict]:
    """WS-Discovery: las cámaras y grabadores ONVIF de la red contestan con su dirección."""
    msg = (f'<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
           f'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
           f'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:{uuid.uuid4()}</w:MessageID>'
           f'<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
           f'<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
           f'<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>').encode()
    if ip_local:
        locales = [ip_local]
    else:                     # por cada tarjeta de red de casa (en un PC con varias, la búsqueda sale por todas)
        try:
            from .inversor import ips_propias
            locales = ips_propias() or [""]
        except Exception:  # noqa: BLE001
            locales = [""]
    socks = []
    for ip in locales:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        try:
            if ip:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
                s.bind((ip, 0))
            for _ in range(2):
                s.sendto(msg, ("239.255.255.250", 3702))
            socks.append(s)
        except OSError:
            s.close()
    vistos: dict[str, dict] = {}
    try:
        fin = time.time() + espera
        while time.time() < fin and socks:
            d = q = None
            for s in socks:
                try:
                    d, q = s.recvfrom(65535)
                    break
                except socket.timeout:
                    continue
            if d is None:
                continue
            t = d.decode("utf-8", "replace")
            xa = (re.findall(r"XAddrs>([^<]+)<", t) or [""])[0].split()
            sc = " ".join(re.findall(r"Scopes>([^<]+)<", t))
            url = next((x for x in xa if q[0] in x), xa[0] if xa else "")
            nombre = re.findall(r"onvif://www\.onvif\.org/name/(\S+)", sc)
            hw = re.findall(r"onvif://www\.onvif\.org/hardware/(\S+)", sc)
            vistos[q[0]] = {"ip": q[0], "url": url, "nombre": urllib.parse.unquote(nombre[0]) if nombre else "",
                            "modelo": urllib.parse.unquote(hw[0]) if hw else ""}
    finally:
        for s in socks:
            s.close()
    return sorted(vistos.values(), key=lambda x: tuple(int(p) for p in x["ip"].split(".")))


class Onvif:
    def __init__(self, url: str, usuario: str = "", clave: str = "", espera: float = 6.0) -> None:
        self.url, self.usuario, self.clave, self.espera = url, usuario, clave, espera
        self.desfase = 0.0             # hora de la cámara - hora de aquí (para el digest)
        self.servicios: dict[str, str] = {}
        self._hora_hecha = False

    def _seguridad(self) -> str:
        if not self.usuario:
            return ""
        nonce = os.urandom(16)
        creado = datetime.fromtimestamp(time.time() + self.desfase, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        digest = base64.b64encode(hashlib.sha1(nonce + creado.encode() + self.clave.encode()).digest()).decode()
        return ('<s:Header><Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
                f'<UsernameToken><Username>{_xml(self.usuario)}</Username>'
                f'<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">{digest}</Password>'
                f'<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce>'
                f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{creado}</Created>'
                '</UsernameToken></Security></s:Header>')

    def llamar(self, servicio: str, cuerpo: str, con_clave: bool = True):
        if con_clave and not self._hora_hecha:
            self.hora()
        url = self.servicios.get(servicio) or self.url
        sobre = (f'<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="{NS["s"]}" xmlns:tds="{NS["tds"]}" '
                 f'xmlns:trt="{NS["trt"]}" xmlns:timg="{NS["timg"]}" xmlns:tt="{NS["tt"]}">'
                 f'{self._seguridad() if con_clave else ""}<s:Body>{cuerpo}</s:Body></s:Envelope>').encode()
        pet = urllib.request.Request(url, data=sobre, headers={"Content-Type": "application/soap+xml; charset=utf-8"})
        try:
            with urllib.request.urlopen(pet, timeout=self.espera) as r:
                datos = r.read()
        except urllib.error.HTTPError as exc:
            raiz = _parse(exc.read())
            motivo = (_texto(raiz, "Text") or _texto(raiz, "Value")) if raiz is not None else ""
            if exc.code == 401 or "auth" in motivo.lower() or "sender" in motivo.lower():
                raise ErrorOnvif("usuario o clave mal (o el usuario no tiene permiso ONVIF)") from None
            raise ErrorOnvif(motivo or f"HTTP {exc.code}") from None
        except OSError as exc:
            raise ErrorOnvif(f"no contesta: {exc}") from None
        raiz = _parse(datos)
        if raiz is None:
            raise ErrorOnvif("respuesta que no es ONVIF")
        if _buscar(raiz, "Fault") is not None:
            raise ErrorOnvif(_texto(raiz, "Text") or "la cámara dice que no")
        return raiz

    def hora(self) -> None:
        self._hora_hecha = True
        try:
            r = self.llamar("device", "<tds:GetSystemDateAndTime/>", con_clave=False)
            u = _buscar(r, "UTCDateTime")
            if u is not None:
                f = {k: int(_texto(u, k, "0")) for k in ("Year", "Month", "Day", "Hour", "Minute", "Second")}
                suya = datetime(f["Year"], f["Month"], f["Day"], f["Hour"], f["Minute"], f["Second"], tzinfo=timezone.utc).timestamp()
                self.desfase = suya - time.time()
        except (ErrorOnvif, ValueError):
            pass

    def info(self) -> dict:
        r = self.llamar("device", "<tds:GetDeviceInformation/>")
        return {k: _texto(r, k) for k in ("Manufacturer", "Model", "FirmwareVersion", "SerialNumber")}

    def cargar_servicios(self) -> dict:
        try:
            r = self.llamar("device", "<tds:GetServices><tds:IncludeCapability>false</tds:IncludeCapability></tds:GetServices>")
            for s in _todos(r, "Service"):
                ns, x = _texto(s, "Namespace"), _texto(s, "XAddr")
                for clave, trozo in (("media", "ver10/media"), ("ptz", "ver20/ptz"), ("imaging", "ver20/imaging"),
                                     ("events", "ver10/events"), ("device", "ver10/device")):
                    if trozo in ns and x:
                        self.servicios[clave] = x
        except ErrorOnvif:
            r = self.llamar("device", "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>")
            for clave, nombre in (("media", "Media"), ("ptz", "PTZ"), ("imaging", "Imaging"), ("events", "Events")):
                n = _buscar(r, nombre)
                if n is not None and _texto(n, "XAddr"):
                    self.servicios[clave] = _texto(n, "XAddr")
        base = urllib.parse.urlparse(self.url)          # muchas ponen su IP interna: se usa la que contesta
        for k, v in list(self.servicios.items()):
            self.servicios[k] = urllib.parse.urlparse(v)._replace(netloc=base.netloc).geturl()
        return dict(self.servicios)

    def perfiles(self) -> list[dict]:
        r = self.llamar("media", "<trt:GetProfiles/>")
        sal = []
        for p in _todos(r, "Profiles"):
            res = _buscar(p, "Resolution")
            vsc = _buscar(p, "VideoSourceConfiguration")
            fuente = _buscar(vsc, "SourceToken") if vsc is not None else None
            sal.append({"token": p.get("token", ""), "nombre": _texto(p, "Name"),
                        "ancho": int(_texto(res, "Width", "0")) if res is not None else 0,
                        "alto": int(_texto(res, "Height", "0")) if res is not None else 0,
                        "ptz": _buscar(p, "PTZConfiguration") is not None,
                        "fuente": (fuente.text or "").strip() if fuente is not None and fuente.text else ""})
        return sal

    def url_foto(self, perfil: str) -> str:
        r = self.llamar("media", f"<trt:GetSnapshotUri><trt:ProfileToken>{_xml(perfil)}</trt:ProfileToken></trt:GetSnapshotUri>")
        return self._arreglar_ip(_texto(r, "Uri"))

    def url_video(self, perfil: str) -> str:
        r = self.llamar("media", "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol>"
                                 f"</tt:Transport></trt:StreamSetup><trt:ProfileToken>{_xml(perfil)}</trt:ProfileToken></trt:GetStreamUri>")
        return self._arreglar_ip(_texto(r, "Uri"))

    def _arreglar_ip(self, uri: str) -> str:
        if not uri:
            return ""
        ip = urllib.parse.urlparse(self.url).hostname
        p = urllib.parse.urlparse(uri)
        if p.hostname and p.hostname != ip:
            uri = p._replace(netloc=p.netloc.replace(p.hostname, ip)).geturl()
        return uri

    def ir_cut(self, fuente: str) -> str | None:
        """Modo día/noche (filtro IR): ON, OFF, AUTO; None si la cámara no lo deja ver."""
        try:
            r = self.llamar("imaging", f"<timg:GetImagingSettings><timg:VideoSourceToken>{_xml(fuente)}</timg:VideoSourceToken></timg:GetImagingSettings>")
        except ErrorOnvif:
            return None
        return _texto(r, "IrCutFilter") or None


def ficha(url: str, usuario: str = "", clave: str = "") -> dict:
    """Quién es la cámara, sus canales y la mejor dirección para la foto (HTTP si la da; si no, RTSP del canal pequeño)."""
    o = Onvif(url, usuario, clave)
    o.cargar_servicios()
    try:
        info = o.info()
    except ErrorOnvif:
        info = {}
    perfiles = o.perfiles()
    if not perfiles:
        raise ErrorOnvif("la cámara no tiene ningún canal de vídeo")
    por_tam = sorted(perfiles, key=lambda p: p["ancho"] or 99999)
    url_foto = ""
    for p in por_tam:
        try:
            url_foto = o.url_foto(p["token"])
        except ErrorOnvif:
            url_foto = ""
        if url_foto:
            break
    videos = []
    for p in perfiles:
        try:
            v = o.url_video(p["token"])
        except ErrorOnvif:
            v = ""
        if v:
            videos.append({"nombre": p["nombre"], "ancho": p["ancho"], "alto": p["alto"], "url": v})
    peq = min(videos, key=lambda v: v["ancho"] or 99999) if videos else None
    ir = o.ir_cut(por_tam[0]["fuente"]) if por_tam[0].get("fuente") and "imaging" in o.servicios else None
    return {"marca": info.get("Manufacturer", ""), "modelo": info.get("Model", ""), "firmware": info.get("FirmwareVersion", ""),
            "canales": videos, "url_foto": url_foto, "url_video": peq["url"] if peq else "",
            "url": url_foto or (peq["url"] if peq else ""),
            "ptz": "ptz" in o.servicios and any(p["ptz"] for p in perfiles), "dia_noche": ir}


def _parse(datos: bytes):
    try:
        return ET.fromstring(datos)
    except ET.ParseError:
        return None
