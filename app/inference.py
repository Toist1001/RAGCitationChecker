import json
from functools import lru_cache
from importlib.util import find_spec
from math import isclose

import httpx
from pydantic import Field

from .config import ROOT, Settings
from .models import Advice, Assessment, Claim, Schema, Score, Verdict, validated


class Embeddings(Schema):
    vectors: list[list[float]] = Field(min_length=1)
    model_config = {"allow_inf_nan": False}


class Ranking(Schema):
    scores: list[Score]


class Probabilities(Schema):
    entailment: Score
    neutral: Score
    contradiction: Score


class NliRow(Schema):
    label: str
    score: Score


class NliOutput(Schema):
    rows: list[NliRow] = Field(min_length=3, max_length=3)


@lru_cache(maxsize=1)
def encoder(name):
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(name, trust_remote_code=False)


def encode(name, texts):
    raw = encoder(name).encode(texts, normalize_embeddings=True, show_progress_bar=False)
    vectors = validated(Embeddings, {"vectors": raw.tolist()}).vectors
    if len(vectors) != len(texts) or not vectors[0] or len({len(v) for v in vectors}) != 1:
        raise ValueError("向量维度错误")
    return vectors


@lru_cache(maxsize=1)
def cross_encoder(name):
    from sentence_transformers import CrossEncoder

    return CrossEncoder(name, max_length=512, trust_remote_code=False)


def rerank(name, pairs):
    import torch

    raw = cross_encoder(name).predict(
        pairs, activation_fn=torch.nn.Sigmoid(), show_progress_bar=False
    )
    scores = validated(Ranking, {"scores": raw.reshape(-1).tolist()}).scores
    if len(scores) != len(pairs):
        raise ValueError("重排输出数量错误")
    return scores


@lru_cache(maxsize=1)
def nli_pipeline(name):
    from transformers import pipeline

    return pipeline("text-classification", model=name, trust_remote_code=False)


def nli_assess(name, claim, evidence_id, quote):
    # 前提是原文，假设是答案。拒绝猜测 LABEL_0 等标签的含义
    rows = nli_pipeline(name)(
        {"text": quote, "text_pair": claim.text}, top_k=None, truncation=True, max_length=512
    )
    checked = validated(NliOutput, {"rows": rows})
    data = {row.label.lower(): row.score for row in checked.rows}
    probs = validated(Probabilities, data)
    if len(rows) != 3 or not isclose(sum(probs.model_dump().values()), 1, abs_tol=1e-4):
        raise ValueError("NLI 概率错误")
    label = max(data, key=data.get)
    verdict = {
        "entailment": Verdict.SUPPORTED,
        "neutral": Verdict.UNSUPPORTED,
        "contradiction": Verdict.CONTRADICTED,
    }[label]
    return Assessment(
        model=name,
        method="nli",
        verdict=verdict,
        confidence=data[label],
        evidence_id=evidence_id,
        reason=f"NLI: {label}",
    )


PROMPT = (ROOT / "app/prompts/judge.txt").read_text(encoding="utf-8")


def llm_assess(cfg: Settings, question: str, claim: Claim, quotes: dict[str, str]):
    if not cfg.openai_api_key.get_secret_value():
        raise ValueError("未设置 API Key")
    payload = {
        "model": cfg.llm_model,
        "messages": [
            {"role": "system", "content": PROMPT + "\n" + json.dumps(Advice.model_json_schema())},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "question": question,
                        "claim": claim.text,
                        "evidence": quotes,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    res = httpx.post(
        cfg.openai_base_url.rstrip("/") + "/chat/completions",
        headers={"Authorization": "Bearer " + cfg.openai_api_key.get_secret_value()},
        json=payload,
        timeout=cfg.llm_timeout,
        follow_redirects=False,
    )
    res.raise_for_status()
    response = res.json()
    raw = json.loads(response["choices"][0]["message"]["content"])
    advice = validated(Advice, raw)
    if advice.evidence_id not in quotes:
        raise ValueError("未知证据")
    return Assessment(method="llm", model=cfg.llm_model, **advice.model_dump())


def nli_enabled(cfg):
    return cfg.judge_mode in ("hybrid", "nli") or (
        cfg.judge_mode == "auto"
        and find_spec("transformers") is not None
        and find_spec("torch") is not None
    )
