"""Telegram en los tres idiomas: los avisos salen en el idioma de la casa y el bot entiende es/en/pt."""
from home import sabe
from home.avisos import Telegram
from home.idioma import detectar, tr


def test_avisos_traducidos(monkeypatch):
    from home import idioma
    monkeypatch.setattr(idioma, "_propios", lambda: {"Mi casa"})
    zig = "⚠️ Mi casa: Zigbee no funciona (IALABHOME no llega al servidor MQTT)."
    assert tr(zig, "en") == "⚠️ Mi casa: Zigbee isn't working (IALABHOME can't reach the MQTT server)."
    assert "não funciona" in tr(zig, "pt-BR")
    assert tr(zig, "es") == zig
    pilas = "🔋 Pilas que se acaban pronto:\n- Sensor puerta: 12 %, unos 9 días"
    assert tr(pilas, "en") == "🔋 Batteries running out soon:\n- Sensor puerta: 12 %, about 9 days"
    assert tr(pilas, "pt-BR").startswith("🔋 Pilhas que vão acabar logo:\n- Sensor puerta: 12 %, uns 9 dias")


def test_nunca_medio_traducido():
    # lo que no está en el diccionario sale tal cual (los textos de cada uno no se tocan)
    propio = "Acuérdate de regar el huerto del abuelo"
    assert tr(propio, "en") == propio


def test_ayuda_con_sus_saltos():
    r = tr("No te he entendido.\n" + sabe.AYUDA, "en")
    assert r.startswith("I didn't understand you.\nYou can ask me:\n• ")


def test_detectar_idioma():
    assert detectar("why did the kitchen light turn on?") == "en"
    assert detectar("por que a luz da cozinha acendeu ontem?") == "pt-BR"
    assert detectar("¿por qué se encendió la luz de la cocina?") == "es"
    assert detectar("por que se encendio la luz") == "es"


class _Historial:
    def leer(self, *a, **k):
        return []


class _Casa:
    presencia = None
    solar = None
    estados: dict = {}
    historial = _Historial()


def test_bot_entiende_los_tres():
    for t in ("help", "ajuda", "ayuda"):
        assert sabe.responder(_Casa(), t) == sabe.AYUDA
    for t in ("batteries", "pilhas", "pilas"):
        assert sabe.responder(_Casa(), t) == "No veo ningún aparato con pila."
    for t in ("sun", "sol"):
        assert sabe.responder(_Casa(), t) == "Las placas solares no están puestas en Ajustes."


def test_mandar_en_el_idioma():
    enviados = []
    tg = Telegram("x", [1], enviar=lambda url, campos: enviados.append(campos) or {"ok": True})
    tg.mandar({"message": "No veo ningún aparato con pila.", "idioma": "en"})
    tg.mandar({"message": "No veo ningún aparato con pila.", "idioma": "pt-BR"})
    tg.mandar({"message": "No veo ningún aparato con pila.", "idioma": "es"})
    assert [c["text"] for c in enviados] == ["I don't see any battery device.", "Não vejo nenhum aparelho a pilha.",
                                             "No veo ningún aparato con pila."]


def test_voz_numeros_y_palabras_en_los_tres():
    from home.voz import con_cifras, palabras_de
    assert con_cifras("pon el aire a veinte y cinco") == "pon el aire a 25"
    assert con_cifras("al treinta y cinco por ciento") == "al 35 por ciento"
    assert con_cifras("set the blind to thirty five percent", "en") == "set the blind to 35 percent"
    assert con_cifras("set the heating to twenty two degrees", "en") == "set the heating to 22 degrees"
    assert con_cifras("põe a persiana em trinta e cinco por cento", "pt") == "põe a persiana em 35 por cento"
    assert {"turn", "off", "blind"} <= set(palabras_de(["Kitchen light"], "en"))
    assert {"desliga", "persiana", "cozinha"} <= set(palabras_de(["Luz da cozinha"], "pt"))


def test_respuesta_hablada_traducida():
    from home.voz import respuesta
    r = respuesta({"ok": True, "hecho": ["Encender «Luz salón»", "Apagar «Tele»"]}, True)
    assert tr(r, "en") == "Done: Turn on «Luz salón»; Turn off «Tele»"
    assert tr(r, "pt-BR") == "Pronto: Ligar «Luz salón»; Desligar «Tele»"
    assert tr("Hecho.", "en") != "Hecho."
