@echo off
REM Runs a private opencode server for this project.
REM
REM Why this exists: opencode's free models answer only from inside opencode
REM itself -- a direct call to the hosted inference endpoint is refused with
REM "FreeTierError: the free tier can only be used from within OpenCode".
REM Talking to a local opencode server is inside OpenCode.
REM
REM The password is set here so the pipeline and this server agree on it, and
REM it is local-only: the server binds to 127.0.0.1, so nothing off this
REM machine can reach it.
set OPENCODE_SERVER_PASSWORD=ai-reel-local
set OPENCODE_USER_FOLDER=H:\opencode-data
H:\npm-global\opencode.cmd serve --port 4097 --hostname 127.0.0.1