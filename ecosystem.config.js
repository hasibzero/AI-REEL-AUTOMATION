module.exports = {
  apps: [
    {
      name: 'redis',
      script: 'H:\\AI REEL\\redis\\redis-server.exe',
      watch: false
    },
    { 
      name: 'ollama', 
      script: 'ollama', 
      args: 'serve', 
      watch: false,
      env: {
        OLLAMA_HOST: '127.0.0.1',
        OLLAMA_PORT: '11434'
      }
    },
    { 
      name: 'comfyui', 
      cwd: 'H:\\AI REEL\\comfyui_repo', 
      script: 'python', 
      args: 'main.py --lowvram --vram-headroom 2 --enable-cors-header --listen 0.0.0.0 --port 8188', 
      watch: false 
    },
    { 
      name: 'worker', 
      cwd: 'H:\\AI REEL', 
      script: 'venv\\Scripts\\pythonw.exe', 
      args: '-m src.queue.worker worker-1', 
      watch: false, 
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
      watch: false, 
      env: { 
        PYTHONPATH: 'H:\\AI REEL',
        DB_PATH: 'H:\\AI REEL\\data\\topics.db',
        REDIS_URL: 'redis://localhost:6379',
        N8N_WEBHOOK_URL: 'http://localhost:5678/webhook/shorts'
      } 
    },
    {
      name: 'frontend',
      cwd: 'H:\\AI REEL\\web_ui\\frontend',
      script: 'H:\\AI REEL\\web_ui\\frontend\\node_modules\\vite\\bin\\vite.js',
      args: '--host 0.0.0.0 --port 3000',
      watch: false,
      env: {
        VITE_API_URL: 'http://localhost:8000'
      }
    }
  ]
}