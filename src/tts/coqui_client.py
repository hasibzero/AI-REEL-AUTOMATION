"""Coqui XTTS v2 client - high quality, voice cloning, GPU recommended."""

import os

# Set Coqui license agreement BEFORE importing TTS
os.environ["COQUI_TOS_AGREED"] = "1"

import asyncio
import logging
import tempfile
from pathlib import Path
from typing import List, Optional

# Fix PyTorch 2.6+ weights_only=True default for TTS model loading
import torch
import torch.serialization

from src.tts.types import TTSResult

logger = logging.getLogger(__name__)


def _portable_load() -> None:
    """Give torchaudio a soundfile-backed load, once, if it needs one.

    torchaudio 2.9 removed the classic backends: `load()` now always goes
    through torchcodec, whose core DLL is linked against the FFmpeg 4 shared
    libraries and cannot load on a box without them. XTTS reads the cloning
    reference wav with `torchaudio.load`, so without this the one path voice
    cloning actually needs fails before the model ever sees the audio.

    The old workaround was `TORCHAUDIO_USE_TORCHCODEC=0`, which torchaudio 2.9+
    reads as a backwards-compatibility no-op: the parameter is documented as
    ignored. So the backend is replaced at the point of use instead -- and
    only if the original cannot load, so a box with torchcodec working keeps
    using it.
    """
    try:
        import soundfile as sf
        import torchaudio
    except Exception as exc:  # noqa: BLE001 - nothing to fall back to
        logger.debug("torchaudio load fallback unavailable: %s", exc)
        return
    if getattr(torchaudio, "_ai_reel_load", False):
        return
    original = torchaudio.load

    def load(filepath, *args, **kwargs):
        try:
            return original(filepath, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - falls back to soundfile
            logger.info("torchaudio.load fell back to soundfile: %s", exc)
            data, sr = sf.read(str(filepath), dtype="float32", always_2d=True)
            # soundfile returns (frames, channels); torchaudio returns
            # (channels, frames) as float32 in [-1, 1], which sf.read already
            # gives in that dtype.
            return torch.from_numpy(data.T), sr

    torchaudio.load = load
    torchaudio._ai_reel_load = True


class CoquiTTS:
    """Coqui XTTS v2 via TTS library."""

    def __init__(self, model_name: str = "tts_models/multilingual/multi-dataset/xtts_v2",
                 use_gpu: Optional[bool] = None):
        self.model_name = model_name
        # Hardware decides unless the caller overrides. This defaulted to
        # `True` unconditionally, so on a CPU-only box XTTS refused at
        # synthesis time with "CUDA is not availabe on this machine" instead
        # of simply running on the CPU it does have -- which is the only way
        # voice cloning works on a machine without a GPU. Pass use_gpu=True
        # or False explicitly to override.
        self.use_gpu = bool(torch.cuda.is_available()) if use_gpu is None else use_gpu
        self._tts = None

    def _lazy_load(self):
        if self._tts is None:
            # Imported here, not at module level: importing TTS pulls in
            # torchaudio and transformers, and a box where that stack cannot
            # load (no MSVC-built libtorchaudio, or transformers 5.x which
            # dropped BeamSearchScorer) then failed to import this module at
            # all -- and with it src.tts.service and the whole worker, which
            # cannot start without a TTS engine it may never use.
            # Allowlisting custom classes for safe unpickling (PyTorch 2.6+)
            # only matters when a model is actually loaded, so it belongs on
            # this same lazy path.
            from TTS.api import TTS
            # TTS.api imports torchaudio, so the fallback goes in after it and
            # before anything reads audio.
            _portable_load()
            try:
                from TTS.tts.configs.xtts_config import XttsConfig
                from TTS.tts.models.xtts import XttsAudioConfig, XttsArgs
                from TTS.config.shared_configs import BaseDatasetConfig
                torch.serialization.add_safe_globals([
                    XttsConfig,
                    XttsAudioConfig,
                    XttsArgs,
                    BaseDatasetConfig
                ])
            except Exception as e:
                logger.debug(f"TTS safe-globals allowlist skipped: {e}")
            logger.info(f"Loading Coqui XTTS v2 model: {self.model_name}")
            self._tts = TTS(self.model_name, gpu=self.use_gpu)
        return self._tts

    def available_voices(self) -> List[str]:
        """List available speaker voices (built-in + cloned)."""
        try:
            tts = self._lazy_load()
            speakers = tts.speakers
            if speakers:
                return list(speakers)
            return []
        except Exception as e:
            logger.warning(f"Could not list Coqui speakers: {e}")
            return []

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "en_female_1",  # default speaker
        speed: float = 1.0,
        output_path: Optional[Path] = None,
        speaker_wav: Optional[Path] = None,  # for voice cloning
        language: str = "en",
    ) -> TTSResult:
        if output_path is None:
            output_path = Path(tempfile.gettempdir()) / f"coqui_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        tts = await asyncio.to_thread(self._lazy_load)

        # XTTS v2 synthesis
        await asyncio.to_thread(
            tts.tts_to_file,
            text=text,
            speaker_wav=str(speaker_wav) if speaker_wav else None,
            speaker=voice if not speaker_wav else None,
            language=language,
            speed=speed,
            file_path=str(output_path),
        )

        # Get duration
        import soundfile as sf
        info = sf.info(str(output_path))
        duration = info.duration

        # Coqui doesn't provide word timestamps - will need Whisper alignment
        return TTSResult(
            audio_path=str(output_path),
            duration=duration,
            word_timestamps=[]
        )