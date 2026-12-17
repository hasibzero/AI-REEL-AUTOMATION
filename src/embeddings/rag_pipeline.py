"""RAG pipeline for retrieving relevant context for script generation."""
import logging
import os
from pathlib import Path
from typing import List, Dict, Any, Optional

from src.embeddings.local_embeddings import LocalEmbeddings
from src.embeddings.vector_store import FAISSVectorStore

logger = logging.getLogger(__name__)


class RAGPipeline:
    """Retrieve relevant context for script generation from local knowledge base."""

    def __init__(
        self,
        vector_store: FAISSVectorStore,
        embeddings: LocalEmbeddings,
        top_k: int = 5,
        min_score: float = 0.3,
        max_context_chars: int = 3000,
    ):
        self.vector_store = vector_store
        self.embeddings = embeddings
        self.top_k = top_k
        self.min_score = min_score
        self.max_context_chars = max_context_chars

    def get_context(
        self,
        topic: str,
        niche: str = "",
        k: Optional[int] = None,
    ) -> str:
        """Retrieve and format relevant context for a topic.
        
        Args:
            topic: The topic to search for
            niche: Optional niche for filtering
            k: Override default top_k
            
        Returns:
            Formatted context string for prompt injection
        """
        k = k or self.top_k
        
        # Build search query combining topic and niche
        query = f"{topic}"
        if niche:
            query = f"{niche}: {topic}"
        
        # Search
        results = self.vector_store.search_by_text(
            query=query,
            embeddings=self.embeddings,
            k=k,
            filter_metadata={"niche": niche} if niche else None,
        )
        
        # Filter by minimum score
        results = [r for r in results if r["score"] >= self.min_score]
        
        if not results:
            return ""
        
        # Format context
        context_parts = ["=== RELEVANT CONTEXT ==="]
        total_chars = 0
        
        for i, result in enumerate(results, 1):
            text = result["text"]
            score = result["score"]
            meta = result.get("metadata", {})
            source = meta.get("source", "unknown")
            
            entry = f"\n[Source {i}: {source} (relevance: {score:.2f})]\n{text}\n"
            
            if total_chars + len(entry) > self.max_context_chars:
                # Truncate last entry to fit
                remaining = self.max_context_chars - total_chars
                if remaining > 100:
                    entry = entry[:remaining] + "... [truncated]\n"
                    context_parts.append(entry)
                break
            
            context_parts.append(entry)
            total_chars += len(entry)
        
        context_parts.append("=== END CONTEXT ===\n")
        return "".join(context_parts)

    def add_document(
        self,
        text: str,
        metadata: Dict[str, Any],
        doc_id: Optional[str] = None,
    ) -> str:
        """Add a document to the knowledge base."""
        embedding = self.embeddings.embed(text)
        ids = self.vector_store.add(
            embeddings=embedding.reshape(1, -1),
            texts=[text],
            metadatas=[metadata],
            ids=[doc_id] if doc_id else None,
        )
        return ids[0]

    def add_documents_batch(
        self,
        texts: List[str],
        metadatas: List[Dict[str, Any]],
        ids: Optional[List[str]] = None,
    ) -> List[str]:
        """Add multiple documents at once."""
        embeddings = self.embeddings.embed(texts)
        return self.vector_store.add(
            embeddings=embeddings,
            texts=texts,
            metadatas=metadatas,
            ids=ids,
        )

    def stats(self) -> Dict[str, Any]:
        """Get pipeline statistics."""
        return {
            **self.vector_store.stats(),
            "embedding_model": self.embeddings.model_name,
            "embedding_dim": self.embeddings.dimension,
            "top_k": self.top_k,
            "min_score": self.min_score,
        }


def create_rag_pipeline(
    db_path: str = "",
    embedding_model: str = "",
    top_k: int = 5,
    index_type: str = "flat_ip",
) -> RAGPipeline:
    """Factory function to create a RAG pipeline with default settings."""
    db_path = db_path or os.getenv("RAG_DB_PATH", "data/rag_index")
    embedding_model = embedding_model or os.getenv("RAG_EMBEDDING_MODEL", "BAAI/bge-m3")
    
    embeddings = LocalEmbeddings(model_name=embedding_model)
    dimension = embeddings.dimension
    
    path = Path(db_path)
    if path.exists() and (path / "index.faiss").exists():
        vector_store = FAISSVectorStore.load(path, dimension=dimension, index_type=index_type)
    else:
        vector_store = FAISSVectorStore(dimension=dimension, index_type=index_type)
    
    return RAGPipeline(
        vector_store=vector_store,
        embeddings=embeddings,
        top_k=top_k,
    )