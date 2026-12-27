from . import inference, rules
from .config import Settings
from .evidence_matcher import Match
from .models import Assessment, Claim, Evidence, Finding, Result, Verdict

SUGGESTIONS = {
    Verdict.SUPPORTED: "核对原文语境后保留。",
    Verdict.PARTIAL: "保留可证实的部分，补充适用条件或删去绝对化表述。",
    Verdict.UNSUPPORTED: "补充直接依据，无法证实时删除该断言。",
    Verdict.CONTRADICTED: "对照引文修正冲突内容，确认时间、主体及单位一致。",
}


def combine(base, flags, nli, threshold):
    # 强规则优先。模型无法抹去实体缺口，也不能仅凭主题相似判定支持
    if base.verdict in (Verdict.CONTRADICTED, Verdict.SUPPORTED):
        return base
    if nli and nli.confidence >= threshold:
        if nli.verdict == Verdict.CONTRADICTED and not flags:
            return nli
        if nli.verdict == Verdict.SUPPORTED and not flags:
            return nli
    return base


class Judge:
    def __init__(self, cfg: Settings, warnings: list[str]):
        self.cfg, self.warnings = cfg, warnings
        self.nli = inference.nli_enabled(cfg)
        self.llm = cfg.judge_mode in ("llm", "hybrid")

    def assess(self, claim: Claim, match: Match):
        ctx = match.context
        verdict, score, flags, reason = rules.check(claim.text, match.quote)
        base = Assessment(
            method="rules",
            model="rules-v1",
            evidence_id=ctx.id,
            verdict=verdict,
            confidence=score,
            reason=reason,
        )
        nli = None
        if self.nli:
            try:
                nli = inference.nli_assess(self.cfg.nli_model, claim, ctx.id, match.quote)
            except Exception:
                self.nli = False
                self.warnings.append("NLI 不可用或输出无效，剩余证据使用规则判断。")
        chosen = combine(base, flags, nli, self.cfg.nli_threshold)
        ev = Evidence(
            id=ctx.id,
            title=ctx.title,
            quote=match.quote,
            cited=ctx.id in claim.citations,
            vector_score=round(match.vector_score, 5),
            bm25=round(match.bm25, 5),
            rerank_score=round(match.rerank_score, 5),
            verdict=chosen.verdict,
            decided_by=chosen.method,
            findings=flags,
            assessments=[base] + ([nli] if nli else []),
        )
        return ev, chosen

    def evaluate(self, question: str, claim: Claim, matches: list[Match]) -> Result:
        pairs = [self.assess(claim, match) for match in matches]
        evidence = [e for e, _ in pairs]
        if self.llm:
            try:
                advice = inference.llm_assess(
                    self.cfg, question, claim, {e.id: e.quote for e in evidence}
                )
                next(e for e in evidence if e.id == advice.evidence_id).assessments.append(advice)
            except Exception:
                self.llm = False
                self.warnings.append("LLM 请求失败或输出未通过校验，已忽略辅助意见。")
        priority = {
            Verdict.CONTRADICTED: 3,
            Verdict.SUPPORTED: 2,
            Verdict.PARTIAL: 1,
            Verdict.UNSUPPORTED: 0,
        }
        best, decision = max(
            pairs, key=lambda pair: (priority[pair[0].verdict], pair[0].rerank_score)
        )
        verdict = decision.verdict
        flags = list(best.findings)
        valid = [e.id for e in evidence if e.cited and e.verdict == Verdict.SUPPORTED]
        if verdict == Verdict.CONTRADICTED and any(
            e.verdict == Verdict.SUPPORTED for e in evidence
        ):
            flags.append(Finding(code="conflict", message="候选原文之间存在冲突，请核对来源和版本"))
        for ref in claim.citations:
            if not any(e.id == ref for e in evidence):
                flags.append(Finding(code="unknown_citation", message=f"引用 [{ref}] 不存在"))
            elif ref not in valid:
                flags.append(Finding(code="wrong_citation", message=f"引用 [{ref}] 未完整支持断言"))
        # LLM 仅触发复核，不能独立改变标签或提高分数
        if any(
            a.method != "rules" and a.verdict != e.verdict for e in evidence for a in e.assessments
        ):
            flags.append(Finding(code="disagreement", message="模型意见与证据判定不一致，请复核"))
        suggestion = SUGGESTIONS[verdict]
        if verdict == Verdict.SUPPORTED and (not valid or len(valid) != len(claim.citations)):
            suggestion = f"建议核对并标注来源 [{best.id}]。"
        return Result(
            claim=claim,
            verdict=verdict,
            confidence=decision.confidence,
            evidence=evidence,
            best_evidence_id=best.id if verdict != Verdict.UNSUPPORTED else None,
            valid_citations=valid,
            findings=flags,
            suggestion=suggestion,
            needs_review=bool(flags) or verdict != Verdict.SUPPORTED or not valid,
        )
