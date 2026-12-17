// PM2 supervises the pipeline's long-running processes.
//
// Two rules are set on every app, and both exist because of a failure that
// looked like the launcher misbehaving:
//
//   max_restarts / restart_delay -- PM2 restarts a crashed process forever by
//     default. On Windows each restart spawns a console window, so an app that
//     can never start (a missing binary, a bad path) produced a window that
//     flashed and vanished, over and over, for as long as the daemon ran. It
//     looked like a popup bug in the starter. Capping restarts turns that into
//     one visible failure with a name on it.
//
//   autorestart is on, but restart_delay spaces the attempts out, so a service
//     that is still booting is not hammered.
//
// Redis was here until this file was corrected: it pointed at
// H:\AI REEL\redis\redis-server.exe, which does not exist. Nothing reads
// redis_url -- the queue is SQLite -- so the entry only ever failed.
const SUPERVISE = {
  watch: false,
  autorestart: true,
  max_restarts: 3,
  restart_delay: 5000,
  exp_backoff_restart_delay: 10000,
  min_uptime: 20000,
  max_memory_restart: '2G',
  // Without this, every app gets a visible console window that flashes on the
  // taskbar each time it restarts. ComfyUI's own window was appearing over
  // whatever the user was using, with a title reading
  // "G:\comfy\1\ComfyUI\.venv\Scripts\python.exe" -- the interpreter path,
  // because the window is spawned before the process knows what it is.
  windowsHide: true,
};

// The pipeline's own opencode server password, read from .env so the two
// never disagree: the worker authenticates with OPENCODE_SERVER_PASSWORD
// from the same file. (A stale copy of this variable once leaked into the
// PM2 daemon from the desktop app's environment and every script fell
// through to the local model -- so it is read here, not inherited.)
function envPassword() {
  try {
    const fs = require('fs');
    const env = fs.readFileSync('H:\\AI REEL\\.env', 'utf8');
    const m = env.match(/^\s*OPENCODE_SERVER_PASSWORD\s*=\s*(\S+)\s*$/m);
    return (m && m[1]) || '';
  } catch (e) {
    return '';
  }
}

module.exports = {
  apps: [
    {
      // ComfyUI Desktop's install, which is where the Qwen-Image weights are.
      //
      // This pointed at H:\AI REEL\comfyui_repo, a checkout with no models
      // directory at all, and ran it with `script: 'python'`, which resolves to
      // whatever python is first on PATH -- here, an unrelated agent's venv.
      // Both together meant ComfyUI came up healthy on /system_stats and then
      // rejected every graph with `unet_name not in []`, because it had no
      // models to load. The launcher's health check passes on a server that
      // cannot generate anything, which is why it went unnoticed.
      //
      // The python must be this install's own venv: the standalone build pins
      // torch for its CUDA version and its own comfy-kitchen, and running it
      // under a different interpreter is how the graph ends up invalid.
      name: 'comfyui',
      cwd: 'G:\\comfy\\1\\ComfyUI',
      // pythonw, not python: ComfyUI's console window was appearing over
      // whatever the user was using, titled with the interpreter path
      // ("G:\comfy\1\ComfyUI\.venv\Scripts\python.exe"), and it reappeared on
      // every restart. pythonw is the same interpreter with no console, so the
      // window never exists. PM2's windowsHide is set too but this build of
      // PM2 did not honour it for an already-spawned window.
      //
      // The cost is that ComfyUI's stdout is discarded rather than captured, so
      // `pm2 logs comfyui` will not show its startup output. Its own log files
      // under ComfyUI/user/ and the port serving requests are the signals that
      // matter; the launcher checks that its models are loadable, not its logs.
      script: 'G:\\comfy\\1\\ComfyUI\\.venv\\Scripts\\pythonw.exe',
      args: 'main.py --lowvram --vram-headroom 2 --enable-cors-header --listen 0.0.0.0 --port 8188',
      ...SUPERVISE,
    },
    {
      name: 'worker',
      cwd: 'H:\\AI REEL',
      script: 'H:\\AI REEL\\venv\\Scripts\\pythonw.exe',
      args: '-m src.queue.worker worker-1',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
        DB_PATH: 'H:\\AI REEL\\data\\topics.db',
        COMFYUI_URL: 'http://127.0.0.1:8188',
        OLLAMA_URL: 'http://127.0.0.1:11434',
        OUTPUT_DIR: 'H:\\AI REEL\\output',
        MUSIC_DIR: 'H:\\AI REEL\\music',
        // Pinned, not inherited. The OpenCode desktop app sets a user-level
        // OPENCODE_SERVER_PASSWORD, and `pm2 restart --update-env` copies the
        // shell's environment into the daemon. The worker then authenticates
        // against its own server with the desktop's password and every script
        // link 1 fails with 401, silently falling through to worse models.
        OPENCODE_SERVER_PASSWORD: envPassword()
      }
    },
    {
      name: 'api',
      cwd: 'H:\\AI REEL',
      script: 'H:\\AI REEL\\venv\\Scripts\\pythonw.exe',
      args: '-m uvicorn web_ui.backend.app.main:app --host 0.0.0.0 --port 8000',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
        DB_PATH: 'H:\\AI REEL\\data\\topics.db',
        N8N_WEBHOOK_URL: 'http://localhost:5678/webhook/shorts',
        // Same reason as the worker: the API lists the script models by
        // asking the private opencode server, and an inherited desktop
        // password turns that into a 401 and an empty picker.
        OPENCODE_SERVER_PASSWORD: envPassword()
      }
    },
    {
      name: 'frontend',
      cwd: 'H:\\AI REEL\\web_ui\\frontend',
      script: 'H:\\AI REEL\\web_ui\\frontend\\node_modules\\vite\\bin\\vite.js',
      // Port 5173, not 3000. Windows reserves 2991-3190 for Hyper-V and
      // friends, so 3000 cannot be bound at all -- vite fails with EACCES on
      // 0.0.0.0:3000 and the UI simply never comes up. The reservation
      // appeared after this was first set up, which is why it worked once.
      // 5173 is outside every excluded range and is vite's own default.
      args: '--host 0.0.0.0 --port 5173',
      ...SUPERVISE,
      // No VITE_API_URL. It was set to 'http://localhost:8000', which wins over
      // the same-origin fallback in api.ts because import.meta.env is baked in
      // at build time -- so the fallback never took effect and every device
      // but this one sent its API calls to its own localhost, where nothing
      // listens. The page loaded and then failed every request with an API
      // error. Left unset, the UI uses the relative /api paths that the dev
      // server proxies below, which work from any host.
    },
    {
      // Shared local voice + captions API (OpenAI-compatible subset).
      //
      // The Remotion studio app ("H:\Ai-REEL-remotion") uses this instead of
      // running its own Kokoro/Whisper engines: GET /v1/models,
      // POST /v1/audio/speech (Kokoro ONNX) and POST /v1/audio/transcriptions
      // (Whisper base) on :8881. Same weights the worker uses (models/ dir),
      // one load in RAM, both apps. Engines load lazily on first request, so
      // the process boots fast; /health reports what is loaded.
      name: 'voice-api',
      cwd: 'H:\\AI REEL',
      script: 'H:\\AI REEL\\venv\\Scripts\\pythonw.exe',
      args: '-m uvicorn src.voice_api.server:app --host 0.0.0.0 --port 8881',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
        KOKORO_MODEL_PATH: 'H:\\AI REEL\\models\\kokoro-v0_19.onnx',
        KOKORO_VOICES_PATH: 'H:\\AI REEL\\models\\voices-v1.0.bin',
        WHISPER_MODEL: 'base',
      }
    },
    {
      // Separate :5003 voice slot for the Remotion studio app's `coqui-tts`
      // provider (GET / probes root, POST /api/tts synthesizes).
      //
      // Engine is Piper, not Coqui XTTS: the `TTS` package ships as source
      // and needs MSVC C++ to build; this box has no compiler and C: is
      // full so Build Tools cannot be installed. Piper ships prebuilt
      // wheels, runs offline on CPU, and serves the same contract, so the
      // provider needed no changes. Own venv (coqui-venv) so its numpy/
      // onnxruntime versions never fight the pipeline venv's pinned torch.
      // Weights: H:\AI REEL\models\piper (NOT C:, which is full).
      name: 'coqui-tts',
      cwd: 'H:\\AI REEL',
      script: 'coqui-venv\\Scripts\\pythonw.exe',
      args: '-m uvicorn src.voice_api.piper_server:app --host 0.0.0.0 --port 5003',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
      }
    },
    {
      // opencode is deliberately NOT a PM2 app.
      //
      // It tried three ways. Through wscript for a hidden window: started
      // nothing at all -- a .cmd shim behind nested "cmd /c" with escaped
      // quotes does not survive WSH -- and PM2 reported success with an empty
      // log. Through cmd.exe directly, which is closer: PM2 accepted the
      // config and then refused to list the app at all. The batch file itself
      // works every time when a shell runs it.
      //
      // So the launcher runs it, hidden, with Start-Process. That is also where
      // it belongs: it holds the page token and can post with it, so it is a
      // thing you start deliberately rather than something that restarts
      // itself after a crash.
      name: 'opencode',
      cwd: 'H:\\npm-global',
      // Kept in the file as documentation of the above, not as a running app.
      interpreter: 'cmd.exe',
      args: '/c ""H:\\AI REEL\\Start-opencode.bat""',
      ...SUPERVISE,
      autorestart: false,
    },
    {
      // The pipeline's private opencode server: the free-model script writer
      // (muse-spark) the worker pins. Port 4098, because 4097 belongs to the
      // OpenCode desktop app, which uses its own password -- sharing the port
      // meant sharing its credentials, and the pipeline authenticated
      // against the wrong server.
      //
      // Supervised (not a stray background process) because an unsupervised
      // one died silently once and every script fell through to worse
      // models with no error naming the server. If this app will not stay
      // up, the worker log says "All connection attempts failed" and the
      // scripts come from llama3.1:8b instead.
      name: 'opencode-local',
      cwd: 'H:\\AI REEL',
      // The exe directly, not the .cmd shim: PM2 needs a script path, and a
      // shim through cmd.exe both breaks that and flashes consoles.
      script: 'H:\\npm-global\\node_modules\\opencode-ai\\bin\\opencode.exe',
      args: 'serve --port 4098 --hostname 127.0.0.1',
      ...SUPERVISE,
      env: {
        OPENCODE_SERVER_PASSWORD: envPassword(),
        // opencode reads its data folder from the XDG variables, not from
        // OPENCODE_USER_FOLDER. Without these it opened the desktop app's
        // database on C: (a newer schema) and crashed at boot with
        // "Database is not empty and has no session table". Kept on H:.
        XDG_DATA_HOME: 'H:\\opencode-data',
        XDG_STATE_HOME: 'H:\\opencode-data\\state',
        XDG_CACHE_HOME: 'H:\\opencode-data\\cache',
      },
    },
    {
      // The public HTTPS URL Instagram fetches the finished video from.
      // Instagram will not accept an upload -- it is handed a URL and pulls
      // the file itself -- so a public host for the local API is a hard
      // requirement, not a convenience. A cloudflared quick tunnel supplies
      // one with no account and no DNS setup.
      //
      // Supervised, because the URL dies with the process and every publish
      // after that fails with "Instagram needs a PUBLIC https URL". The
      // supervisor writes each new hostname into .env's PUBLIC_MEDIA_URL, and
      // the worker reads that value at publish time, so a changing URL never
      // needs a worker restart.
      name: 'tunnel',
      cwd: 'H:\\AI REEL',
      // python.exe, not pythonw.exe: this app's whole job is to say which URL
      // it got, and pythonw.exe has no stdout for PM2 to log.
      script: 'H:\\AI REEL\\venv\\Scripts\\python.exe',
      // Quoted: PM2 splits args on spaces, and the path has one.
      args: '"H:\\AI REEL\\tools\\cloudflared_tunnel.py"',
      ...SUPERVISE,
      autorestart: true,
    },
  ]
}

// ---------------------------------------------------------------------------
// n8n: auto-posting. NOT started with the pipeline, and deliberately so.
//
// The chain itself works -- the worker fires the webhook, n8n runs the
// workflow, the API calls Facebook -- and Facebook refuses the file transfer
// with NotAuthorizedError. Booting 233MB of Node on every launch, and waiting
// on it during startup, to reach a step that is refused is cost without
// benefit, and it misleads: the pipeline looks like it depends on it.
//
// To bring it back once the app's permission to publish video is sorted:
//     pm2 start ecosystem.config.js --only n8n
// or uncomment the block below and it rejoins the one-click start.
//
// The workflow, the uploader and the credentials are all still in place, so
// there is nothing to rebuild when that happens.
// ---------------------------------------------------------------------------
/*
    {
      // n8n runs here rather than from a terminal window, for the same reason
      // the rest do: no console flashing on the taskbar, restarted if it dies,
      // and started by the one-click launcher instead of a window that has to
      // be left open.
      //
      // N8N_USER_FOLDER is set explicitly rather than left to the user
      // environment variable, because the default is %USERPROFILE%\.n8n on a
      // C: drive that was nearly full. That folder holds the encryption key
      // for stored credentials, so it is not something to lose to a default.
      name: 'n8n',
      cwd: 'H:\\npm-global',
      // Through WScript, with window style 0, so the whole process tree is
      // hidden.
      //
      // PM2's windowsHide covers only the process it starts, and n8n spawns a
      // task runner as a child that inherits nothing -- a console window sat on
      // the taskbar and would not go away. N8N_RUNNERS_ENABLED=false does not
      // help: n8n starts the internal runner regardless. Launching through
      // WScript with a hidden window is what the children inherit.
      interpreter: 'wscript.exe',
      script: 'H:\\npm-global\\run-n8n-hidden.vbs',
      ...SUPERVISE,
      // n8n is supervised loosely: it is a convenience, not part of the
      // pipeline, and a restart loop here should never cost a render.
      min_uptime: 60000,
      autorestart: false,
      env: {
        N8N_USER_FOLDER: 'H:\\n8n-data',
        N8N_PORT: '5678',
        // Loopback only. The UI, the worker and n8n are all on this machine;
        // exposing the editor, which holds a page token and can post to it, is
        // not a default worth having.
        N8N_HOST: '127.0.0.1',
        // The task runner is a separate Node process that n8n spawns for code
        // nodes, and it does not inherit this app's hidden-window setting --
        // so it opened a console window on the taskbar that would not go away.
        // The reel workflow is HTTP requests only, so nothing here executes
        // code and the runner is pure weight.
        //
        // Note the sign: n8n reads N8N_RUNNERS_ENABLED, not
        // N8N_RUNNERS_DISABLED. The negative form is silently ignored, which
        // is why the window survived the first attempt at this.
        N8N_RUNNERS_ENABLED: 'false',
        // n8n 2.0 restricted filesystem access by default. The Read Binary
        // File node then returns nothing at all -- no error -- so the workflow
        // stopped there and n8n reported SUCCESS, having posted nothing. That
        // is the worst kind of failure: it looks like it worked.
        // Scoped to the one folder the reels live in, not the whole disk.
        // The workflow reads the page token as \.FB_PAGE_ACCESS_TOKEN.
        // n8n allows that by DEFAULT and this variable must therefore be left
        // unset. Setting it to the string 'false' turns access OFF, because
        // n8n tests it with if (process.env.N8N_BLOCK_ENV_ACCESS_IN_NODE)
        // and any non-empty string -- including 'false' -- is truthy in
        // JavaScript. It was set to 'false' to try to allow access, and that is
        // what produced 'access to env vars denied'.
        // Update and template checks reach out on every start and are no use to
        // a single-user local install.
        N8N_DIAGNOSTICS_ENABLED: 'false',
        N8N_VERSION_NOTIFICATIONS_ENABLED: 'false',
        N8N_TEMPLATES_ENABLED: 'false',
      },
    }
*/
