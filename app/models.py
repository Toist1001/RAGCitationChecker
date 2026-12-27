from enum import StrEnum
from typing import Annotated, Literal

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
ContextId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_\-.:]{1,64}$")]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Context(Schema):
    id: ContextId
    text: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    title: str | None = Field(default=None, max_length=200)


class CheckRequest(Schema):
    question: str = Field(min_length=1, max_length=2000, pattern=r"\S")
    answer: str = Field(min_length=1, max_length=12000, pattern=r"\S")
    contexts: list[Context] = Field(min_length=1, max_length=100)

    @field_validator("contexts")
    @classmethod
    def unique_ids(cls, contexts):
        if len({c.id for c in contexts}) != len(contexts):
            raise ValueError("文档 ID 不能重复")
        return contexts


class Verdict(StrEnum):
    SUPPORTED = "supported"
    PARTIAL = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


class Claim(Schema):
    id: str
    text: str
    citations: list[ContextId]


class Finding(Schema):
    code: Literal[
        "scope",
        "number",
        "date",
        "person",
        "term",
        "absolute",
        "negation",
        "unknown_citation",
        "wrong_citation",
        "conflict",
        "disagreement",
    ]
    message: str


class Advice(Schema):
    verdict: Verdict
    confidence: Score
    evidence_id: ContextId
    reason: str = Field(min_length=1, max_length=500, pattern=r"\S")


class Assessment(Advice):
    model: str
    method: Literal["rules", "nli", "llm"]


class Evidence(Schema):
    id: ContextId
    title: str | None
    quote: str
    vector_score: Score
    bm25: float = Field(ge=0, allow_inf_nan=False)
    rerank_score: Score
    cited: bool
    verdict: Verdict
    decided_by: Literal["rules", "nli"]
    findings: list[Finding]
    assessments: list[Assessment]


class Result(Schema):
    claim: Claim
    verdict: Verdict
    confidence: Score
    evidence: list[Evidence]
    best_evidence_id: ContextId | None
    valid_citations: list[ContextId]
    findings: list[Finding]
    suggestion: str
    needs_review: bool


class Summary(Schema):
    total: int
    supported: int
    partially_supported: int
    unsupported: int
    contradicted: int
    citation_coverage: Score
    support_rate: Score
    review_count: int


class Report(Schema):
    report_id: str
    question: str
    models: dict[str, str]
    warnings: list[str]
    summary: Summary
    results: list[Result]


def validated(model: type[Schema], data):
    # 对外部推理结果先验证原始类型，再构造业务对象
    Draft202012Validator(model.model_json_schema()).validate(data)
    return model.model_validate(data)
