"""Voz de IALABHOME: un micro y un altavoz USB enchufados al propio equipo de IALABHOME.

Se activa en Ajustes → Voz. Todo pasa en este equipo y sin internet: Vosk entiende lo que dices
(con los nombres de tus aparatos como vocabulario) y Piper contesta. El audio no sale de aquí.
Se llama por su nombre («IALAB, apaga la luz del salón») o con el nombre, un pitido y la orden.

La primera vez baja el modelo de español de Vosk y una voz de Piper a datos/voz/ (las direcciones
están en los ajustes y se pueden cambiar). Necesita arecord/aplay (alsa-utils): solo Linux.
"""
from __future__ import annotations

import io
import json
import math
import queue
import re
import shutil
import struct
import subprocess
import threading
import time
import unicodedata
import urllib.request
import wave
import zipfile
from pathlib import Path

from . import config
from . import consulta as _consulta

VERBOS = ("enciende encender apaga apagar sube subir baja bajar abre abrir cierra cerrar para parar pon poner "
          "activa activar desactiva desactivar conecta desconecta cambia ajusta todo todas todos toda la el los "
          "las lo del de en al a y por ciento grados con sin mi mis ya luz luces persiana persianas cortina "
          "cortinas aire enchufe ventilador tele televisión radiador calefacción música modo escena").split()
NUMEROS = {"cero": 0, "uno": 1, "una": 1, "un": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
           "quince": 15, "dieciséis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
           "veintiuno": 21, "veintidós": 22, "veintitrés": 23, "veinticuatro": 24, "veinticinco": 25,
           "veintiséis": 26, "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30,
           "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90,
           "cien": 100}
# inglés y portugués: las palabras de las órdenes y los números que oye Vosk
VERBOS_IDI = {
    "es": VERBOS,
    "en": tuple(("turn switch on off open close raise lower stop set put start activate deactivate change all the "
                 "a an to of in and at by percent degrees with without my please light lights blind blinds curtain "
                 "curtains air conditioner plug fan tv television heater heating music mode scene up down").split()),
    "pt": tuple(("liga ligar desliga desligar acende acender apaga apagar sobe subir baixa baixar abre abrir fecha "
                 "fechar para parar põe pôr ativa ativar desativa desativar muda ajusta todo toda todos todas o a os "
                 "as do da dos das de em no na ao e por cento graus com sem meu minha luz luzes persiana persianas "
                 "cortina cortinas ar condicionado tomada ventilador tv televisão aquecedor aquecimento música modo "
                 "cena").split()),
}
# «revisa tu web / la casa / todo»: el repaso (home/repaso.py) también tiene que poder oírse
REPASO_IDI = {
    "es": tuple("revisa repasa comprueba tu web casa programa sistema todo toda".split()),
    "en": tuple("review check your the home house website system everything all".split()),
    "pt": tuple("revise verifique confira a o sua seu casa sistema tudo desligue ligue baixe suba feche abra".split()),
}

NUMEROS_IDI = {
    "es": NUMEROS,
    "en": {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
           "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
           "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100},
    "pt": {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "quatro": 4, "cinco": 5, "seis": 6,
           "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14,
           "quatorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19,
           "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60, "setenta": 70, "oitenta": 80,
           "noventa": 90, "cem": 100},
}
UNE = {"es": "y", "en": "", "pt": "e"}      # «treinta y cinco», «thirty five», «trinta e cinco»
# lo que se baja la primera vez en cada idioma (si en Ajustes se dejó la dirección de español de serie)
MODELOS = {
    "es": ("https://alphacephei.com/vosk/models/vosk-model-small-es-0.42.zip",
           "https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx"),
    "en": ("https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
           "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx"),
    "pt": ("https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip",
           "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx"),
}
COMO_SUENA = {"es": "ia lab, ya lab, y a lab, i a lab", "en": "ia lab, eye a lab, i a lab, ya lab",
              "pt": "ia labs, ia la, i a labs, ia lapa"}     # el modelo portugués no tiene «lab»: estas sí
DOMINIOS = ("light", "switch", "cover", "climate", "fan", "scene", "script", "media_player", "lock",
            "input_boolean", "select", "vacuum", "button")


# --- texto (sin dependencias: se prueba en tests/test_voz.py) ---------------------------------------

_TILDES = {"a": "áâãà", "e": "éê", "i": "í", "o": "óôõ", "u": "ú"}


def plano(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def formas_de(como_suena: str, nombre: str) -> list[list[str]]:
    """«ia lab, ya lab» → [["ia", "lab"], ["ya", "lab"]]; vacío = el nombre tal cual."""
    f = [plano(x).split() for x in re.split(r"[,;\n]", como_suena or "") if x.strip()]
    propio = plano(nombre).split()
    return f + ([propio] if propio and propio not in f else [])        # el nombre tal cual, siempre


def nombre_al_principio(palabras: list[str], formas: list[list[str]]) -> int:
    """Cuántas palabras del principio son el nombre (0 = no empieza por el nombre)."""
    ws = [plano(x) for x in palabras]
    for f in formas:
        if f and ws[:len(f)] == f:
            return len(f)
    return 0


def nombre_en(resultado: list[dict], formas: list[list[str]], seguridad: float) -> tuple[list[dict], float]:
    """Las palabras de Vosk que son el nombre (y lo seguro que está de la última); ([], 0) si no está."""
    for i in range(len(resultado)):
        for f in formas:
            trozo = resultado[i:i + len(f)]
            if f and [plano(x["word"]) for x in trozo] == f:
                seg = float(trozo[-1].get("conf", 0))
                return (trozo if seg >= seguridad else []), seg
    return [], 0.0


# lo que el oído confunde al principio de una orden: «apagado despacho» es «apaga despacho» (nadie empieza así)
PARTICIPIOS_IDI = {
    "es": {"apagado": "apaga", "apagada": "apaga", "apagados": "apaga", "apagadas": "apaga",
           "encendido": "enciende", "encendida": "enciende", "encendidos": "enciende", "encendidas": "enciende",
           "abierto": "abre", "abierta": "abre", "cerrado": "cierra", "cerrada": "cierra",
           "subido": "sube", "subida": "sube", "bajado": "baja", "bajada": "baja"},
}
PREGUNTA_IDI = {"es": "qué", "en": "what", "pt": "qual", "pt-BR": "qual"}   # la palabra corta que el oído se come


def variantes_oidas(frase: str, idioma: str = "es") -> list[str]:
    """La frase tal cual y, detrás, cómo pudo ser: el participio del principio como orden, o con «qué» delante."""
    w = frase.split()
    if not w:
        return [frase]
    out = [frase]
    part = PARTICIPIOS_IDI.get(idioma, {})
    if w[0] in part:
        out.insert(0, " ".join([part[w[0]]] + w[1:]))
    q = PREGUNTA_IDI.get(idioma)
    if q and w[0] not in (q, q.replace("é", "e")) and w[0] not in part:
        out.append(f"{q} {frase}")
    return out


def palabras_de(nombres: list[str], idioma: str = "es") -> list[str]:
    vistas = set()
    for n in nombres:
        for w in re.findall(r"[a-záàâãéêíóôõúüçñ]+", n.lower()):
            if len(w) > 1 or w in ("a", "y", "e", "o"):
                vistas.add(w)
    return sorted(vistas | set(VERBOS_IDI.get(idioma, VERBOS)) | set(NUMEROS_IDI.get(idioma, NUMEROS))
                  | set(REPASO_IDI.get(idioma, REPASO_IDI["es"])) | set(_consulta.PALABRAS_VOZ.get(idioma, "").split()))


def con_cifras(t: str, idioma: str = "es") -> str:
    """«al cincuenta por ciento» → «al 50 por ciento»; «treinta y cinco», «thirty five», «trinta e cinco» → 35."""
    nums, une = NUMEROS_IDI.get(idioma, NUMEROS), UNE.get(idioma, "y")
    w = t.split()
    out = []
    i = 0
    while i < len(w):
        if w[i] in nums:
            n = nums[w[i]]
            if n >= 20 and n % 10 == 0:
                if une and i + 2 < len(w) and w[i + 1] == une and nums.get(w[i + 2], 99) < 10:
                    n += nums[w[i + 2]]
                    i += 2
                elif not une and i + 1 < len(w) and nums.get(w[i + 1], 99) < 10:
                    n += nums[w[i + 1]]
                    i += 1
            out.append(str(n))
        else:
            out.append(w[i])
        i += 1
    return " ".join(out)


def respuesta(r: dict, larga: bool) -> str:
    """Lo que dice en voz alta con lo que contesta una orden escrita."""
    if r.get("decir"):                                  # un repaso: ya viene dicho en corto
        return r["decir"]
    if r.get("pregunta"):
        return (r["pregunta"] + " " + ", ".join(o["nombre"] for o in r.get("opciones", [])[:4])).strip()
    if r.get("ok"):
        return "Hecho: " + "; ".join(r["hecho"])[:160] if larga and r.get("hecho") else "Hecho."
    return str(r.get("error") or "No ha salido.").split("\n")[0][:160]


# --- audio ------------------------------------------------------------------------------------------

def dispositivo(tipo: str, elegido: str) -> str:
    """«auto» = el primer micro/altavoz USB (si no, el primero que haya); «ninguno» = este equipo no escucha."""
    if elegido == "ninguno":
        raise OSError("no hay " + ("micrófono" if tipo == "c" else "altavoz") + " (puesto «ninguno» en Ajustes)")
    if elegido and elegido != "auto":
        return elegido
    opciones = []
    for p in Path("/proc/asound").glob("card*/pcm*" + tipo):
        usb = (p.parent / "usbid").exists()
        opciones.append((0 if usb else 1, f"plughw:{p.parent.name[4:]},{p.name[3:-1]}"))
    if not opciones:
        raise OSError("no hay " + ("micrófono" if tipo == "c" else "altavoz"))
    return min(opciones)[1]


def _volumenes(dev: str, micro, altavoz) -> None:
    n = re.search(r"hw:(\d+)", dev)
    if not n:
        return
    for valor, controles in ((micro, ("Capture Volume", "Capture", "Mic")),
                             (altavoz, ("Playback Volume", "PCM", "Speaker", "Master"))):
        if valor in (None, ""):
            continue
        for c in controles:
            if subprocess.run(["amixer", "-q", "-c", n.group(1), "sset", c, f"{int(float(valor))}%"],
                              capture_output=True).returncode == 0:
                break


def _bajar(url: str, destino: Path) -> None:
    tmp = destino.with_name(destino.name + ".bajando")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(destino)


# --- lo principal -----------------------------------------------------------------------------------

try:
    from .satelite import Satelite      # pieza aparte: solo en las casas que la tienen puesta
except ImportError:
    class Satelite:  # type: ignore[no-redef]
        def sin_micro(self, exc) -> bool:
            return False


class Voz(Satelite):
    def __init__(self, casa, cfg: dict):
        self.casa = casa
        self.cfg = cfg
        self.dir = config.DATOS / "voz"
        from .idioma import de_la_casa  # noqa: PLC0415
        # su propio idioma: cambiar la pantalla a otro idioma no le cambia el oído («casa» = el de la casa)
        propio = str(cfg.get("idioma") or "casa")
        self.idioma_casa = propio if propio in ("es", "en", "pt-BR") else de_la_casa()
        self.idioma = {"pt-BR": "pt"}.get(self.idioma_casa, self.idioma_casa)
        como = cfg.get("como_suena", "")
        nombre = cfg.get("nombre") or "IALAB"
        if (como or "").strip() in {v.strip() for v in COMO_SUENA.values()}:      # el de serie: no lo ha tocado
            # el de serie es el de «IALAB»: con otro nombre no vale; con IALAB, el del idioma en que le hablan
            como = COMO_SUENA[self.idioma] if plano(nombre).replace(" ", "") == "ialab" else ""
        self.formas = formas_de(como, nombre)
        self.vocab_nombre: list[str] = []
        self.estado = "arrancando"
        self.hablando = threading.Event()
        self.ocupada = False
        self.vocab: list[str] = []
        self.rec = None
        self.cuando_vocab = 0.0
        self.espero_orden_hasta = 0.0
        self.parar = threading.Event()
        self.cache: dict[str, bytes] = {}
        self.modelo = None
        self.piper = None
        self.cerrojo_hablar = threading.Lock()

    def num(self, clave: str, defecto: float) -> float:
        try:
            return float(self.cfg.get(clave) if self.cfg.get(clave) not in (None, "") else defecto)
        except (TypeError, ValueError):
            return defecto

    def log(self, t: str) -> None:
        self.casa.log("VOZ · " + t)

    def arrancar(self) -> None:
        threading.Thread(target=self._vivir, name="voz", daemon=True).start()

    def _vivir(self) -> None:
        while not self.parar.is_set():
            try:
                self._preparar()
                self._escuchar()
            except Exception as exc:  # noqa: BLE001 — sin micro, sin modelo…: se dice y se reintenta
                if self.sin_micro(exc):
                    continue
                self.estado = f"parada: {exc}"
                self.log(f"parada ({exc}); lo vuelvo a intentar en 60 s")
                self.parar.wait(60)

    # modelos: se bajan una vez a datos/voz/
    def _preparar(self) -> None:
        import sys  # noqa: PLC0415

        def probar() -> str:
            """Se prueba aparte: si falla a medias no deja este proceso tocado."""
            r = subprocess.run([sys.executable, "-c", "import vosk, piper"], capture_output=True, text=True)
            return "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["?"])[-1]

        fallo = probar()
        if fallo.startswith("ModuleNotFoundError"):
            self.estado = "instalando lo que hace falta para la voz (una vez)"
            self.log(self.estado)
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "vosk==0.3.45", "piper-tts==1.9.2"],
                               capture_output=True, text=True)
            if r.returncode:
                raise OSError("no se ha podido instalar: " + (r.stderr.strip().splitlines() or ["?"])[-1])
            fallo = probar()
        if fallo:
            if "optimizations" in fallo or "doesn't support" in fallo or "Illegal" in fallo:
                raise OSError("el procesador de este equipo no vale para la voz (le faltan instrucciones x86-64-v2)")
            raise OSError(fallo)
        from vosk import Model, SetLogLevel  # noqa: PLC0415
        from piper import PiperVoice  # noqa: PLC0415

        self.dir.mkdir(parents=True, exist_ok=True)
        # cada idioma con su modelo y su voz (el español, donde estaba siempre)
        sufijo = "" if self.idioma == "es" else "_" + self.idioma
        url_modelo, url_voz = self.cfg.get("modelo_url") or "", self.cfg.get("voz_url") or ""
        if self.idioma != "es":
            if not url_modelo or url_modelo == MODELOS["es"][0]:
                url_modelo = MODELOS[self.idioma][0]
            if not url_voz or url_voz == MODELOS["es"][1]:
                url_voz = MODELOS[self.idioma][1]
        modelo = self.dir / ("modelo" + sufijo)
        if not any(modelo.rglob("final.mdl")):          # «am/» no lo traen todos (el portugués lo tiene suelto)
            self.estado = f"bajando el modelo de voz ({self.idioma}, una vez)"
            self.log(self.estado)
            z = self.dir / "modelo.zip"
            _bajar(url_modelo, z)
            with zipfile.ZipFile(z) as zf:
                raiz = zf.namelist()[0].split("/")[0]
                zf.extractall(self.dir)
            if modelo.exists():
                shutil.rmtree(modelo)
            (self.dir / raiz).rename(modelo)
            z.unlink()
        voz = self.dir / f"voz{sufijo}.onnx"
        if not voz.exists() or not (self.dir / f"voz{sufijo}.onnx.json").exists():
            self.estado = "bajando la voz (una vez)"
            self.log(self.estado)
            _bajar(url_voz + ".json", self.dir / f"voz{sufijo}.onnx.json")
            _bajar(url_voz, voz)
        SetLogLevel(-1)
        if self.modelo is None or self.piper is None:     # una vez: no se recargan en cada reintento
            self.modelo = Model(str(modelo))
            self._nombre_se_oye()
            self.piper = PiperVoice.load(str(voz))
        self.dev_micro = dispositivo("c", self.cfg.get("micro") or "auto")
        self.dev_altavoz = dispositivo("p", self.cfg.get("altavoz") or "auto")
        _volumenes(self.dev_micro, self.cfg.get("volumen_micro"), self.cfg.get("volumen_altavoz"))
        for f in ("Hecho.", "No ha salido."):
            self._wav(self._tr(f))

    def _conoce(self, palabra: str) -> bool:
        try:
            buscar = getattr(self.modelo, "vosk_model_find_word", None) or self.modelo.find_word
            return buscar(palabra) >= 0
        except Exception:  # noqa: BLE001 — si no se puede preguntar, se da por buena
            return True

    def _conocida(self, trozo: str) -> str | None:
        """El trozo tal cual o con una tilde (cafe → café) si el modelo lo conoce así."""
        if self._conoce(trozo):
            return trozo
        for i, ch in enumerate(trozo):
            for a in _TILDES.get(ch, ""):
                if self._conoce(trozo[:i] + a + trozo[i + 1:]):
                    return trozo[:i] + a + trozo[i + 1:]
        return None

    def _partir(self, palabra: str) -> list[str] | None:
        """Una palabra que el modelo no tiene, hecha de dos o tres que sí (buenacasa → buena casa)."""
        n, mejor = len(palabra), None
        for i in range(2, n - 1):
            a, b = self._conocida(palabra[:i]), self._conocida(palabra[i:])
            if a and b and (mejor is None or min(i, n - i) > mejor[0]):
                mejor = (min(i, n - i), [a, b])
        if mejor:
            return mejor[1]
        for i in range(2, n - 3):
            for j in range(i + 2, n - 1):
                partes = [self._conocida(palabra[:i]), self._conocida(palabra[i:j]), self._conocida(palabra[j:])]
                if all(partes):
                    return partes
        return None

    def _nombre_se_oye(self) -> None:
        """El modelo ignora en silencio las palabras que no tiene: si al nombre le falta alguna, no se oiría nunca.
        Se busca cómo decirlo con palabras que sí tiene; si no hay manera, se avisa."""
        buenas: list[tuple[list[str], list[str]]] = []          # (como se compara, como lo oye el modelo)
        for f in self.formas:
            reales: list[str] | None = []
            for w in f:
                k = self._conocida(w)
                partes = [k] if k else self._partir(w)
                if not partes:
                    reales = None
                    break
                reales += partes
            if reales:
                buenas.append(([plano(x) for x in reales], reales))
                if [plano(x) for x in reales] != f and [plano(x) for x in reales] not in self.formas:
                    self.casa.log(f"VOZ · el modelo no tiene «{' '.join(f)}»: lo oigo como «{' '.join(reales)}»")
        if not buenas:
            faltan = sorted({w for f in self.formas for w in f if not self._conocida(w)})
            self.casa.log(f"VOZ · el nombre no se puede oír en este idioma (el modelo no conoce: {', '.join(faltan)}): "
                          "cambia el nombre o «Cómo suena el nombre» en Ajustes → Voz")
            return
        vistas: list[list[str]] = []
        for comp, _ in buenas:
            if comp not in vistas:
                vistas.append(comp)
        self.formas = vistas
        self.vocab_nombre = sorted({w for _, reales in buenas for w in reales})
        self.oir_nombre = list(dict.fromkeys(" ".join(reales) for _, reales in buenas))   # como las tiene el modelo (con tilde)

    def _reconocedor(self):
        from vosk import KaldiRecognizer  # noqa: PLC0415
        if self.rec is None or time.time() - self.cuando_vocab > 600:
            nombres = [v.get("nombre") or e.split(".", 1)[1].replace("_", " ")
                       for e, v in self.casa.todo().items()
                       if isinstance(v, dict) and not v.get("oculta") and e.split(".", 1)[0] in DOMINIOS]
            try:
                from .areas import lista as habitaciones  # noqa: PLC0415
                nombres += [h["nombre"] for h in habitaciones()]
            except Exception:  # noqa: BLE001
                pass
            nombres += _consulta.palabras_propias()           # las preguntas que ha escrito el usuario
            nuevo = sorted({w for w in palabras_de(nombres, self.idioma) if self._conoce(w)} | set(self.vocab_nombre))
            if nuevo != self.vocab or self.rec is None:
                self.vocab = nuevo
                self.rec = KaldiRecognizer(self.modelo, 16000, json.dumps(self.vocab + ["[unk]"], ensure_ascii=False))
            self.cuando_vocab = time.time()
        return self.rec

    # hablar
    def _wav(self, texto: str) -> bytes:
        if texto in self.cache:
            return self.cache[texto]
        b = io.BytesIO()
        with self.cerrojo_hablar, wave.open(b, "wb") as w:
            self.piper.synthesize_wav(texto, w)
        if len(texto) < 40:
            self.cache[texto] = b.getvalue()
        return b.getvalue()

    def _tocar(self, wav: bytes) -> None:
        self.hablando.set()
        try:
            subprocess.run(["aplay", "-q", "-D", self.dev_altavoz, "-"], input=wav, check=False)
        finally:
            time.sleep(0.25)
            self.hablando.clear()

    def _tr(self, texto: str) -> str:
        from .idioma import tr  # noqa: PLC0415
        return tr(texto, self.idioma_casa)

    def decir(self, texto: str) -> None:
        self._tocar(self._wav(self._tr(texto)))

    def _pitar(self) -> None:
        b = io.BytesIO()
        with wave.open(b, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * f * i / 16000)))
                                   for f, n in ((880, 1600), (1320, 1600)) for i in range(n)))
        self._tocar(b.getvalue())

    # órdenes
    def _mandar(self, frase: str) -> None:
        from . import orden_escrita  # noqa: PLC0415
        frase = con_cifras(frase, self.idioma)
        self.ocupada = True
        try:
            try:
                from .motor import causa  # noqa: PLC0415

                with causa("la voz"):
                    r = orden_escrita.hacer(self.casa, frase, idioma=self.idioma)
            except Exception as exc:  # noqa: BLE001
                r = {"ok": False, "error": f"No ha salido ({exc})"}
            self.log(f"«{frase}» → {'; '.join(r.get('hecho') or []) or r.get('pregunta') or r.get('error')}")
            self.decir(respuesta(r, self.cfg.get("respuesta") == "larga"))
        finally:
            self.ocupada = False
            self.vaciar = True

    def _oido(self, texto: str) -> None:
        w = [x for x in texto.split() if x != "[unk]"]
        n = nombre_al_principio(w, self.formas)
        if not n:
            if w and time.time() < self.espero_orden_hasta:
                self.espero_orden_hasta = 0
                self._mandar(" ".join(w))
            return
        resto = " ".join(w[n:])
        if resto:
            self._mandar(resto)
            return
        self.espero_orden_hasta = time.time() + self.num("espera_orden", 6)
        if self.cfg.get("pitido", "si") != "no":
            self._pitar()

    def _escuchar(self) -> None:
        from vosk import KaldiRecognizer  # noqa: PLC0415
        self._reconocedor()
        p = subprocess.Popen(["arecord", "-q", "-D", self.dev_micro, "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1"],
                             stdout=subprocess.PIPE)
        cola: queue.Queue = queue.Queue(maxsize=200)

        def leer() -> None:
            while True:
                b = p.stdout.read(3200)
                try:
                    cola.put_nowait(b)
                except queue.Full:
                    pass
                if not b:
                    return
        threading.Thread(target=leer, daemon=True).start()
        llamada = KaldiRecognizer(self.modelo, 16000, json.dumps((getattr(self, "oir_nombre", None) or [" ".join(f) for f in self.formas])
                                                                  + list(VERBOS_IDI.get(self.idioma, VERBOS)) + ["[unk]"],
                                                                  ensure_ascii=False))
        llamada.SetWords(True)
        seguridad = self.num("seguridad", 0.55)
        frase = bytearray()
        self.vaciar = False
        self.estado = f"escuchando en {self.dev_micro}"
        self.log(f"escuchando en {self.dev_micro}; contesta por {self.dev_altavoz}")
        try:
            while not self.parar.is_set():
                if self.vaciar:
                    self.vaciar = False
                    while not cola.empty():
                        cola.get_nowait()
                    llamada.Reset()
                    frase.clear()
                trozo = cola.get()
                if not trozo:
                    raise OSError("el micrófono se ha desconectado")
                if self.hablando.is_set() or self.ocupada:
                    llamada.Reset()
                    frase.clear()
                    continue
                if time.time() < self.espero_orden_hasta:            # tras el pitido: la orden
                    rec = self._reconocedor()
                    if rec.AcceptWaveform(trozo):
                        texto = " ".join(x for x in json.loads(rec.Result())["text"].split() if x != "[unk]")
                        if texto:
                            self.espero_orden_hasta = 0
                            self._mandar(texto)
                    continue
                frase.extend(trozo)
                if len(frase) > 32000 * 12:
                    del frase[:len(frase) - 32000 * 12]
                if not llamada.AcceptWaveform(trozo):
                    continue
                buenas, _ = nombre_en(json.loads(llamada.Result()).get("result") or [], self.formas, seguridad)
                if not buenas:
                    frase.clear()
                    continue
                # la frase otra vez, con el vocabulario de la casa, desde donde dijo el nombre
                desde = int(max(0.0, buenas[0]["start"] - 0.3) * 32000) & ~1
                audio = bytes(frase[desde:])
                frase.clear()
                rec = self._reconocedor()
                rec.AcceptWaveform(audio)
                texto = json.loads(rec.FinalResult())["text"]
                rec.Reset()
                w = [x for x in texto.split() if x != "[unk]"]
                self._oido(texto if nombre_al_principio(w, self.formas) else " ".join(self.formas[0]))
        finally:
            p.kill()
