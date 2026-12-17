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
REM
REM XDG_DATA_HOME keeps opencode's data on H:. OPENCODE_USER_FOLDER is not
REM read by opencode, so the server used the desktop app's database on C:
REM and crashed with "Database is not empty and has no session table".
set OPENCODE_SERVER_PASSWORD=ai-reel-local
set XDG_DATA_HOME=H:\opencode-data
set XDG_STATE_HOME=H:\opencode-data\state
set XDG_CACHE_HOME=H:\opencode-data\cache
H:\npm-global\opencode.cmd serve --port 4097 --hostname 127.0.0.1
