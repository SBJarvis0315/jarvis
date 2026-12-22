"""분기 리뷰 수집 — 월간 리포트와 같은 연결(소하 고객사 계정 · Google 읽기 전용 · 노션)만 씁니다.

월간 리포트는 그 달 마지막 분석 한 번만 읽지만, 분기 리뷰는 분기 안의 모든 분석 회차와
비교용 직전 분기 회차를 읽습니다. 여기서는 원본을 그대로 저장만 하고 계산은 `quarter_math` 가 합니다.

저장 위치: work/<고객사>/<YYYY-Qn>/
  soha-runs.json      회차 목록과 회차별 개요(소하 화면 숫자 그대로)
  soha-latest.json    마지막 회차의 출처 순위·경쟁사 비교(소하 화면 숫자 그대로)
  soha-csv/<날짜>.csv  회차별 답변 원문·인용 출처(소하 '프롬프트 > 다운로드' 와 같은 파일)
  google.json         Search Console 월별 클릭·노출, 브랜드/비브랜드 검색어, 분기 상위 글·검색어
  google-pages.json   월별 글 단위·검색어 단위 클릭·노출(직전 분기 뒤 두 달 + 이번 분기)
  notion.json         피드백 플래너 월별 발행 완료·예정 수, 발행 글 주소, 프로젝트 시작일
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests

from . import google_source, notion_source, soha_source, tables


def folder(client: str, quarter: str) -> Path:
    """work/<고객사>/<YYYY-Qn>/ (월간 리포트 작업 폴더 옆)."""
    from . import workspace

    quarter_range(quarter)
    return workspace.folder(client, f"{quarter[:4]}-01").parent / quarter


def quarter_range(quarter: str) -> tuple[date, date]:
    """'2026-Q4' → (2026-10-01, 2026-12-31)."""
    match = re.fullmatch(r"(\d{4})-Q([1-4])", quarter)
    if not match:
        raise ValueError(f"분기는 2026-Q4 처럼 적어 주세요: {quarter}")
    year, number = int(match[1]), int(match[2])
    start = date(year, 3 * number - 2, 1)
    end = date(year + (number == 4), 1 if number == 4 else 3 * number + 1, 1) - timedelta(days=1)
    return start, end


QUARTER_TEXT = re.compile(r"(?:(\d{2}|\d{4})\s*[.\-/년]?\s*)?(?:Q\s*([1-4])|([1-4])\s*(?:Q|분기))", re.IGNORECASE)


def is_quarter(text: str) -> bool:
    """'2026-Q4', '2026년 4분기', '26.4Q', '4분기' 처럼 분기를 적은 글인지."""
    return bool(QUARTER_TEXT.fullmatch((text or "").strip()))


def parse_quarter(text: str, today: date | None = None) -> str:
    """분기 표기를 '2026-Q4' 로 맞춥니다. 비어 있으면 지난 분기, 연도가 없으면 가장 최근에 시작한 그 분기입니다."""
    today = today or date.today()
    current = f"{today.year}-Q{(today.month - 1) // 3 + 1}"
    text = (text or "").strip()
    if not text:
        return previous_quarter(current)
    match = QUARTER_TEXT.fullmatch(text)
    if not match:
        raise ValueError(f"분기를 읽을 수 없습니다: {text!r} (예: 2026-Q4, 2026년 4분기)")
    number = match[2] or match[3]
    if match[1]:
        year = int(match[1]) + (2000 if len(match[1]) == 2 else 0)
    else:
        year = today.year if f"{today.year}-Q{number}" <= current else today.year - 1
    quarter = f"{year}-Q{number}"
    if quarter > current:
        raise ValueError(f"{quarter}은 아직 시작하지 않은 분기입니다.")
    return quarter


def previous_quarter(quarter: str) -> str:
    year, number = int(quarter[:4]), int(quarter[-1])
    return f"{year - 1}-Q4" if number == 1 else f"{year}-Q{number - 1}"


def months(first: date, last: date) -> list[str]:
    out, cursor = [], date(first.year, first.month, 1)
    while cursor <= last:
        out.append(f"{cursor.year}-{cursor.month:02d}")
        cursor = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
    return out


# ── 소하 ────────────────────────────────────────────────────────────────────


def _runs_by_day(session: soha_source.Session, first: date, last: date) -> tuple[list[dict[str, Any]], list[str]]:
    """그 기간의 분석 회차와, 같은 날 두 번 이상 돌린 날짜. 같은 날은 나중에 끝난 회차 하나만 씁니다."""
    runs = soha_source._pages(session, "soha_list_analysis_runs", "offset",
                              **{"from": first.isoformat(), "to": last.isoformat()})
    picked: dict[str, dict[str, Any]] = {}
    repeated: set[str] = set()
    for run in runs:
        day = str(run.get("analysisDate", ""))
        if not first.isoformat() <= day <= last.isoformat() or not run.get("finalizedAt"):
            continue
        if day in picked:
            repeated.add(day)
        if day not in picked or str(run["finalizedAt"]) > str(picked[day]["finalizedAt"]):
            picked[day] = run
    return [picked[day] for day in sorted(picked)], sorted(repeated)


def collect_soha(client: str, quarter: str, folder: Path) -> dict[str, Any]:
    start, end = quarter_range(quarter)
    compare_start, _ = quarter_range(previous_quarter(quarter))
    notion = notion_source.client()
    _, page = notion_source.find_project(notion, client)
    user, password = soha_source.account(notion, page)
    session = soha_source.login(user, password, "")
    listed = session.tool("soha_list_sites")
    sites = [site for site in listed.get("sites", []) if site.get("id") == listed.get("pinnedSiteId")]
    if len(sites) != 1:
        raise soha_source.SohaAccessError("소하 연결이 사이트 하나로 고정돼 있지 않습니다.")
    site = sites[0]
    runs, repeated = _runs_by_day(session, compare_start, end)
    if not any(start.isoformat() <= run["analysisDate"] for run in runs):
        raise soha_source.SohaAccessError(f"소하에 {quarter} 분석 회차가 없습니다.")
    for run in runs:
        day = run["analysisDate"]
        overview = session.tool("soha_get_overview", **{"from": day, "to": day})
        if overview.get("period") != {"from": day, "to": day}:
            raise soha_source.SohaAccessError(f"{day} 개요를 요청했는데 다른 기간이 돌아왔습니다.")
        run["stats"] = overview.get("stats") or {}
        run["sourceSummary"] = overview.get("sourceSummary") or {}
    latest = {
        "date": runs[-1]["analysisDate"],
        "sources": session.tool("soha_list_sources", sort="citations-desc", limit=20),
        "competitors": session.tool("soha_get_competitor_comparison"),
        "models": session.tool("soha_get_model_analytics", limit=20),
    }
    csv_dir = folder / "soha-csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    wanted = {run["analysisDate"]: run["runId"] for run in runs
              if not (csv_dir / f"{run['analysisDate']}.csv").exists()}
    problems: list[str] = []
    if wanted:
        env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, SITE=str(site["id"]),
                   RUNS=json.dumps(wanted), OUT=str(csv_dir))
        result = subprocess.run(["node", str(soha_source.EXPORT_SCRIPT)], env=env, capture_output=True,
                                text=True, timeout=1800)
        problems += [line[5:].strip() for line in result.stdout.splitlines() if line.startswith("STOP ")]
    data = {"quarter": quarter, "site": {"id": site["id"], "domain": site.get("domain", "")},
            "runs": runs, "duplicates": repeated, "problems": problems}
    (folder / "soha-runs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (folder / "soha-latest.json").write_text(json.dumps(latest, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"runs": len(runs), "csv": len(list(csv_dir.glob("*.csv"))), "problems": problems,
            "credentials": (user, password)}


# ── Google Search Console ──────────────────────────────────────────────────


def _query(account: google_source.Account, prop: str, body: dict[str, Any]) -> list[dict[str, Any]]:
    url = f"{google_source.SEARCH}/sites/{urllib.parse.quote(prop, safe='')}/searchAnalytics/query"
    return account.call("POST", url, json=body).get("rows", [])


SETTLE_DAYS = 2  # Search Console 은 최근 이틀 수치가 뒤에 더 늘어납니다. 그 전날까지만 씁니다.


def collect_google(domain: str, quarter: str, brand_terms: list[str], wanted: str = "",
                   history: int = 15, today: date | None = None) -> dict[str, Any]:
    """월별 클릭·노출(최근 history 개월), 브랜드/비브랜드 검색어 월별 클릭·노출, 분기 상위 글·검색어, 월별 글 단위 성과."""
    found = google_source.accounts()
    domain = tables.bare_domain(domain)
    candidates: dict[str, google_source.Account] = {}
    for account in found:
        for site in account.call("GET", f"{google_source.SEARCH}/sites").get("siteEntry", []):
            url = site["siteUrl"]
            if site.get("permissionLevel") == "siteUnverifiedUser":
                continue
            if (wanted and url == wanted) or (not wanted and google_source._site_domain(url) == domain):
                candidates.setdefault(url, account)
    if len(candidates) != 1:
        return {"error": f"Search Console 속성을 하나로 정하지 못했습니다: {sorted(candidates) or '없음'}"}
    prop, account = next(iter(candidates.items()))
    start, end = quarter_range(quarter)
    end = min(end, (today or date.today()) - timedelta(days=SETTLE_DAYS))
    first = date(end.year, end.month, 1)
    for _ in range(history - 1):
        first = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    span = {"startDate": first.isoformat(), "endDate": end.isoformat(), "dataState": "all", "rowLimit": 25000}

    def monthly(filters: list[dict[str, str]] | None = None) -> dict[str, dict[str, float]]:
        body = {**span, "dimensions": ["date"]}
        if filters:
            body["dimensionFilterGroups"] = [{"groupType": "and", "filters": filters}]
        out: dict[str, dict[str, float]] = defaultdict(lambda: {"clicks": 0, "impressions": 0})
        last = ""
        for row in _query(account, prop, body):
            day = row["keys"][0]
            last = max(last, day)
            out[day[:7]]["clicks"] += row["clicks"]
            out[day[:7]]["impressions"] += row["impressions"]
        return {"months": dict(sorted(out.items())), "last_day": last}

    regex = "|".join(re.escape(term) for term in brand_terms)
    total = monthly()
    brand = monthly([{"dimension": "query", "operator": "includingRegex", "expression": regex}])
    nonbrand = monthly([{"dimension": "query", "operator": "excludingRegex", "expression": regex}])
    q_span = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dataState": "all"}
    pages = _query(account, prop, {**q_span, "dimensions": ["page"], "rowLimit": 15})
    queries = _query(account, prop, {**q_span, "dimensions": ["query"], "rowLimit": 15,
                                     "dimensionFilterGroups": [{"groupType": "and", "filters": [
                                         {"dimension": "query", "operator": "excludingRegex", "expression": regex}]}]})
    # 글 단위·검색어 단위 월별 성과: 직전 분기 뒤 두 달부터. 글은 전부 받습니다(상위만 받으면 합계가 모자랍니다).
    by_month: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for month in [*months(*quarter_range(previous_quarter(quarter)))[-2:], *months(start, end)]:
        year, number = int(month[:4]), int(month[5:])
        month_end = min(date(year + (number == 12), number % 12 + 1, 1) - timedelta(days=1), end)
        window = {"startDate": f"{month}-01", "endDate": month_end.isoformat(), "dataState": "all"}
        by_month[month] = {
            name: [{"key": row["keys"][0], "clicks": row["clicks"], "impressions": row["impressions"],
                    "position": round(row["position"], 1)}
                   for row in _query(account, prop, {**window, "dimensions": [name], "rowLimit": limit})]
            for name, limit in (("page", 25000), ("query", 500))
        }
    return {"property": prop, "brand_terms": brand_terms, "total": total, "brand": brand, "nonbrand": nonbrand,
            "quarter_pages": pages, "quarter_queries": queries, "last_day": total["last_day"], "by_month": by_month}


# ── 노션 ────────────────────────────────────────────────────────────────────


def _moved(urls: list[str], domain: str) -> dict[str, str]:
    """플래너에 적힌 주소가 지금은 다른 주소로 넘어가는 글. 지금 주소 → 플래너 주소."""
    out: dict[str, str] = {}
    session = requests.Session()

    def same(url: str) -> str:  # 끝의 '/', www, 인코딩 차이는 같은 주소로 봅니다
        return urllib.parse.unquote(url).split("#")[0].rstrip("/").replace("://www.", "://")

    for url in urls:
        try:
            reply = session.head(url, allow_redirects=True, timeout=15)
        except requests.RequestException:
            continue
        host = (urllib.parse.urlsplit(reply.url).hostname or "").removeprefix("www.")
        if reply.ok and reply.history and host == domain and same(reply.url) != same(url):
            out[reply.url] = url
    return out


def planner_month(props: dict[str, Any]) -> str:
    """플래너 행의 발행 월. '발행 예정일'이 먼저이고, 없으면 작업년월입니다."""
    day = notion_source.plain(props.get("발행 예정일"))[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        return day[:7]
    return notion_source.work_month(notion_source.plain(props.get("작업년월")))


def published_months(notion: notion_source.Client, page: str) -> set[str]:
    """그 프로젝트에서 발행 완료된 글이 있는 달. 피드백 플래너가 먼저이고, 없으면 콘텐츠 플래너입니다."""
    planners = notion_source.find_planners(notion, page, prefer_main=True)
    found = set()
    for row in notion.rows(planners.get("feedback") or planners["content"]):
        props = row["properties"]
        if notion_source.plain(props.get("진행 상황")) in notion_source.DONE and planner_month(props):
            found.add(planner_month(props))
    return found


def collect_notion(client: str, domain: str = "") -> dict[str, Any]:
    """피드백 플래너의 월별·유형별 발행 완료 수와 아직 발행 전인 수, 발행 글 주소, 프로젝트 시작일.

    콘텐츠 플래너는 월말 보고 때 채워져 분기 도중에는 빠진 글이 있습니다. 피드백 플래너가 없을 때만 씁니다.
    발행 월은 '발행 예정일'(없으면 작업년월) 기준이고, 월이 정해지지 않은 행은 세지 않습니다.
    """
    notion = notion_source.client()
    official, page = notion_source.find_project(notion, client)
    planners = notion_source.find_planners(notion, page, prefer_main=True)
    facts = notion_source.project_facts(notion, page)
    source = "feedback" if planners.get("feedback") else "content"
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    planned: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    titles: dict[str, list[list[str]]] = defaultdict(list)
    for row in notion.rows(planners[source]):
        props = row["properties"]
        kind = notion_source.plain(props.get("유형"))
        month = planner_month(props)
        if not month or not kind:
            continue
        if notion_source.plain(props.get("진행 상황")) not in notion_source.DONE:
            planned[month][kind] += 1
            continue
        counts[month][kind] += 1
        titles[month].append([kind, notion_source.plain(props.get("제목")), notion_source.plain(props.get("URL"))])
    domain = tables.bare_domain(domain) if domain else ""
    own = [url for rows in titles.values() for _, _, url in rows if domain and domain in url]
    return {"client": official, "start": facts["start"], "source": source, "as_of": date.today().isoformat(),
            "other_planners": planners.get("others", []),
            "published": {month: dict(kinds) for month, kinds in sorted(counts.items())},
            "planned": {month: dict(kinds) for month, kinds in sorted(planned.items())},
            "titles": dict(titles), "moved": _moved(own, domain) if domain else {}}


def collect(client: str, quarter: str, folder: Path, brand_terms: list[str], domain: str = "") -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {}
    soha = collect_soha(client, quarter, folder)
    soha.pop("credentials", None)
    report["soha"] = soha
    site_domain = domain or json.loads((folder / "soha-runs.json").read_text(encoding="utf-8"))["site"]["domain"]
    google = collect_google(site_domain, quarter, brand_terms)
    by_month = google.pop("by_month", None)
    (folder / "google.json").write_text(json.dumps(google, ensure_ascii=False, indent=1), encoding="utf-8")
    if by_month:
        (folder / "google-pages.json").write_text(json.dumps(by_month, ensure_ascii=False), encoding="utf-8")
    report["google"] = google.get("error") or google["property"]
    notion = collect_notion(client, site_domain)
    (folder / "notion.json").write_text(json.dumps(notion, ensure_ascii=False, indent=1), encoding="utf-8")
    report["notion"] = {"start": notion["start"], "months": len(notion["published"])}
    return report


if __name__ == "__main__":  # pragma: no cover - 수동 실행용
    import sys

    name, period = sys.argv[1], sys.argv[2]
    terms = sys.argv[3].split(",") if len(sys.argv) > 3 else []
    print(json.dumps(collect(name, period, folder(name, period), terms), ensure_ascii=False, indent=1))
