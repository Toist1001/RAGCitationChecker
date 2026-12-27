import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.claim_extractor import extract_claims
from app.config import ROOT, Settings
from app.evidence_matcher import EvidenceMatcher
from app.main import app, settings
from app.models import CheckRequest, Claim, Context
from app.pipeline import run_check
from app.rules import check
from scripts.evaluate import evaluate
from scripts.export_schemas import schemas


def sample(name):
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


CASES = sample("cases.json")
LOCAL = Settings(_env_file=None, judge_mode="rules", embedding_model="", reranker_model="", top_k=3)


@pytest.fixture
def client():
    app.dependency_overrides[settings] = lambda: LOCAL
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_golden(case):
    request = CheckRequest.model_validate(case["input"])
    before = deepcopy(request)
    (result,) = run_check(request, LOCAL).results
    assert result.verdict == case["gold"][0]["verdict"]
    assert result.valid_citations == sorted(
        set(result.claim.citations) & set(case["gold"][0]["sources"])
    )
    assert request == before
    assert all(
        e.quote in next(c.text for c in request.contexts if c.id == e.id) for e in result.evidence
    )
    if case["name"] == "错误引用":
        assert any(f.code == "wrong_citation" for f in result.findings)
        assert result.best_evidence_id == "doc-3" and result.needs_review


def test_api_and_schemas(client):
    request = sample("mixed.json")
    response = client.post("/api/check", json=request)
    assert response.status_code == 200
    report = response.json()
    assert report["summary"] == dict(
        total=5,
        supported=2,
        partially_supported=1,
        unsupported=1,
        contradicted=1,
        citation_coverage=0.2,
        support_rate=0.4,
        review_count=4,
    )
    for path, schema in schemas():
        assert schema == json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        if path.name != "judge.schema.json":
            Draft202012Validator(schema).validate(
                request if path.name.startswith("input") else report
            )
    assert client.get("/health").json()["status"] == "ok"
    assert len(client.get("/api/examples").json()) == 6
    assert client.get("/").status_code == 200
    assert client.get("/static/../.env").status_code == 404


@pytest.mark.parametrize(
    "update",
    [
        {"contexts": []},
        {"question": " "},
        {"answer": "[1]。"},
        {"answer": "文本。" * 61},
        {"api_key": "not-allowed"},
        {"contexts": [{"id": "a", "text": "1"}, {"id": "a", "text": "2"}]},
    ],
)
def test_reject_bad_input(client, update):
    res = client.post("/api/check", json={**sample("mixed.json"), **update})
    assert res.status_code == 422
    assert "not-allowed" not in res.text


def test_split_and_inherit_subject():
    rows = extract_claims("系统支持中文，并且提供离线模式[1, 2]。准确率为99.5%。[3]")
    assert [(c.text, c.citations) for c in rows] == [
        ("系统支持中文", ["1", "2"]),
        ("系统提供离线模式", ["1", "2"]),
        ("准确率为99.5%", ["3"]),
    ]


@pytest.mark.parametrize(
    "claim,quote,code,verdict",
    [
        ("项目于2025年发布", "项目于2023年发布", "date", "contradicted"),
        ("平均时长为60天", "平均时长为30天", "number", "contradicted"),
        ("项目负责人是李明", "项目负责人是王强", "person", "contradicted"),
        ("系统支持MySQL", "系统支持SQLite", "term", "unsupported"),
        ("所有人必须注册", "部分人可以注册", "absolute", "partially_supported"),
        ("甲公司收入为10万元", "乙公司收入为20万元", "term", "unsupported"),
        ("用户可以申请退款", "仅会员用户可以申请退款", "scope", "partially_supported"),
        ("平台支持退款", "如果会员有效，平台支持退款", "scope", "partially_supported"),
        ("平台一定支持退款", "平台一定支持退款", "absolute", "supported"),
        ("平台支持退款", "平台不支持退款", "negation", "contradicted"),
        ("价格为10元", "价格为110元", "number", "contradicted"),
    ],
)
def test_rules(claim, quote, code, verdict):
    status, _, flags, _ = check(claim, quote)
    assert any(f.code == code for f in flags)
    assert status == verdict


def test_unknown_ref_and_short_pool():
    data = CheckRequest(
        question="何时？", answer="今天开会[x]", contexts=[Context(id="a", text="今天开会")]
    )
    row = run_check(data, LOCAL).results[0]
    assert row.findings[0].code == "unknown_citation"
    assert row.needs_review and len(row.evidence) == 1


def test_decimal_and_conflicting_sources():
    assert check("平台支持退款", "平台一定支持退款")[0] == "supported"
    assert extract_claims("3.5%的样本缺失。")[0].text == "3.5%的样本缺失"
    data = CheckRequest(
        question="价格？",
        answer="套餐价格为20元[a]。",
        contexts=[
            Context(id="a", text="套餐价格为20元。"),
            Context(id="b", text="套餐价格为30元。"),
        ],
    )
    row = run_check(data, LOCAL).results[0]
    assert row.verdict == "contradicted" and row.needs_review
    assert "conflict" in [f.code for f in row.findings]


def test_two_candidates_include_wrong_source():
    data = [Context(id=str(i), text="无关内容") for i in range(20)]
    data.append(Context(id="right", text="明天放假。后天上班。"))
    matcher = EvidenceMatcher(data, LOCAL.model_copy(update={"top_k": 2}), [])
    rows = matcher.match(Claim(id="c1", text="后天上班", citations=["19"]))
    assert [r.context.id for r in rows] == ["right", "19"]
    assert rows[0].vector_score > 0 and rows[0].bm25 > 0
    assert rows[0].quote == "后天上班。"


def test_metrics():
    assert evaluate(CASES, LOCAL) == {
        "Claim Accuracy": 1,
        "Citation Precision": 0.25,
        "Citation Recall": 0.5,
        "Hallucination Rate": 0.4,
        "Contradiction Detection Rate": 1,
    }
    assert evaluate(CASES[:1], LOCAL)["Contradiction Detection Rate"] is None
