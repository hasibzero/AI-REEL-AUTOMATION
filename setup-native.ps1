<# 
.SYNOPSIS
    AI Reel - Native Windows Setup Script
    Run as Administrator in PowerShell
#>

Set-ExecutionPolicy Bypass -Scope Process -Force
$ErrorActionPreference = "Stop"

Write-Host "=== AI Reel Native Windows Setup ===" -ForegroundColor Cyan

# Check Admin
if (-NOT ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole] "Administrator")) {
    Write-Error "Run as Administrator!"
    exit 1
}

$BASE_DIR = "H:\AI REEL"
$VENV_DIR = "$BASE_DIR\venv"
$COMFY_DIR = "$BASE_DIR\comfyui_repo"

# 1. Install Prerequisites via winget
Write-Host "`n[1/8] Installing prerequisites..." -ForegroundColor Yellow
$packages = @(
    "Python.Python.3.11",
    "Redis.Redis", 
    "Gyan.FFmpeg",
    "Ollama.Ollama",
    "Node.js.LTS",
    "Git.Git"
)
foreach ($pkg in $packages) {
    Write-Host "  Installing $pkg..."
    winget install --id $pkg --silent --accept-source-agreements --accept-package-agreements 2>$null || Write-Warning "$pkg may already be installed"
}

# 2. Start Redis as Service
Write-Host "`n[2/8] Configuring Redis..." -ForegroundColor Yellow
if (-not (Get-Service "Redis" -ErrorAction SilentlyContinue)) {
    Write-Host "  Redis not installed as service. Starting manually..."
    Start-Process "redis-server" -WindowStyle Hidden
} else {
    Restart-Service Redis -Force
}
Start-Sleep 2

# 3. Start Ollama & Pull Model
Write-Host "`n[3/8] Starting Ollama..." -ForegroundColor Yellow
$ollamaProc = Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden -PassThru
Start-Sleep 5
Write-Host "  Pulling llama3.1:8b..."
ollama pull llama3.1:8b

# 4. Clone ComfyUI
Write-Host "`n[4/8] Setting up ComfyUI..." -ForegroundColor Yellow
if (-not (Test-Path $COMFY_DIR)) {
    git clone https://github.com/comfyanonymous/ComfyUI $COMFY_DIR
}
cd $COMFY_DIR
pip install -r requirements.txt -q

# Copy model
$modelSrc = "$BASE_DIR\models\comfyui\checkpoints\Qwen-Image-2.1.safetensors"
$modelDst = "$COMFY_DIR\models\checkpoints\Qwen-Image-2.1.safetensors"
if (Test-Path $modelSrc) {
    Copy-Item $modelSrc $modelDst -Force
    Write-Host "  Model copied to ComfyUI"
} else {
    Write-Warning "Model not found at $modelSrc - download manually!"
}

# 5. Python Virtual Environment
Write-Host "`n[5/8] Creating Python venv..." -ForegroundColor Yellow
if (-not (Test-Path $VENV_DIR)) {
    python -m venv $VENV_DIR
}
$pip = "$VENV_DIR\Scripts\pip.exe"
& $pip install --upgrade pip -q
& $pip install -r "$BASE_DIR\requirements.txt" -q
& $pip install kokoro-onnx openai-whisper torch torchaudio --index-url https://download.pytorch.org/whl/cu121 -q

# 6. Install PM2
Write-Host "`n[6/8] Installing PM2..." -ForegroundColor Yellow
npm install -g pm2 -q

# 7. Create PM2 Ecosystem Config
Write-Host "`n[7/8] Creating PM2 config..." -ForegroundColor Yellow
$ecosystem = @"
module.exports = {
  apps: [
    { name: 'redis', script: 'redis-server', watch: false },
    { name: 'ollama', script: 'ollama', args: 'serve', watch: false },
    { name: 'comfyui', cwd: '$COMFY_DIR', script: 'python', args: 'main.py --cpu-offload --gpu-memory-fraction 0.85 --enable-cors-header --listen 0.0.0.0 --port 8188', watch: false },
    { name: 'worker', cwd: '$BASE_DIR', script: '$VENV_DIR\Scripts\python.exe', args: '-m src.queue.worker worker-1', watch: false, env: { PYTHONPATH: '$BASE_DIR' } },
    { name: 'api', cwd: '$BASE_DIR', script: '$VENV_DIR\Scripts\python.exe', args: '-m uvicorn web-ui.backend.app.main:app --host 0.0.0.0 --port 8000', watch: false, env: { PYTHONPATH: '$BASE_DIR' } },
    { name: 'frontend', cwd: '$BASE_DIR\web-ui\frontend', script: 'npm', args: 'run dev', watch: false },
    { name: 'n8n', script: 'n8n', args: 'start', watch: false }
  ]
}
"@
$ecosystem | Out-File -Encoding utf8 "$BASE_DIR\ecosystem.config.js"

# 8. Install Frontend Dependencies
Write-Host "`n[8/8] Installing frontend..." -ForegroundColor Yellow
cd "$BASE_DIR\web-ui\frontend"
npm install --silent

# Create .env if missing
if (-not (Test-Path "$BASE_DIR\.env")) {
    Copy-Item "$BASE_DIR\.env.example" "$BASE_DIR\.env" -Force
    Write-Warning "Created .env from example - EDIT IT with your GEMINI_API_KEY!"
}

Write-Host "`n=== SETUP COMPLETE ===" -ForegroundColor Green
Write-Host "`nNext steps:" -ForegroundColor Cyan
Write-Host "1. Edit H:\AI REEL\.env with your GEMINI_API_KEY"
Write-Host "2. Run: pm2 start $BASE_DIR\ecosystem.config.js"
Write-Host "3. Import n8n workflow: n8n/workflows/shorts-pipeline.json"
Write-Host "4. Access: http://localhost:3000"
Write-Host "`nTo manage services:" -ForegroundColor Cyan
Write-Host "  pm2 list          # Show all"
Write-Host "  pm2 logs          # View logs"
Write-Host "  pm2 restart all   # Restart all"
Write-Host "  pm2 stop all      # Stop all"