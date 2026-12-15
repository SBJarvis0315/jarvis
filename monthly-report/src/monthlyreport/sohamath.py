"""Soha 원본 집계 → 리포트 수치.

수집(소하 화면·MCP 응답 읽기)은 이 모듈 밖에서 하고, 여기에는 정규화한 원본만 들어옵니다.
한 달치 원본(`analysis`)의 모양:

    {
      "analysis_id": "…", "date": "2026-11-30", "site_id": "…", "domain": "shesmedi.co.kr",
      "filters": "전체 프롬프트",                       # 필터가 남아 있으면 그 이름
      "summary": {"answers": 512, "cited": 94, "mentioned": 49},   # 전체 요약에 있을 때만
      "sov": 52.1, "rank": 1,
      "competitors": [{"name": "…", "visibility": 9.6, "own": true}, …],
      "prompts": [
        {"id": "p1", "text": "질문 원문", "category": "추천",
         "answers": [{"channel": "Gemini", "answered": true, "mentioned": true,
                      "own_citations": ["https://…"]}, …]}
      ]
    }

`own_citations` 가 None 이면 '판정 불가'(잘린 출처 등)입니다. 미인용 0건으로 세지 않습니다.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from fractions import Fraction
from typing import Any

from . import tables


class SohaError(ValueError):
    """이 소스를 보류해야 하는 불일치. 메시지가 그대로 내부 경고가 됩니다."""


def rate(numerator: int, denominator: int) -> float | None:
    """분모가 0이면 미측정(None), 양수 분모에서 0건이면 0.0 입니다."""
    if denominator <= 0:
        return None
    return _one(Fraction(numerator * 100, denominator))


def _one(value: Fraction | float | int) -> float:
    """소수 첫째 자리까지, 원래 값에서 한 번만 반올림합니다(25/848 → 2.9, 198/848 → 23.3)."""
    exact = value if isinstance(value, Fraction) else Fraction(str(value))
    tenths = exact * 10
    whole = tenths.numerator // tenths.denominator
    if tenths - whole >= Fraction(1, 2):
        whole += 1
    return whole / 10


def delta_pp(previous: tuple[int, int], current: tuple[int, int]) -> float | None:
    """증감은 원시 비율로 계산한 뒤 반올림합니다(60/510 → 94/512 는 +6.59%p)."""
    if previous[1] <= 0 or current[1] <= 0:
        return None
    return round((current[0] / current[1] - previous[0] / previous[1]) * 100, 2)


BASIS_HELP = "다른 날짜가 맞다면 요청 메모에 ‘소하 {label} 기준일 M/D’처럼 적고 ‘다시 생성’해 주세요."


def basis_note(analysis: dict[str, Any], period: str, label: str) -> str:
    """월말 값으로 말일이 아닌 분석을 썼을 때 사람이 확인할 문장. 말일 분석이면 빈 문자열."""
    start, end = tables.month_range(period)
    observed = date.fromisoformat(str(analysis["date"]))
    month = start.month
    day = f"{observed.month}월 {observed.day}일"
    if analysis.get("basis") == "manual":
        return f"Soha AI {label} 기준일: 요청 메모에 따라 {day} 분석을 {month}월 말 값으로 썼습니다."
    if observed == end:
        return ""
    if observed > end:
        return (f"Soha AI {label} 기준일: {month}월 말일({end.day}일) 분석이 없어 익월 1일({day}) 분석을 "
                f"{month}월 말 값으로 썼습니다. " + BASIS_HELP.format(label=label))
    return (f"Soha AI {label} 기준일: {month}월 말일과 익월 1일 분석이 모두 없어 그 달의 마지막 분석({day})을 썼습니다. "
            + BASIS_HELP.format(label=label))


@dataclass
class AnswerTotals:
    answered: int = 0
    mentioned: int = 0
    cited: int = 0
    exposed: int = 0  # 언급 또는 인용. 같은 답변을 두 번 세지 않습니다.
    undetermined: int = 0


def _dedupe(analysis: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """(분석 ID, 질문 ID, 채널)로 중복 답변을 걷어냅니다."""
    seen: set[tuple[str, str, str]] = set()
    out = []
    for prompt in analysis.get("prompts", []):
        for answer in prompt.get("answers", []):
            key = (str(analysis.get("analysis_id")), str(prompt.get("id")), str(answer.get("channel")))
            if key in seen:
                continue
            seen.add(key)
            out.append((prompt, answer))
    return out


def totals(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> AnswerTotals:
    total = AnswerTotals()
    for _, answer in pairs:
        if not answer.get("answered"):
            continue  # 미응답은 분모에서 뺍니다.
        total.answered += 1
        citations = answer.get("own_citations")
        mentioned = bool(answer.get("mentioned"))
        if citations is None:
            total.undetermined += 1
        cited = bool(citations)  # 자사 URL 이 여러 개여도 한 답변은 한 번.
        total.mentioned += mentioned
        total.cited += cited
        total.exposed += mentioned or cited
    return total


def check_analysis(analysis: dict[str, Any], *, period: str, domain: str, site_id: str = "") -> None:
    """요청한 달·고객사의 분석이 맞는지 대조합니다. 아니면 폐기합니다."""
    start, end = tables.month_range(period)
    try:
        observed = date.fromisoformat(str(analysis.get("date", "")))
    except ValueError as exc:
        raise SohaError(f"분석일을 읽을 수 없습니다: {analysis.get('date')!r}") from exc
    # 말일 분석이 없으면 익월 1일 분석을 월말 값으로 씁니다. 요청 메모가 정한 기준일은 앞뒤 한 달 안에서 받습니다.
    allowed = (start, end + timedelta(days=1))
    if analysis.get("basis") == "manual":
        allowed = (start - timedelta(days=31), end + timedelta(days=31))
    if not allowed[0] <= observed <= allowed[1]:
        raise SohaError(
            f"{period} 분석을 요청했는데 {observed.isoformat()} 결과가 돌아왔습니다. "
            "최신값이나 다른 달의 분석은 사용하지 않습니다."
        )
    got = _bare(str(analysis.get("domain", "")))
    if not got or got != _bare(domain):
        raise SohaError(f"소하 사이트 도메인({got or '없음'})이 고객사 도메인({_bare(domain)})과 다릅니다.")
    if site_id and str(analysis.get("site_id", "")) != site_id:
        raise SohaError("저장된 소하 사이트 ID와 응답의 사이트 ID가 다릅니다.")
    filters = str(analysis.get("filters") or "").strip()
    if filters and filters not in ("전체", "전체 프롬프트", "all"):
        raise SohaError(f"필터({filters})가 남아 있습니다. 전체 프롬프트 기준으로 다시 조회하세요.")


def _bare(domain: str) -> str:
    return tables.bare_domain(domain)


@dataclass
class SohaResult:
    data: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def citation_counts(analysis: dict[str, Any]) -> tuple[tuple[int, int] | None, str]:
    """인용 답변 수와 실제 답변 수. (분자, 분모) 또는 None 과 사유.

    우선순위: 전체 요약 → 답변별 출처. 분자·분모를 비율에서 역산하지 않습니다.
    """
    summary = analysis.get("summary") or {}
    detail = totals(_dedupe(analysis)) if analysis.get("prompts") else None
    has_summary = isinstance(summary.get("cited"), int) and isinstance(summary.get("answers"), int)

    if detail and detail.undetermined:
        if has_summary:
            return (summary["cited"], summary["answers"]), ""
        return None, f"답변 {detail.undetermined}건의 출처를 판정할 수 없습니다(잘린 출처)."
    if has_summary and detail and detail.answered:
        if (summary["cited"], summary["answers"]) != (detail.cited, detail.answered):
            return None, (
                f"전체 요약({summary['cited']}/{summary['answers']})과 답변별 집계"
                f"({detail.cited}/{detail.answered})가 다릅니다. 날짜·필터·누락 페이지를 확인하세요."
            )
    if has_summary:
        return (summary["cited"], summary["answers"]), ""
    if detail and detail.answered:
        return (detail.cited, detail.answered), ""
    return None, "인용 답변 수와 실제 답변 수를 읽지 못했습니다."


def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    text = f"{_one(value):.1f}".rstrip("0").rstrip(".")
    return text or "0"


def compute(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    *,
    period: str,
    domain: str,
    site_id: str = "",
) -> SohaResult:
    """두 분석(전월·당월) → metrics·prompts·channels·categories·competitors 와 내부 경고.

    전월이 없거나 폐기되면 당월 수치는 남기고 전월 칸만 비웁니다.
    """
    result = SohaResult()
    check_analysis(current, period=period, domain=domain, site_id=site_id)
    if previous is not None:
        try:
            check_analysis(previous, period=tables.shift(period, -1), domain=domain, site_id=site_id)
        except SohaError as exc:
            result.warnings.append(f"Soha 전월 분석: {exc} 전월 칸을 비웠습니다.")
            previous = None
    if previous is not None and str(previous.get("date")) >= str(current.get("date")):
        result.warnings.append("Soha 전월 분석: 전월 기준일이 당월 기준일보다 앞서지 않아 전월 칸을 비웠습니다.")
        previous = None
    for analysis, month, label in ((previous, tables.shift(period, -1), "전월"), (current, period, "당월")):
        note = basis_note(analysis, month, label) if analysis else ""
        if note:
            result.warnings.append(note)

    cur_pairs = _dedupe(current)
    prev_pairs = _dedupe(previous) if previous else []
    cur, prev = totals(cur_pairs), totals(prev_pairs)

    metrics: list[list[str]] = []

    # 질문 커버리지율 — 한 질문이 여러 채널에 노출돼도 한 번.
    def coverage(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> tuple[int, int]:
        measured: dict[str, bool] = {}
        for prompt, answer in pairs:
            if not answer.get("answered"):
                continue
            exposed = bool(answer.get("mentioned")) or bool(answer.get("own_citations"))
            measured[str(prompt["id"])] = measured.get(str(prompt["id"]), False) or exposed
        return sum(measured.values()), len(measured)

    cur_cov, prev_cov = coverage(cur_pairs), coverage(prev_pairs)
    if cur_cov[1]:
        metrics.append([
            "질문 커버리지율", _fmt(rate(*prev_cov)), _fmt(rate(*cur_cov)),
            f"{cur_cov[1]}개 질문 중 {cur_cov[0]}개에서 노출",
        ])
    if current.get("sov") is not None:
        metrics.append(["브랜드 점유율", _fmt((previous or {}).get("sov")), _fmt(current["sov"]), ""])
    if cur.answered:
        metrics.append([
            "브랜드 언급률", _fmt(rate(prev.mentioned, prev.answered)), _fmt(rate(cur.mentioned, cur.answered)),
            f"{cur.answered}개 AI 답변 중 {cur.mentioned}개에서 언급",
        ])

    cur_counts, cur_reason = citation_counts(current)
    prev_counts, prev_reason = citation_counts(previous) if previous else (None, "")
    if cur_counts and cur_counts[1] > 0:
        prev_rate = rate(*prev_counts) if prev_counts else None
        metrics.append([
            tables.CITATION_KPI, _fmt(prev_rate), _fmt(rate(*cur_counts)),
            f"{cur_counts[1]}개 AI 답변 중 {cur_counts[0]}개에서 인용",
        ])
        if previous and not prev_counts:
            result.warnings.append(f"Soha 전월 인용률: {prev_reason} 증감을 생략했습니다.")
    else:
        reason = cur_reason or "실제 답변 수가 0이라 미측정입니다."
        result.warnings.append(
            f"{tables.CITATION_KPI}: {current.get('date')} 분석(ID {current.get('analysis_id')}), "
            f"전체 프롬프트 기준 조회. {reason}"
        )
    if current.get("rank") is not None:
        metrics.append(["브랜드 순위", _fmt((previous or {}).get("rank")), _fmt(current["rank"]), ""])

    # 질문별 비교 — 질문 ID 가 같아야 같은 질문입니다.
    prev_by_id: dict[str, bool] = {}
    prev_text: dict[str, str] = {}
    for prompt, answer in prev_pairs:
        if answer.get("answered"):
            key = str(prompt["id"])
            exposed = bool(answer.get("mentioned")) or bool(answer.get("own_citations"))
            prev_by_id[key] = prev_by_id.get(key, False) or exposed
            prev_text[key] = str(prompt.get("text", ""))
    prompts: list[list[str]] = []
    held = 0
    cur_by_id: dict[str, tuple[dict[str, Any], bool]] = {}
    for prompt, answer in cur_pairs:
        if not answer.get("answered"):
            continue
        key = str(prompt["id"])
        exposed = bool(answer.get("mentioned")) or bool(answer.get("own_citations"))
        cur_by_id[key] = (prompt, cur_by_id.get(key, (prompt, False))[1] or exposed)
    known_texts = set(prev_text.values())
    for key, (prompt, exposed) in cur_by_id.items():
        text = str(prompt.get("text", ""))
        if key in prev_by_id:
            before = "1" if prev_by_id[key] else "0"
        else:
            before = ""  # 전월 미측정 — 신규 판정에서 제외됩니다.
            if text in known_texts:
                held += 1  # 같은 문구인데 ID 가 다름: 동일성을 확인할 수 없어 보류.
        prompts.append([text, str(prompt.get("category") or "기타"), before, "1" if exposed else "0"])
    if held:
        result.warnings.append(f"Soha 질문 {held}개는 ID가 바뀌어 전월과 같은 질문인지 확인하지 못해 신규 판정에서 뺐습니다.")

    def by(key: str, pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, tuple[int, int]]:
        grouped: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for prompt, answer in pairs:
            if not answer.get("answered"):
                continue
            name = str(answer.get("channel")) if key == "channel" else str(prompt.get("category") or "기타")
            grouped[name][1] += 1
            grouped[name][0] += bool(answer.get("mentioned")) or bool(answer.get("own_citations"))
        return {name: (a, b) for name, (a, b) in grouped.items()}

    for field_name, key in (("channels", "channel"), ("categories", "category")):
        cur_groups, prev_groups = by(key, cur_pairs), by(key, prev_pairs)
        rows = []
        for name, counts in sorted(cur_groups.items(), key=lambda item: -(rate(*item[1]) or 0)):
            before = rate(*prev_groups[name]) if name in prev_groups else None
            if before is None:
                continue  # 두 시점이 모두 있어야 비교 그래프에 넣습니다.
            rows.append([name, _fmt(before), _fmt(rate(*counts))])
        result.data[field_name] = tables.serialize(rows)

    competitors = []
    prev_comp = {c["name"]: c.get("visibility") for c in (previous or {}).get("competitors", [])}
    ordered = sorted(current.get("competitors", []), key=lambda c: (not c.get("own"), -(c.get("visibility") or 0)))
    for item in ordered:
        if prev_comp.get(item["name"]) is None or item.get("visibility") is None:
            continue
        competitors.append([item["name"], _fmt(prev_comp[item["name"]]), _fmt(item["visibility"])])
    if competitors and not ordered[0].get("own"):
        result.warnings.append("Soha 경쟁사 비교: 고객사 행을 찾지 못해 비교 그래프를 뺐습니다.")
        competitors = []
    if set(prev_comp) and {c["name"] for c in current.get("competitors", [])} != set(prev_comp):
        result.warnings.append("Soha 경쟁사 비교: 전월과 당월의 비교 브랜드 목록이 다릅니다.")

    result.data["metrics"] = tables.serialize(metrics)
    result.data["prompts"] = tables.serialize(prompts)
    result.data["competitors"] = tables.serialize(competitors)
    result.data["sohaSource"] = tables.serialize([[
        str(previous.get("date")) if previous else "", str(current.get("date")),
        str(current.get("site_id") or ""), _bare(str(current.get("domain") or "")),
        str(previous.get("basis") or "") if previous else "", str(current.get("basis") or ""),
    ]])
    return result
