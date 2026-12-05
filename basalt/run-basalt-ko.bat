@echo off
setlocal
rem Basalt + ko-filter proxy launcher. Edit the four values below for this PC.
rem Clients must connect to KO_PORT. BASALT_PORT must match the port Basalt listens on.
rem   set KO_FILTER=0            run Basalt only (no filter)
rem   set KO_MESSAGES_MODE=...   translate (default, verified on Basalt 0.6.2) or inject
rem   set KO_BIAS_FORMAT=...     object (default, verified on Basalt 0.6.2) or pairs
rem Details: README-basalt.md
set "BASALT_DIR=C:\basalt"
set "BASALT_ARGS=serve --config basalt_config.json"
set BASALT_PORT=8080
set KO_PORT=8090

set "HERE=%~dp0"
set "BASALT_EXE=%BASALT_DIR%\bin\basalt.exe"
set "PY=%BASALT_DIR%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if not exist "%BASALT_EXE%" (
  echo [ko-filter] not found: %BASALT_EXE%
  echo [ko-filter] edit BASALT_DIR in %~nx0
  exit /b 1
)
"%PY%" "%HERE%run_basalt_ko.py" --listen-port %KO_PORT% --upstream-port %BASALT_PORT% --cwd "%BASALT_DIR%" -- "%BASALT_EXE%" %BASALT_ARGS% %*
