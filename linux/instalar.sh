#!/bin/sh
# IALABHOME en un PC con Linux (Debian 12/13, Ubuntu 24.04+, Linux Mint 22, Raspberry Pi OS de 64 bits).
# Se ejecuta como root desde la carpeta que contiene ialabhome.py:
#     sudo sh linux/instalar.sh                 (zona horaria: la que ya tenga el PC)
#     sudo ZONA=Europe/Madrid sh linux/instalar.sh
# No borra nada de datos/ si ya existe: se puede repetir sin miedo (sirve también para actualizar).
set -eu
ORIGEN=$(cd "$(dirname "$0")/.." && pwd)
DESTINO=/opt/ialabhome

# La hora: las autos con hora fija («a las 8:00») y el sol van por la hora del PC. Ubuntu Server se
# instala en UTC: si el PC está en UTC y no se dice ZONA, se avisa (todo saltaría a deshora).
ZONA=${ZONA:-}
if [ -n "$ZONA" ]; then
  timedatectl set-timezone "$ZONA" 2>/dev/null || ln -sf "/usr/share/zoneinfo/$ZONA" /etc/localtime
elif [ "$(timedatectl show -p Timezone --value 2>/dev/null || echo UTC)" = "UTC" ]; then
  echo "AVISO: este PC está en hora UTC. Si no es lo que quieres, repite con  sudo ZONA=Europe/Madrid sh linux/instalar.sh"
fi

echo "1/6 Paquetes del sistema"
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip python3-dev build-essential libffi-dev curl ca-certificates rsync unzip ffmpeg bluez alsa-utils >/dev/null
# la foto de las cámaras más rápida en el motor (si la versión de Linux la tiene)
apt-get install -y -qq libturbojpeg0 >/dev/null 2>&1 || true
# Zigbee2MQTT pide Node 20 o más. Debian 13 lo trae; Linux Mint 22 / Ubuntu 24.04 traen el 18:
# entonces se pone el 22 de NodeSource (el paquete oficial de Node para Debian/Ubuntu).
NODE_OK=0
if command -v node >/dev/null 2>&1; then
  node -e 'process.exit(+process.versions.node.split(".")[0] >= 20 ? 0 : 1)' && NODE_OK=1
fi
if [ "$NODE_OK" = 0 ]; then
  CANDIDATO=$(apt-cache policy nodejs | awk '/Candidate:/ {print $2}' | cut -d. -f1 | sed 's/^[0-9]*://')
  if [ -n "$CANDIDATO" ] && [ "$CANDIDATO" -ge 20 ] 2>/dev/null; then
    apt-get install -y -qq nodejs npm >/dev/null
  else
    curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource_setup.sh
    bash /tmp/nodesource_setup.sh >/dev/null
    apt-get install -y -qq nodejs >/dev/null
  fi
fi
node -e 'const v=+process.versions.node.split(".")[0]; if(v<20){console.error("Node "+v+" es viejo: hace falta 20 o más"); process.exit(1)}'

echo "2/6 Usuario y carpeta"
id ialabhome >/dev/null 2>&1 || useradd --system --home "$DESTINO" --shell /usr/sbin/nologin ialabhome
# el coordinador Zigbee USB es /dev/ttyUSB0 o /dev/ttyACM0: hace falta el grupo dialout para abrirlo
usermod -aG dialout ialabhome 2>/dev/null || true
# y el Bluetooth del PC (sensores BLE): el grupo que deja hablar con BlueZ
getent group bluetooth >/dev/null && usermod -aG bluetooth ialabhome 2>/dev/null || true
# y el micro/altavoz USB (Ajustes → Voz)
usermod -aG audio ialabhome 2>/dev/null || true
# y el cable USB de los inversores Voltronic (sale como /dev/hidraw*, que de serie solo abre root)
echo 'KERNEL=="hidraw*", SUBSYSTEM=="hidraw", GROUP="dialout", MODE="0660"' > /etc/udev/rules.d/91-ialabhome-inversor.rules
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --subsystem-match=hidraw 2>/dev/null || true
mkdir -p "$DESTINO"
# el programa se pone siempre al día; datos/ solo se rellena lo que falta (no pisa lo de la casa)
rsync -a --exclude venv --exclude /motor --exclude node_modules --exclude /datos --exclude /zigbee/data --exclude '__pycache__' \
      --exclude /dart-sdk --exclude .dart_tool \
      --exclude 'cloudflared/*.exe' "$ORIGEN"/ "$DESTINO"/
# la red Zigbee (base de datos de aparatos) tampoco se pisa si ya vive aquí
mkdir -p "$DESTINO/zigbee/data"
[ -d "$ORIGEN/zigbee/data" ] && rsync -a --ignore-existing "$ORIGEN/zigbee/data"/ "$DESTINO/zigbee/data"/
mkdir -p "$DESTINO/datos"
chmod 700 "$DESTINO/datos"
[ -d "$ORIGEN/datos" ] && rsync -a --ignore-existing --exclude '*.log' --exclude 'secretos*' "$ORIGEN/datos"/ "$DESTINO/datos"/

echo "3/6 Python"
[ -x "$DESTINO/venv/bin/python" ] || python3 -m venv "$DESTINO/venv"
"$DESTINO/venv/bin/pip" install -q --upgrade pip
"$DESTINO/venv/bin/pip" install -q -r "$DESTINO/requirements.txt"

echo "4/6 Broker MQTT y Zigbee2MQTT (npm, puede tardar unos minutos)"
(cd "$DESTINO/broker" && npm ci --omit=dev --no-audit --no-fund --loglevel=error)
(cd "$DESTINO/zigbee" && npm ci --omit=dev --no-audit --no-fund --loglevel=error)

echo "4b/6 Dart (para las autos escritas en castellano)"
# El motor de frases es Dart. Se baja el Dart oficial (de Google) dentro de IALABHOME; no toca el sistema.
case "$(uname -m)" in
  aarch64|arm64) DARQ=arm64 ;;
  armv7l) DARQ=arm ;;
  *) DARQ=x64 ;;
esac
if [ ! -x "$DESTINO/dart-sdk/bin/dart" ]; then
  if curl -fsSL -o /tmp/dartsdk.zip \
       "https://storage.googleapis.com/dart-archive/channels/stable/release/latest/sdk/dartsdk-linux-$DARQ-release.zip"; then
    rm -rf "$DESTINO/dart-sdk" && unzip -q /tmp/dartsdk.zip -d "$DESTINO" && rm -f /tmp/dartsdk.zip
  else
    echo "AVISO: no he podido bajar Dart; IALABHOME funciona igual, solo sin las autos escritas en castellano"
  fi
fi
if [ -x "$DESTINO/dart-sdk/bin/dart" ]; then
  (cd "$DESTINO/escritas" && HOME="$DESTINO" "$DESTINO/dart-sdk/bin/dart" --disable-analytics >/dev/null 2>&1; \
   cd "$DESTINO/escritas" && HOME="$DESTINO" "$DESTINO/dart-sdk/bin/dart" pub get --offline >/dev/null) \
    || echo "AVISO: el motor de frases no se ha preparado; las autos escritas no saldrán"
fi

echo "4c/6 Motor de integraciones (para traer cualquier integración de una copia de Home Assistant)"
# El motor de Home Assistant (Apache 2.0) con su propio Python (3.14, licencia PSF), dentro de IALABHOME.
# No toca el Python del sistema. Solo escucha dentro del PC (127.0.0.1) y sin pantalla.
MOTOR="$DESTINO/motor"
MOTOR_VERSION="$(cat "$DESTINO/motor_version.txt" 2>/dev/null || echo 2026.12.2)"
mkdir -p "$MOTOR"
if [ ! -x "$MOTOR/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR="$MOTOR" UV_NO_MODIFY_PATH=1 sh >/dev/null 2>&1 \
    || echo "AVISO: no he podido bajar uv; IALABHOME funciona igual, solo sin el motor de integraciones"
fi
if [ -x "$MOTOR/uv" ]; then
  export UV_PYTHON_INSTALL_DIR="$MOTOR/python" UV_CACHE_DIR="$MOTOR/cache"
  "$MOTOR/uv" python install 3.14 >/dev/null 2>&1 \
  && { [ -x "$MOTOR/venv/bin/python" ] || "$MOTOR/uv" venv -q --python 3.14 "$MOTOR/venv"; } \
  && "$MOTOR/uv" pip install -q --python "$MOTOR/venv/bin/python" "homeassistant==$MOTOR_VERSION" uv \
  && { # las piezas, en las versiones que el motor fija: si no, las cambia él al arrancar, ya cargadas, y fallan integraciones
       FIJAS=$(ls "$MOTOR"/venv/lib/python*/site-packages/homeassistant/package_constraints.txt 2>/dev/null | head -1)
       [ -z "$FIJAS" ] || "$MOTOR/uv" pip install -q --python "$MOTOR/venv/bin/python" -c "$FIJAS" "homeassistant==$MOTOR_VERSION" uv \
         || echo "AVISO: no he podido igualar las piezas del motor; se igualan solas en su primer arranque"; } \
  && echo "   motor $MOTOR_VERSION listo" \
  || echo "AVISO: el motor de integraciones no se ha instalado; IALABHOME funciona igual con lo suyo"
fi

echo "5/6 Cloudflare (solo se usa si activas «Entrar desde fuera» en Ajustes)"
if [ ! -x "$DESTINO/cloudflared/cloudflared" ]; then
  mkdir -p "$DESTINO/cloudflared"
  case "$(uname -m)" in
    aarch64|arm64) ARQ=arm64 ;;
    armv7l) ARQ=arm ;;
    *) ARQ=amd64 ;;
  esac
  curl -fsSL -o "$DESTINO/cloudflared/cloudflared" \
       "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$ARQ" \
    && chmod 755 "$DESTINO/cloudflared/cloudflared" \
    || echo "AVISO: no he podido bajar cloudflared; IALABHOME funciona igual, solo sin entrar desde fuera"
fi

echo "5b/6 USB (para traer la copia de Home Assistant desde un pincho)"
# Todo pincho USB se monta solo, de SOLO LECTURA, en /media/ialabhome-usb/<nombre>: el que ya está puesto
# al arrancar y el que se enchufa después. Así IALABHOME encuentra la copia de Home Assistant sola.
rm -f /etc/udev/rules.d/90-ialabhome-usb.rules
udevadm control --reload-rules 2>/dev/null || true
sed "s#/opt/ialabhome#$DESTINO#g" "$DESTINO/linux/ialabhome-usb.service" > /etc/systemd/system/ialabhome-usb.service
systemctl daemon-reload
systemctl enable ialabhome-usb >/dev/null 2>&1 || true
systemctl restart ialabhome-usb || true

echo "6/6 Servicio (arranca solo al encender)"
# es la casa: que no se duerma nunca (Mint con escritorio suspende solo si nadie lo toca)
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 || true
chown -R ialabhome:ialabhome "$DESTINO"
chmod 700 "$DESTINO/datos"
cp "$DESTINO/linux/ialabhome.service" /etc/systemd/system/ialabhome.service
# apagar o reiniciar el PC desde Ajustes (la casa corre sin permisos de administrador)
cp "$DESTINO/linux/ialabhome-apagar.path" "$DESTINO/linux/ialabhome-apagar.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ialabhome-apagar.path >/dev/null 2>&1 || true
systemctl enable ialabhome
systemctl restart ialabhome
sleep 5
systemctl --no-pager --lines=5 status ialabhome || true
echo "Hecho. Abre en el navegador (la primera vez sale el asistente de bienvenida): http://$(hostname -I | awk '{print $1}'):$(python3 -c "import json;print(json.load(open('$DESTINO/datos/config.json')).get('puerto',8124))" 2>/dev/null || echo 8124)"
