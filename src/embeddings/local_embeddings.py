"""Local embeddings using sentence-transformers (BGE, Nomic, E5, Jina, etc.)."""
import logging
import os
from pathlib import Path
from typing import List, Optional, Union

import numpy as np

logger = logging.getLogger(__name__)


class LocalEmbeddings:
    """Local embeddings via sentence-transformers.
    
    Supported models:
    - BAAI/bge-m3 (best general, 1024 dim, multilingual)
    - BAAI/bge-large-en-v1.5 (English, 1024 dim)
    - nomic-ai/nomic-embed-text-v1.5 (768 dim, long context)
    - intfloat/e5-large-v2 (1024 dim, needs "query: " prefix)
    - jinaai/jina-embeddings-v3 (1024 dim, multilingual)
    - sentence-transformers/all-MiniLM-L6-v2 (384 dim, fast)
    """

    def __init__(
        self,
        model_name: str = "",
        device: str = "cuda",
        normalize: bool = True,
        batch_size: int = 32,
    ):
        self.model_name = model_name or os.getenv("RAG_EMBEDDING_MODEL", "BAAI/bge-m3")
        self.device = device
        self.normalize = normalize
        self.batch_size = batch_size
        self._model = None
        self._dim = None

    def _load_model(self):
        """Load sentence-transformers model."""
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            raise RuntimeError("sentence-transformers not installed. Run: pip install sentence-transformers")

        logger.info(f"Loading embedding model: {self.model_name} on {self.device}")
        self._model = SentenceTransformer(self.model_name, device=self.device)
        self._dim = self._model.get_sentence_embedding_dimension()

    @property
    def dimension(self) -> int:
        """Get embedding dimension."""
        if self._model is None:
            self._load_model()
        return self._dim

    def embed(self, texts: Union[str, List[str]]) -> np.ndarray:
        """Generate embeddings for text(s).
        
        Args:
            texts: Single string or list of strings
            
        Returns:
            numpy array of shape (n_texts, dim) or (dim,) for single text
        """
        if self._model is None:
            self._load_model()

        if isinstance(texts, str):
            texts = [texts]
            single = True
        else:
            single = False

        # Handle model-specific prefixes
        processed_texts = []
        for text in texts:
            if "e5" in self.model_name.lower() and not text.startswith("query: ") and not text.startswith("passage: "):
                processed_texts.append(f"query: {text}")
            elif "nomic" in self.model_name.lower() and not text.startswith("search_query: ") and not text.startswith("search_document: "):
                processed_texts.append(f"search_query: {text}")
            else:
                processed_texts.append(text)

        embeddings = self._model.encode(
            processed_texts,
            batch_size=self.batch_size,
            normalize_embeddings=self.normalize,
            show_progress_bar=False,
            convert_to_numpy=True,
        )

        return embeddings[0] if single else embeddings

    def similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """Cosine similarity between two embeddings (assumes normalized)."""
        return float(np.dot(a, b))

    def similarity_matrix(self, embeddings: np.ndarray) -> np.ndarray:
        """Pairwise cosine similarity matrix (assumes normalized)."""
        return embeddings @ embeddings.T


def get_embedding_model(model_name: str = "") -> LocalEmbeddings:
    """Factory function to create embeddings model."""
    return LocalEmbeddings(model_name=model_name)