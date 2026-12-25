# IALABHOME

La casa en un PC: luces, enchufes, persianas, sensores, aire, energía y avisos, con su pantalla,
sus autos y un diagnóstico que dice qué falla y cómo arreglarlo. Funciona sin nube; la nube es opcional.

## Instalar

**Linux** (Debian 12/13, Ubuntu 24.04+, Linux Mint 22, Raspberry Pi OS de 64 bits), desde esta carpeta:

    sudo ZONA=Europe/Madrid sh linux/instalar.sh

Queda como servicio: arranca sola al encender el PC y se levanta sola si se cae. La zona horaria
importa: las autos con hora («a las 8:00») y el sol van por la hora del PC.

**Windows** (con Python 3.11+ y Node 20+ instalados): doble clic en `windows\IALABHOME.bat`.
La primera vez prepara todo y tarda unos minutos.

Los dos instaladores bajan solos lo que falta: las librerías de Python y de Node, y el **Dart oficial**
(dentro de la carpeta de IALABHOME, sin tocar el sistema) para las autos escritas en castellano. Si
algo no se puede bajar, IALABHOME funciona igual y lo dice.

## Primera vez

Abre `http://IP-DEL-PC:8124` desde cualquier navegador de la casa. Sale la bienvenida:

1. Nombre de la casa.
2. Contraseña (solo hace falta para entrar desde fuera; desde casa se entra sin ella).
3. Integraciones: activa lo que tengas (Zigbee, Tuya, Broadlink, Telegram, placas solares…).

Al terminar, IALABHOME se reinicia con lo que hayas puesto y sale la casa con un panel hecho solo
a partir de los aparatos que encuentre. Con **EDITAR** se cambia todo (tarjetas, pestañas, plano).

## Lo que trae

- **Autos** (cuándo / si / entonces). Se escriben en YAML o **como las dirías**: «si hay movimiento
  en el recibidor enciende la luz de la cocina 5 minutos». IALABHOME te dice en palabras lo que ha
  entendido y la guarda **apagada**, para que la revises y la enciendas tú.
- **Scripts**: varias cosas de una vez, sin «cuándo». Una frase sin «cuándo» («baja todas las
  persianas y apaga las luces») sale como script. Se lanzan con un botón, desde una tarjeta o desde
  una auto.
- **Diagnóstico**: revisa las autos solo, dice qué falla y cómo arreglarlo; cada mañana a las 9 avisa
  por Telegram si hay fallos nuevos.
- **Broadlink** (Ajustes → Broadlink): busca los mandos en la red y **aprende los botones del mando
  de verdad**, de infrarrojos o de radio. Con ellos se hacen interruptores, botones y persianas.
- **Solar** (Ajustes → Placas solares): lo producido cada día, si los paneles rinden lo que
  deberían con la luz que ha habido (con aviso si rinden poco), el autoconsumo, lo ahorrado y
  **qué te compensa más: más batería o más paneles**, y en cuántos años se paga, calculado con lo que
  pasa de verdad en tu casa. Los precios orientativos salen de SolarLab y se pueden cambiar.

- **Qué pasa** (pestaña): IALABHOME apunta todo lo que pasa en casa y quién lo mandó (35 días). Con eso:
  - **¿Por qué ha pasado?** «¿por qué se encendió la luz del recibidor a las 3?» → qué auto fue y por qué
    saltó, o que fue a mano. También **por Telegram**: el bot contesta en los chats de la casa
    («¿por qué…?», «pilas», «sol», «presencia sí/no»).
  - **¿Cuándo habría saltado?** (en el editor de cada auto): la repasa sobre lo que pasó de verdad los
    últimos 7 días antes de encenderla.
  - **Costumbres**: lo que haces a mano casi cada día a la misma hora, convertido en auto si quieres.
  - **Pilas**: cuántos días le quedan a cada una, con aviso por Telegram dos semanas antes.
  - **Simular que hay alguien**: repite las luces de hace una semana, con unos minutos de azar.
  - **Qué aparato gasta**: con el medidor de toda la casa (IAMMETER, Shelly EM, inversor…) reconoce los
    aparatos por sus saltos de potencia. Es aproximado.
- **Inversores y baterías** (Ajustes → Inversores y baterías): «Buscar en la red» encuentra el palito WiFi
  Solarman (Deye, Sofar, Solis, Afore, Kstar…) o el Modbus TCP (Huawei, Victron, y SMA, Fronius y demás por
  SunSpec), prueba sus 33 mapas y propone cuál es, enseñando lo que lee. Tú lo añades. Solo lee: nunca cambia
  nada del inversor. Por cable RS485 también. Con SolarAssistant: basta con que publique en el MQTT de IALABHOME.
  Luego, en Placas solares, «Rellenar con…» pone los sensores solo.
- **Semáforo solar** (pestaña Solar): si sobra sol ahora («buen momento para la lavadora») o estás
  comprando; sensor «Sol que sobra» para las autos y aviso por Telegram opcional.

## Dónde está cada cosa

| | |
|---|---|
| `datos/` | Lo de cada casa: ajustes, panel, autos, scripts, mandos Broadlink, historia solar, historia de la casa (`historial/`), nombres, registro de aparatos. Las claves van cifradas aparte. **Es lo único que hay que copiar para una copia de seguridad** (junto con `zigbee/data/`). |
| `zigbee/data/` | La red Zigbee (aparatos emparejados). Si se pierde, hay que volver a emparejarlos. |
| `home/` | El motor. |
| `web/` | La pantalla. |
| `escritas/` | El motor de frases (autos escritas en castellano). |

## Puertos

8124 pantalla · 1883 MQTT · 8099 Zigbee2MQTT (si Zigbee está activo).

## Licencias

Ver `LICENCIAS.md`: lo de IALABHOME es propio; las piezas de otros (Zigbee2MQTT, iconos, librerías)
van con su licencia.
