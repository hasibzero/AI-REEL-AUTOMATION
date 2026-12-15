# AI Reel - Automated Short-Form Video Pipeline

An end-to-end automated system that takes a niche topic and produces platform-ready vertical shorts (1080×1920) with images, voiceover, captions, music/SFX, and transitions. Multi-platform output (TikTok, YouTube Shorts, Instagram Reels).

## Architecture

```
┌─────────────┐     POST /api/topics      ┌─────────────┐
│  React UI   │ ────────────────────────► │  FastAPI    │
│  (Port 3000)│                           │  (Port 8000)│
└─────────────┘                           └──────┬──────┘
                                                  │
                                    INSERT topic + queue jobs
                                                  ▼
                                         ┌─────────────────┐
                                         │   SQLite +      │
                                         │   Redis Queue   │
                                         └────────┬────────┘
                                                  │
                                    ┌─────────────┼─────────────┐
                                    ▼             ▼             ▼
                             ┌──────────┐  ┌──────────┐  ┌──────────┐
                             │ Worker 1 │  │ Worker 2 │  │ Worker N │
                             │ (GPU)    │  │ (GPU)    │  │ (GPU)    │
                             └────┬─────┘  └────┬─────┘  └────┬─────┘
                                  │             │             │
                    ┌─────────────┼─────────────┼─────────────┐
                    ▼             ▼             ▼             ▼
             ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
             │ Script   │ │ Images   │ │ TTS      │ │ Render   │
             │ (Gemini) │ │(ComfyUI) │ │(Kokoro)  │ │(FFmpeg)  │
             └──────────┘ └──────────┘ └──────────┘ └──────────┘
                    │             │             │             │
                    └─────────────┼─────────────┼─────────────┘
                                  ▼
                         ┌─────────────────┐
                         │ Update SQLite + │
                         │ WebSocket push  │
                         └─────────────────┘
```

## Components

| Component | Technology | Purpose |
|-----------|------------|---------|
| **Orchestrator** | n8n (Docker) | Workflow trigger via webhook |
| **Queue** | Redis + BullMQ | Job queue for pipeline stages |
| **Workers** | Python (GPU) | Process pipeline jobs |
| **Primary LLM** | Gemini 1.5 Flash | Research, script, scene planning |
| **Fallback LLM** | Ollama (Llama 3.1) | Offline fallback |
| **Image Gen** | ComfyUI + Qwen-Image-2.1 GGUF | 1080×1920 images |
| **TTS** | Kokoro ONNX + Whisper | Voice with word timestamps |
| **Video** | FFmpeg (Python) | Ken Burns, captions, transitions |
| **Storage** | SQLite + YAML | Topics, scenes, style bibles |
| **Web UI** | FastAPI + React | Dashboard, management, analytics |

## Quick Start

### Prerequisites

- Windows 10 Pro/Enterprise (build 19041+)
- WSL2 enabled: `wsl --install -d Ubuntu`
- NVIDIA Driver 550+ on Windows host
- Docker Desktop with "Use WSL2 based engine" enabled
- RTX 3060 12GB or better

### Setup

```bash
# In WSL2 Ubuntu
git clone <repo> ai-reel
cd ai-reel

# Install NVIDIA container toolkit
curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
  sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
  sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt update && sudo apt install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker

# Verify GPU access
docker run --rm --gpus all nvidia/cuda:12.4-base nvidia-smi

# Download models
mkdir -p models/comfyui/checkpoints
# Qwen-Image-2.1 Q4_K_M GGUF → models/comfyui/checkpoints/
# Kokoro v0.19 ONNX → models/kokoro-v0_19.onnx
# Fonts (Space Grotesk, JetBrains Mono, Orbitron) → fonts/

# Configure environment
cp .env.example .env
# Edit .env with your Gemini API key and other settings

# Start stack
docker-compose -f docker-compose.yml -f docker-compose.wsl.yml up -d
```

### Access Points

| Service | URL |
|---------|-----|
| Web UI | http://localhost:3000 |
| n8n | http://localhost:5678 |
| ComfyUI | http://localhost:8188 |
| API Docs | http://localhost:8000/docs |

## Usage

### Creating a Video

1. Open Web UI at http://localhost:3000
2. Click "Create Topic"
3. Select niche (science, health, quotes, personal_finance, legal_drama, family, love, life)
4. Enter topic (e.g., "Why black holes don't actually suck things in")
5. Select platforms (TikTok, YouTube Shorts, Instagram Reels)
6. Click "Create Topic"
7. Watch progress in real-time on Dashboard
8. View/download results in Topic Detail

### API Usage

```bash
curl -X POST http://localhost:8000/api/topics \
  -H "Content-Type: application/json" \
  -d '{
    "niche": "science",
    "topic_text": "Quantum entanglement explained simply",
    "platforms": ["tiktok", "youtube_shorts", "instagram_reels"]
  }'
```

### Style Bibles

Each niche has a YAML configuration in `style_bibles/`:
- Visual identity (palette, materials, lighting, composition, camera)
- Typography (fonts, colors, stroke, animation, placement)
- Transitions per scene type
- Audio (music style, SFX, volumes)
- Platform-specific safe zones

Edit via Web UI at `/style-bibles` or directly modify YAML files.

## Model Requirements

| Model | Source | Destination |
|-------|--------|-------------|
| Qwen-Image-2.1 Q4_K_M GGUF | HuggingFace: `Qwen/Qwen-Image-2.1-GGUF` | `models/comfyui/checkpoints/` |
| Kokoro v0.19 ONNX | HuggingFace: `hexgrad/Kokoro-82M` | `models/kokoro-v0_19.onnx` |
| Kokoro voices.json | Same repo | `models/voices.json` |
| Ollama llama3.1:8b | Auto-pulled | Docker volume |
| Fonts | Google Fonts | `fonts/` |

## Scaling

```bash
# RTX 3060 12GB: 1 worker (default)
docker-compose up --scale worker=1

# RTX 4090 24GB: 2 workers possible
docker-compose up --scale worker=2
```

## Monitoring

- **n8n**: http://localhost:5678 - Workflow executions
- **Web UI Analytics**: http://localhost:3000/analytics - Pipeline metrics
- **FastAPI Health**: http://localhost:8000/health
- **Redis**: `docker exec -it redis redis-cli monitor`

## Cost Tracking

Gemini API tokens tracked per topic in SQLite:
- `topics.gemini_tokens` - Tokens per topic
- `cost_tracking` table - Daily aggregates

Estimated cost: ~$0.001-0.005 per video (Gemini 1.5 Flash)

## Troubleshooting

### GPU Not Visible in Containers
```bash
# Verify host driver
nvidia-smi

# Verify Docker GPU access
docker run --rm --gpus all nvidia/cuda:12.4-base nvidia-smi

# Check WSL2 GPU passthrough
ls /dev/dxg  # Should exist on WSL2
```

### ComfyUI OOM
- Reduce batch size (already 1)
- Enable CPU offload: `--cpu-offload` flag
- Use tiled VAE (configured in workflow)
- Lower resolution fallback in worker

### Kokoro TTS Issues
- Ensure kokoro-onnx installed: `pip install kokoro-onnx`
- Check model file exists at `KOKORO_MODEL_PATH`
- Verify voices.json in same directory

### FFmpeg Errors
- Ensure FFmpeg installed in worker container
- Check font files exist in `/fonts/`
- Verify input files exist before render

## Development

### Project Structure

```
ai-reel/
├── docker-compose.yml
├── docker-compose.wsl.yml
├── n8n/workflows/shorts-pipeline.json
├── comfyui/workflows/qwen-image-gen.json
├── src/
│   ├── llm/           # Gemini/Ollama clients
│   ├── image_gen/     # ComfyUI client
│   ├── tts/           # Kokoro + Whisper
│   ├── video/         # FFmpeg builder
│   ├── queue/         # BullMQ worker
│   ├── db/            # SQLite repository
│   ├── style_bible/   # YAML loader
│   └── utils/         # Config, logging
├── style_bibles/      # YAML configs per niche
├── web-ui/
│   ├── backend/       # FastAPI
│   └── frontend/      # React + Vite
├── music/             # Optional music per niche
├── output/            # Generated videos
└── fonts/             # TTF fonts
```

### Adding a New Niche

1. Create `style_bibles/new_niche.yaml` (copy from existing)
2. Add music files to `music/new_niche/`
3. Restart workers (or they'll hot-reload on next run)

## License

MIT License - Feel free to use and modify.