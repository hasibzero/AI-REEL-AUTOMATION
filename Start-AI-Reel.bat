@echo off
REM ===================================================================
REM  AI Reel - one-click starter
REM
REM  Double-click to start with the usual settings.
REM  For a batch with chosen models, run it from a command prompt:
REM
REM      Start-AI-Reel.bat -Model groq:openai/gpt-oss-120b -Quality high_detail
REM
REM  Options:
REM    -Model    writing model for every topic produced this session
REM              (omit for the chain's own order)
REM    -Quality  fast ^| balanced ^| high_detail ^| ultra
REM    -Caption  word ^| sentence ^| karaoke
REM
REM  Ollama is NOT started here. Start it yourself when you want local models.
REM
REM  n8n is NOT started here either -- it is a separate service with its own
REM  data folder on H:. Use Start-n8n.bat when you want auto-posting.
REM ===================================================================
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ai-reel.ps1" -Action start %*
echo.
pause
