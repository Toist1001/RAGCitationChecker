import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from . import inference
from .config import Settings
from .models import Claim, Context


def clean(text):
    return re.sub(r"[^\w%]", "", unicodedata.normalize("NFKC", text).lower())


def tokens(text):
    parts = re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+(?:\.\d+)?%?", text.lower())
    for part in parts:
        if "\u4e00" <= part[0] <= "\u9fff":
            yield from part
            yield from (part[i : i + 2] for i in range(len(part) - 1))
        else:
            yield part


def shingles(text):
    text = clean(text)
    return Counter(text[i : i + n] for n in (2, 3) for i in range(len(text) - n + 1)) or Counter(
        text
    )


def unit_vector(terms, df, size):
    weights = {term: n * (1 + math.log((size + 1) / (1 + df[term]))) for term, n in terms.items()}
    norm = math.sqrt(sum(x * x for x in weights.values())) or 1
    return {key: value / norm for key, value in weights.items()}


def relevance(query, passage):
    a, b = clean(query), clean(passage)
    if not a or not b:
        return 0.0
    if a in b:
        return 1.0
    q, p = shingles(a), shingles(b)
    coverage = sum((q & p).values()) / sum(q.values())
    return 0.6 * coverage + 0.4 * SequenceMatcher(None, a, b).ratio()


@dataclass
class Match:
    context: Context
    quote: str
    vector_score: float
    bm25: float
    rerank_score: float


class EvidenceMatcher:
    def __init__(self, contexts: list[Context], cfg: Settings, warnings: list[str]):
        self.contexts, self.cfg, self.warnings = contexts, cfg, warnings
        self.size = len(contexts)
        self.terms = [Counter(tokens(c.text)) for c in contexts]
        self.df = Counter(t for row in self.terms for t in row)
        self.lengths = [sum(row.values()) for row in self.terms]
        self.avg = sum(self.lengths) / self.size or 1
        features = [shingles(c.text) for c in contexts]
        self.feature_df = Counter(t for row in features for t in row)
        self.vectors = [unit_vector(row, self.feature_df, self.size) for row in features]
        self.dense = {}
        self.reranker = cfg.reranker_model

    def prepare(self, claims):
        if not self.cfg.embedding_model:
            return
        try:
            rows = inference.encode(
                self.cfg.embedding_model, [c.text for c in self.contexts + claims]
            )
            self.dense = dict(zip((c.text for c in self.contexts + claims), rows, strict=True))
        except Exception:
            self.warnings.append("向量模型不可用或输出无效，已改用 TF-IDF。")

    def bm25(self, terms, i):
        score = 0.0
        for term in terms:
            freq = self.terms[i][term]
            if freq:
                idf = math.log(1 + (self.size - self.df[term] + 0.5) / (self.df[term] + 0.5))
                score += (
                    idf * freq * 2.5 / (freq + 1.5 * (0.25 + 0.75 * self.lengths[i] / self.avg))
                )
        return score

    def match(self, claim: Claim) -> list[Match]:
        query = unit_vector(shingles(claim.text), self.feature_df, self.size)
        terms = set(tokens(claim.text))
        candidates = []
        for i, context in enumerate(self.contexts):
            if self.dense:
                vector = sum(
                    a * b
                    for a, b in zip(self.dense[claim.text], self.dense[context.text], strict=True)
                )
            else:
                vector = sum(weight * self.vectors[i].get(t, 0) for t, weight in query.items())
            candidates.append(Match(context, "", min(1, max(0, vector)), self.bm25(terms, i), 0))

        # 两路召回取并集，保留显式引用以便核查错引
        pool = {
            m.context.id: m
            for key in ("vector_score", "bm25")
            for m in sorted(candidates, key=lambda m: getattr(m, key), reverse=True)[:10]
        }
        pool.update({m.context.id: m for m in candidates if m.context.id in claim.citations})
        matches = list(pool.values())
        peak = max(m.bm25 for m in matches) or 1
        for m in matches:
            sentences = [
                s
                for s in re.split(r"(?<=[。！？!?\n])|(?<=\.)\s+(?=[A-Z0-9])", m.context.text)
                if s.strip()
            ]
            m.quote = max(
                sentences or [m.context.text], key=lambda s: relevance(claim.text, s)
            ).strip()
            m.rerank_score = (
                0.65 * relevance(claim.text, m.quote) + 0.2 * m.vector_score + 0.15 * m.bm25 / peak
            )
        if self.reranker:
            try:
                scores = inference.rerank(self.reranker, [(claim.text, m.quote) for m in matches])
                for m, score in zip(matches, scores, strict=True):
                    m.rerank_score = score
            except Exception:
                self.warnings.append("重排模型不可用或输出无效，已切换至本地重排。")
                self.reranker = ""
        matches.sort(key=lambda m: m.rerank_score, reverse=True)
        selected = [m for m in matches if m.context.id in claim.citations]
        for m in matches:
            if len(selected) >= self.cfg.top_k:
                break
            if m not in selected:
                selected.append(m)
        return sorted(selected, key=lambda m: m.rerank_score, reverse=True)
