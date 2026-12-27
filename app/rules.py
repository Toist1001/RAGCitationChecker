import re
from difflib import SequenceMatcher

from .evidence_matcher import clean, relevance
from .models import Finding, Verdict

DATE = re.compile(
    r"\d{4}(?:年(?:\d{1,2}月(?:\d{1,2}[日号])?)?|[-/]\d{1,2}[-/]\d{1,2})|\d{1,2}月\d{1,2}[日号]"
)
NUMBER = re.compile(
    r"(?<![a-zA-Z])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[%％]|万元|亿元|万|亿|元|天|人|次|个|家|年|岁|小时|分钟|GB|MB|km)?"
)
ABSOLUTE = re.compile(
    r"一定|必须|全部|永远|所有|任何|绝对|从不|始终|一律|百分之百|100%|\b(?:always|never|must|all|every)\b",
    re.I,
)
NEGATIVE = re.compile(
    r"不(?:能|会|可|再|允许|支持|提供|是|含|包括|接受|开放|需要|免费)|禁止|尚未|没有|未曾|\b(?:not|never|cannot)\b",
    re.I,
)
PERSON = re.compile(
    r"(?:负责人|创始人|作者|董事长|首席执行官|主编|经理)(?:是|为|：|:)?\s*([\u4e00-\u9fff]{2,4}|[A-Z][a-z]+(?: [A-Z][a-z]+)?)"
)
TERM = re.compile(
    r"《([^》]+)》|“([^”]+)”|「([^」]+)」|([A-Za-z][A-Za-z0-9_-]{1,})|([\u4e00-\u9fff]{1,6}(?:公司|大学|计划|平台|项目|基金会))"
)


def surface(text):
    return re.sub(r"[\s，。！？、；,;!?]", "", text.lower()).rstrip(".")


def identifiers(text):
    for match in TERM.finditer(text):
        value = next(v for v in match.groups() if v)
        if not value.isascii() or value.isupper() or re.search(r"[A-Z].*[A-Z]|\d", value):
            yield value


def values(text):
    dates = DATE.findall(text)
    numbers = NUMBER.findall(DATE.sub("", text))
    return {
        "date": dates,
        "number": numbers,
        "person": PERSON.findall(text),
        "term": list(identifiers(text)),
    }


def different_slot(text, quote, value, alternative):
    # 仅在相同属性位置有不同值时判为矛盾
    left, _, right = surface(text).partition(surface(value))
    other_left, _, other_right = surface(quote).partition(surface(alternative))
    suffix = 0
    for i in range(1, min(len(left), len(other_left)) + 1):
        if left[-i] != other_left[-i]:
            break
        suffix = i
    prefix = 0
    for a, b in zip(right, other_right, strict=False):
        if a != b:
            break
        prefix += 1
    return suffix + prefix >= 3 and (suffix >= 2 or not left) and (prefix >= 1 or not right)


def check(text: str, quote: str):
    a, b = surface(text), surface(quote)
    original, source = values(text), values(quote)
    flags = []
    strong_conflict = False
    related = SequenceMatcher(None, a, b).ratio() >= 0.5 or relevance(text, quote) >= 0.4
    names = {"number": "数值", "date": "日期", "person": "人名", "term": "专有名词"}
    for key, entries in original.items():
        for value in dict.fromkeys(entries):
            if value in source[key] or (key in {"person", "term"} and value in quote):
                continue
            alternatives = source[key]
            msg = f"{names[key]}「{value}」未在原文匹配"
            if alternatives:
                msg += "，原文中有「" + "、".join(alternatives[:4]) + "」"
            flags.append(Finding(code=key, message=msg))
            if (
                key != "term"
                and related
                and any(different_slot(text, quote, value, other) for other in alternatives)
            ):
                strong_conflict = True
    absolute = [w for w in ABSOLUTE.findall(text) if w.lower() not in b]
    if absolute:
        flags.append(
            Finding(code="absolute", message="原文未使用绝对表述「" + "、".join(absolute) + "」")
        )
    elif ABSOLUTE.search(text):
        flags.append(Finding(code="absolute", message="原文也含绝对化表述，请核对适用条件"))
    stripped_a, stripped_b = (
        clean(re.sub(r"尚未|没有|不|未|\bnot\b", "", t, flags=re.I)) for t in (text, quote)
    )
    if (
        bool(NEGATIVE.search(text)) != bool(NEGATIVE.search(quote))
        and stripped_a
        and stripped_a in stripped_b
    ):
        flags.append(Finding(code="negation", message="原文与断言的肯定、否定方向相反"))
        strong_conflict = True
    if strong_conflict and not any(f.code == "term" for f in flags):
        return Verdict.CONTRADICTED, 0.92, flags, "同一属性的取值或肯定、否定方向冲突"
    if any(f.code in ("number", "date", "person", "term") for f in flags):
        return Verdict.UNSUPPORTED, 0.72, flags, "关键事实缺少直接依据"
    if (
        a
        and a in b
        and re.search(r"仅|限于|部分|只有|如果|前提|条件|可能|有时|试点|特定", b.split(a, 1)[0])
    ):
        flags.append(Finding(code="scope", message="断言省略了原文中的适用范围或条件"))
        return Verdict.PARTIAL, 0.75, flags, "需要补充原文限定条件"
    if (
        a
        and (a in b or a == b.replace("一定", ""))
        and not absolute
        and bool(NEGATIVE.search(text)) == bool(NEGATIVE.search(quote))
    ):
        return Verdict.SUPPORTED, 0.98, flags, "原文包含完整断言"
    reduced = ABSOLUTE.sub("", text)
    if (absolute and (relevance(reduced, quote) >= 0.38 or related)) or (
        len(b) >= 5 and b in a and len(b) >= 0.45 * len(a)
    ):
        return Verdict.PARTIAL, 0.78, flags, "可定位部分内容，范围或限定条件缺乏支持"
    return Verdict.UNSUPPORTED, 0.65, flags, "未找到完整的直接依据"
