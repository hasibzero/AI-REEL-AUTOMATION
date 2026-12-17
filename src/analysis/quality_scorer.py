"""Quality scorer for scripts using local classifiers (DistilBERT, MiniLM)."""
import logging
import os
from pathlib import Path
from typing import Dict, List, Any, Optional

import numpy as np

logger = logging.getLogger(__name__)


class QualityScorer:
    """Score scripts for hook strength, retention prediction, clarity.
    
    Uses local DistilBERT/MiniLM classifiers trained on script quality data.
    Falls back to heuristic scoring if models not available.
    """

    def __init__(
        self,
        model_dir: str = "",
        device: str = "cuda",
        use_heuristics: bool = True,
    ):
        self.model_dir = Path(model_dir) if model_dir else Path(os.getenv("QUALITY_MODEL_DIR", "models/quality"))
        self.device = device
        self.use_heuristics = use_heuristics
        self._hook_classifier = None
        self._retention_classifier = None
        self._clarity_classifier = None

    def _load_classifiers(self):
        """Load quality classifiers."""
        try:
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            import torch
        except ImportError:
            logger.warning("transformers not installed, using heuristic scoring only")
            self.use_heuristics = True
            return

        # Try to load fine-tuned models, fall back to base models with heuristic heads
        model_path = self.model_dir
        if not model_path.exists():
            logger.warning(f"Quality model dir not found: {model_path}, using heuristics")
            self.use_heuristics = True
            return

        try:
            # Hook classifier
            hook_path = model_path / "hook"
            if hook_path.exists():
                self._hook_classifier = {
                    "model": AutoModelForSequenceClassification.from_pretrained(str(hook_path)).to(self.device),
                    "tokenizer": AutoTokenizer.from_pretrained(str(hook_path)),
                }
            
            # Retention classifier
            retention_path = model_path / "retention"
            if retention_path.exists():
                self._retention_classifier = {
                    "model": AutoModelForSequenceClassification.from_pretrained(str(retention_path)).to(self.device),
                    "tokenizer": AutoTokenizer.from_pretrained(str(retention_path)),
                }
            
            # Clarity classifier
            clarity_path = model_path / "clarity"
            if clarity_path.exists():
                self._clarity_classifier = {
                    "model": AutoModelForSequenceClassification.from_pretrained(str(clarity_path)).to(self.device),
                    "tokenizer": AutoTokenizer.from_pretrained(str(clarity_path)),
                }
                
            logger.info("Loaded quality classifiers")
        except Exception as e:
            logger.warning(f"Failed to load quality classifiers: {e}, using heuristics")
            self.use_heuristics = True

    def _classify(self, classifier: Dict, text: str) -> float:
        """Run classifier on text, return probability of positive class."""
        if classifier is None:
            return 0.5
        
        try:
            import torch
            tokenizer = classifier["tokenizer"]
            model = classifier["model"]
            
            inputs = tokenizer(text, return_tensors="pt", truncation=True, max_length=512).to(self.device)
            with torch.no_grad():
                logits = model(**inputs).logits
                probs = torch.softmax(logits, dim=-1)
                return probs[0, 1].item()  # Probability of positive class
        except Exception as e:
            logger.debug(f"Classifier error: {e}")
            return 0.5

    def score_hook(self, first_scene_narration: str) -> float:
        """Score hook strength (0-1). Higher = stronger hook."""
        if self._hook_classifier:
            return self._classify(self._hook_classifier, first_scene_narration)
        
        if not self.use_heuristics:
            return 0.5
        
        # Heuristic hook scoring
        text = first_scene_narration.lower()
        score = 0.5
        
        # Positive signals
        if any(text.startswith(w) for w in ["what if", "imagine", "did you know", "here's why", "the secret"]):
            score += 0.15
        if "?" in first_scene_narration:
            score += 0.1
        if any(w in text for w in ["shocking", "surprising", "unknown", "hidden", "revealed", "never"]):
            score += 0.1
        if len(first_scene_narration.split()) <= 20:
            score += 0.1  # Concise hooks are better
        
        # Negative signals
        if any(text.startswith(w) for w in ["in this video", "today we", "let's talk", "welcome to"]):
            score -= 0.2
        if len(first_scene_narration.split()) > 40:
            score -= 0.1
        
        return max(0.0, min(1.0, score))

    def score_retention(self, scenes_narration: List[str]) -> float:
        """Score predicted retention (0-1). Higher = better retention."""
        if self._retention_classifier:
            full_text = " ".join(scenes_narration)
            return self._classify(self._retention_classifier, full_text)
        
        if not self.use_heuristics:
            return 0.5
        
        # Heuristic retention scoring
        score = 0.5
        total_words = sum(len(s.split()) for s in scenes_narration)
        avg_words = total_words / len(scenes_narration) if scenes_narration else 0
        
        # Good: consistent scene length, good flow, varied sentence structure
        if 8 <= avg_words <= 25:
            score += 0.15
        
        # Check for transition words (flow)
        transition_words = ["however", "meanwhile", "furthermore", "consequently", "additionally", "in fact"]
        transitions = sum(1 for s in scenes_narration for w in transition_words if w in s.lower())
        if transitions >= 2:
            score += 0.1
        
        # Check for repeated openers (bad)
        openers = [s.split()[0].lower() for s in scenes_narration if s.split()]
        if len(set(openers)) < len(openers) * 0.5:
            score -= 0.15
        
        # Check for cliffhangers/forward references
        forward_refs = sum(1 for s in scenes_narration if any(w in s.lower() for w in ["next", "then", "after", "later", "finally"]))
        if forward_refs >= 2:
            score += 0.1
        
        return max(0.0, min(1.0, score))

    def score_clarity(self, scenes_narration: List[str]) -> float:
        """Score clarity/understandability (0-1). Higher = clearer."""
        if self._clarity_classifier:
            full_text = " ".join(scenes_narration)
            return self._classify(self._clarity_classifier, full_text)
        
        if not self.use_heuristics:
            return 0.5
        
        # Heuristic clarity scoring
        score = 0.5
        full_text = " ".join(scenes_narration)
        words = full_text.split()
        
        if not words:
            return 0.0
        
        # Flesch-Kincaid inspired
        sentences = full_text.count(".") + full_text.count("!") + full_text.count("?")
        if sentences > 0:
            avg_words_per_sentence = len(words) / sentences
            if 10 <= avg_words_per_sentence <= 20:
                score += 0.15
            elif avg_words_per_sentence > 30:
                score -= 0.15
        
        # Check for jargon density (simplified)
        long_words = sum(1 for w in words if len(w) > 8)
        jargon_ratio = long_words / len(words) if words else 0
        if jargon_ratio < 0.15:
            score += 0.1
        elif jargon_ratio > 0.3:
            score -= 0.1
        
        # Check for concrete nouns vs abstract
        concrete_indicators = ["the", "this", "that", "it", "he", "she", "they", "we", "you"]
        concrete_count = sum(1 for w in words if w.lower() in concrete_indicators)
        if concrete_count / len(words) > 0.1:
            score += 0.05
        
        return max(0.0, min(1.0, score))

    def score_script(self, package: Any) -> Dict[str, Any]:
        """Score a full production package.
        
        Returns:
            Dict with hook_strength, retention_prediction, clarity, issues list
        """
        if not package.scenes:
            return {
                "hook_strength": 0.0,
                "retention_prediction": 0.0,
                "clarity": 0.0,
                "issues": ["no_scenes"],
            }
        
        narrations = [s.narration for s in package.scenes if s.narration]
        
        hook = self.score_hook(narrations[0] if narrations else "")
        retention = self.score_retention(narrations)
        clarity = self.score_clarity(narrations)
        
        issues = []
        if hook < 0.3:
            issues.append("weak_hook")
        if retention < 0.3:
            issues.append("low_retention")
        if clarity < 0.3:
            issues.append("unclear")
        
        # Check for repetitive content
        from src.llm.models import repeated_words
        reps = repeated_words(package.scenes, topic_text="", niche="")
        if reps:
            issues.append("repetitive_words")
        
        # Check for fragmented scenes
        from src.llm.models import fragmented_scenes
        frags = fragmented_scenes(package.scenes)
        if frags:
            issues.append("fragmented_scenes")
        
        # Check for echo (visual prompt = narration)
        from src.llm.models import count_echo_scenes
        echoes = count_echo_scenes(package.scenes)
        if echoes > 0:
            issues.append("visual_echo")
        
        return {
            "hook_strength": round(hook, 3),
            "retention_prediction": round(retention, 3),
            "clarity": round(clarity, 3),
            "issues": issues,
        }


def create_quality_scorer(model_dir: str = "", device: str = "cuda") -> QualityScorer:
    """Factory function to create quality scorer."""
    return QualityScorer(model_dir=model_dir, device=device)