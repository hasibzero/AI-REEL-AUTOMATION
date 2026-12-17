"""FAISS vector store: add/search/save/load with or without faiss installed."""
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, 'H:/AI REEL')

failures = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        failures.append(name)


from src.embeddings.vector_store import FAISSVectorStore

try:
    import faiss  # noqa: F401
    HAS_FAISS = True
except ImportError:
    HAS_FAISS = False

store = FAISSVectorStore(dimension=3)
check("empty store searches to []", store.search(np.ones(3, dtype=np.float32)) == [])
check("len of empty store is 0", len(store) == 0)
check("stats reports dimension", store.stats()["dimension"] == 3)

if HAS_FAISS:
    embs = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    ids = store.add(embs, ["alpha", "beta"], [{"niche": "science"}, {"niche": "family"}])
    check("add returns ids", ids == ["doc_0", "doc_1"])
    res = store.search(np.array([1.0, 0.0, 0.0], dtype=np.float32), k=1)
    check("search finds nearest text", res and res[0]["text"] == "alpha", str(res))
    check("metadata filter works",
          store.search(np.array([0.0, 1.0, 0.0], dtype=np.float32), k=2,
                       filter_metadata={"niche": "family"})[0]["text"] == "beta")
    check("delete marks doc removed", store.delete("doc_0") is True)
    with tempfile.TemporaryDirectory(prefix="faiss_test_") as tmp:
        store.save(tmp)
        loaded = FAISSVectorStore.load(tmp, dimension=3)
        check("save/load keeps vectors", len(loaded) == 1)
        check("load accepts index_type argument",
              FAISSVectorStore.load(tmp, dimension=3, index_type="flat_ip") is not None)
else:
    try:
        store.add(np.ones((1, 3), dtype=np.float32), ["a"])
        check("missing faiss raises RuntimeError", False)
    except RuntimeError as e:
        check("missing faiss raises RuntimeError", "faiss not installed" in str(e))

print("\n" + ("ALL PASS" if not failures else "{} FAILURES: {}".format(len(failures), failures)))
sys.exit(1 if failures else 0)
