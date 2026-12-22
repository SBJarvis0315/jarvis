"""분기 리뷰 계산 — quarter_source 가 저장한 원본만 읽어 슬라이드에 쓸 수치를 만듭니다.

수치는 모두 여기서 원본으로부터 계산합니다. 문안(prose.json)은 사람이 쓰거나 고치며, 이 모듈은 문안을 만들지 않습니다.
읽지 못한 값은 0으로 채우지 않고 None 으로 둡니다.
"""

from __future__ import annotations

import csv
import json
import re
import urllib.parse
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from . import quarter_source

csv.field_size_limit(1 << 30)

CHANNELS = ["ChatGPT", "Claude", "Perplexity", "Gemini", "Google AI Overview", "Google AI Mode", "Naver AI 브리핑", "Naver AI 탭"]
KINDS = ["추천 목록", "본문 참고", "출처 표기", "확인 필요"]
KIND_NOTE = {
    "추천 목록": "병원을 묻는 질문에 답변 본문이 병원 이름을 후보로 든 경우(여러 병원을 함께 나열하거나 예시로 든 경우 포함)",
    "본문 참고": "정보형 답변 본문이 병원 이름과 자료를 근거로 소개",
    "출처 표기": "답변 옆 출처 칩·링크·영상 카드 이름으로만 병원 이름이 표시",
    "확인 필요": "병원 이름을 본문에서 확인하지 못했거나 다른 병원 정보가 섞여 있어 따로 둔 답변",
}


def _read_json(folder: Path, name: str) -> Any:
    path = folder / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _rows(folder: Path, day: str) -> list[dict[str, str]]:
    path = folder / "soha-csv" / f"{day}.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _true(value: str) -> bool:
    return value.strip().lower() == "true"


def _own_urls(rows: list[dict[str, str]], domain: str) -> set[str]:
    out = set()
    for row in rows:
        for url in row.get("인용 출처", "").split(" | "):
            host = urllib.parse.urlsplit(url.strip()).hostname or ""
            if host.removeprefix("www.") == domain or host.endswith("." + domain):
                out.add(_norm_url(url))
    return out


def _norm_url(url: str) -> str:
    """같은 글을 하나로 묶는 주소 표기. 인코딩, www, http/https, 끝의 '/', # 뒤는 무시하고 ? 뒤(게시판 글 번호)는 남깁니다."""
    text = urllib.parse.unquote(url.strip()).split("#")[0].rstrip("/")
    return re.sub(r"^https?://(www\.)?", "https://", text)


NAME_LINK = 14  # 링크 글자가 병원 이름에 이 정도만 더 붙은 길이면(지역, 예약 등) 이름에 링크를 건 것으로 봅니다
PAGE_WORDS = ("블로그", "칼럼", "건강", "안내", "자료", "홈페이지")  # 이런 말이 붙은 링크는 병원이 아니라 병원 글을 가리킵니다


def mention_kind(text: str, brand: str) -> tuple[str, list[str]]:
    """브랜드가 답변 어디에 나왔는지. body: 본문 글자, name: 이름에 건 링크뿐, source: 글 제목 링크·출처 칩·영상 카드뿐."""
    kinds = []
    for match in re.finditer(re.escape(brand), text):
        start, end = match.start(), match.end()
        before, after = text[max(0, start - 3) : start], text[end : end + 8]
        opened = re.search(r"\[([^\[\]\n]{0,120})$", text[max(0, start - 120) : start])
        closed = re.match(r"([^\]\n]{0,40})\]\(", text[end : end + 60])
        if "\u2060" in before or re.match(r"\s*(\+\d+)?\[\[", after) or 'data-text="' in text[max(0, start - 12) : start]:
            kinds.append("chip")
        elif opened and closed:
            # [참포도나무병원](주소) 는 답변이 병원을 직접 부른 것이고, [글 제목 - 참포도나무병원](주소) 는 출처 글의 제목입니다.
            extra = opened[1] + closed[1]
            kinds.append("name_link" if len(extra) <= NAME_LINK and not any(word in extra for word in PAGE_WORDS) else "link")
        elif re.match(r"[^\n]{0,80}조회수", text[end : end + 90]):
            kinds.append("video")  # 답변에 붙은 영상 카드의 제목
        else:
            kinds.append("body")
    if not kinds:
        return "none", kinds
    return ("body" if "body" in kinds else "name" if "name_link" in kinds else "source"), kinds


def judgment_key(day: str, channel: str, prompt_id: str) -> str:
    return f"{day}|{channel}|{prompt_id}"


def classify_mentions(
    rows: list[dict[str, str]],
    brand: str,
    mix_text: str = "",
    mix_sources: str = "",
    judged: dict[str, str] | None = None,
    day: str = "",
    domain: str = "",
) -> list[dict[str, Any]]:
    """병원명이 언급된 응답의 유형.

    규칙으로 먼저 나누고, 추천 질문 가운데 규칙만으로 정하기 어려운 응답(이름에 링크만 걸린 응답, 다른 병원 정보가
    섞였을 수 있는 응답)은 needs_read 로 표시합니다. 그 응답은 원문을 읽고 judgments.json 에 적은 유형이 우선합니다.
    """
    out = []
    for row in rows:
        if not _true(row.get("언급 여부", "")):
            continue
        text = row.get("응답 텍스트", "")
        where, hits = mention_kind(text, brand)
        if where == "none" and domain and domain in text:
            where = "source"  # 이름 대신 홈페이지 주소가 출처 칩·링크로 보인 응답
        flat = re.sub(r"\s+", "", text)
        mix = bool(mix_text and re.search(mix_text, flat)) or bool(
            mix_sources and re.search(mix_sources, row.get("인용 출처", ""))
        )
        recommend = row.get("카테고리") == "추천"
        if where == "none" or mix:
            kind = "확인 필요"  # 본문에 이름이 없거나 다른 병원과 섞였을 수 있는 답변(원문 확인)
        elif where == "body":
            kind = "추천 목록" if recommend else "본문 참고"
        elif where == "name" and recommend:
            kind = "추천 목록"  # 후보 목록에서 병원 이름에 링크를 건 답변. '자세한 내용은 ○○ 블로그' 같은 안내와 섞여 있어 원문을 읽습니다.
        else:
            kind = "출처 표기"
        needs_read = recommend and (kind == "확인 필요" or where == "name")
        read = (judged or {}).get(judgment_key(day, row["분석 모델"], row["프롬프트 ID"]))
        if read in KINDS:
            kind = read
        out.append(
            {
                "channel": row["분석 모델"],
                "category": row.get("카테고리", ""),
                "question": row["프롬프트 내용"],
                "prompt_id": row["프롬프트 ID"],
                "rank": row.get("언급 순위", ""),
                "cited": _true(row.get("인용 여부", "")),
                "kind": kind,
                "hits": hits,
                "mix": mix,
                "needs_read": needs_read,
                "read": read in KINDS,
            }
        )
    return out


def judgments(folder: Path) -> dict[str, str]:
    """원문을 읽고 정한 언급 유형. '날짜|AI|질문 ID' → 유형."""
    return _read_json(folder, "judgments.json") or {}


def _domain(folder: Path) -> str:
    return str(((_read_json(folder, "soha-runs.json") or {}).get("site") or {}).get("domain", "")).removeprefix("www.")


def unread(folder: Path, days: list[str], brand: str, mix: dict[str, str]) -> list[dict[str, Any]]:
    """원문을 읽어야 하는데 아직 judgments.json 에 없는 응답."""
    judged = judgments(folder)
    domain = _domain(folder)
    out = []
    for day in days:
        for item in classify_mentions(_rows(folder, day), brand, mix.get("text", ""), mix.get("sources", ""), judged, day, domain):
            if item["needs_read"] and not item["read"]:
                out.append({**item, "day": day})
    return out


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url.strip()).hostname or "").removeprefix("www.")


def _cites(row: dict[str, str], domains: list[str]) -> bool:
    hosts = {_host(url) for url in row.get("인용 출처", "").split(" | ") if url.strip()}
    return any(host == domain or host.endswith("." + domain) for host in hosts for domain in domains)


def domain_counts(rows: list[dict[str, str]], brands: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """병원별 인용 응답 수를 응답 단위로 다시 셉니다.

    Soha 화면 값은 하위 도메인별 수를 더한 것이라 한 응답이 두 번 세어질 수 있습니다. 등록 주소가 인용 0건인 병원은
    이름이 같은 다른 주소(.com 과 .co.kr)가 인용됐는지도 봅니다.
    """
    out, notes = [], []
    for item in brands:
        domains = [entry["domain"] for entry in item.get("domains") or []] or [item["domain"]]
        count = sum(1 for row in rows if _cites(row, domains))
        out.append(
            {
                "name": item["name"],
                "domain": item["domain"],
                "domains": domains,
                "urls": item.get("urlCount"),
                "exposures": count,
                "soha_exposures": item.get("exposureCount"),
                "own": item.get("isMine", False),
            }
        )
        if count:
            continue
        label = item["domain"].split(".")[0]
        twins: Counter = Counter()
        for row in rows:
            hosts = {_host(url) for url in row.get("인용 출처", "").split(" | ") if url.strip()}
            for host in {host for host in hosts if label in host.split(".") and not any(host.endswith(d) for d in domains)}:
                twins[".".join(host.split(".")[host.split(".").index(label) :])] += 1
        if twins:
            other, seen = twins.most_common(1)[0]
            notes.append({"name": item["name"], "registered": item["domain"], "cited": other, "count": seen})
    out.sort(key=lambda entry: -entry["exposures"])
    for rank, entry in enumerate(out, 1):
        entry["rank"] = rank
    return out, notes


def _quarter_end_run(runs: list[dict[str, Any]], last: str) -> dict[str, Any] | None:
    picked = [run for run in runs if run["analysisDate"] <= last]
    return picked[-1] if picked else None


def soha_part(folder: Path, quarter: str, brand: str, mix: dict[str, str]) -> dict[str, Any]:
    data = _read_json(folder, "soha-runs.json")
    latest = _read_json(folder, "soha-latest.json")
    if not data or not data.get("runs"):
        return {"error": "Soha AI 분석 회차를 읽지 못했습니다."}
    domain = data["site"]["domain"].removeprefix("www.")
    start, end = quarter_source.quarter_range(quarter)
    runs = data["runs"]
    base = _quarter_end_run(runs, date.fromordinal(start.toordinal() - 1).isoformat())  # 직전 분기 마지막 회차
    inside = [run for run in runs if start.isoformat() <= run["analysisDate"] <= end.isoformat()]
    trend = []
    for run in ([base] if base else []) + inside:
        stats, summary = run.get("stats", {}), run.get("sourceSummary", {})
        rows = _rows(folder, run["analysisDate"])
        trend.append(
            {
                "date": run["analysisDate"],
                "coverage": stats.get("queryCoverageRate"),
                "covered": stats.get("coveredQueryCount"),
                "questions": stats.get("totalTrackedQueries"),
                "answers": stats.get("totalQueries"),
                "mentions": stats.get("mentionCount"),
                "cited": summary.get("selfCitationCount"),
                "own_urls": len(_own_urls(rows, domain)) if rows else None,
                "base": run is base,
            }
        )
    first, last = trend[0], trend[-1]

    def channel_table(day: str) -> dict[str, dict[str, int]]:
        table: dict[str, Counter] = defaultdict(Counter)
        for row in _rows(folder, day):
            item = table[row["분석 모델"]]
            item["answers"] += 1
            item["cited"] += _true(row.get("인용 여부", ""))
            item["mentioned"] += _true(row.get("언급 여부", ""))
            item["either"] += _true(row.get("인용 및 언급 여부", ""))
        return {name: dict(values) for name, values in table.items()}

    before, after = channel_table(first["date"]), channel_table(last["date"])
    channels = [
        {"channel": name, "before": before.get(name), "after": after.get(name)}
        for name in CHANNELS
        if name in before or name in after
    ]

    judged = judgments(folder)
    mentions = classify_mentions(_rows(folder, last["date"]), brand, mix.get("text", ""), mix.get("sources", ""), judged, last["date"], domain)
    base_mentions = classify_mentions(
        _rows(folder, first["date"]), brand, mix.get("text", ""), mix.get("sources", ""), judged, first["date"]
    )
    by_kind = Counter(item["kind"] for item in mentions)
    matrix = {name: Counter(item["kind"] for item in mentions if item["channel"] == name) for name in CHANNELS}

    recommend = [item for item in mentions if item["kind"] == "추천 목록"]
    base_recommend = [item for item in base_mentions if item["kind"] == "추천 목록"]
    rec_questions = sorted({row["프롬프트 ID"] for row in _rows(folder, last["date"]) if row.get("카테고리") == "추천"})

    out: dict[str, Any] = {
        "domain": domain,
        "base_date": first["date"],
        "last_date": last["date"],
        "trend": trend,
        "channels": channels,
        "mentions": {
            "items": mentions,
            "by_kind": dict(by_kind),
            "total": len(mentions),
            "matrix": {name: dict(values) for name, values in matrix.items() if values},
            "base_by_kind": dict(Counter(item["kind"] for item in base_mentions)),
            "base_total": len(base_mentions),
        },
        "recommend": {
            "items": recommend,
            "questions": len(rec_questions),
            "named_questions": len({item["prompt_id"] for item in recommend}),
            "base_named_questions": len({item["prompt_id"] for item in base_recommend}),
        },
    }
    if latest:
        ranking = latest.get("sources", {}).get("summary", {}).get("domainRanking") or {}
        latest_rows = _rows(folder, latest.get("date", ""))
        out["domains"], out["domain_notes"] = domain_counts(latest_rows, ranking.get("brands", []))
        out["domains_date"] = latest.get("date")
        rivals = [item for item in out["domains"] if not item["own"]]
        topics = (latest.get("competitors", {}).get("citations") or {}).get("topics", [])
        out["topics"] = []
        for topic in topics:
            leader = topic.get("leader") or {}
            # 1위가 여러 곳이면 Soha 는 한 곳만 보여 줍니다. 응답 단위로 다시 세어 같은 수인 병원을 함께 적습니다.
            asked = [row for row in latest_rows if row.get("카테고리") == topic["name"] and not row["분석 모델"].startswith("Naver")]
            counts = {item["name"]: sum(1 for row in asked if _cites(row, item["domains"])) for item in rivals}
            top = max(counts.values(), default=0)
            tied = [name for name, count in counts.items() if count == top]
            names = tied if top and top == leader.get("citedAnswers") else [leader.get("name")]
            out["topics"].append(
                {
                    "name": topic["name"],
                    "answers": topic["answerCount"],
                    "own": topic["ownCitedAnswers"],
                    "rate": topic["ownRate"],
                    "leader": "·".join(name for name in names if name) or None,
                    "leader_rate": leader.get("rate"),
                    "standing": topic.get("standing"),
                }
            )
    return out


def google_part(folder: Path, quarter: str) -> dict[str, Any]:
    data = _read_json(folder, "google.json")
    if not data or data.get("error"):
        return {"error": (data or {}).get("error", "Search Console 자료가 없습니다.")}
    start, end = quarter_source.quarter_range(quarter)
    prev_start, prev_end = quarter_source.quarter_range(quarter_source.previous_quarter(quarter))
    total, brand, nonbrand = (data[key]["months"] for key in ("total", "brand", "nonbrand"))
    last_day = date.fromisoformat(data["last_day"])
    months = []
    for month in sorted(total):
        months.append(
            {
                "month": month,
                "clicks": total[month]["clicks"],
                "impressions": total[month]["impressions"],
                "brand": brand.get(month, {}).get("clicks", 0),
                "nonbrand": nonbrand.get(month, {}).get("clicks", 0),
                "partial": month == last_day.isoformat()[:7] and last_day.month == end.month and last_day < end,
            }
        )

    def window(first: date, last: date) -> dict[str, Any]:
        last = min(last, last_day)
        keys = quarter_source.months(first, last)
        clicks = sum(total.get(key, {}).get("clicks", 0) for key in keys)
        impressions = sum(total.get(key, {}).get("impressions", 0) for key in keys)
        days = (last - first).days + 1
        return {
            "from": first.isoformat(),
            "to": last.isoformat(),
            "days": days,
            "clicks": clicks,
            "impressions": impressions,
            "per_day": round(clicks / days, 1),
            "nonbrand": sum(nonbrand.get(key, {}).get("clicks", 0) for key in keys),
            "brand": sum(brand.get(key, {}).get("clicks", 0) for key in keys),
        }

    def page_name(url: str) -> str:
        path = urllib.parse.unquote(urllib.parse.urlsplit(url).path).strip("/")
        name = path.split("/")[-1].replace("-", " ")
        return "홈" if not name else ("/" + path if name.isdigit() else name)

    return {
        "property": data["property"],
        "last_day": data["last_day"],
        "months": months,
        "quarter": window(start, end),
        "previous": window(prev_start, prev_end),
        "pages": [
            {
                "name": page_name(row["keys"][0]),
                "url": row["keys"][0],
                "clicks": row["clicks"],
                "impressions": row["impressions"],
                "position": round(row["position"], 1),
            }
            for row in data["quarter_pages"]
        ],
        "queries": [
            {
                "query": row["keys"][0],
                "clicks": row["clicks"],
                "impressions": row["impressions"],
                "position": round(row["position"], 1),
            }
            for row in data["quarter_queries"]
        ],
    }


def notion_part(folder: Path, quarter: str) -> dict[str, Any]:
    data = _read_json(folder, "notion.json")
    if not data:
        return {"error": "플래너를 읽지 못했습니다."}
    start, end = quarter_source.quarter_range(quarter)
    first = date.fromisoformat(data["start"][:10]) if data.get("start") else start
    months = quarter_source.months(min(first, start), end)
    published, planned = data.get("published", {}), data.get("planned", {})
    kinds = sorted(
        {kind for counts in published.values() for kind in counts},
        key=lambda kind: ["롱폼", "숏폼", "네이버", "엔티티", kind].index(kind),
    )
    in_quarter = quarter_source.months(start, end)
    quarter_counts, quarter_planned = Counter(), Counter()
    for month in in_quarter:
        quarter_counts.update(published.get(month, {}))
        quarter_planned.update(planned.get(month, {}))
    return {
        "start": data.get("start"),
        "as_of": data.get("as_of"),
        "kinds": kinds,
        "months": [
            {
                "month": month,
                "counts": published.get(month, {}),
                "total": sum(published.get(month, {}).values()),
                "planned": sum(planned.get(month, {}).values()) if month in in_quarter else 0,
                "planned_counts": planned.get(month, {}) if month in in_quarter else {},
            }
            for month in months
        ],
        "quarter": dict(quarter_counts),
        "quarter_total": sum(quarter_counts.values()),
        "quarter_planned": sum(quarter_planned.values()),
        "to_date": sum(sum(counts.values()) for month, counts in published.items() if month <= end.isoformat()[:7]),
    }


def compute(folder: Path, quarter: str, brand: str, mix: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "quarter": quarter,
        "brand": brand,
        "soha": soha_part(folder, quarter, brand, mix or {}),
        "google": google_part(folder, quarter),
        "notion": notion_part(folder, quarter),
    }


# ── 분기 리뷰 확장 계산(샘플 구성: 미노출 질문 · 많이 인용된 글 · 분기 합산 채널 · 추천 질문 · 검색 글 그룹) ──

CHANNEL_KO = {
    "Google AI Overview": "Google AI 개요",
    "Google AI Mode": "Google AI 모드",
    "Naver AI 브리핑": "네이버 AI 브리핑",
    "Naver AI 탭": "네이버 AI 탭",
}


def ko(channel: str) -> str:
    return CHANNEL_KO.get(channel, channel)


def _published(folder: Path, domain: str) -> dict[str, dict[str, str]]:
    """플래너에서 발행 완료된 글 가운데 자사 도메인 주소가 적힌 글. 주소 → 유형·제목·발행월."""
    notion = _read_json(folder, "notion.json") or {}
    out = {}
    for month, rows in (notion.get("titles") or {}).items():
        for kind, title, url in rows:
            if url and domain in url:
                out[_norm_url(url)] = {"kind": kind, "title": title, "month": month}
    for current, written in (notion.get("moved") or {}).items():  # 플래너 주소가 지금은 다른 주소로 넘어가는 글
        if _norm_url(written) in out:
            out[_norm_url(current)] = out[_norm_url(written)]
    return out


def _short_title(title: str) -> str:
    return re.split(r"\s*[|｜]\s*", title)[0].strip()


NOT_SHOWN = "노출되지 않았습니다"  # Google AI 개요가 뜨지 않은 질문에 Soha 가 넣는 문구


def _shown(row: dict[str, str]) -> bool:
    text = row.get("응답 텍스트", "").strip()
    return bool(text) and NOT_SHOWN not in text[:60]


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


COMPLETE = 0.95  # 한 AI 의 응답이 질문 수의 이 비율보다 적으면 덜 수집된 회차로 봅니다(한두 개 빠진 것은 흔합니다)


def collection(folder: Path, days: list[str], expected: int) -> dict[str, Any]:
    """회차마다 응답이 다 수집됐는지, AI 별 응답당 수집 출처 수가 달라졌는지 봅니다.

    incomplete: 질문 수보다 응답이 적게 수집된 회차·AI.
    source_gaps: 평소에는 거의 모든 응답에 출처가 붙는 AI 인데 그 회차만 출처가 거의 없는 경우.
    shifts: 응답당 출처 수가 앞뒤 세 회차를 놓고 봐도 계속 달라진 시점(수집 조건이 바뀐 것으로 봅니다).
    """
    table: dict[str, dict[str, dict[str, float]]] = {}
    for day in days:
        per: dict[str, Counter] = defaultdict(Counter)
        for row in _rows(folder, day):
            item = per[row["분석 모델"]]
            item["answered"] += bool(row.get("응답 텍스트", "").strip())
            item["shown"] += _shown(row)
            urls = [url for url in row.get("인용 출처", "").split(" | ") if url.strip()]
            item["with_sources"] += bool(urls)
            item["sources"] += len(urls)
        table[day] = {name: dict(values) for name, values in per.items()}
    incomplete, gaps, shifts = [], [], []
    for day in days:
        short = [
            {"channel": name, "answered": int(table[day][name].get("answered", 0)), "expected": expected}
            for name in CHANNELS
            if name in table[day] and table[day][name].get("answered", 0) < expected * COMPLETE
        ]
        if short:
            incomplete.append({"date": day, "answers": sum(int(v.get("answered", 0)) for v in table[day].values()), "channels": short})
    for name in CHANNELS:
        have = [day for day in days if table[day].get(name, {}).get("shown")]
        ratios = {day: table[day][name].get("with_sources", 0) / table[day][name]["shown"] for day in have}
        if len(ratios) >= 4 and _median(list(ratios.values())) >= 0.6:
            usual = _median(list(ratios.values()))
            for day in have:
                if ratios[day] < usual * 0.3:
                    gaps.append(
                        {
                            "date": day,
                            "channel": name,
                            "with_sources": int(table[day][name].get("with_sources", 0)),
                            "shown": int(table[day][name]["shown"]),
                        }
                    )
        skip = {gap["date"] for gap in gaps if gap["channel"] == name}
        series = [
            (day, table[day][name]["sources"] / table[day][name]["with_sources"])
            for day in have
            if table[day][name].get("with_sources") and day not in skip
        ]
        index = 2
        while index <= len(series) - 3:
            was = _median([value for _, value in series[max(0, index - 3) : index]])
            now = [value for _, value in series[index : index + 3]]
            if was and (min(now) / was >= 1.4 or max(now) / was <= 0.65):
                shifts.append({"date": series[index][0], "channel": name, "before": round(was, 1), "after": round(_median(now), 1)})
                index += 3
            else:
                index += 1
    return {"incomplete": incomplete, "source_gaps": gaps, "shifts": sorted(shifts, key=lambda item: item["date"])}


# Soha AI 전체에 적용된 측정 변경. 이 날짜 앞뒤의 언급 수치는 바로 비교하지 않습니다.
SOHA_CHANGES = [["2026-08-14", "브랜드 언급 판정 방식 변경(이후 언급 수치 수준이 달라짐)", "언급 수치는 8/14 회차 이후끼리 비교"]]


def compare_days(folder: Path, quarter: str, logic_from: str = "") -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """(비교 구간 회차, 이번 분기 회차, 질문 수가 바뀐 시점).

    비교 구간은 직전 분기 회차 가운데 측정 조건이 이번 분기와 같은 것만입니다. Soha AI 판정 방식이 바뀐 날(SOHA_CHANGES)이나
    고객사 설정의 기준일 이전 회차, 추적 질문 수가 이번 분기와 다른 회차는 뺍니다.
    """
    data = _read_json(folder, "soha-runs.json")
    start, end = quarter_source.quarter_range(quarter)
    prev_start, _ = quarter_source.quarter_range(quarter_source.previous_quarter(quarter))
    since = max(prev_start.isoformat(), logic_from or SOHA_CHANGES[-1][0])
    asked = {run["analysisDate"]: (run.get("stats") or {}).get("totalTrackedQueries") for run in data["runs"]}
    days = sorted(asked)
    inside = [day for day in days if start.isoformat() <= day <= end.isoformat()]
    before = [day for day in days if since <= day < start.isoformat()]
    same = []
    for day in reversed(before):  # 질문 수가 이번 분기 첫 회차와 같은 회차까지만 거슬러 올라갑니다
        if inside and asked[day] != asked[inside[0]]:
            break
        same.append(day)
    window = [day for day in days if prev_start.isoformat() <= day <= end.isoformat()]
    changes = [
        {"date": day, "before": asked[prev], "after": asked[day]}
        for prev, day in zip(window, window[1:], strict=False)  # noqa: RUF007
        if asked[prev] and asked[day] and asked[prev] != asked[day]
    ]
    return (same[::-1] or before), inside, changes


def soha_more(folder: Path, quarter: str, brand: str, mix: dict[str, str], logic_from: str = "") -> dict[str, Any]:
    data = _read_json(folder, "soha-runs.json")
    domain = data["site"]["domain"].removeprefix("www.")
    start, _ = quarter_source.quarter_range(quarter)
    before, inside, question_changes = compare_days(folder, quarter, logic_from)
    if len(inside) < 2:
        raise ValueError(f"{quarter} 안의 Soha AI 분석 회차가 {len(inside)}회뿐이라 분기 리뷰를 만들 수 없습니다.")
    if not before:
        raise ValueError(f"{quarter} 이전의 Soha AI 분석 회차가 없어 비교할 기준이 없습니다. 다음 분기부터 만듭니다.")
    base, last, prev = before[-1], inside[-1], inside[-2]
    published = _published(folder, domain)
    judged = judgments(folder)
    by_day = {run["analysisDate"]: run for run in data["runs"]}

    def classify(day: str) -> list[dict[str, Any]]:
        return classify_mentions(_rows(folder, day), brand, mix.get("text", ""), mix.get("sources", ""), judged, day, domain)

    # 회차별 추이(비교 구간 + 이번 분기)와 구간 평균. 한 회차끼리 비교하면 그 회차가 유독 높거나 낮을 때 결과가 달라집니다.
    trend_all = []
    for day in [*before, *inside]:
        stats, summary = by_day[day].get("stats", {}), by_day[day].get("sourceSummary", {})
        trend_all.append(
            {
                "date": day,
                "before": day < start.isoformat(),
                "coverage": stats.get("queryCoverageRate"),
                "covered": stats.get("coveredQueryCount"),
                "answers": stats.get("totalQueries"),
                "cited": summary.get("selfCitationCount"),
                "own_urls": len(_own_urls(_rows(folder, day), domain)),
            }
        )

    def average(items: list[dict[str, Any]], field: str) -> float | None:
        values = [item[field] for item in items if item[field] is not None]
        return sum(values) / len(values) if values else None

    period = {
        key: {field: average([item for item in trend_all if item["before"] is flag], field) for field in ("coverage", "cited", "own_urls")}
        for key, flag in (("before", True), ("after", False))
    }
    expected = by_day[last].get("stats", {}).get("totalTrackedQueries") or 0

    # 미노출 질문(마지막 회차)
    covered: dict[str, bool] = defaultdict(bool)
    category: dict[str, str] = {}
    for row in _rows(folder, last):
        covered[row["프롬프트 내용"]] |= _true(row.get("인용 및 언급 여부", ""))
        category[row["프롬프트 내용"]] = row.get("카테고리", "")
    uncovered = [{"question": question, "category": category[question]} for question, seen in covered.items() if not seen]

    # 분기 합산 채널별 노출률·언급률, 많이 인용된 자사 글, 회차별 언급 유형, 추천 질문
    def quarter_channels(chosen: list[str]) -> dict[str, dict[str, int]]:
        table: dict[str, Counter] = defaultdict(Counter)
        for day in chosen:
            for row in _rows(folder, day):
                if not row.get("응답 텍스트", "").strip():
                    continue
                item = table[row["분석 모델"]]
                item["answers"] += 1
                item["exposed"] += _true(row.get("인용 및 언급 여부", ""))
                item["mentioned"] += _true(row.get("언급 여부", ""))
                if _shown(row):  # 답변이 실제로 뜬 응답만 따로(Google AI 개요는 뜨지 않는 질문이 있습니다)
                    item["shown"] += 1
                    item["shown_exposed"] += _true(row.get("인용 및 언급 여부", ""))
        return {name: dict(values) for name, values in table.items()}

    was, now = quarter_channels(before), quarter_channels(inside)
    channel_quarters = [{"channel": name, "before": was.get(name), "after": now.get(name)} for name in CHANNELS]
    totals = {
        key: {field: sum(item.get(field, 0) for item in table.values()) for field in ("answers", "exposed", "mentioned")}
        for key, table in (("before", was), ("after", now))
    }

    cited: Counter = Counter()
    cited_channels: dict[str, set[str]] = defaultdict(set)
    own_answers = published_answers = 0
    kinds_by_run, rec_by_run = {}, {}
    channel_cited_runs: dict[str, list[int]] = defaultdict(list)
    for day in [*before[:-1], base, *inside]:
        rows = _rows(folder, day)
        items = classify(day)
        kinds_by_run[day] = dict(Counter(item["kind"] for item in items))
        rec_by_run[day] = [item for item in items if item["kind"] == "추천 목록"]
        per_channel: Counter = Counter()
        for row in rows:
            per_channel[row["분석 모델"]] += _true(row.get("인용 여부", ""))
            if day < start.isoformat():
                continue
            pages = {
                _norm_url(url.strip())
                for url in row.get("인용 출처", "").split(" | ")
                if (urllib.parse.urlsplit(url.strip()).hostname or "").removeprefix("www.").endswith(domain)
            }
            if pages:
                own_answers += 1
                published_answers += any(page in published for page in pages)
            for page in pages:
                cited[page] += 1
                cited_channels[page].add(row["분석 모델"])
        if day >= base:
            for name in CHANNELS:
                channel_cited_runs[name].append(per_channel.get(name, 0))
    top_pages = [
        {
            "url": page,
            "answers": count,
            "channels": len(cited_channels[page]),
            "title": _short_title(published[page]["title"]) if page in published else "",
            "kind": published.get(page, {}).get("kind", ""),
            "month": published.get(page, {}).get("month", ""),
        }
        for page, count in cited.most_common(10)
    ]

    rec_questions: dict[str, str] = {}
    for row in _rows(folder, last):
        if row.get("카테고리") == "추천":
            rec_questions[row["프롬프트 ID"]] = row["프롬프트 내용"]
    rec_rows = []
    for prompt_id, question in rec_questions.items():

        def cell(day: str, prompt_id: str = prompt_id) -> list[dict[str, Any]]:
            found = [item for item in rec_by_run[day] if item["prompt_id"] == prompt_id]
            return sorted(
                ({"channel": item["channel"], "rank": int(item["rank"]) if item["rank"].isdigit() else None} for item in found),
                key=lambda item: item["rank"] or 99,
            )

        runs_named = sum(any(item["prompt_id"] == prompt_id for item in rec_by_run[day]) for day in inside)
        rec_rows.append({"question": question, "base": cell(base), "last": cell(last), "runs": runs_named})
    rec_rows.sort(key=lambda row: (-len(row["last"]), -row["runs"], -len(row["base"])))

    def rec_stats(day: str) -> dict[str, int]:
        items = rec_by_run[day]
        return {
            "answers": len(items),
            "top3": sum(1 for item in items if item["rank"].isdigit() and int(item["rank"]) <= 3),
            "first": sum(1 for item in items if item["rank"] == "1"),
            "channels": len({item["channel"] for item in items}),
            "questions": len({item["prompt_id"] for item in items}),
        }

    def by_channel(day: str) -> dict[str, dict[str, int]]:
        items = classify(day)
        return {name: dict(Counter(item["kind"] for item in items if item["channel"] == name)) for name in CHANNELS}

    return {
        "base": base,
        "prev": prev,
        "last": last,
        "runs_before": before,
        "runs_inside": inside,
        "uncovered": uncovered,
        "channel_quarters": channel_quarters,
        "channel_totals": totals,
        "channel_cited_runs": dict(channel_cited_runs),
        "run_days": [base, *inside],
        "top_pages": top_pages,
        "cited_pages": len(cited),
        "cited_published_pages": sum(1 for page in cited if page in published),
        "trend_all": trend_all,
        "period": period,
        "collection": collection(folder, [*before, *inside], expected),
        "duplicates": [day for day in data.get("duplicates", []) if day in before or day in inside],
        "unread": len(unread(folder, [*before, *inside], brand, mix)),
        "question_changes": question_changes,
        "recommend_often": sum(1 for row in rec_rows if row["runs"] >= 10),
        "recommend_never": [row["question"] for row in rec_rows if not row["runs"]],
        "own_answers": own_answers,
        "published_answers": published_answers,
        "kinds_by_run": kinds_by_run,
        "kinds_by_channel": {day: by_channel(day) for day in (base, prev, last)},
        "recommend_rows": rec_rows,
        "recommend_total": len(rec_questions),
        "recommend_ever": sum(1 for row in rec_rows if row["runs"]),
        "recommend_stats": {day: rec_stats(day) for day in (base, prev, last)},
    }


def google_more(folder: Path, quarter: str, domain: str) -> dict[str, Any]:
    """월별 글 단위 검색 성과: 발행 글과 그 밖의 글로 나눈 월별 클릭·노출, 줄어든 글, 분기 발행 글 상위."""
    data = _read_json(folder, "google-pages.json")
    if not data:
        return {"error": "글 단위 검색 자료가 없습니다."}
    published = _published(folder, domain)
    start, _ = quarter_source.quarter_range(quarter)
    months = sorted(data)
    groups = []
    for month in months:
        ours = [row for row in data[month]["page"] if _norm_url(row["key"]) in published]
        rest = [row for row in data[month]["page"] if _norm_url(row["key"]) not in published]
        groups.append(
            {
                "month": month,
                "ours": sum(row["clicks"] for row in ours),
                "ours_impressions": sum(row["impressions"] for row in ours),
                "ours_pages": len(ours),
                "rest": sum(row["clicks"] for row in rest),
                "rest_impressions": sum(row["impressions"] for row in rest),
                "total": sum(row["clicks"] for row in data[month]["page"]),
            }
        )

    def name_of(url: str) -> str:
        page = _norm_url(url)
        if page in published:
            return _short_title(published[page]["title"])
        tail = urllib.parse.urlsplit(page).path.strip("/")
        last = tail.split("/")[-1].replace("-", " ")
        return "홈" if not tail else ("/" + tail if last.isdigit() else last)

    def compare(first: str, second: str, count: int = 8) -> list[dict[str, Any]]:
        was = {row["key"]: row for row in data[first]["page"]}
        now = {row["key"]: row for row in data[second]["page"]}
        rows = sorted(was, key=lambda key: now.get(key, {}).get("clicks", 0) - was[key]["clicks"])[:count]
        return [
            {
                "name": name_of(key),
                "ours": _norm_url(key) in published,
                "before": was[key]["clicks"],
                "after": now.get(key, {}).get("clicks", 0),
                "before_position": was[key]["position"],
                "after_position": now.get(key, {}).get("position"),
                "before_impressions": was[key]["impressions"],
                "after_impressions": now.get(key, {}).get("impressions", 0),
            }
            for key in rows
        ]

    in_quarter = [month for month in months if month >= start.isoformat()[:7]]
    totals: dict[str, dict[str, float]] = defaultdict(lambda: {"clicks": 0, "impressions": 0, "weighted": 0})
    for month in in_quarter:
        for row in data[month]["page"]:
            page = _norm_url(row["key"])
            if page in published:
                totals[page]["clicks"] += row["clicks"]
                totals[page]["impressions"] += row["impressions"]
                totals[page]["weighted"] += row["position"] * row["impressions"]
    ours_top = [
        {
            "title": _short_title(published[page]["title"]),
            "kind": published[page]["kind"],
            "month": published[page]["month"],
            "clicks": values["clicks"],
            "impressions": values["impressions"],
            "position": round(values["weighted"] / values["impressions"], 1) if values["impressions"] else None,
        }
        for page, values in sorted(totals.items(), key=lambda item: -item[1]["clicks"])[:8]
    ]
    return {
        "groups": groups,
        "published_urls": len({id(record) for record in published.values()}),
        "ours_top": ours_top,
        "compare": {
            "from": months[1] if len(months) > 1 else months[0],
            "to": in_quarter[-2] if len(in_quarter) > 1 else in_quarter[-1],
        },
        "decliners": compare(*(lambda a, b: (a, b))(months[1], in_quarter[-2])),
    }
