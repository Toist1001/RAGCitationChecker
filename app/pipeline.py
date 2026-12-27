from collections import Counter
from uuid import uuid4

from .claim_extractor import extract_claims
from .config import Settings
from .evidence_matcher import EvidenceMatcher
from .judge import Judge
from .models import CheckRequest, Report, Summary, Verdict


def run_check(request: CheckRequest, cfg: Settings) -> Report:
    claims = extract_claims(request.answer)
    if any(len(c.citations) > cfg.top_k for c in claims):
        raise ValueError(f"每条断言最多可标注 {cfg.top_k} 个来源")
    warnings = []
    matcher = EvidenceMatcher(request.contexts, cfg, warnings)
    matcher.prepare(claims)
    judge = Judge(cfg, warnings)
    results = [judge.evaluate(request.question, c, matcher.match(c)) for c in claims]
    counts = Counter(r.verdict for r in results)
    total = len(results)
    models = {
        "vector": cfg.embedding_model if matcher.dense else "char-tfidf-v1",
        "lexical": "BM25",
        "reranker": matcher.reranker or "local-reranker-v1",
        "rules": "rules-v1",
    }
    for row in results:
        for evidence in row.evidence:
            for assessment in evidence.assessments:
                models[assessment.method] = assessment.model
    return Report(
        report_id=str(uuid4()),
        question=request.question,
        models=models,
        warnings=warnings,
        summary=Summary(
            total=total,
            **{label.value: counts[label] for label in Verdict},
            citation_coverage=sum(bool(r.valid_citations) for r in results) / total,
            support_rate=counts[Verdict.SUPPORTED] / total,
            review_count=sum(r.needs_review for r in results),
        ),
        results=results,
    )
