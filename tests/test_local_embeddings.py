"""Local embeddings: similarity math and safe configuration."""
import sys

import numpy as np

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.embeddings.local_embeddings import LocalEmbeddings, get_embedding_model
from src.utils.config import settings

e = LocalEmbeddings(model_name="BAAI/bge-m3")
check("model name is stored", e.model_name == "BAAI/bge-m3")
check("default normalizes embeddings", e.normalize is True)

a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
b = np.array([1.0, 0.0, 0.0], dtype=np.float32)
c = np.array([0.0, 1.0, 0.0], dtype=np.float32)
check("same vector similarity is 1", abs(e.similarity(a, b) - 1.0) < 1e-6)
check("orthogonal vector similarity is 0", abs(e.similarity(a, c)) < 1e-6)

m = e.similarity_matrix(np.vstack([a, b, c]))
check("similarity matrix is symmetric", np.allclose(m, m.T))
check("factory returns LocalEmbeddings", isinstance(get_embedding_model(""), LocalEmbeddings))
check("config has rag fields",
      hasattr(settings, "rag_enabled") and hasattr(settings, "rag_embedding_model"))
check("rag is off by default", settings.rag_enabled is False)
check("rag_top_k is 5 by default", settings.rag_top_k == 5)

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
