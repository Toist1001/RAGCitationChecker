import json

import httpx
import pytest
from pydantic import SecretStr

from app import inference
from app.config import Settings
from app.models import CheckRequest
from app.pipeline import run_check


def request():
    return CheckRequest(
        question="怎么申请？",
        answer="支持网上申请[a]。",
        contexts=[{"id": "a", "text": "可在线提交申请。"}],
    )


def config(mode):
    return Settings(
        _env_file=None,
        judge_mode=mode,
        openai_api_key=SecretStr("test-key"),
        embedding_model="",
        reranker_model="",
        nli_threshold=0.8,
    )


def nli_stub(monkeypatch, probs):
    def infer(pair, **kwargs):
        assert pair == {"text": "可在线提交申请。", "text_pair": "支持网上申请"}
        return [{"label": k, "score": v} for k, v in probs.items()]

    monkeypatch.setattr(inference, "nli_pipeline", lambda name: infer)


def test_nli_accepts_paraphrase(monkeypatch):
    nli_stub(monkeypatch, {"neutral": 0.03, "entailment": 0.96, "contradiction": 0.01})
    report = run_check(request(), config("nli"))
    assert report.summary.supported == 1
    row = report.results[0]
    assert row.confidence == 0.96 and row.evidence[0].assessments[-1].method == "nli"


@pytest.mark.parametrize(
    "probs",
    [
        {"LABEL_0": 1},
        {"neutral": 0, "entailment": 1.01, "contradiction": 0},
        {"neutral": 0.2, "entailment": 0.9, "contradiction": 0.1},
    ],
)
def test_bad_nli_degrades(monkeypatch, probs):
    nli_stub(monkeypatch, probs)
    report = run_check(request(), config("nli"))
    assert report.warnings and report.summary.unsupported == 1


def mock_chat(monkeypatch, patch):
    def send(url, **kwargs):
        assert url.endswith("/chat/completions")
        assert kwargs["headers"]["Authorization"] == "Bearer test-key"
        advice = {
            "verdict": "supported",
            "confidence": 0.99,
            "evidence_id": "a",
            "reason": "模拟意见",
            **patch,
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(advice)}}]},
        )

    monkeypatch.setattr(httpx, "post", send)


def test_llm_cannot_decide(monkeypatch):
    mock_chat(monkeypatch, {})
    report = run_check(request(), config("llm"))
    row = report.results[0]
    assert not report.warnings and row.verdict == "unsupported"
    assert row.evidence[0].assessments[-1].method == "llm"
    assert row.needs_review and row.findings[-1].code == "disagreement"
    assert "test-key" not in report.model_dump_json()


@pytest.mark.parametrize(
    "patch",
    [
        {"confidence": "0.9"},
        {"verdict": "factual"},
        {"evidence_id": "unknown"},
        {"confidence": 2},
        {"extra": 1},
        {"reason": ""},
    ],
)
def test_reject_bad_llm(monkeypatch, patch):
    mock_chat(monkeypatch, patch)
    report = run_check(request(), config("llm"))
    assert report.warnings and "llm" not in report.models
    assert report.summary.unsupported == 1


def test_invalid_vectors_and_reranker(monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError

    monkeypatch.setattr(inference, "encoder", broken)
    monkeypatch.setattr(inference, "rerank", broken)
    cfg = config("rules")
    cfg.embedding_model = cfg.reranker_model = "test"
    report = run_check(request(), cfg)
    assert len(report.warnings) == 2
    assert report.models["vector"] == "char-tfidf-v1"
