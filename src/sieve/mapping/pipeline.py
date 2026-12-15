"""Embed -> cluster -> project. Pure functions over text, no database and no model server, so the map is
cheap to recompute and easy to test. The embedder is the swap point: TF-IDF today, a sentence-transformer
(bge-m3) later, with the same two members (`vectors`, `distinguishing`)."""
from dataclasses import dataclass

import numpy as np
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA, TruncatedSVD
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.manifold import TSNE
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import normalize

MIN_CANDIDATES = 3
MAX_CLUSTERS = 8


class MapError(ValueError):
    """A request the recruiter can fix (shown as-is in the UI)."""


class TfidfEmbedder:
    """Cheap, local, deterministic: TF-IDF weighted words, compressed with SVD (latent semantic analysis)."""

    def __init__(self, texts: list[str], exclude: frozenset[str] = frozenset()):
        n = len(texts)
        self._tfidf = TfidfVectorizer(stop_words=sorted(ENGLISH_STOP_WORDS | exclude), sublinear_tf=True, ngram_range=(1, 2),
                                      min_df=2 if n >= 8 else 1, max_df=0.9, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#.\-]{2,}\b")
        self._matrix = self._tfidf.fit_transform(texts)
        dims = max(1, min(50, self._matrix.shape[1] - 1, n - 1))
        self.vectors = normalize(TruncatedSVD(n_components=dims, random_state=0).fit_transform(self._matrix))
        self._terms = np.array(self._tfidf.get_feature_names_out())

    def distinguishing(self, members: np.ndarray, k: int = 8) -> list[str]:
        """Terms that are heavier in this group than in everyone else."""
        m = self._matrix
        inside = np.asarray(m[members].mean(axis=0)).ravel()
        outside = np.asarray(m[~members].mean(axis=0)).ravel() if (~members).any() else 0
        order = np.argsort(inside - outside)[::-1][:k]
        return [str(self._terms[i]) for i in order if inside[i] - (outside[i] if (~members).any() else 0) > 0]


def choose_clusters(vectors: np.ndarray) -> np.ndarray:
    """KMeans with k picked by silhouette; a pool too small to split stays one group."""
    n = len(vectors)
    if n < 4:
        return np.zeros(n, dtype=int)
    best, best_score = None, -1.0
    for k in range(2, min(MAX_CLUSTERS, n - 1) + 1):
        labels = KMeans(n_clusters=k, n_init=10, random_state=0).fit_predict(vectors)
        if len(set(labels)) < 2:
            continue
        score = silhouette_score(vectors, labels, metric="cosine")
        if score > best_score + 1e-9:
            best, best_score = labels, score
    return best if best is not None else np.zeros(n, dtype=int)


def project(vectors: np.ndarray) -> np.ndarray:
    """3D layout in [0.05, 0.95]: similar candidates sit near each other (distances are only indicative).
    x and y are the flat map; z adds depth for the 3D view."""
    n = len(vectors)
    dims = min(3, vectors.shape[1])
    if n >= 12:
        xyz = TSNE(n_components=3, perplexity=min(30.0, (n - 1) / 3), init="pca", metric="cosine",
                   random_state=0).fit_transform(vectors)
    else:
        xyz = PCA(n_components=dims, random_state=0).fit_transform(vectors) if dims >= 2 else vectors[:, :1]
    xyz = np.c_[xyz, np.zeros((n, 3 - xyz.shape[1]))]
    lo, span = xyz.min(axis=0), np.maximum(xyz.max(axis=0) - xyz.min(axis=0), 1e-9)
    return 0.05 + 0.9 * (xyz - lo) / span


@dataclass
class MapResult:
    xyz: np.ndarray           # (n, 3)
    labels: np.ndarray        # (n,) cluster index
    terms: dict[int, list[str]]


def build_map(texts: list[str], exclude: frozenset[str] = frozenset()) -> MapResult:
    """`exclude`: words that identify people (names) rather than what they do; kept out of the vocabulary."""
    if len(texts) < MIN_CANDIDATES:
        raise MapError(f"The map needs at least {MIN_CANDIDATES} candidates; this position has {len(texts)}.")
    emb = TfidfEmbedder(texts, exclude)
    labels = choose_clusters(emb.vectors)
    return MapResult(project(emb.vectors), labels,
                     {int(c): emb.distinguishing(labels == c) for c in sorted(set(labels))})
