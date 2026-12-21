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
    "추천 목록": "병원을 묻는 질문에 답변이 병원 이름을 후보로 직접 제시",
    "본문 참고": "정보형 답변 본문이 병원 이름과 자료를 근거로 소개",
    "출처 표기": "답변 옆 출처 칩·링크·영상 카드 이름으로만 병원 이름이 표시",
    "확인 필요": "다른 병원과 섞였을 수 있어 집계에서 따로 둔 답변",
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
        flat = re.sub(r"\s+", "", text)
        mix = bool(mix_text and re.search(mix_text, flat)) or bool(
            mix_sources and re.search(mix_sources, row.get("인용 출처", ""))
        )
        if where == "none" or mix:
            kind = "확인 필요"  # 본문에 이름이 없거나 다른 병원과 섞였을 수 있는 답변(사람이 원문 확인)
        elif where == "body":
            kind = "추천 목록" if row.get("카테고리") == "추천" else "본문 참고"
        else:
            kind = "출처 표기"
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


# ── 분기 리뷰 확장 계산(샘플 구성: 미노출 질문 · 많이 인용된 글 · 분기 합산 채널 · 추천 질문 · 검색 글 그룹) ──

CHANNEL_KO = {
    "Google AI Overview": "Google AI 개요",
    "Google AI Mode": "Google AI 모드",
    "Naver AI 브리핑": "네이버 AI 브리핑",
    "Naver AI 탭": "네이버 AI 탭",
}


def ko(channel: str) -> str:
    return CHANNEL_KO.get(channel, channel)


def _norm_url(url: str) -> str:
    return urllib.parse.unquote(url).split("#")[0].split("?")[0].rstrip("/").replace("://www.", "://")


def _published(folder: Path, domain: str) -> dict[str, dict[str, str]]:
    """플래너에서 발행 완료된 글 가운데 자사 도메인 주소가 적힌 글. 주소 → 유형·제목·발행월."""
    notion = _read_json(folder, "notion.json") or {}
    out = {}
    for month, rows in (notion.get("titles") or {}).items():
        for kind, title, url in rows:
            if url and domain in url:
                out[_norm_url(url)] = {"kind": kind, "title": title, "month": month}
    return out


def _short_title(title: str) -> str:
    return re.split(r"\s*[|｜]\s*", title)[0].strip()


def soha_more(folder: Path, quarter: str, brand: str, mix: dict[str, str], logic_from: str = "") -> dict[str, Any]:
    data = _read_json(folder, "soha-runs.json")
    domain = data["site"]["domain"].removeprefix("www.")
    start, end = quarter_source.quarter_range(quarter)
    prev_start, _ = quarter_source.quarter_range(quarter_source.previous_quarter(quarter))
    days = [run["analysisDate"] for run in data["runs"]]
    inside = [day for day in days if start.isoformat() <= day <= end.isoformat()]
    before = [day for day in days if max(prev_start.isoformat(), logic_from) <= day < start.isoformat()]
    base, last, prev = before[-1], inside[-1], inside[-2]
    published = _published(folder, domain)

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
        items = classify_mentions(rows, brand, mix.get("text", ""), mix.get("sources", ""))
        kinds_by_run[day] = dict(Counter(item["kind"] for item in items))
        rec_by_run[day] = [item for item in items if item["kind"] == "추천 목록" and not item["mix"]]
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
        items = classify_mentions(_rows(folder, day), brand, mix.get("text", ""), mix.get("sources", ""))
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
        "published_urls": len(published),
        "ours_top": ours_top,
        "compare": {
            "from": months[1] if len(months) > 1 else months[0],
            "to": in_quarter[-2] if len(in_quarter) > 1 else in_quarter[-1],
        },
        "decliners": compare(*(lambda a, b: (a, b))(months[1], in_quarter[-2])),
    }
