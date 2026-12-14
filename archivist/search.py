"""BM25 keyword search over sections, with a relevance score that decides "not found"."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .documents import Chunk
from .text import sentences, synonyms, tokenize


@dataclass
class Hit:
    chunk: Chunk
    score: float  # BM25, used for ranking
    relevance: float  # 0..1: share of the query's weight this section matches
    snippet: str


class BM25Index:
    """Okapi BM25. Small and dependency-free; fine for thousands of sections."""

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [tokenize(f"{c.title} {c.section} {c.text}") for c in chunks]
        self.n = len(self.docs)
        self.avgdl = sum(len(d) for d in self.docs) / self.n if self.n else 0.0
        self.tf: list[dict[str, int]] = []
        df: dict[str, int] = {}
        for d in self.docs:
            counts: dict[str, int] = {}
            for t in d:
                counts[t] = counts.get(t, 0) + 1
            self.tf.append(counts)
            for t in counts:
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        # A word the corpus has never seen counts as the rarest possible word, so a question
        # about something absent cannot reach the relevance bar on its common words alone.
        self.unknown_idf = math.log(1 + (self.n + 0.5) / 0.5) if self.n else 1.0

    def _idf(self, term: str) -> float:
        return self.idf.get(term, self.unknown_idf)

    def _bm25(self, i: int, terms: set[str]) -> float:
        tf, dl, score = self.tf[i], len(self.docs[i]), 0.0
        for t in terms:
            f = tf.get(t, 0)
            if f:
                denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                score += self.idf[t] * f * (self.k1 + 1) / denom
        return score

    def _relevance(self, i: int, query_terms: set[str]) -> float:
        """Weighted share of query terms present in section i (a synonym counts as a match)."""
        tf = self.tf[i]
        total = matched = 0.0
        for t in query_terms:
            w = self._idf(t)
            total += w
            if t in tf or any(s in tf for s in synonyms(t)):
                matched += w
        return matched / total if total else 0.0

    def search(
        self,
        query: str,
        top_k: int = 5,
        tags: list[str] | None = None,
        kinds: list[str] | None = None,
    ) -> list[Hit]:
        query_terms = set(tokenize(query))
        if not query_terms:
            return []
        expanded = query_terms | {s for t in query_terms for s in synonyms(t)}
        hits = []
        for i, c in enumerate(self.chunks):
            if tags and not set(tags) & set(c.tags):
                continue
            if kinds and c.kind not in kinds:
                continue
            score = self._bm25(i, expanded)
            if score <= 0:
                continue
            hits.append(Hit(c, score, self._relevance(i, query_terms), snippet(c.text, expanded)))
        hits.sort(key=lambda h: (h.relevance, h.score), reverse=True)
        return hits[:top_k]


def snippet(text: str, terms: set[str], limit: int = 320) -> str:
    """The one or two sentences of a section that share the most words with the query."""
    sents = sentences(text)
    if not sents:
        return ""
    scored = sorted(range(len(sents)), key=lambda i: -len(terms & set(tokenize(sents[i]))))
    best = sorted(scored[:2])
    out = " ".join(sents[i] for i in best)
    return out if len(out) <= limit else out[: limit - 1].rsplit(" ", 1)[0] + "…"
