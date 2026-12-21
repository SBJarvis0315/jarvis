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
KINDS = ["추천 목록", "본문 참고", "출처 표기"]
KIND_NOTE = {
    "추천 목록": "병원을 묻는 질문에 답변이 병원 이름을 후보로 직접 제시",
    "본문 참고": "정보형 답변 본문이 병원 이름과 자료를 근거로 소개",
    "출처 표기": "답변 옆 출처 칩·링크·영상 카드 이름으로만 병원 이름이 표시",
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
                out.add(url.strip().split("#")[0])
    return out


def mention_kind(text: str, brand: str) -> tuple[str, list[str]]:
    """브랜드가 답변 어디에 나왔는지로 언급 유형을 가립니다(본문 / 출처 칩 / 링크 이름)."""
    kinds = []
    for match in re.finditer(re.escape(brand), text):
        start, end = match.start(), match.end()
        before, after = text[max(0, start - 3) : start], text[end : end + 8]
        if "\u2060" in before or re.match(r"\s*(\+\d+)?\[\[", after) or 'data-text="' in text[max(0, start - 12) : start]:
            kinds.append("chip")
        elif re.search(r"\[[^\[\]\n]{0,120}$", text[max(0, start - 120) : start]) and re.match(
            r"[^\]\n]{0,40}\]\(", text[start : start + 60]
        ):
            kinds.append("link")
        elif "youtube.com/" in text[max(0, start - 120) : start] or "조회수" in text[end : end + 40]:
            kinds.append("video")  # 답변에 붙은 영상 카드의 제목
        else:
            kinds.append("body")
    if not kinds:
        return "none", kinds
    return ("body" if "body" in kinds else "source"), kinds


def classify_mentions(rows: list[dict[str, str]], brand: str, mix_text: str = "", mix_sources: str = "") -> list[dict[str, Any]]:
    out = []
    for row in rows:
        if not _true(row.get("언급 여부", "")):
            continue
        text = row.get("응답 텍스트", "")
        where, hits = mention_kind(text, brand)
        if where == "none":
            kind = "확인 필요"
        elif where == "body":
            kind = "추천 목록" if row.get("카테고리") == "추천" else "본문 참고"
        else:
            kind = "출처 표기"
        flat = re.sub(r"\s+", "", text)
        mix = bool(mix_text and re.search(mix_text, flat)) or bool(
            mix_sources and re.search(mix_sources, row.get("인용 출처", ""))
        )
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
            }
        )
    return out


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

    mentions = classify_mentions(_rows(folder, last["date"]), brand, mix.get("text", ""), mix.get("sources", ""))
    base_mentions = classify_mentions(_rows(folder, first["date"]), brand, mix.get("text", ""), mix.get("sources", ""))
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
        out["domains"] = [
            {
                "name": item["name"],
                "domain": item["domain"],
                "urls": item["urlCount"],
                "exposures": item["exposureCount"],
                "rank": item["rank"],
                "own": item["isMine"],
            }
            for item in ranking.get("brands", [])
        ]
        out["domains_date"] = latest.get("date")
        topics = (latest.get("competitors", {}).get("citations") or {}).get("topics", [])
        out["topics"] = [
            {
                "name": topic["name"],
                "answers": topic["answerCount"],
                "own": topic["ownCitedAnswers"],
                "rate": topic["ownRate"],
                "leader": (topic.get("leader") or {}).get("name"),
                "leader_rate": (topic.get("leader") or {}).get("rate"),
                "standing": topic.get("standing"),
            }
            for topic in topics
        ]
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
        return {"error": "콘텐츠 플래너를 읽지 못했습니다."}
    start, end = quarter_source.quarter_range(quarter)
    first = date.fromisoformat(data["start"][:10]) if data.get("start") else start
    months = quarter_source.months(min(first, start), end)
    published = data.get("published", {})
    kinds = sorted(
        {kind for counts in published.values() for kind in counts},
        key=lambda kind: ["롱폼", "숏폼", "네이버", "엔티티", kind].index(kind),
    )
    in_quarter = quarter_source.months(start, end)
    quarter_counts = Counter()
    for month in in_quarter:
        quarter_counts.update(published.get(month, {}))
    return {
        "start": data.get("start"),
        "kinds": kinds,
        "months": [
            {"month": month, "counts": published.get(month, {}), "total": sum(published.get(month, {}).values())}
            for month in months
        ],
        "quarter": dict(quarter_counts),
        "quarter_total": sum(quarter_counts.values()),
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
