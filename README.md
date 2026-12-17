# AI Reel Automation: AI Video Generator for Reels and Shorts

**Turn a topic into a vertical short-form video with AI-generated scripts, visuals, voiceover, captions, and rendering.** AI Reel Automation is a self-hosted video creation pipeline for producing content for TikTok, YouTube Shorts, Instagram Reels, and Facebook Reels.

The project combines a Python video-processing backend, a React dashboard, configurable language models, image generation, text-to-speech, and local job tracking. It is designed for creators and developers who want to automate repeatable AI video production on their own hardware.

> **Before you clone:** API credentials, downloaded model weights, generated videos, and your local database are intentionally not stored in this repository. A fresh setup requires configuration and model downloads.

## Contents

- [Features](#features)
- [Local and low-cost AI options](#local-and-low-cost-ai-options)
- [How the AI video pipeline works](#how-the-ai-video-pipeline-works)
- [Technology stack](#technology-stack)
- [Requirements](#requirements)
- [Getting started](#getting-started)
- [Model files and local data](#model-files-and-local-data)
- [Create a video](#create-a-video)
- [API example](#api-example)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [License](#license)

## Features

- **Automated short-form video production:** build a video from a topic, script, scenes, narration, captions, and rendered visuals.
- **Vertical social video formats:** create 9:16 videos for TikTok, YouTube Shorts, Instagram Reels, and Facebook Reels.
- **AI-assisted writing:** configure supported hosted or local language-model providers for research, scripts, and scene planning.
- **AI image generation:** connect ComfyUI workflows to create scene visuals.
- **Text-to-speech options:** use Kokoro, Piper, or Coqui voices, depending on your local setup.
- **Video rendering:** choose supported rendering paths for captions, transitions, and finished video output.
- **Reusable style bibles:** define niche-specific visual, typography, and audio direction in YAML.
- **Web dashboard:** manage topics, review progress, configure channels, and explore analytics.
- **Self-hosted services:** use FastAPI, Redis, and SQLite as part of a locally managed workflow.
- **Optional local backends:** add local LLMs, image models, video models, music and sound effects, embeddings for RAG, local translation, and script quality checks. Each option is off by default.

## Local and low-cost AI options

The pipeline can use local and free AI backends for more stages. Every option is opt-in and off by default, so a default install works as before. Turn an option on in `.env` only when you have the backend and its model files ready.

| Stage | Backends | Main settings |
|---|---|---|
| Language models | LocalAI, LM Studio, Jan.ai, llama.cpp, KoboldCPP | `LOCALAI_BASE_URL`, `LLAMACPP_MODEL_PATH`, `KOBOLDCPP_URL` |
| Image generation | ComfyUI workflows for Flux.1-schnell and SDXL; Automatic1111, InvokeAI, Fooocus clients | `IMAGE_GEN_ENGINE`, `FLUX_MODEL_PATH`, `SDXL_MODEL_PATH` |
| Text-to-speech | XTTS v2 (voice cloning), Fish Speech | `XTTS_MODEL_PATH`, `XTTS_SPEAKER_WAV`, `FISH_SPEECH_MODEL_PATH` |
| Video generation | LTX-Video, CogVideoX, Mochi | `VIDEO_GEN_ENGINE`, `VIDEO_GEN_MODEL_PATH` |
| Music and sound | MusicGen, AudioGen, Stable Audio | `MUSIC_GEN_ENABLED`, `SFX_GEN_ENABLED` |
| RAG for writing | Local embeddings (BGE, Nomic, E5) with FAISS | `RAG_ENABLED` |
| Translation | Local translation model | `TRANSLATION_ENABLED`, `TRANSLATION_ENGINE` |
| Script checks | Quality scorer and toxicity filter | `QUALITY_GATE_ENABLED`, `TOXICITY_FILTER_ENABLED` |

Notes:

- A local backend only joins the chain when its URL or model path is set. Empty values keep it off.
- RAG needs the optional packages `sentence-transformers` and `faiss-cpu`.
- If the video generation path fails, the worker falls back to the normal render engine.
- The full list of settings and defaults is in `.env.example` and `src/utils/config.py`.

## How the AI video pipeline works

1. Choose a topic, niche, target platforms, and video settings.
2. The writing pipeline prepares a script and scene plan.
3. ComfyUI generates scene images using your configured workflow and model files.
4. A text-to-speech provider creates narration; the pipeline prepares captions.
5. The renderer assembles the vertical video with visuals, captions, transitions, and configured audio.
6. Job status and results are available through the web dashboard and local storage.

## Technology stack

| Area | Technologies |
|---|---|
| Web interface | React, TypeScript, Vite |
| API | Python, FastAPI |
| Background processing | Python workers, Redis |
| Topic and job data | SQLite |
| Language models | Gemini, Groq, Kilo, OpenCode, and Ollama integrations |
| Image generation | ComfyUI workflows |
| Speech synthesis | Kokoro, Piper, and Coqui integrations |
| Video rendering | FFmpeg, Pillow, and MoviePy-based components |
| Niche configuration | YAML style bibles |

Provider availability depends on your configuration, credentials, installed packages, and local services.

## Requirements

The included GPU-oriented setup targets Windows with WSL2 and Docker Desktop. A compatible NVIDIA GPU is recommended for local image generation and other GPU workloads.

You will also need:

- Docker Desktop with the WSL2 backend and NVIDIA Container Toolkit, or an equivalent local service setup.
- Python and Node.js for native development workflows.
- The model files required by your selected image and speech providers.
- API credentials for any hosted services you choose to use.

The Docker Compose files are environment-specific development configuration, not a one-click installer. Check their build paths and service settings against your checkout before starting the stack.

## Getting started

### 1. Clone the repository

```bash
git clone https://github.com/hasibzero/AI-REEL-AUTOMATION.git
cd AI-REEL-AUTOMATION
```

### 2. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` and add your own API credentials and local paths. Never commit `.env` or paste secret keys into `.env.example`.

### 3. Download the models you plan to use

The model weights are not included in Git. Download them from their model publishers and place them at the paths configured by the application:

| Model or asset | Source | Typical destination |
|---|---|---|
| Qwen Image GGUF for ComfyUI | [Qwen Image GGUF on Hugging Face](https://huggingface.co/Qwen/Qwen-Image-2.1-GGUF) | `models/comfyui/checkpoints/` |
| Kokoro ONNX voice model | [Kokoro-82M on Hugging Face](https://huggingface.co/hexgrad/Kokoro-82M) | `models/kokoro-v0_19.onnx` |
| Kokoro voice metadata | Included in this repository | `models/voices.json` |
| Ollama language model | [Ollama library](https://ollama.com/library) | Managed by Ollama |

You may need additional ComfyUI nodes, fonts, or provider-specific assets depending on the workflow you select. Follow each model's license and download instructions.

### 4. Start and configure the services

Start Redis, ComfyUI, Ollama (if selected), the API, worker, and frontend using the service runner configured for your machine. The included Compose and Windows setup files may need local path or build-context adjustments. Model weights and API keys are not downloaded or configured automatically.

When the services are running, the project uses these default local addresses:

| Service | Address |
|---|---|
| Web dashboard | `http://localhost:3000` |
| API | `http://localhost:8000` |
| API documentation | `http://localhost:8000/docs` |
| ComfyUI | `http://localhost:8188` |

## Model files and local data

This repository contains application code and selected configuration files, not a ready-to-run bundle of model weights or generated content.

- **Not included:** `.env`, virtual environments, downloaded model weights, runtime caches, databases, and rendered videos.
- **Created locally:** SQLite data, logs, temporary files, and generated output.
- **For a fresh clone:** configure credentials, install dependencies, and download the models required by your chosen workflow.

Keep model files and generated media in local storage or a suitable model/media host. Use Git LFS only if you specifically need to version large assets and have checked its storage and bandwidth quotas.

## Create a video

1. Open the dashboard and create a topic.
2. Select a niche, enter a topic, and choose target platforms.
3. Configure the voice, writing model, caption style, and rendering options.
4. Submit the job and monitor its progress in the dashboard.
5. Review and download the rendered result from local output storage.

Available niches and options depend on the style-bible YAML files and the providers configured for your installation.

## API example

The API can create a video topic through `POST /api/topics`:

```bash
curl -X POST http://localhost:8000/api/topics \
  -H "Content-Type: application/json" \
  -d '{
    "niche": "science",
    "topic_text": "Explain quantum entanglement in simple terms",
    "platforms": ["tiktok", "youtube_shorts", "instagram_reels"]
  }'
```

## Project structure

```text
AI-REEL-AUTOMATION/
├── comfyui/workflows/       # ComfyUI workflow definitions
├── models/                  # Small model metadata; large weights are downloaded separately
├── src/
│   ├── db/                  # SQLite repositories and schema
│   ├── image_gen/           # ComfyUI client and image profiles
│   ├── llm/                 # Language-model integrations and prompts
│   ├── publish/             # Channel and publishing clients
│   ├── queue/               # Background workers and job handling
│   ├── style_bible/         # YAML style-bible loading
│   ├── tts/                 # Speech synthesis integrations
│   └── video/               # Video rendering components
├── style_bibles/            # Niche-specific visual and writing configuration
├── tests/                   # Automated tests
└── web_ui/
    ├── backend/             # FastAPI application
    └── frontend/            # React and Vite dashboard
```

## Troubleshooting

### GPU is not visible in WSL2 or Docker

- Confirm the NVIDIA driver is installed on Windows.
- Verify GPU access from WSL2 and Docker before starting GPU-dependent services.
- Check that the selected service configuration requests the correct GPU.

### ComfyUI cannot find a model

- Confirm the model file is in the checkpoint directory expected by the workflow.
- Check that the filename and model format match the workflow.
- Install any required custom nodes for that workflow.

### Speech synthesis fails

- Confirm the selected TTS provider's packages and model files are installed.
- Check `KOKORO_MODEL_PATH` and the voice metadata path when using Kokoro.
- Verify the selected voice is supported by the configured engine.

### Rendering fails

- Confirm FFmpeg is installed and available to the worker.
- Check that required fonts, input images, and output directories are accessible.
- Review worker logs for the failing pipeline stage.

## License

MIT License.
