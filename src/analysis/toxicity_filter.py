"""Local toxicity filter using Detoxify or similar models."""
import logging
import os
from typing import Dict, List, Any, Optional

logger = logging.getLogger(__name__)


class ToxicityFilter:
    """Local toxicity detection using Detoxify (BERT-based).
    
    Categories: toxicity, severe_toxicity, obscene, threat, insult, identity_attack
    """

    def __init__(
        self,
        model_name: str = "original",
        device: str = "cuda",
        threshold: float = 0.5,
    ):
        self.model_name = model_name
        self.device = device
        self.threshold = threshold
        self._model = None

    def _load_model(self):
        """Load Detoxify model."""
        try:
            from detoxify import Detoxify
        except ImportError:
            logger.warning("detoxify not installed, toxicity filter disabled. Run: pip install detoxify")
            return

        logger.info(f"Loading Detoxify model: {self.model_name}")
        self._model = Detoxify(self.model_name, device=self.device)

    def check(self, text: str) -> Dict[str, Any]:
        """Check text for toxicity.
        
        Returns:
            Dict with toxic (bool), categories (dict), score (max toxicity)
        """
        if not text or not text.strip():
            return {"toxic": False, "categories": {}, "score": 0.0}
        
        if self._model is None:
            self._load_model()
        
        if self._model is None:
            return {"toxic": False, "categories": {}, "score": 0.0, "error": "model_not_loaded"}
        
        try:
            results = self._model.predict(text)
            # Detoxify returns: toxicity, severe_toxicity, obscene, threat, insult, identity_attack
            categories = {k: float(v) for k, v in results.items()}
            max_score = max(categories.values()) if categories else 0.0
            toxic = max_score >= self.threshold
            
            return {
                "toxic": toxic,
                "categories": categories,
                "score": max_score,
            }
        except Exception as e:
            logger.error(f"Toxicity check failed: {e}")
            return {"toxic": False, "categories": {}, "score": 0.0, "error": str(e)}

    def check_batch(self, texts: List[str]) -> List[Dict[str, Any]]:
        """Check multiple texts at once."""
        if not texts:
            return []
        
        if self._model is None:
            self._load_model()
        
        if self._model is None:
            return [{"toxic": False, "categories": {}, "score": 0.0} for _ in texts]
        
        try:
            results = self._model.predict(texts)
            # Results is dict of lists
            outputs = []
            for i in range(len(texts)):
                categories = {k: float(v[i]) for k, v in results.items()}
                max_score = max(categories.values()) if categories else 0.0
                toxic = max_score >= self.threshold
                outputs.append({
                    "toxic": toxic,
                    "categories": categories,
                    "score": max_score,
                })
            return outputs
        except Exception as e:
            logger.error(f"Batch toxicity check failed: {e}")
            return [{"toxic": False, "categories": {}, "score": 0.0, "error": str(e)} for _ in texts]


class PerspectiveAPILocal:
    """Alternative: Use a local Perspective API compatible model.
    
    Can use models like:
    - unitary/toxic-bert
    - unitary/unbiased-toxic-roberta
    """

    def __init__(
        self,
        model_name: str = "unitary/toxic-bert",
        device: str = "cuda",
        threshold: float = 0.5,
    ):
        self.model_name = model_name
        self.device = device
        self.threshold = threshold
        self._tokenizer = None
        self._model = None

    def _load_model(self):
        """Load transformer model."""
        try:
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            import torch
        except ImportError:
            logger.warning("transformers not installed")
            return

        logger.info(f"Loading toxicity model: {self.model_name}")
        self._tokenizer = AutoTokenizer.from_pretrained(self.model_name)
        self._model = AutoModelForSequenceClassification.from_pretrained(self.model_name).to(self.device)

    def check(self, text: str) -> Dict[str, Any]:
        """Check text for toxicity."""
        if not text or not text.strip():
            return {"toxic": False, "categories": {}, "score": 0.0}
        
        if self._model is None:
            self._load_model()
        
        if self._model is None:
            return {"toxic": False, "categories": {}, "score": 0.0, "error": "model_not_loaded"}
        
        try:
            import torch
            inputs = self._tokenizer(text, return_tensors="pt", truncation=True, max_length=512).to(self.device)
            with torch.no_grad():
                logits = self._model(**inputs).logits
                probs = torch.sigmoid(logits)[0]
            
            # Get labels from model config
            labels = self._model.config.id2label
            categories = {labels[i]: float(probs[i]) for i in range(len(probs))}
            max_score = max(categories.values()) if categories else 0.0
            toxic = max_score >= self.threshold
            
            return {
                "toxic": toxic,
                "categories": categories,
                "score": max_score,
            }
        except Exception as e:
            logger.error(f"Toxicity check failed: {e}")
            return {"toxic": False, "categories": {}, "score": 0.0, "error": str(e)}


def create_toxicity_filter(
    backend: str = "detoxify",
    model_name: str = "",
    device: str = "cuda",
    threshold: float = 0.5,
) -> ToxicityFilter:
    """Factory function to create toxicity filter."""
    if backend == "detoxify":
        return ToxicityFilter(model_name=model_name or "original", device=device, threshold=threshold)
    elif backend == "transformers":
        return PerspectiveAPILocal(model_name=model_name or "unitary/toxic-bert", device=device, threshold=threshold)
    else:
        raise ValueError(f"Unknown backend: {backend}")