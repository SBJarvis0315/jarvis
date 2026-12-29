"""Soha 수집기 — 고객사 소하 계정으로 직접 로그인해 두 달의 분석을 읽습니다.

1. 프로젝트 페이지 '계정' 표에서 소하 행 하나만 읽습니다(다른 행은 보지 않습니다).
2. 브라우저로 로그인해 **읽기 전용 · 이 고객사 사이트 고정** 연결만 승인합니다.
3. 소하 공식 조회 도구(MCP)로 그 달의 마지막 분석을 답변 단위까지 읽습니다.

계정 값과 연결 토큰은 메모리에만 두고, 화면·로그·파일 어디에도 남기지 않습니다.
여기서는 값을 읽기만 하고, 비율·증감 계산은 전부 `sohamath` 가 합니다.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import urllib.parse
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import requests

from . import notion_source, tables

csv.field_size_limit(1 << 30)  # 답변 원문 한 칸이 기본 한도를 넘습니다.

BASE = "https://www.soha-ai.com"
FEATURES = "account,insights,sites,prompts,analysis"
REDIRECT = "http://127.0.0.1:53682/callback"
LOGIN_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "soha_login.js"
CAPTURE_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "soha_capture.js"
EXPORT_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "soha_export.js"
CHANNELS = {
    "chatgpt": "ChatGPT", "claude": "Claude", "perplexity": "Perplexity", "gemini": "Gemini",
    "naver-ai-briefing": "Naver AI 브리핑", "naver-ai-tab": "Naver AI 탭",
    "google-ai-overview": "Google AI Overview", "google-ai-mode": "Google AI Mode",
}


class SohaAccessError(RuntimeError):
    """로그인·연결·조회 실패. 메시지에 계정 값이 들어가지 않게 씁니다."""


def account(notion: notion_source.Client, page: str) -> tuple[str, str]:
    """프로젝트 페이지의 표에서 첫 칸에 '소하'가 든 행 하나의 (아이디, 비밀번호)."""
    found: list[tuple[str, str]] = []

    def walk(block: str, depth: int) -> None:
        for child in notion.children(block):
            kind = child["type"]
            if kind == "table":
                for row in notion.children(child["id"]):
                    cells = ["".join(part["plain_text"] for part in cell).strip()
                             for cell in row.get("table_row", {}).get("cells", [])]
                    if len(cells) >= 3 and ("소하" in cells[0] or "soha" in cells[0].lower()) and cells[1] and cells[2]:
                        found.append((cells[1], cells[2]))
            elif kind in notion_source.CONTAINERS and child.get("has_children") and depth < 4:
                walk(child["id"], depth + 1)

    walk(page, 0)
    if not found:
        raise SohaAccessError("프로젝트 페이지 '계정' 표에서 소하 계정 행(이름·아이디·비밀번호)을 찾지 못했습니다.")
    if len(set(found)) > 1:
        raise SohaAccessError("프로젝트 페이지에 소하 계정 행이 둘 이상입니다. 하나만 남겨 주세요.")
    return found[0]


class Session:
    """읽기 전용 소하 연결 하나."""

    def __init__(self, token: str):
        self._http = requests.Session()
        self._http.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                   "Accept": "application/json, text/event-stream"})
        self._url = f"{BASE}/api/mcp?features={urllib.parse.quote(FEATURES, safe='')}"
        self._id = 0
        self._rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                 "clientInfo": {"name": "leadgen-monthly-report", "version": "1"}})
        self._rpc("notifications/initialized", notify=True)

    def _rpc(self, method: str, params: dict[str, Any] | None = None, notify: bool = False) -> dict[str, Any]:
        body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            body["params"] = params
        if not notify:
            self._id += 1
            body["id"] = self._id
        delay = 2.0
        for attempt in range(4):
            response = self._http.post(self._url, json=body, timeout=90)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(float(response.headers.get("Retry-After", delay)))
                delay *= 2
                continue
            break
        if response.status_code in (401, 403):
            raise SohaAccessError(f"소하가 연결을 거절했습니다({response.status_code}).")
        if not response.ok:
            raise SohaAccessError(f"소하 조회 실패 {response.status_code}: {method}")
        if response.headers.get("Mcp-Session-Id"):
            self._http.headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
        if notify:
            return {}
        text = response.text
        if "text/event-stream" in response.headers.get("Content-Type", ""):
            lines = [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]
            text = lines[-1] if lines else "{}"
        return json.loads(text)

    def tool(self, name: str, **arguments: Any) -> dict[str, Any]:
        reply = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in reply:
            raise SohaAccessError(f"소하 조회 실패({name}): {str(reply['error'].get('message', ''))[:200]}")
        result = reply.get("result", {})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        if result.get("isError"):
            raise SohaAccessError(f"소하 조회 실패({name}): {text[:200]}")
        if result.get("structuredContent") is not None:
            return result["structuredContent"]
        try:
            return json.loads(text)
        except ValueError as exc:
            raise SohaAccessError(f"소하 응답을 읽을 수 없습니다({name}).") from exc


def login(user: str, password: str, domain: str) -> Session:
    """브라우저 로그인 → 읽기 전용·사이트 고정 승인 → 연결. 쓰기 권한이 붙으면 승인하지 않습니다."""
    registered = requests.post(f"{BASE}/api/mcp/oauth/register", timeout=30, json={
        "client_name": "LeadgenLab monthly report", "redirect_uris": [REDIRECT],
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none", "scope": "mcp:read"})
    if not registered.ok:
        raise SohaAccessError(f"소하 연결 등록 실패({registered.status_code}).")
    client_id = registered.json()["client_id"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = f"{BASE}/mcp/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT, "scope": "mcp:read",
        "state": secrets.token_urlsafe(12), "code_challenge": challenge, "code_challenge_method": "S256",
        "resource": f"{BASE}/api/mcp"})
    env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, AUTH_URL=url, REDIRECT=REDIRECT,
               SITE=tables.bare_domain(domain) if domain else "")
    try:
        run = subprocess.run(["node", str(LOGIN_SCRIPT)], env=env, capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired as exc:
        raise SohaAccessError("소하 로그인 화면이 제한 시간 안에 끝나지 않았습니다.") from exc
    code, problem = "", ""
    for line in run.stdout.splitlines():
        if line.startswith("CODE "):
            code = line[5:].strip()
        elif line.startswith("STOP "):
            problem = line[5:].strip()
    if not code:
        raise SohaAccessError("소하 로그인 실패: " + (problem or "승인 화면을 끝내지 못했습니다."))
    token = requests.post(f"{BASE}/api/mcp/oauth/token", timeout=30, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": client_id,
        "code_verifier": verifier, "resource": f"{BASE}/api/mcp"})
    if not token.ok:
        raise SohaAccessError(f"소하 연결 발급 실패({token.status_code}).")
    granted = token.json()
    if "write" in str(granted.get("scope", "")):
        raise SohaAccessError("소하가 쓰기 권한이 붙은 연결을 내줬습니다. 사용하지 않고 버립니다.")
    return Session(granted["access_token"])


def _pages(session: Session, name: str, key: str, **arguments: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for _ in range(50):
        page = session.tool(name, limit=100, **{key: len(out) if key == "offset" else len(out) // 100}, **arguments)
        out += page.get("items", [])
        if not page.get("hasMore") or not page.get("items"):
            return out
    raise SohaAccessError(f"소하 목록이 끝나지 않습니다({name}).")


def pick_run(session: Session, period: str, wanted: date | None = None,
             before: str = "") -> tuple[dict[str, Any] | None, str]:
    """그 달의 '월말 값'으로 쓸 분석 회차와 고른 근거.

    말일 분석 → 없으면 익월 1일 분석 → 그것도 없으면 그 달 안의 마지막 분석 순서로 고릅니다.
    wanted 를 주면(요청 메모가 기준일을 정한 경우) 그날 분석만 씁니다.
    before 는 당월 기준일입니다. 전월 값은 그보다 앞선 분석이어야 합니다.
    """
    def latest(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
        return max(runs, key=lambda run: (run["analysisDate"], str(run.get("finalizedAt") or ""))) if runs else None

    def listed(first: date, last: date) -> list[dict[str, Any]]:
        runs = _pages(session, "soha_list_analysis_runs", "offset", **{"from": first.isoformat(), "to": last.isoformat()})
        return [run for run in runs if first.isoformat() <= str(run.get("analysisDate", "")) <= last.isoformat()
                and (not before or str(run["analysisDate"]) < before)]

    if wanted:
        run = latest(listed(wanted, wanted))
        if not run:
            raise SohaAccessError(f"소하에 {wanted.isoformat()} 분석이 없습니다. 요청 메모에 적은 기준일을 확인해 주세요.")
        return run, "manual"
    start, end = tables.month_range(period)
    following = end + timedelta(days=1)
    runs = listed(start, following)
    on = {day: latest([run for run in runs if run["analysisDate"] == day.isoformat()]) for day in (end, following)}
    if on[end]:
        return on[end], ""
    if on[following]:
        return on[following], "next_first"
    return latest([run for run in runs if run["analysisDate"] <= end.isoformat()]), ""


def read_analysis(session: Session, run: dict[str, Any], prompt_ids: list[str], site: dict[str, Any]) -> dict[str, Any]:
    """한 분석일의 전체 요약과 질문별·채널별 답변."""
    day = run["analysisDate"]
    overview = session.tool("soha_get_overview", **{"from": day, "to": day})
    if overview.get("period") != {"from": day, "to": day}:
        raise SohaAccessError(f"{day} 요약을 요청했는데 다른 기간이 돌아왔습니다.")
    stats, sources = overview.get("stats") or {}, overview.get("sourceSummary") or {}
    prompts: list[dict[str, Any]] = []
    brands: dict[str, list[Any]] = {}
    own_name = ""
    for prompt_id in prompt_ids:
        detail = session.tool("soha_get_prompt_detail", promptId=prompt_id, date=day)
        if detail.get("selectedDate") != day or not detail.get("responses"):
            continue  # 그날 측정하지 않은 질문. 최신값으로 대신하지 않습니다.
        own_name = own_name or str((detail.get("brands") or {}).get("own") or "")
        for name in [own_name, *((detail.get("brands") or {}).get("competitors") or [])]:
            brands.setdefault(name, [0, name == own_name])
        answers = []
        for response in detail["responses"]:
            cited = response.get("citedOwnDomain")
            named = sorted({str(item.get("name")) for item in response.get("mentionedBrands") or [] if item.get("name")})
            domains = response.get("citationDomains")
            answers.append({
                "channel": CHANNELS.get(response.get("aiModel"), str(response.get("aiModel"))),
                "answered": True,
                "mentioned": bool(response.get("isMentioned")),
                "own_citations": None if cited is None else ([site["domain"]] if cited else []),
                # 병원별 비교표에 씁니다: 이 답변에 이름이 나온 등록 브랜드와, 출처로 쓰인 도메인.
                "brands": named,
                "domains": None if domains is None else sorted({tables.bare_domain(str(item)) for item in domains if item}),
            })
            for brand in named:
                if brand in brands:
                    brands[brand][0] += 1
        first = detail["responses"][0]
        prompts.append({"id": prompt_id, "text": str(first.get("prompt") or ""),
                        "category": str(first.get("category") or "기타"), "answers": answers})
    answered = sum(len(prompt["answers"]) for prompt in prompts)
    summary = {}
    if isinstance(stats.get("totalQueries"), int) and isinstance(sources.get("selfCitationCount"), int):
        summary = {"answers": stats["totalQueries"], "cited": sources["selfCitationCount"],
                   "mentioned": stats.get("mentionCount")}
    return {
        "analysis_id": run["runId"], "date": day, "basis": str(run.get("basis") or ""),
        "site_id": site["id"], "domain": overview.get("siteDomain") or "",
        "filters": "전체 프롬프트", "summary": summary, "sov": stats.get("sov"), "rank": stats.get("rank"),
        # 출처 순위(전체 출처 도메인 중 우리 도메인의 순위)
        "stats": {name: stats.get(name) for name in ("geoRank", "uniqueSourceDomains") if isinstance(stats.get(name), int)},
        "competitors": [{"name": name, "visibility": round(count / answered * 100, 1), "count": count, "own": own}
                        for name, (count, own) in brands.items() if name] if answered else [],
        "prompts": prompts,
    }


def brand_domains(session: Session) -> dict[str, list[str]]:
    """Soha 에 등록된 브랜드(자사·비교 브랜드)마다 홈페이지 도메인. 읽지 못하면 빈 값입니다(병원별 인용 수만 빠집니다)."""
    try:
        listed = [*(session.tool("soha_get_site_settings").get("competitors") or []),
                  *((session.tool("soha_list_competitors").get("counts") or {}).get("brands") or [])]
    except SohaAccessError:
        return {}
    found: dict[str, list[str]] = {}
    for item in listed:
        name, host = str(item.get("name") or "").strip(), tables.bare_domain(str(item.get("domain") or ""))
        if name and host and host not in found.setdefault(name, []):
            found[name].append(host)
    return found


def collect(session: Session, period: str, domain: str = "",
            current_day: date | None = None, previous_day: date | None = None) -> dict[str, Any]:
    """`workspace.convert('soha', …)` 에 그대로 넣는 원본. 당월 분석이 없으면 멈춥니다.

    current_day·previous_day 는 요청 메모가 기준일을 정했을 때만 넣습니다.
    """
    listed = session.tool("soha_list_sites")
    # 도메인을 따로 정해 두지 않았으면 이 고객사 소하 계정에 고정된 사이트의 도메인이 공식 도메인입니다.
    sites = [site for site in listed.get("sites", []) if site.get("id") == listed.get("pinnedSiteId")]
    wanted = tables.bare_domain(domain or (str(sites[0].get("domain", "")) if sites else ""))
    if len(sites) != 1 or not wanted or tables.bare_domain(str(sites[0].get("domain", ""))) != wanted:
        raise SohaAccessError(f"소하 연결이 {wanted or '이 고객사'} 사이트 하나로 고정돼 있지 않습니다.")
    site = sites[0]
    current, basis = pick_run(session, period, current_day)
    if not current:
        raise SohaAccessError(f"소하에 {period} 말일·익월 1일·그 달 안에 끝난 분석이 없습니다. 다른 달의 값은 쓰지 않습니다.")
    current = {**current, "basis": basis}
    previous, basis = pick_run(session, tables.shift(period, -1), previous_day, before=str(current["analysisDate"]))
    previous = {**previous, "basis": basis} if previous else None
    # 지금 지운 질문도 그달에는 측정했을 수 있어 관리 목록과 최신 결과 목록을 합칩니다.
    ids = [str(item["id"]) for item in _pages(session, "soha_list_managed_prompts", "offset")]
    ids += [str(item["id"]) for item in _pages(session, "soha_list_prompts", "page") if str(item["id"]) not in ids]
    return {
        "expected_domain": wanted,
        "current": read_analysis(session, current, ids, site),
        "previous": read_analysis(session, previous, ids, site) if previous else None,
        "brand_domains": brand_domains(session),
    }


def candidates(current: dict[str, Any], limit: int = 6) -> list[dict[str, Any]]:
    """캡처할 답변 후보. 언급+자사 인용 > 언급 > 인용 순으로, 질문과 채널이 겹치지 않게 고릅니다."""
    scored = []
    for prompt in current.get("prompts", []):
        for answer in prompt["answers"]:
            score = (2 if answer.get("mentioned") else 0) + (1 if answer.get("own_citations") else 0)
            if score:
                scored.append((-score, prompt["text"], answer["channel"], prompt["id"]))
    picked: list[dict[str, Any]] = []
    for distinct in (True, False):  # 먼저 서로 다른 질문·채널로, 모자라면 질문만 다르게
        for _, text, channel, prompt_id in sorted(scored):
            if len(picked) >= limit or any(item["id"] == prompt_id for item in picked):
                continue
            if distinct and any(item["channel"] == channel for item in picked):
                continue
            picked.append({"id": prompt_id, "channel": channel, "question": text, "date": current["date"]})
    return picked


def capture(user: str, password: str, raw: dict[str, Any], folder: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """소하 '프롬프트 상세' 화면을 그대로 찍어 최대 3장. 찍지 못하면 빈 목록과 사유를 돌려줍니다(화면을 지어내지 않습니다)."""
    current = raw["current"]
    jobs = candidates(current)
    if not jobs:
        return [], ["Soha AI 노출 사례: 이번 달 분석에 브랜드 언급·자사 인용 답변이 없어 캡처할 화면이 없습니다."]
    folder.mkdir(parents=True, exist_ok=True)
    for index, job in enumerate(jobs, 1):
        job["file"] = str(folder / f"soha-capture-{index}.jpg")
    brand = next((str(item["name"]) for item in current.get("competitors", []) if item.get("own")), "")
    env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, DOMAIN=tables.bare_domain(raw.get("expected_domain", "")),
               BRAND=brand, JOBS=json.dumps(jobs, ensure_ascii=False))
    try:
        run = subprocess.run(["node", str(CAPTURE_SCRIPT)], env=env, capture_output=True, text=True, timeout=420)
    except subprocess.TimeoutExpired:
        return [], ["Soha AI 노출 사례: 답변 화면 캡처가 제한 시간 안에 끝나지 않았습니다."]
    shots: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for line in run.stdout.splitlines():
        if line.startswith("SHOT "):
            shot = json.loads(line[5:])
            shots[shot["file"]] = shot
        elif line.startswith("STOP "):
            problems.append(line[5:].strip())
        elif line.startswith("SKIP "):
            problems.append(str(json.loads(line[5:]).get("reason", "")))
    evidence = []
    # 화면에서 브랜드명이 보이는 장을 먼저 씁니다.
    for job in sorted(jobs, key=lambda item: not (shots.get(item["file"]) or {}).get("mentioned")):
        shot = shots.get(job["file"])
        if shot and Path(job["file"]).exists() and len(evidence) < 3:
            evidence.append({"channel": job["channel"], "question": job["question"], "date": job["date"],
                             "image": Path(job["file"]).name, "mentioned": bool(shot.get("mentioned")),
                             "cited_url": shot.get("cited") or ""})
    if evidence:
        return evidence, []
    reason = problems[0] if problems else "화면을 열지 못했습니다."
    return [], [f"Soha AI 노출 사례: 답변 화면을 캡처하지 못했습니다({reason}). "
                "필수 영역이니 '다시 생성'하거나 캡처를 직접 넣어 주세요."]


def mixups(user: str, password: str, raw: dict[str, Any], signals: dict[str, Any]) -> tuple[list[dict[str, str]], str]:
    """브랜드가 언급된 답변 중 다른 곳과 섞였을 수 있는 답변(혼입 의심). 원문은 소하 프롬프트 CSV 로만 읽을 수 있습니다.

    signals: {"text": 본문 정규식, "sources": 인용 출처 정규식}. 돌려주는 값은 (의심 답변 목록, 확인하지 못한 사유).
    판정은 하지 않습니다. 사람이 원문을 읽고 정합니다.
    """
    text_sign = re.compile(signals["text"]) if signals.get("text") else None
    source_sign = re.compile(signals["sources"]) if signals.get("sources") else None
    runs = {a["date"]: a["analysis_id"] for a in (raw.get("previous"), raw.get("current")) if a}
    if not runs or not (text_sign or source_sign):
        return [], ""
    with tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, SITE=str(raw["current"]["site_id"]),
                   RUNS=json.dumps(runs), OUT=folder)
        try:
            run = subprocess.run(["node", str(EXPORT_SCRIPT)], env=env, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            return [], "답변 원문을 제한 시간 안에 내려받지 못했습니다."
        stop = next((line[5:].strip() for line in run.stdout.splitlines() if line.startswith("STOP ")), "")
        if stop or run.returncode:
            return [], stop or "답변 원문을 내려받지 못했습니다."
        found = []
        for day in runs:
            path = Path(folder) / f"{day}.csv"
            if not path.exists():
                return [], f"{day} 답변 원문을 내려받지 못했습니다."
            with path.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            if not rows or not {"분석 날짜", "분석 모델", "프롬프트 내용", "언급 여부", "응답 텍스트"} <= set(rows[0]):
                return [], "소하 프롬프트 CSV 의 형식이 달라져 답변 원문을 읽지 못했습니다."
            for row in rows:
                if row["분석 날짜"] != day or row["언급 여부"] != "true":
                    continue
                body = re.sub(r"\s+", "", row["응답 텍스트"] or "")
                if (text_sign and text_sign.search(body)) or (source_sign and source_sign.search(row.get("인용 출처") or "")):
                    found.append({"date": day, "channel": row["분석 모델"], "question": row["프롬프트 내용"]})
    return found, ""


ANSWER_COLUMNS = {"분석 날짜", "분석 모델", "프롬프트 내용", "인용 여부", "언급 여부", "응답 텍스트", "인용 출처"}


def export_answers(user: str, password: str, raw: dict[str, Any], folder: Path, both: bool = False) -> str:
    """기준 분석의 답변 원자료(질문·AI별 답변 원문과 인용 출처)를 folder/soha-csv/<날짜>.csv 로 받습니다.

    돌려주는 값은 받지 못한 사유(받았으면 빈 글). 당월 분석만 받고, both 면 전월 기준 분석도 함께 받습니다
    (성과·운영계획 양식의 사실표가 두 회차를 답변 단위로 비교합니다).
    """
    runs = {str(item["date"]): item["analysis_id"]
            for item in (raw.get("previous") if both else None, raw["current"]) if item}
    target = Path(folder) / "soha-csv"
    target.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, SITE=str(raw["current"]["site_id"]),
               RUNS=json.dumps(runs), OUT=str(target))
    try:
        run = subprocess.run(["node", str(EXPORT_SCRIPT)], env=env, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return "제한 시간 안에 내려받지 못했습니다."
    stop = next((line[5:].strip() for line in run.stdout.splitlines() if line.startswith("STOP ")), "")
    if stop or run.returncode:
        return stop or "내려받지 못했습니다."
    for day in runs:
        path = target / f"{day}.csv"
        if not path.exists():
            return f"{day} 분석의 답변을 내려받지 못했습니다."
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if not rows or not ANSWER_COLUMNS <= set(rows[0]) or any(row["분석 날짜"] != day for row in rows):
            path.unlink()
            return "소하 프롬프트 CSV 의 형식이나 날짜가 달라 쓰지 않았습니다."
    return ""


def fetch(client: str, period: str, domain: str = "", folder: Path | None = None,
          current_day: date | None = None, previous_day: date | None = None,
          signals: dict[str, Any] | None = None, answers: bool = False, both: bool = False) -> dict[str, Any]:
    """노션에서 계정 행을 찾아 로그인하고 두 달치를 읽어 옵니다. folder 를 주면 답변 화면 캡처도 함께 찍습니다.

    signals 는 고객사 설정(clients.json 의 mixups)이 있을 때만 줍니다. 혼입 의심 답변을 찾아 mixups 에 담습니다.
    """
    notion = notion_source.client()
    _, page = notion_source.find_project(notion, client)
    user, password = account(notion, page)
    raw = collect(login(user, password, domain), period, domain, current_day, previous_day)
    if folder is not None:
        raw["evidence"], raw["evidence_warnings"] = capture(user, password, raw, folder)
    if signals:
        raw["mixups"], raw["mixups_error"] = mixups(user, password, raw, signals)
    if answers and folder is not None:
        raw["answers_error"] = export_answers(user, password, raw, folder, both)
    return raw
