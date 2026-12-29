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

import copy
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
    둘이 어긋나면 비우되, 답변 수가 같고 요약의 인용 수만 더 큰 경우에는 답변별 집계를 씁니다.
    """
    summary = analysis.get("summary") or {}
    detail = totals(_dedupe(analysis)) if analysis.get("prompts") else None
    has_summary = isinstance(summary.get("cited"), int) and isinstance(summary.get("answers"), int)

    if detail and detail.undetermined:
        if has_summary:
            return (summary["cited"], summary["answers"]), ""
        return None, f"답변 {detail.undetermined}건의 출처를 판정할 수 없습니다(잘린 출처)."
    if has_summary and detail and detail.answered:
        # 답변을 빠짐없이 읽었는데 요약의 인용 수만 더 크면, 요약이 사이트 주소별 인용 답변 수를 더한 값입니다
        # (주소가 둘인 고객사는 두 주소를 함께 인용한 답변이 두 번 잡힙니다). 답변 단위로 센 값이 맞습니다.
        if summary["answers"] == detail.answered and summary["cited"] > detail.cited:
            return (detail.cited, detail.answered), ""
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


def _share(brands: list[dict[str, Any]]) -> tuple[float, int] | None:
    """브랜드별 언급 수로 다시 센 (점유율, 순위). 언급 수를 모두 읽지 못했으면 None."""
    own = next((brand for brand in brands if brand.get("own")), None)
    if own is None or any(not isinstance(brand.get("count"), int) for brand in brands):
        return None
    total = sum(brand["count"] for brand in brands)
    if total <= 0:
        return None
    return (float(_one(Fraction(own["count"] * 100, total))),
            1 + sum(brand["count"] > own["count"] for brand in brands))


def _adjust(analysis: dict[str, Any], custom: dict[str, Any], notes: list[str], grouped: bool) -> dict[str, Any]:
    """고객사 설정을 한 분석에 적용한 사본. 원본(raw)은 바꾸지 않습니다.

    grouped 는 이 리포트가 경쟁 비교를 그룹으로 나눠 보는 달인지. 등록 전 측정의 소급 집계값은 그룹 계산에만 씁니다.
    """
    day = str(analysis.get("date"))
    excluded = [item for item in (custom.get("mixups") or {}).get("excluded", []) if item.get("date") == day]
    pinned = ((custom.get("competitor_groups") or {}).get("pinned_counts") or {}).get(day) or {} if grouped else {}
    analysis = copy.deepcopy(analysis)
    brands = analysis.get("competitors") or []
    stated = _share(brands)  # Soha 가 준 점유율·순위가 언급 수와 같은 기준인지 보려고, 빼기 전에 한 번 셉니다.
    removed = 0
    answered = sum(bool(answer.get("answered")) for prompt in analysis.get("prompts", []) for answer in prompt["answers"])
    for item in excluded:
        hit = next((answer for prompt in analysis.get("prompts", []) if prompt.get("text") == item.get("question")
                    for answer in prompt["answers"]
                    if answer.get("channel") == item.get("channel") and answer.get("mentioned")), None)
        where = f"{day} {item.get('channel')} ‘{item.get('question')}’ 답변"
        if hit is None:
            notes.append(f"Soha AI 혼입 제외: {where}을 찾지 못해 빼지 못했습니다. 설정(clients.json)을 확인하세요.")
            continue
        hit["mentioned"] = False
        for brand in brands:
            if brand.get("own") and isinstance(brand.get("count"), int):
                brand["count"] -= 1
        removed += 1
        notes.append(f"Soha AI 혼입 제외: {where}은 다른 곳과 섞인 답변으로 확인되어 브랜드 언급에서 뺐습니다"
                     "(인용 집계에는 포함).")
    if removed and analysis.get("sov") is not None:
        # 언급에서 뺀 답변은 점유율·순위에서도 뺍니다. Soha 값이 언급 수로 센 값과 같을 때만 다시 세고, 아니면 그대로 둡니다.
        after = _share(brands)
        if stated and after and stated[0] == float(_one(analysis["sov"])) and stated[1] == analysis.get("rank"):
            analysis["sov"], analysis["rank"] = after
        else:
            notes.append(f"Soha AI 브랜드 점유율: {day} 값은 혼입으로 뺀 답변 {removed}건이 든 Soha 값 그대로입니다"
                         "(브랜드별 언급 수로 다시 셀 수 없었습니다).")
    if pinned:
        by_name = {brand["name"]: brand for brand in brands}
        for name, count in pinned.items():
            by_name.setdefault(name, {"name": name, "own": False})["count"] = int(count)
        analysis["competitors"] = list(by_name.values())
        reason = str((custom.get("competitor_groups") or {}).get("pinned_reason") or "설정에 고정해 둔 값을 씁니다.")
        notes.append(f"Soha AI 경쟁 그룹: {day} 측정의 {', '.join(pinned)} 언급 수는 Soha 기록 대신 고정값을 썼습니다. {reason}")
    for brand in analysis.get("competitors") or []:
        if isinstance(brand.get("count"), int) and answered:
            brand["visibility"] = float(_one(Fraction(brand["count"] * 100, answered)))
    return analysis


#: 유형별 표에서 채널을 늘어놓는 순서
CHANNEL_ORDER = ("ChatGPT", "Claude", "Perplexity", "Gemini", "Google AI Overview", "Google AI Mode", "Naver AI 브리핑", "Naver AI 탭",
                 "네이버 AI 브리핑", "네이버 AI 탭")


def _retype(analysis: dict[str, Any], setting: dict[str, Any]) -> list[str]:
    """고객사가 정한 질문 유형으로 바꿉니다(_adjust 가 만든 사본에만). 돌려주는 값은 유형이 정해지지 않은 질문들."""
    known = {_squash(text): str(kind) for kind, texts in (setting.get("types") or {}).items() for text in texts}
    missing = []
    for prompt in analysis.get("prompts", []):
        kind = known.get(_squash(str(prompt.get("text", ""))))
        if kind is None:
            missing.append(str(prompt.get("text", "")))
        prompt["category"] = kind or tables.UNTYPED
    return missing


def _squash(text: str) -> str:
    return "".join(text.split())


def type_rates(previous: list[tuple[dict[str, Any], dict[str, Any]]], current: list[tuple[dict[str, Any], dict[str, Any]]],
               order: list[str]) -> list[list[str]]:
    """유형·채널별 인용률과 언급률. 한 줄: 유형, 채널, 질문 수, 답변 수, 인용 수, 인용률, 전월 인용률, 언급 수, 언급률, 전월 언급률.

    채널 "전체"는 그 유형의 모든 채널을 합친 줄입니다. 출처를 판정할 수 없는 답변이 섞인 칸은 인용 쪽을 비웁니다.
    """
    def count(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[tuple[str, str], dict[str, Any]]:
        cells: dict[tuple[str, str], dict[str, Any]] = {}
        for prompt, answer in pairs:
            if not answer.get("answered"):
                continue
            for channel in (tables.ALL_CHANNELS, str(answer.get("channel"))):
                cell = cells.setdefault((str(prompt.get("category")), channel),
                                        {"questions": set(), "answers": 0, "cited": 0, "mentioned": 0, "unknown": False})
                cell["questions"].add(str(prompt["id"]))
                cell["answers"] += 1
                cell["mentioned"] += bool(answer.get("mentioned"))
                if answer.get("own_citations") is None:
                    cell["unknown"] = True
                else:
                    cell["cited"] += bool(answer["own_citations"])
        return cells

    now, before = count(current), count(previous)
    kinds = [kind for kind in order if any(key[0] == kind for key in now)]
    kinds += sorted({key[0] for key in now} - set(kinds))
    seen = dict.fromkeys(str(answer.get("channel")) for _, answer in current if answer.get("answered"))
    channels = [tables.ALL_CHANNELS, *[name for name in CHANNEL_ORDER if name in seen], *[name for name in seen if name not in CHANNEL_ORDER]]
    rows = []
    for kind in kinds:
        for channel in channels:
            cell, old = now.get((kind, channel)), before.get((kind, channel))
            if not cell:
                continue
            cited = None if cell["unknown"] else cell["cited"]
            rows.append([
                kind, channel, str(len(cell["questions"])), str(cell["answers"]),
                "" if cited is None else str(cited), "" if cited is None else _fmt(rate(cited, cell["answers"])),
                _fmt(rate(old["cited"], old["answers"])) if old and not old["unknown"] else "",
                str(cell["mentioned"]), _fmt(rate(cell["mentioned"], cell["answers"])),
                _fmt(rate(old["mentioned"], old["answers"])) if old else "",
            ])
    return rows


def _group(analysis: dict[str, Any] | None, members: list[str]) -> tuple[int, int, int] | None:
    """한 분석에서 그룹의 (우리 언급 수, 그룹 언급 수 합, 우리 순위). 셀 수 없으면 None."""
    if not analysis:
        return None
    counts = {brand["name"]: brand.get("count") for brand in analysis.get("competitors") or []}
    own = next((brand["name"] for brand in analysis.get("competitors") or [] if brand.get("own")), "")
    if own not in members or any(not isinstance(counts.get(member), int) for member in members):
        return None
    total = sum(counts[member] for member in members)
    if total <= 0:
        return None
    return counts[own], total, 1 + sum(counts[member] > counts[own] for member in members)


def _groups(custom: dict[str, Any], period: str, previous: dict[str, Any] | None, current: dict[str, Any],
            notes: list[str]) -> list[tuple[str, list[str], tuple[int, int, int] | None, tuple[int, int, int]]]:
    """경쟁 비교를 그룹으로 나눠 보는 고객사만: [(그룹 이름, 구성, 전월 값, 당월 값)]. 아니면 빈 목록."""
    setting = custom.get("competitor_groups") or {}
    if not setting.get("groups") or period < str(setting.get("from") or ""):
        return []
    out = []
    for group in setting["groups"]:
        members = [str(member) for member in group["members"]]
        after = _group(current, members)
        if after is None:
            known = {brand["name"] for brand in current.get("competitors") or []}
            missing = [member for member in members if member not in known]
            notes.append(f"Soha AI 경쟁 그룹: ‘{group['name']}’을 계산하지 못해 Soha 전체 기준 값으로 냈습니다"
                         + (f"(Soha 비교 브랜드에 없음: {', '.join(missing)})." if missing
                            else "(브랜드별 언급 수를 읽지 못했습니다)."))
            return []
        before = _group(previous, members)
        if previous and before is None:
            notes.append(f"Soha AI 경쟁 그룹: ‘{group['name']}’의 전월 값을 계산하지 못해 전월 칸을 비웠습니다.")
        out.append((str(group["name"]), members, before, after))
    return out


def brand_table(previous: dict[str, Any] | None, current: dict[str, Any], domains: dict[str, list[str]],
                first_group: list[str]) -> list[list[str]]:
    """등록 브랜드마다 한 줄: [이름, 구분, 전월 언급 답변, 당월 언급 답변, 당월 언급률, 전월 인용 답변, 당월 인용 답변,
    당월 언급 채널 수, 전월 노출 질문, 당월 노출 질문, 질문 수]. 세지 못한 칸은 비웁니다(0 과 다릅니다).

    언급 답변 수는 이미 보정한 값(혼입 제외·등록 전 소급값)을 쓰고, 인용 답변은 그 브랜드 홈페이지가 출처로 쓰인 답변입니다.
    """
    def cited_by(answer: dict[str, Any], hosts: list[str]) -> bool:
        return any(host == mine or host.endswith("." + mine) for host in answer.get("domains") or [] for mine in hosts)

    def measure(analysis: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        if not analysis:
            return {}
        pairs = [(prompt, answer) for prompt, answer in _dedupe(analysis) if answer.get("answered")]
        readable = bool(pairs) and all(answer.get("domains") is not None for _, answer in pairs)
        named = all("brands" in answer for _, answer in pairs)
        out = {}
        for brand in analysis.get("competitors") or []:
            name, own, hosts = str(brand["name"]), bool(brand.get("own")), domains.get(str(brand["name"])) or []
            said = [(prompt, answer) for prompt, answer in pairs
                    if (answer.get("mentioned") if own else name in (answer.get("brands") or []))]
            cited = [(prompt, answer) for prompt, answer in pairs
                     if (bool(answer.get("own_citations")) if own else cited_by(answer, hosts))]
            # 답변에서 센 언급 수가 보정한 언급 수와 다르면(등록 전 소급값) 채널 수와 노출 질문은 알 수 없습니다.
            counted = named and isinstance(brand.get("count"), int) and len(said) == brand["count"]
            known = own or (readable and bool(hosts))
            out[name] = {
                "own": own, "count": brand.get("count"), "answers": len(pairs),
                "cited": len(cited) if known else None,
                "channels": len({answer["channel"] for _, answer in said}) if counted else None,
                "covered": len({prompt["id"] for prompt, _ in [*said, *cited]}) if counted and known else None,
                "questions": len({prompt["id"] for prompt, _ in pairs}),
            }
        return out

    now, before = measure(current), measure(previous)
    rows = []
    for name, item in sorted(now.items(), key=lambda pair: (-(pair[1]["count"] or 0), not pair[1]["own"], pair[0])):
        if not isinstance(item["count"], int) or not item["answers"]:
            continue
        old = before.get(name) or {}
        kind = "자사" if item["own"] else "기존" if name in first_group else "신규" if first_group else ""
        cells = [name, kind, old.get("count"), item["count"], _fmt(rate(item["count"], item["answers"])),
                 old.get("cited"), item["cited"], item["channels"], old.get("covered"), item["covered"], item["questions"]]
        rows.append(["" if cell is None else str(cell) for cell in cells])
    return rows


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
    custom: dict[str, Any] | None = None,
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

    # 고객사별 설정(clients.json): 확인된 혼입 답변 제외, 등록 전 측정의 소급 집계값.
    custom = custom or {}
    setting = custom.get("competitor_groups") or {}
    grouped = bool(setting.get("groups")) and period >= str(setting.get("from") or "")
    current = _adjust(current, custom, result.warnings, grouped)
    previous = _adjust(previous, custom, result.warnings, grouped) if previous else None
    # 질문 유형을 고객사가 정한 분류로 봅니다(Soha AI 의 카테고리 대신).
    typed = custom.get("question_types") or {}
    typed = typed if typed.get("types") and period >= str(typed.get("from") or "") else {}
    if typed:
        missing = _retype(current, typed)
        if previous:
            _retype(previous, typed)
        if missing:
            result.warnings.append(
                f"Soha AI 질문 유형: 질문 {len(missing)}개가 아직 분류되지 않아 ‘{tables.UNTYPED}’로 넣었습니다"
                f"(‘{missing[0]}’{' 외' if len(missing) > 1 else ''}). 유형을 정해 설정(clients.json)에 추가해 주세요.")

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
    groups = _groups(custom, period, previous, current, result.warnings)
    for name, _, before, after in groups:
        metrics.append([f"브랜드 점유율 · {name}", _fmt(rate(before[0], before[1])) if before else "",
                        _fmt(rate(after[0], after[1])), f"그룹 언급 {after[1]}회 중 {after[0]}회"])
    if not groups and current.get("sov") is not None:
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
    for name, members, before, after in groups:
        metrics.append([f"브랜드 순위 · {name}", str(before[2]) if before else "", str(after[2]),
                        f"{len(members)}곳 중"])
    if not groups and current.get("rank") is not None:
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

    if typed:
        result.data["typeRates"] = tables.serialize(type_rates(prev_pairs, cur_pairs, list(typed["types"])))

    competitors = []
    prev_comp = {c["name"]: c.get("visibility") for c in (previous or {}).get("competitors", [])}
    ordered = sorted(current.get("competitors", []), key=lambda c: (not c.get("own"), -(c.get("visibility") or 0)))
    if groups:  # 그룹에 든 곳만 그립니다.
        grouped = {member for _, members, _, _ in groups for member in members}
        ordered = [item for item in ordered if item["name"] in grouped]
    for item in ordered:
        if prev_comp.get(item["name"]) is None or item.get("visibility") is None:
            continue
        competitors.append([item["name"], _fmt(prev_comp[item["name"]]), _fmt(item["visibility"])])
    if competitors and not ordered[0].get("own"):
        result.warnings.append("Soha 경쟁사 비교: 고객사 행을 찾지 못해 비교 그래프를 뺐습니다.")
        competitors = []
    # 그룹으로 나눠 보는 고객사는 그룹에 든 곳만 쓰고, 전월 값이 없으면 위에서 따로 알립니다.
    if not groups and set(prev_comp) and {c["name"] for c in current.get("competitors", [])} != set(prev_comp):
        result.warnings.append("Soha 경쟁사 비교: 전월과 당월의 비교 브랜드 목록이 다릅니다.")

    result.data["metrics"] = tables.serialize(metrics)
    result.data["prompts"] = tables.serialize(prompts)
    result.data["competitors"] = tables.serialize(competitors)
    if groups and competitors:
        result.data["competitorGroups"] = tables.serialize([[name, "|".join(members)] for name, members, _, _ in groups])
        result.data["competitorNote"] = str((custom.get("competitor_groups") or {}).get("note") or "")
    brands = brand_table(previous, current, (custom.get("_brand_domains") or {}),
                         [str(member) for member in (setting.get("groups") or [{}])[0].get("members", [])] if grouped else [])
    if any(row[6] for row in brands):  # 브랜드별 홈페이지 인용을 읽은 원본일 때만
        result.data["brandTable"] = tables.serialize(brands)
    stats = current.get("stats") or {}
    if isinstance(stats.get("geoRank"), int):
        old = (previous or {}).get("stats") or {}
        result.data["sourceRank"] = tables.serialize([[old.get("geoRank", ""), stats["geoRank"],
                                                       old.get("uniqueSourceDomains", ""), stats.get("uniqueSourceDomains", "")]])
    result.data["sohaSource"] = tables.serialize([[
        str(previous.get("date")) if previous else "", str(current.get("date")),
        str(current.get("site_id") or ""), _bare(str(current.get("domain") or "")),
        str(previous.get("basis") or "") if previous else "", str(current.get("basis") or ""),
    ]])
    return result
