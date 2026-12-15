import asyncio
import os
import threading
from pathlib import Path
from typing import List, Optional
import logging

from src.tts.voices import (
    base_voice, niche_default_voice, transform_spec,
)
from src.tts.types import TTSResult

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).parent.parent.parent


def _default_model_path() -> str:
    return os.getenv("KOKORO_MODEL_PATH", str(_REPO_ROOT / "models" / "kokoro-v0_19.onnx"))


def _default_voices_path() -> str:
    return os.getenv("KOKORO_VOICES_PATH", str(_REPO_ROOT / "models" / "voices-v1.0.bin"))


def _ffmpeg_exe() -> str:
    """A working ffmpeg, preferring the one on PATH."""
    import shutil
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _wav_duration(path: Path) -> float:
    import soundfile as sf
    info = sf.info(str(path))
    return float(info.frames / info.samplerate) if info.samplerate else 0.0


def _apply_voice_transform(path: Path, spec: dict) -> None:
    """Rewrite a synthesised wav as a synthetic voice, in place.

    One rubberband pass does both changes: `pitch` moves the read down into
    male range, `tempo` tightens the pace, and `formant` decides whether the
    throat moves with it. Doing the two in separate passes re-analyses the
    audio twice and smears the consonants.

    The level is then matched to the pack. The pitch shift on its own leaves
    the file about 2 dB quieter than every native voice, which is heard as "too
    low" long before anyone measures it.
    """
    import subprocess
    import tempfile

    import soundfile as sf
    import numpy as np

    semitones = float(spec.get("semitones", 0.0))
    tempo = float(spec.get("tempo", 1.0))
    formant = spec.get("formant", "shifted")
    factor = 2 ** (semitones / 12.0)

    filt = f"rubberband=pitch={factor:.5f}:tempo={tempo:.5f}:formant={formant}"
    tmp = Path(tempfile.gettempdir()) / "kokoro_tts" / f"xf_{path.stem}.wav"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(path), "-af", filt, str(tmp)],
        check=True, capture_output=True)

    data, sr = sf.read(str(tmp), dtype="float32")
    target = float(spec.get("target_rms") or 0.0)
    if target > 0:
        rms = float(np.sqrt(np.mean(np.square(data)))) or 0.0
        peak = float(np.max(np.abs(data))) or 0.0
        if rms > 0 and peak > 0:
            gain = target / rms
            # Leave headroom: the level match must not clip the loud lines.
            gain = min(gain, 0.98 / peak)
            data = np.clip(data * gain, -1.0, 1.0)
    sf.write(str(tmp), data, sr)
    import shutil
    # Temp lives on C: and the output on H:, so this cannot be os.replace.
    shutil.move(str(tmp), str(path))


class KokoroTTS:
    """Kokoro TTS via the kokoro-onnx Python API (no CLI needed).

    Word-level timestamps are NOT produced by the model; use
    TTSService (Whisper alignment) to fill them in.
    """

    def __init__(self, model_path: Optional[str] = None, voices_path: Optional[str] = None):
        self.model_path = model_path or _default_model_path()
        self.voices_path = voices_path or _default_voices_path()
        self._engine = None
        # The API warms this engine on a worker thread at startup while a
        # request can already be synthesizing on another, and two threads
        # reaching the 345MB load together means loading it twice.
        self._engine_lock = threading.Lock()

    def _engine_lazy(self):
        if self._engine is None:
            with self._engine_lock:
                if self._engine is None:
                    if not Path(self.model_path).exists():
                        raise FileNotFoundError(
                            f"Kokoro model not found at {self.model_path} "
                            f"(set KOKORO_MODEL_PATH)"
                        )
                    if not Path(self.voices_path).exists():
                        raise FileNotFoundError(
                            f"Kokoro voices not found at {self.voices_path} "
                            f"(set KOKORO_VOICES_PATH)"
                        )
                    from kokoro_onnx import Kokoro
                    logger.info(f"Loading Kokoro model: {self.model_path}")
                    self._engine = Kokoro(self.model_path, self.voices_path)
        return self._engine

    def available_voices(self) -> List[str]:
        try:
            return self._engine_lazy().get_voices()
        except Exception as e:
            logger.warning(f"Could not list Kokoro voices: {e}")
            return []

    async def synthesize_with_timestamps(
        self,
        text: str,
        voice: str = "af_jessica",
        speed: float = 1.0,
        output_path: Optional[Path] = None,
    ) -> TTSResult:
        if output_path is None:
            output_path = _REPO_ROOT / "output" / "_tmp" / f"tts_{abs(hash(text))}.wav"

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        engine = await asyncio.to_thread(self._engine_lazy)

        # A synthetic voice ("nicole_male") is a pack voice plus a fixed
        # transform, so the pack voice is what the engine reads and the
        # transform is applied to the wav afterwards.
        spec = transform_spec(voice)
        pack_voice = base_voice(voice)
        if pack_voice not in engine.get_voices():
            logger.warning(f"Voice '{voice}' not available, falling back to af_jessica")
            pack_voice = "af_jessica"
            spec = None

        audio, sample_rate = await asyncio.to_thread(engine.create, text, pack_voice, speed)

        import soundfile as sf
        # On Windows, soundfile can fail with [Errno 22] Invalid argument
        # for certain paths. Use a short temp path and then move.
        import tempfile
        # Use a short temp path to avoid Windows path length limits
        tmp_dir = Path(tempfile.gettempdir()) / "kokoro_tts"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"tts_{abs(hash(text))}_{id(audio)}.wav"
        try:
            logger.debug(f"Writing temp audio to: {tmp_path}")
            await asyncio.to_thread(sf.write, str(tmp_path), audio, sample_rate)
            logger.debug(f"Temp audio written, size: {Path(tmp_path).stat().st_size}")
            # Move to final destination
            import shutil
            logger.debug(f"Moving to final destination: {output_path}")
            shutil.move(str(tmp_path), str(output_path))
            logger.debug(f"Move successful")
        except Exception as e:
            logger.error(f"Audio write/move failed: {e}")
            logger.error(f"  tmp_path: {tmp_path}")
            logger.error(f"  output_path: {output_path}")
            # Cleanup temp file on error
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except Exception:
                pass
            raise

        duration = float(len(audio) / sample_rate)
        if spec:
            # The pitch/tempo change shortens the file and the pitch shift
            # costs about 2 dB, so the duration has to be re-read and the level
            # brought back to where the pack sits. Skipping either leaves a
            # scene that ends early or plays quiet under the music.
            try:
                await asyncio.to_thread(_apply_voice_transform, output_path, spec)
                duration = await asyncio.to_thread(_wav_duration, output_path)
                logger.info(
                    "Applied '%s' transform to %s (%+.1f semitones, tempo %.2f)",
                    voice, output_path, spec.get("semitones", 0.0),
                    spec.get("tempo", 1.0))
            except Exception as e:
                logger.error(f"Voice transform failed for {voice}: {e}")
                output_path.unlink(missing_ok=True)
                raise
        # A zero-length file satisfies "the path exists" and then breaks the
        # render, minutes later, with a confusing FFmpeg error. Catch it here
        # where the cause is still obvious, and clear the bad file so a retry
        # does not find it already written.
        if duration <= 0.0 or not output_path.exists() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            raise ValueError(
                f"Kokoro produced no audio for {len(text)} chars "
                f"(voice={voice}); refusing to write an empty scene")
        logger.info(f"Kokoro synthesized {len(text)} chars -> {output_path} ({duration:.1f}s)")

        return TTSResult(
            audio_path=str(output_path),
            duration=duration,
            word_timestamps=[]  # filled by Whisper alignment in TTSService
        )

    def _voice_for_niche(self, niche: str) -> str:
        # The per-niche choices and the measurements behind them live in
        # src.tts.voices, which the voices API and the picker also read. They
        # used to be duplicated here and in the frontend, so the label a user
        # picked from and the voice that actually played could disagree.
        #
        # Any of these can be overridden per topic from the topic page.
        return niche_default_voice(niche)
