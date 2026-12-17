"""FAISS vector store for local similarity search."""
import json
import logging
import os
import pickle
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger(__name__)


class FAISSVectorStore:
    """Local vector similarity search using FAISS.
    
    Supports:
    - IndexFlatIP (inner product, for normalized embeddings = cosine similarity)
    - IndexFlatL2 (Euclidean distance)
    - IndexHNSWFlat (approximate, faster for large datasets)
    """

    def __init__(
        self,
        dimension: int,
        index_type: str = "flat_ip",
        metric: str = "cosine",
    ):
        self.dimension = dimension
        self.index_type = index_type
        self.metric = metric
        self._index = None
        self._metadata: List[Dict[str, Any]] = []
        self._id_to_idx: Dict[str, int] = {}

    def _create_index(self):
        """Create FAISS index."""
        try:
            import faiss
        except ImportError:
            raise RuntimeError("faiss not installed. Run: pip install faiss-cpu (or faiss-gpu)")

        if self.index_type == "flat_ip":
            self._index = faiss.IndexFlatIP(self.dimension)
        elif self.index_type == "flat_l2":
            self._index = faiss.IndexFlatL2(self.dimension)
        elif self.index_type == "hnsw":
            self._index = faiss.IndexHNSWFlat(self.dimension, 32)
            self._index.hnsw.efConstruction = 200
            self._index.hnsw.efSearch = 128
        else:
            raise ValueError(f"Unknown index_type: {self.index_type}")

    def add(
        self,
        embeddings: np.ndarray,
        texts: List[str],
        metadatas: Optional[List[Dict[str, Any]]] = None,
        ids: Optional[List[str]] = None,
    ) -> List[str]:
        """Add embeddings to the index.
        
        Args:
            embeddings: Array of shape (n, dimension)
            texts: List of text strings
            metadatas: Optional list of metadata dicts
            ids: Optional list of IDs (auto-generated if not provided)
            
        Returns:
            List of IDs added
        """
        if self._index is None:
            self._create_index()

        n = embeddings.shape[0]
        if n != len(texts):
            raise ValueError(f"embeddings count ({n}) != texts count ({len(texts)})")

        if metadatas is None:
            metadatas = [{} for _ in range(n)]
        elif len(metadatas) != n:
            raise ValueError(f"metadatas count ({len(metadatas)}) != texts count ({n})")

        if ids is None:
            ids = [f"doc_{len(self._metadata) + i}" for i in range(n)]
        elif len(ids) != n:
            raise ValueError(f"ids count ({len(ids)}) != texts count ({n})")

        # Ensure embeddings are float32
        embeddings = embeddings.astype(np.float32)
        
        # Normalize for cosine similarity (IndexFlatIP)
        if self.metric == "cosine" and self.index_type in ("flat_ip", "hnsw"):
            norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
            norms[norms == 0] = 1.0
            embeddings = embeddings / norms

        start_idx = len(self._metadata)
        self._index.add(embeddings)
        
        for i, (text, metadata, doc_id) in enumerate(zip(texts, metadatas, ids)):
            idx = start_idx + i
            self._metadata.append({
                "id": doc_id,
                "text": text,
                **metadata,
            })
            self._id_to_idx[doc_id] = idx

        return ids

    def search(
        self,
        query_embedding: np.ndarray,
        k: int = 5,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Search for similar vectors.
        
        Args:
            query_embedding: Query vector of shape (dimension,)
            k: Number of results
            filter_metadata: Optional metadata filter (exact match)
            
        Returns:
            List of dicts with keys: id, text, score, metadata
        """
        if self._index is None or len(self._metadata) == 0:
            return []

        # Ensure query is 2D
        if query_embedding.ndim == 1:
            query_embedding = query_embedding.reshape(1, -1)
        
        query_embedding = query_embedding.astype(np.float32)
        
        # Normalize for cosine
        if self.metric == "cosine" and self.index_type in ("flat_ip", "hnsw"):
            norm = np.linalg.norm(query_embedding)
            if norm > 0:
                query_embedding = query_embedding / norm

        # Search
        k = min(k, len(self._metadata))
        scores, indices = self._index.search(query_embedding, k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1:
                continue
            meta = self._metadata[idx]
            result = {
                "id": meta["id"],
                "text": meta["text"],
                "score": float(score),
                "metadata": {k: v for k, v in meta.items() if k not in ("id", "text")},
            }
            
            # Apply filter if provided
            if filter_metadata:
                match = all(
                    meta.get(k) == v for k, v in filter_metadata.items()
                )
                if not match:
                    continue
                    
            results.append(result)

        return results

    def search_by_text(
        self,
        query: str,
        embeddings: 'LocalEmbeddings',
        k: int = 5,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Search by text query (embeds query first)."""
        query_emb = embeddings.embed(query)
        return self.search(query_emb, k, filter_metadata)

    def get(self, doc_id: str) -> Optional[Dict[str, Any]]:
        """Get document by ID."""
        idx = self._id_to_idx.get(doc_id)
        if idx is None:
            return None
        meta = self._metadata[idx]
        return {
            "id": meta["id"],
            "text": meta["text"],
            "metadata": {k: v for k, v in meta.items() if k not in ("id", "text")},
        }

    def delete(self, doc_id: str) -> bool:
        """Delete document by ID (marks as deleted, doesn't reclaim space)."""
        idx = self._id_to_idx.get(doc_id)
        if idx is None:
            return False
        # Mark as deleted by setting text to empty
        self._metadata[idx]["text"] = ""
        self._metadata[idx]["deleted"] = True
        del self._id_to_idx[doc_id]
        return True

    def save(self, path: Union[str, Path]) -> None:
        """Save index and metadata to disk."""
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        
        import faiss
        faiss.write_index(self._index, str(path / "index.faiss"))
        
        with open(path / "metadata.json", "w") as f:
            json.dump(self._metadata, f)
        
        with open(path / "id_to_idx.pkl", "wb") as f:
            pickle.dump(self._id_to_idx, f)
        
        logger.info(f"Saved FAISS index to {path} ({len(self._metadata)} vectors)")

    @classmethod
    def load(cls, path: Union[str, Path], dimension: int,
             index_type: str = "flat_ip") -> 'FAISSVectorStore':
        """Load index and metadata from disk."""
        path = Path(path)
        
        import faiss
        store = cls(dimension=dimension, index_type=index_type)
        store._index = faiss.read_index(str(path / "index.faiss"))
        
        with open(path / "metadata.json", "r") as f:
            store._metadata = json.load(f)
        
        with open(path / "id_to_idx.pkl", "rb") as f:
            store._id_to_idx = pickle.load(f)
        
        logger.info(f"Loaded FAISS index from {path} ({len(store._metadata)} vectors)")
        return store

    def __len__(self) -> int:
        return len(self._metadata) - sum(1 for m in self._metadata if m.get("deleted"))

    def stats(self) -> Dict[str, Any]:
        """Get index statistics."""
        return {
            "total_vectors": len(self._metadata),
            "active_vectors": len(self),
            "dimension": self.dimension,
            "index_type": self.index_type,
            "metric": self.metric,
        }