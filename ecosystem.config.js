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
      script: 'venv\\Scripts\\pythonw.exe',
      args: '-m src.queue.worker worker-1',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
        DB_PATH: 'H:\\AI REEL\\data\\topics.db',
        COMFYUI_URL: 'http://127.0.0.1:8188',
        OLLAMA_URL: 'http://127.0.0.1:11434',
        OUTPUT_DIR: 'H:\\AI REEL\\output',
        MUSIC_DIR: 'H:\\AI REEL\\music'
      }
    },
    {
      name: 'api',
      cwd: 'H:\\AI REEL',
      script: 'venv\\Scripts\\pythonw.exe',
      args: '-m uvicorn web_ui.backend.app.main:app --host 0.0.0.0 --port 8000',
      ...SUPERVISE,
      env: {
        PYTHONPATH: 'H:\\AI REEL',
        DB_PATH: 'H:\\AI REEL\\data\\topics.db',
        N8N_WEBHOOK_URL: 'http://localhost:5678/webhook/shorts'
      }
    },
    {
      name: 'frontend',
      cwd: 'H:\\AI REEL\\web_ui\\frontend',
      script: 'H:\\AI REEL\\web_ui\\frontend\\node_modules\\vite\\bin\\vite.js',
      args: '--host 0.0.0.0 --port 3000',
      ...SUPERVISE,
      // No VITE_API_URL. It was set to 'http://localhost:8000', which wins over
      // the same-origin fallback in api.ts because import.meta.env is baked in
      // at build time -- so the fallback never took effect and every device
      // but this one sent its API calls to its own localhost, where nothing
      // listens. The page loaded and then failed every request with an API
      // error. Left unset, the UI uses the relative /api paths that the dev
      // server proxies below, which work from any host.
    }
  ]
}
