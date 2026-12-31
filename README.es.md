# IALABHOME

[English](README.md) · **Español** · [Português (Brasil)](README.pt-BR.md)

Tu casa inteligente, fácil. Luces, enchufes, persianas, sensores, aire, cámaras, energía solar y avisos, con su pantalla, sus automatizaciones escritas en castellano, inglés y portugués, y un diagnóstico que dice qué falla y cómo arreglarlo. Funciona en local, sin nube; la nube es opcional.

IALABHOME funciona de manera independiente, sin necesidad de Home Assistant. Si vienes de Home Assistant, puede importar tu casa desde una copia de seguridad.

Aquí está **todo el código fuente**, para leerlo y auditarlo antes de instalar nada. La imagen instalable va aparte, en [Releases](../../releases).

## Instalar

### Con el USB (lo más fácil)

En [Releases](../../releases) está `IALABHOME-PC.img`. Instala Debian 13 y la casa encima, sola y sin tocar ficheros.

**OJO: al instalar se BORRA TODO el disco del PC.** Úsalo en un PC que sea solo para la casa.

Se graba con [Raspberry Pi Imager](https://www.raspberrypi.com/software/) («Usar personalizado») o [balenaEtcher](https://etcher.balena.io/), en un USB de 2 GB o más.

```
1. (Opcional) Abre ialabhome.txt con el Bloc de notas: wifi y contrasena. Con cable de red no hace falta.
2. Enchufa el USB, enciende el PC y entra al menu de arranque (suele ser F7, F11, F12 o ESC)
   y elige el USB. Sale un menu: "Instalar IALABHOME en este PC (BORRA TODO el disco)". Pulsa Enter.
   Cuando el PC se reinicie, quita el USB. Si lo dejas puesto, el menu sale otra vez y a los 5 segundos
   arranca solo lo instalado ("No instalar"): no se borra nada.
   ¿Vienes de Home Assistant? Haz alli una copia de seguridad (Ajustes > Sistema > Copias de seguridad),
   guarda el fichero .tar en OTRO USB y dejalo enchufado en el aparato al encenderlo. IALABHOME la
   encuentra sola y, al acabar, te ofrece traer la casa entera.
3. Se instala sola. Necesita internet. Tarda entre 15 y 40 minutos segun el aparato.
4. Cuando acabe, desde el movil o el PC de casa abre:  http://ialabhome.local:8124
```

Usuario del aparato: `casa` (contraseña: la de `ialabhome.txt`). Hace falta un PC con arranque UEFI y 64 bits.

### Desde este código

**Linux** (Debian 12/13, Ubuntu 24.04+, Linux Mint 22, Raspberry Pi OS de 64 bits):

    sudo ZONA=Europe/Madrid sh linux/instalar.sh

**Windows** (con Python 3.11+ y Node 20+): doble clic en `windows\IALABHOME.bat`.

Más detalles en [LEEME.md](LEEME.md).

## Actualizaciones

Desde la versión 2026.12.31, IALABHOME se actualiza desde **Ajustes → Actualizaciones**. Baja de aquí solo los ficheros que han cambiado, comprueba cada uno y, si la versión nueva no arranca, vuelve sola a la de antes. Los datos de la casa no se tocan. Tú eliges si te avisa, si se pone sola a una hora o si no mira.

Versiones anteriores: ejecuta esto una sola vez en el equipo de la casa (conserva todos tus datos):

```sh
curl -L https://github.com/ialabhome/IALABHOME/archive/refs/tags/v2026.12.31.1.tar.gz | tar xz -C /tmp
sudo sh /tmp/IALABHOME-2026.12.31.1/linux/instalar.sh
```

## Cómo escribir las automatizaciones

Al motor de frases le gustan las frases cortas y secas, como una nota rápida: qué aparato, qué estado, cuánto tiempo y qué hacer. Sin palabras de relleno. Si no entiende algo, lo dice en vez de adivinar.

    pir despacho on enciende luz pasillo
    pir despacho off 5 minutos apaga luz cocina
    puerta entrada abierta enciende luz pasillo
    8:00 abre persiana dormitorio
    temperatura salon mayor de 26 enciende aire salon

Usa los nombres de los aparatos tal como están en tu casa.

## Cómo está hecho

| Carpeta | Qué es |
|---|---|
| `ialabhome.py` | El arranque: carga la casa, las integraciones y la web. |
| `home/` | El núcleo en Python: aparatos, autos, panel, energía, avisos, diagnóstico y cada integración. |
| `home/motor_hass.py`, `puente_motor/` | El motor de integraciones: usa las integraciones de Home Assistant por dentro, sin que el usuario vea Home Assistant. |
| `escritas/` | El motor de frases (Dart): interpreta automatizaciones escritas en lenguaje natural, tal y como hablamos: «Si hay movimiento en el recibidor, enciende la luz». Su arquitectura está inspirada en la filosofía de programación de COBOL: leer, identificar, clasificar, interpretar y ejecutar mediante reglas deterministas. Funciona completamente offline, sin depender de modelos de IA generativa. Su vocabulario se encuentra en escritas/vocabulario/. Cambia el lenguaje de programación, pero la filosofía sigue siendo la misma: lógica, precisión y resultados predecibles. |
| `web/` | La pantalla: panel, editor, ajustes, tablet de pared y la versión en inglés y portugués (`web/idiomas/`). |
| `broker/` | El servidor MQTT propio (Node). |
| `zigbee/` | Zigbee2MQTT, para el coordinador Zigbee por USB o por red. |
| `mapas/inversores/` | Los registros de cada inversor (Deye, Sofar, Pylontech, INVT…) para leerlos por Modbus. |
| `linux/`, `windows/` | Instaladores y servicios. |
| `apps/movil/` | La app del móvil (Flutter): panel, avisos y voz. |
| `apps/tablet/` | La app de la tablet de pared (Android, Kotlin). |
| `tests/` | Las pruebas, con simuladores de red e inversor. No necesitan aparatos reales. |

Integraciones propias en `home/`: Zigbee (`z2m.py`, `buscar_zigbee.py`), Tuya local (`tuya_lan.py`), Broadlink (`broadlink_ir.py`), Midea (`midea.py`), Sonoff/eWeLink (`ewelink.py`, `sonoff.py`), Philips Hue (`hue.py`), cámaras ONVIF (`onvif.py`, `camaras.py`), inversores por Modbus y Voltronic (`inversor.py`, `modbus.py`, `voltronic.py`), SolarAssistant (`solar_assistant.py`), estaciones meteorológicas (`estacion.py`), Alexa (`alexa.py`), Telegram (`avisos.py`) y voz (`voz.py`).

## Pruebas

    pip install -r requirements.txt pytest
    python -m pytest tests

## Lo que no está en este repositorio

- **Las APK y la imagen del USB:** se generan desde este código y van en [Releases](../../releases).
- **`home/tuya_nube/motor/`:** la firma de la nube de Tuya usa una librería de Tuya con copyright propio, que no se puede repartir. Sin ella IALABHOME funciona igual con Tuya en local; solo falta la cuenta de la nube de Tuya.
- **Las claves de firma de las apps:** cada uno firma las suyas.

## Manual

- [Español](manual/IALABHOME-Espanol.pdf)
- [English](manual/IALABHOME-English.pdf)
- [Português (Brasil)](manual/IALABHOME-Portugues-Brasil.pdf)
- [Los tres idiomas en un PDF](manual/IALABHOME-3-idiomas.pdf)

## Licencia

Copyright (C) 2026 los autores de IALABHOME.

IALABHOME es software libre bajo la **GPL-3.0** (texto completo en [LICENSE](LICENSE)): se puede usar gratis, copiar, estudiar y mejorar. Quien lo reparta, cambiado o no, tiene que mantener este aviso de autoría y entregar el código con la misma licencia: no se puede presentar como obra propia ni cerrarlo. Se ofrece sin ninguna garantía.

Las piezas de otros que usa, cada una con su licencia, están en [LICENCIAS.md](LICENCIAS.md).
