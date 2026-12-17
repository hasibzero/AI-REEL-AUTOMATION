"""RAG pipeline: empty-store safety and context formatting."""
import sys

import numpy as np

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.embeddings.rag_pipeline import RAGPipeline, create_rag_pipeline
from src.embeddings.vector_store import FAISSVectorStore
from src.embeddings.local_embeddings import LocalEmbeddings
from src.utils.config import settings


class FakeEmbeddings(LocalEmbeddings):
    """Fixed vectors so the test needs no model download."""

    def __init__(self):
        super().__init__(model_name="fake")
        self._dim = 3

    @property
    def dimension(self):
        return 3

    def embed(self, texts):
        single = isinstance(texts, str)
        if single:
            texts = [texts]
        out = np.zeros((len(texts), 3), dtype=np.float32)
        out[:, 0] = 1.0
        return out[0] if single else out


emb = FakeEmbeddings()
store = FAISSVectorStore(dimension=3)
rag = RAGPipeline(store, emb, top_k=3)
check("empty store gives empty context", rag.get_context("black holes", "science") == "")
check("stats includes top_k", rag.stats()["top_k"] == 3)

try:
    pipe = create_rag_pipeline(db_path="H:/AI REEL/data/__missing_rag__")
    check("factory returns RAGPipeline", isinstance(pipe, RAGPipeline))
except RuntimeError as e:
    # sentence-transformers is optional in this venv; the error must be clear.
    check("missing sentence-transformers gives a clear error",
          "sentence-transformers not installed" in str(e))

check("config has rag db path", bool(settings.rag_db_path))
check("rag stays opt-in", settings.rag_enabled is False)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
