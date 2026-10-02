@echo off
REM Starts n8n with its data on H:, not C:.
REM
REM The data folder holds the encryption key that protects stored credentials,
REM so it belongs wherever there is room -- C: was nearly full. The path is
REM also set as a user environment variable, so this script is belt and
REM braces for anyone who starts n8n from somewhere that predates that.
setlocal
set "N8N_USER_FOLDER=H:\n8n-data"
set "N8N_PORT=5678"
if not exist "H:\npm-global\n8n.cmd" (
  echo n8n is not installed at H:\npm-global\n8n.cmd
  echo Install it with:  npm install -g n8n --omit=dev
  echo.
  pause
  exit /b 1
)
echo Starting n8n - data folder: %N8N_USER_FOLDER%
echo Open http://localhost:%N8N_PORT% when it says "Editor is now accessible".
echo.
"H:\npm-global\n8n.cmd"
