"""Casa nueva: buscar solo el coordinador Zigbee y lo demás de la casa."""
import socket
import threading

from home import bienvenida, buscar_zigbee as bz, config


def _servidor(contesta):
    """Un coordinador de mentira por TCP: contesta(lo_recibido) → bytes o None."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)

    def atender():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            c.settimeout(3)
            junto = b""
            try:
                while True:
                    t = c.recv(64)
                    if not t:
                        break
                    junto += t
                    r = contesta(junto)
                    if r:
                        c.sendall(r)
                        break
            except OSError:
                pass
            finally:
                c.close()
    threading.Thread(target=atender, daemon=True).start()
    return s, s.getsockname()[1]


def test_reconoce_zstack_por_la_radio():
    s, p = _servidor(lambda d: b"\xfe\x02\x61\x01\x59\x06\x3d" if bz._ZNP_PING in d else None)
    try:
        assert bz._preguntar(bz._abrir_tcp("127.0.0.1", p)) == "zstack"
    finally:
        s.close()


def test_reconoce_ember_por_la_radio():
    s, p = _servidor(lambda d: b"\x1a\xc1\x02\x0b\x0a\x52\x7e" if b"\xc0\x38\xbc\x7e" in d else None)
    try:
        assert bz._preguntar(bz._abrir_tcp("127.0.0.1", p)) == "ember"
    finally:
        s.close()


def test_lo_que_no_contesta_no_es_coordinador():
    s, p = _servidor(lambda d: None)
    try:
        assert bz._preguntar(bz._abrir_tcp("127.0.0.1", p)) == ""
    finally:
        s.close()


def test_red_primero_su_pagina_y_no_habla_al_que_esta_en_uso(monkeypatch):
    abiertos = {("10.0.0.5", 6638), ("10.0.0.6", 6638), ("10.0.0.7", 6638)}
    monkeypatch.setattr(bz, "_abierto", lambda ip, pu, espera: (ip, pu) in abiertos)
    monkeypatch.setattr(bz, "_en_uso", lambda: {"tcp://10.0.0.7:6638"})
    monkeypatch.setattr(bz, "_adaptador_en_uso", lambda: "zstack")
    monkeypatch.setattr("home.red_local.ips_propias", lambda: ["10.0.0.1"])
    hablados = []

    def preguntar(abrir):
        hablados.append(abrir)
        return "ember"
    pagina = lambda ip: ("zstack", "SLZB-06") if ip == "10.0.0.5" else ("", "")
    r = {x["coordinador"]: x for x in bz.buscar_red(["10.0.0.5", "10.0.0.6", "10.0.0.7", "10.0.0.8"], preguntar, pagina)}
    assert r["tcp://10.0.0.5:6638"]["adaptador"] == "zstack" and "SLZB-06" in r["tcp://10.0.0.5:6638"]["nombre"]
    assert r["tcp://10.0.0.6:6638"]["adaptador"] == "ember"
    assert r["tcp://10.0.0.7:6638"].get("en_uso") and len(hablados) == 1      # solo se le habló al .6
    assert "tcp://10.0.0.8:6638" not in r


def test_puertos_zigbee_de_fabrica_y_cambiables():
    assert config.AVANZADO["puertos_zigbee"] == [6638]


def test_buscar_todo_un_buscador_roto_no_tapa_a_los_demas(monkeypatch):
    class Casa:
        def log(self, t):
            pass
    def roto(casa):
        raise RuntimeError("se cayó")
    monkeypatch.setattr(bienvenida, "BUSCADORES", {"zigbee": lambda c: {"id": "zigbee", "cuantos": 1, "activada": True},
                                                  "tuya": roto})
    r = bienvenida.buscar_todo(Casa())
    assert r["fallos"] == ["tuya"] and r["grupos"][0]["activada"]


def test_un_coordinador_solo_queda_puesto(monkeypatch):
    guardado = {}
    monkeypatch.setattr("home.buscar_zigbee.buscar", lambda: [{"tipo": "usb", "coordinador": "/dev/serial/by-id/x",
                                                                "adaptador": "ember", "nombre": "Sonoff", "confirmado": True}])
    monkeypatch.setattr(bienvenida.integraciones, "guardar", lambda n, a, v: guardado.update({n: (a, v)}))
    g = bienvenida._zigbee(None)
    assert g["activada"] and guardado["zigbee"] == (True, {"coordinador": "/dev/serial/by-id/x", "adaptador": "ember"})


def test_voz_con_micro_usb_queda_activada(tmp_path, monkeypatch):
    import pathlib
    raiz = tmp_path / "asound"
    (raiz / "card1" / "pcm0c").mkdir(parents=True)
    (raiz / "card1" / "usbid").write_text("0b0e:0412")
    (raiz / "card1" / "id").write_text("Speak410\n")
    (raiz / "card0" / "pcm0c").mkdir(parents=True)                 # el de la placa (no USB) no cuenta
    real = pathlib.Path

    class P(type(real())):
        def __new__(cls, *a):
            if a and a[0] == "/proc/asound":
                return real(raiz)
            return real(*a)
    monkeypatch.setattr(pathlib, "Path", P)
    guardado = {}
    monkeypatch.setattr(bienvenida.integraciones, "activa", lambda n: False)
    monkeypatch.setattr(bienvenida.integraciones, "datos", lambda n: {"nombre": "IALAB"})
    monkeypatch.setattr(bienvenida.integraciones, "guardar", lambda n, a, v: guardado.update({n: a}))
    g = bienvenida._voz(None)
    assert g["cuantos"] == 1 and g["detalle"] == ["Speak410"] and g["activada"] and guardado == {"voz": True}
