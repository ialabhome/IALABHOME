# Licencias

El código de IALABHOME (carpetas `home/`, `web/`, `linux/`, `windows/`, `tests/` y `ialabhome.py`) es propio.

Copyright (C) 2026 los autores de IALABHOME.

IALABHOME es software libre: se publica bajo la **Licencia Pública General de GNU, versión 3 (GPL-3.0)**, cuyo texto completo está en el fichero `LICENSE`. En pocas palabras: se puede usar gratis, copiar, estudiar y mejorar; quien lo reparta (cambiado o no) tiene que mantener este aviso de autoría y entregar el código con la misma licencia. No se puede presentar como obra propia ni cerrarlo. IALABHOME se ofrece sin ninguna garantía.

IALABHOME usa estas piezas de otros, cada una con su licencia:

| Pieza | Para qué | Licencia | Dónde |
|---|---|---|---|
| Zigbee2MQTT | Hablar con los aparatos Zigbee (programa aparte, se instala con npm) | GPL-3.0 | https://github.com/Koenkk/zigbee2mqtt |
| Aedes | Servidor MQTT propio (`broker/`) | MIT | https://github.com/moscajs/aedes |
| Material Design Icons | Iconos de la pantalla (`web/mdi/`) | Apache-2.0 (iconos) · MIT (fuente) | https://pictogrammers.com |
| paho-mqtt | Cliente MQTT en Python | EPL-2.0 / EDL-1.0 | https://github.com/eclipse/paho.mqtt.python |
| tinytuya | Aparatos Tuya por la red de casa | MIT | https://github.com/jasonacox/tinytuya |
| python-broadlink | Mandos Broadlink | MIT | https://github.com/mjg59/python-broadlink |
| AlexaPy | Avisos por los Echo | Apache-2.0 | https://gitlab.com/keatontaylor/alexapy |
| PyYAML | Leer las autos en YAML | MIT | https://pyyaml.org |
| securetar (+ PyNaCl) | Abrir las copias cifradas de Home Assistant al traer una casa | Apache-2.0 | https://github.com/pvizeli/securetar |
| requests, aiohttp, websockets, cryptography | Red y cifrado | Apache-2.0 / BSD | PyPI |
| three.js | Dibujar el Floorplan en 3D (dentro de `web/plano3d.js`, con su licencia) | MIT | https://threejs.org |
| OpenCV (opencv-python-headless), NumPy, Shapely | Leer el dibujo del Floorplan y pasarlo a 3D | Apache-2.0 / BSD-3-Clause | PyPI |
| segno | Códigos QR (volver a entrar en una cuenta desde el motor) | BSD-3-Clause | PyPI |
| Mapas de inversores de ha-solarman | Qué hay en cada registro de Deye, Sofar, Solis, Afore, Kstar, SRNE… (`mapas/inversores/*.yaml`, copiados sin cambios del commit 84982c5 de nov. 2026) | MIT (© David Rapan y colaboradores; ver `mapas/inversores/LICENCIA-ha-solarman.txt`) | https://github.com/davidrapan/ha-solarman |
| pyserial | Leer inversores por cable RS485 (opcional) | BSD-3-Clause | https://github.com/pyserial/pyserial |
| cloudflared | Túnel para entrar desde fuera (opcional, se baja al instalar) | Apache-2.0 | https://github.com/cloudflare/cloudflared |
| Motor de integraciones: Home Assistant Core | Las integraciones que IALABHOME no lleva de serie (carpeta `motor/`, se instala con pip al instalar IALABHOME, sin cambiarlo; no tiene pantalla y solo escucha dentro del PC) | Apache-2.0 | https://github.com/home-assistant/core |

El lector de Modbus y del palito Solarman (`home/modbus.py`) y el intérprete de mapas (`home/mapas_inversor.py`)
son propios, escritos a partir de la especificación pública de Modbus y del formato de trama Solarman V5 tal como lo
documenta pysolarmanv5 (MIT, © Jonathan McCrohan). Los mapas `huawei_sun2000.yaml` y `victron_gx.yaml` los escribió
IALABHOME a partir de los documentos públicos de registros de Huawei y Victron. SunSpec es un estándar abierto.
De SolarAssistant (programa de pago y cerrado) solo se usa lo que publica por MQTT y su lista pública de marcas.

Zigbee2MQTT se usa como programa separado, sin cambiarlo: IALABHOME solo le habla por MQTT.
El motor de integraciones también es un programa separado: IALABHOME le habla por la red interna del PC. Cada integración que se pone en él conserva su licencia y sus autores (de su `manifest.json`), que IALABHOME enseña en Ajustes, y las librerías que pide cada una llevan la suya; antes de bajarlas se mira que sean libres. El lector Voltronic/Axpert (`home/voltronic.py`) es propio, escrito a partir del protocolo PI30 publicado.

## Servicios de terceros

Las integraciones marcadas **«nube»** en Ajustes (eWeLink, Alexa, WattSeek) entran en servicios de los
fabricantes por vías no oficiales. Pueden dejar de funcionar si el fabricante cambia algo, y cada uno las
activa bajo su responsabilidad y con su propia cuenta. IALABHOME no está relacionada con esas marcas.

Las autos usan un formato YAML compatible con el habitual en domótica, para poder pegar las que ya se tengan.

## Dart (motor de frases)

Los instaladores bajan el SDK de Dart oficial de Google (licencia BSD de 3 cláusulas) dentro de la
carpeta de IALABHOME, solo para correr el motor de frases de `escritas/`. El motor de frases es
propio, de los autores de IALABHOME.
