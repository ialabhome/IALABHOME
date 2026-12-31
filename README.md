# IALABHOME

**English** · [Español](README.es.md) · [Português (Brasil)](README.pt-BR.md)

Your smart home, made easy. Lights, plugs, blinds, sensors, air conditioning, cameras, solar energy and notifications, with its own dashboard, automations written in plain English, Spanish or Portuguese, and diagnostics that tell you what's wrong and how to fix it. It runs locally, with no cloud; the cloud is optional.

IALABHOME works on its own, without Home Assistant. If you come from Home Assistant, it can import your home from a backup.

This repository holds **all the source code**, so you can read and audit it before installing anything. The installable image is in [Releases](../../releases).

## Install

### From the USB stick (easiest)

[Releases](../../releases) has `IALABHOME-PC.img`. It installs Debian 13 with IALABHOME on top, on its own, without editing any files.

**WARNING: installing ERASES the WHOLE disk of the PC.** Use a PC dedicated to the home.

Write it with [Raspberry Pi Imager](https://www.raspberrypi.com/software/) ("Use custom") or [balenaEtcher](https://etcher.balena.io/) to a USB stick of 2 GB or more.

```
1. (Optional) Open ialabhome.txt with Notepad: Wi-Fi and password. Not needed with a network cable.
2. Plug in the USB stick, turn on the PC, open the boot menu (usually F7, F11, F12 or ESC)
   and choose the USB stick. A menu appears: "Install IALABHOME on this PC (ERASES the whole disk)". Press Enter.
   When the PC restarts, remove the USB stick. If you leave it in, the menu appears again and after 5 seconds
   it boots the installed system ("Don't install"): nothing is erased.
   Coming from Home Assistant? Make a backup there (Settings > System > Backups),
   save the .tar file on ANOTHER USB stick and leave it plugged in when you turn the device on. IALABHOME
   finds it and, when it finishes, offers to bring your whole home over.
3. It installs on its own. It needs internet. It takes 15 to 40 minutes depending on the hardware.
4. When it's done, from your phone or a PC at home open:  http://ialabhome.local:8124
```

Device user: `casa` (password: the one in `ialabhome.txt`). Requires a 64-bit PC with UEFI boot.

### From source

**Linux** (Debian 12/13, Ubuntu 24.04+, Linux Mint 22, Raspberry Pi OS 64-bit):

    sudo ZONA=Europe/Madrid sh linux/instalar.sh

(`ZONA` is your time zone, for example `ZONA=Europe/London` or `ZONA=America/New_York`.)

**Windows** (with Python 3.11+ and Node 20+): double-click `windows\IALABHOME.bat`.

More details (in Spanish) in [LEEME.md](LEEME.md).

## Updates

From version 2026.12.31 on, IALABHOME updates itself: **Settings → Updates**. It downloads from here only the files that changed, checks each one, and if the new version does not start it goes back to the previous one by itself. Your home data is never touched. You choose whether it tells you, installs at a set time or does not check at all.

Older versions: run this once on the home computer (it keeps all your data):

```sh
curl -L https://github.com/ialabhome/IALABHOME/archive/refs/tags/v2026.12.31.2.tar.gz | tar xz -C /tmp
sudo sh /tmp/IALABHOME-2026.12.31.2/linux/instalar.sh
```

## Writing automations

The phrase engine likes short, direct sentences, the way you'd jot down a quick note: which device, what state, how long, and what to do. No filler words needed. If it doesn't understand something, it tells you instead of guessing.

    hall motion on turn on hall light
    pir office off 5 minutes turn off kitchen light
    front door open turn on hall light
    8:00 open bedroom blind
    living room temperature above 26 turn on living room ac

Use the device names as they appear in your home.

## How it's built

| Folder | What it is |
|---|---|
| `ialabhome.py` | Startup: loads the home, the integrations and the web interface. |
| `home/` | The Python core: devices, automations, dashboard, energy, notifications, diagnostics and each integration. |
| `home/motor_hass.py`, `puente_motor/` | The integration engine: it uses Home Assistant integrations internally, without the user ever seeing Home Assistant. |
| `escritas/` | The phrase engine (Dart): it interprets automations written in natural language. Its architecture is inspired by the COBOL programming philosophy: read, identify, classify, interpret and execute with deterministic rules. It works completely offline, without generative AI. Its vocabulary is in `escritas/vocabulario/`. The language changes, but the philosophy stays the same: logic, precision and predictable results. |
| `web/` | The interface: dashboard, editor, settings, wall tablet, and the English and Portuguese versions (`web/idiomas/`). |
| `broker/` | Its own MQTT server (Node). |
| `zigbee/` | Zigbee2MQTT, for a USB or network Zigbee coordinator. |
| `mapas/inversores/` | The registers of each inverter (Deye, Sofar, Pylontech, INVT…) to read them over Modbus. |
| `linux/`, `windows/` | Installers and services. |
| `apps/movil/` | The phone app (Flutter): dashboard, notifications and voice. |
| `apps/tablet/` | The wall tablet app (Android, Kotlin). |
| `tests/` | The tests, with network and inverter simulators. No real devices needed. |

Built-in integrations in `home/`: Zigbee (`z2m.py`, `buscar_zigbee.py`), local Tuya (`tuya_lan.py`), Broadlink (`broadlink_ir.py`), Midea (`midea.py`), Sonoff/eWeLink (`ewelink.py`, `sonoff.py`), Philips Hue (`hue.py`), ONVIF cameras (`onvif.py`, `camaras.py`), inverters over Modbus and Voltronic (`inversor.py`, `modbus.py`, `voltronic.py`), SolarAssistant (`solar_assistant.py`), weather stations (`estacion.py`), Alexa (`alexa.py`), Telegram (`avisos.py`) and voice (`voz.py`).

The code itself (names, comments) is written in Spanish.

## Tests

    pip install -r requirements.txt pytest
    python -m pytest tests

## Not in this repository

- **The APKs and the USB image:** they are built from this code and published in [Releases](../../releases).
- **`home/tuya_nube/motor/`:** the Tuya cloud signature uses a Tuya library with its own copyright, which cannot be redistributed. Without it IALABHOME works the same with local Tuya; only the Tuya cloud account is missing.
- **The app signing keys:** everyone signs their own.

## Manual

- [English](manual/IALABHOME-English.pdf)
- [Español](manual/IALABHOME-Espanol.pdf)
- [Português (Brasil)](manual/IALABHOME-Portugues-Brasil.pdf)
- [All three languages in one PDF](manual/IALABHOME-3-idiomas.pdf)

## License

Copyright (C) 2026 the IALABHOME authors.

IALABHOME is free software under the **GPL-3.0** (full text in [LICENSE](LICENSE)): you can use it for free, copy it, study it and improve it. Anyone who distributes it, modified or not, must keep this authorship notice and provide the source code under the same license: it cannot be presented as their own work or made closed-source. It comes with no warranty.

The third-party components it uses, each with its own license, are listed in [LICENCIAS.md](LICENCIAS.md).
