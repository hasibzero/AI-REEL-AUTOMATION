"""Local translation and localization (NLLB-200, M2M100, SeamlessM4T).

Config example (.env):
    TRANSLATION_ENABLED=true
    TRANSLATION_ENGINE=nllb
    NLLB_MODEL_PATH=G:/models/nllb-200-distilled-600M
    TARGET_LANGUAGES=es,hi,pt,fr

All models are loaded lazily from a local folder. Nothing is downloaded by
this module. Text translation uses NLLB-200 or M2M100 via transformers;
speech translation uses SeamlessM4T when installed.
"""
import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# FLORES-200 codes used by NLLB for common targets.
NLLB_LANG_CODES = {
    "en": "eng_Latn", "es": "spa_Latn", "hi": "hin_Deva", "pt": "por_Latn",
    "fr": "fra_Latn", "de": "deu_Latn", "ar": "arb_Arab", "ur": "urd_Arab",
    "bn": "ben_Beng", "ja": "jpn_Jpan", "ko": "kor_Hang", "zh": "zho_Hans",
    "ru": "rus_Cyrl", "it": "ita_Latn", "id": "ind_Latn", "tr": "tur_Latn",
}


class LocalTranslator:
    """Local text and speech translator."""

    def __init__(self, engine: str = "seamlessm4t", model_path: str = "",
                 device: str = "cuda"):
        self.engine = (engine or "seamlessm4t").lower()
        self.model_path = model_path
        self.device = device
        self._model = None
        self._tokenizer = None
        self._load_lock = asyncio.Lock()

    def _default_model_path(self) -> str:
        env_key = {
            "seamlessm4t": "SEAMLESSM4T_MODEL_PATH",
            "nllb": "NLLB_MODEL_PATH",
            "m2m100": "M2M100_MODEL_PATH",
        }.get(self.engine, "")
        return os.getenv(env_key, "") if env_key else ""

    def _load_text_model(self):
        path = self.model_path or self._default_model_path()
        if not path:
            raise RuntimeError(
                f"Translation model path not configured for engine '{self.engine}' "
                "(set NLLB_MODEL_PATH / M2M100_MODEL_PATH / SEAMLESSM4T_MODEL_PATH)")
        if not Path(path).exists():
            raise FileNotFoundError(f"Translation model not found: {path}")
        try:
            import torch
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
        except ImportError:
            raise RuntimeError("transformers and torch are required for translation")
        self._tokenizer = AutoTokenizer.from_pretrained(path)
        self._model = AutoModelForSeq2SeqLM.from_pretrained(path).to(self.device)
        return torch

    def translate_text(self, text: str, target_lang: str,
                       source_lang: str = "en") -> str:
        """Translate text into target_lang. Blocks until done."""
        if not text or not text.strip():
            return text
        if self._model is None:
            self._load_text_model()
        import torch

        if self.engine == "nllb":
            src = NLLB_LANG_CODES.get(source_lang, source_lang)
            tgt = NLLB_LANG_CODES.get(target_lang, target_lang)
            self._tokenizer.src_lang = src
            inputs = self._tokenizer(text, return_tensors="pt",
                                     truncation=True, max_length=512)
        else:
            # M2M100 / Seamless use plain target language codes
            inputs = self._tokenizer(text, return_tensors="pt",
                                     truncation=True, max_length=512)
        inputs = {k: v.to(self.device) for k, v in inputs.items()}
        with torch.no_grad():
            generated = self._model.generate(**inputs, max_new_tokens=512)
        return self._tokenizer.batch_decode(
            generated, skip_special_tokens=True)[0]

    async def atranslate_text(self, text: str, target_lang: str,
                              source_lang: str = "en") -> str:
        return await asyncio.to_thread(
            self.translate_text, text, target_lang, source_lang)

    def translate_speech(self, audio: Path, target_lang: str,
                         output: Optional[Path] = None) -> Path:
        """Speech-to-speech translation (SeamlessM4T preserves the voice)."""
        if self.engine != "seamlessm4t":
            raise RuntimeError(
                "Speech translation requires the seamlessm4t engine")
        path = self.model_path or self._default_model_path()
        if not path:
            raise RuntimeError("SeamlessM4T model path not configured")
        try:
            import torch
            from transformers import AutoProcessor, SeamlessM4TModel
        except ImportError:
            raise RuntimeError(
                "transformers and torch are required for SeamlessM4T")
        processor = AutoProcessor.from_pretrained(path)
        model = SeamlessM4TModel.from_pretrained(path).to(self.device)
        import torchaudio
        wav, sr = torchaudio.load(str(audio))
        tgt = target_lang
        inputs = processor(audios=wav.squeeze(0), sampling_rate=sr,
                           return_tensors="pt").to(self.device)
        with torch.no_grad():
            out = model.generate(**inputs, tgt_lang=tgt)
        output = Path(output) if output else Path(audio).with_suffix(
            f".{target_lang}.wav")
        import scipy.io.wavfile as wavfile
        wavfile.write(str(output),
                      model.config.sampling_rate,
                      out[0].cpu().numpy())
        return output


def create_translator(engine: str = "", model_path: str = "") -> LocalTranslator:
    return LocalTranslator(engine=engine or os.getenv("TRANSLATION_ENGINE", "seamlessm4t"),
                           model_path=model_path)
