import re

from .models import Claim

ID = r"[a-zA-Z0-9_.:\-]{1,64}"
CITE = re.compile(rf"\[({ID}(?:\s*[,，]\s*{ID})*)\]")
BOUNDARY = re.compile(r"(?<=[。！？!?；;\n])|(?<=\.)\s+(?=[A-Z0-9])")
CLAUSE = re.compile(
    r"(?:[，,]\s*)?(?:并且|而且|同时|此外|但(?:是)?|并(?=提供|支持|允许|要求|拥有|包含|可|于|在|发布|获得))"
    r"|[，,]\s*(?=(?:[\u4e00-\u9fffA-Za-z]{1,14})(?:为|是|有|于|支持|提供|需要|包括|达到|超过|必须|可以|不))"
    r"|(?:,\s*|\s+)(?:and|but)\s+(?=(?:\w+\s+){0,3}(?:is|are|has|have|was|were|can|supports?|offers?)\b)",
    re.I,
)


def extract_claims(answer: str) -> list[Claim]:
    # 将句号后紧跟的引用归入前一句
    answer = re.sub(r"([。.!！？?])([ \t]*(?:\[[^\]\n]+\][ \t]*)+)", r"\2\1", answer)
    claims = []
    for sentence in BOUNDARY.split(answer.strip()):
        sentence = re.sub(r"^\s*(?:[-*•](?!\d)|\d+[.、)](?!\d))\s*", "", sentence).strip()
        sentence = sentence.rstrip("。！？!?；;.")
        if not sentence:
            continue
        pieces = CLAUSE.split(sentence)
        groups = [
            list(
                dict.fromkeys(
                    i for group in CITE.findall(part) for i in re.split(r"\s*[,，]\s*", group)
                )
            )
            for part in pieces
        ]
        # 只有句末有标注时，让并列断言共享这组引用
        shared = groups[-1] if not any(groups[:-1]) else []
        subject = ""
        for part, refs in zip(pieces, groups, strict=True):
            text = CITE.sub("", part).strip(" \n\t，,。；;")
            if not text or not re.search(r"\w", text):
                continue
            if subject and re.match(
                r"^(支持|提供|允许|拥有|包含|要求|可|发布|获得|于|在|offers?\b|supports?\b|has\b|is\b)",
                text,
                re.I,
            ):
                text = subject + text
            match = re.match(
                r"^(.{1,30}?)(?:支持|提供|允许|拥有|包含|要求|发布|获得|于|在|offers?\b|supports?\b|has\b|is\b)",
                text,
                re.I,
            )
            if match:
                subject = match[1]
            claims.append(Claim(id=f"c{len(claims) + 1}", text=text, citations=refs or shared))
    if not claims or len(claims) > 60:
        raise ValueError("答案须包含 1 至 60 条可识别的断言")
    return claims
