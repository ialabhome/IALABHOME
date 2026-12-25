@echo off
rem IALABHOME en Windows. Hace falta Python 3.11+ y Node 20+ instalados (python.org y nodejs.org).
rem La primera vez prepara todo (tarda unos minutos); luego arranca directo.
rem Si se cierra o se reinicia desde Ajustes, vuelve a arrancar sola. Para pararla: cerrar esta ventana.
setlocal
cd /d "%~dp0.."
where python >nul 2>nul || (echo Falta Python: instalalo desde https://www.python.org/downloads/ marcando "Add to PATH" & pause & exit /b 1)
where node >nul 2>nul || (echo Falta Node.js 20 o mas: instalalo desde https://nodejs.org/ & pause & exit /b 1)
if not exist venv\Scripts\python.exe (
  echo Preparando Python...
  python -m venv venv || (pause & exit /b 1)
  venv\Scripts\python -m pip install -q --upgrade pip
  venv\Scripts\python -m pip install -q -r requirements.txt || (pause & exit /b 1)
)
if not exist broker\node_modules (
  echo Preparando el servidor MQTT...
  pushd broker & call npm ci --omit=dev --no-audit --no-fund --loglevel=error & popd
)
if not exist dart-sdk\bin\dart.exe (
  echo Bajando Dart, para las autos escritas en castellano...
  powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { Invoke-WebRequest -UseBasicParsing 'https://storage.googleapis.com/dart-archive/channels/stable/release/latest/sdk/dartsdk-windows-x64-release.zip' -OutFile $env:TEMP\dartsdk.zip; Expand-Archive -Force $env:TEMP\dartsdk.zip .; Remove-Item $env:TEMP\dartsdk.zip } catch { Write-Host 'No he podido bajar Dart: IALABHOME funciona igual, sin las autos escritas' }"
)
if exist dart-sdk\bin\dart.exe if not exist escritas\.dart_tool\package_config.json (
  pushd escritas & ..\dart-sdk\bin\dart.exe pub get --offline >nul & popd
)
if not exist zigbee\node_modules (
  echo Preparando Zigbee2MQTT, puede tardar...
  pushd zigbee & call npm ci --omit=dev --no-audit --no-fund --loglevel=error & popd
)
venv\Scripts\python ialabhome.py --con-reinicio
