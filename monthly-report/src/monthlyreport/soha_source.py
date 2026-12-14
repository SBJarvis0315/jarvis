"""Soha 수집기 — 고객사 소하 계정으로 직접 로그인해 두 달의 분석을 읽습니다.

1. 프로젝트 페이지 '계정' 표에서 소하 행 하나만 읽습니다(다른 행은 보지 않습니다).
2. 브라우저로 로그인해 **읽기 전용 · 이 고객사 사이트 고정** 연결만 승인합니다.
3. 소하 공식 조회 도구(MCP)로 그 달의 마지막 분석을 답변 단위까지 읽습니다.

계정 값과 연결 토큰은 메모리에만 두고, 화면·로그·파일 어디에도 남기지 않습니다.
여기서는 값을 읽기만 하고, 비율·증감 계산은 전부 `sohamath` 가 합니다.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import subprocess
import time
import urllib.parse
from pathlib import Path
from typing import Any

import requests

from . import notion_source, tables

BASE = "https://www.soha-ai.com"
FEATURES = "account,insights,sites,prompts,analysis"
REDIRECT = "http://127.0.0.1:53682/callback"
LOGIN_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "soha_login.js"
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


def last_run(session: Session, period: str) -> dict[str, Any] | None:
    """그 달 안에 끝난 분석 중 분석일이 가장 늦은 회차."""
    start, end = tables.month_range(period)
    runs = _pages(session, "soha_list_analysis_runs", "offset", **{"from": start.isoformat(), "to": end.isoformat()})
    inside = [run for run in runs if start.isoformat() <= str(run.get("analysisDate", "")) <= end.isoformat()]
    if not inside:
        return None
    return max(inside, key=lambda run: (run["analysisDate"], str(run.get("finalizedAt") or "")))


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
            answers.append({
                "channel": CHANNELS.get(response.get("aiModel"), str(response.get("aiModel"))),
                "answered": True,
                "mentioned": bool(response.get("isMentioned")),
                "own_citations": None if cited is None else ([site["domain"]] if cited else []),
            })
            for brand in {str(item.get("name")) for item in response.get("mentionedBrands") or []}:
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
        "analysis_id": run["runId"], "date": day, "site_id": site["id"], "domain": overview.get("siteDomain") or "",
        "filters": "전체 프롬프트", "summary": summary, "sov": stats.get("sov"), "rank": stats.get("rank"),
        "competitors": [{"name": name, "visibility": round(count / answered * 100, 1), "own": own}
                        for name, (count, own) in brands.items() if name] if answered else [],
        "prompts": prompts,
    }


def collect(session: Session, period: str, domain: str = "") -> dict[str, Any]:
    """`workspace.convert('soha', …)` 에 그대로 넣는 원본. 당월 분석이 없으면 멈춥니다."""
    listed = session.tool("soha_list_sites")
    # 도메인을 따로 정해 두지 않았으면 이 고객사 소하 계정에 고정된 사이트의 도메인이 공식 도메인입니다.
    sites = [site for site in listed.get("sites", []) if site.get("id") == listed.get("pinnedSiteId")]
    wanted = tables.bare_domain(domain or (str(sites[0].get("domain", "")) if sites else ""))
    if len(sites) != 1 or not wanted or tables.bare_domain(str(sites[0].get("domain", ""))) != wanted:
        raise SohaAccessError(f"소하 연결이 {wanted or '이 고객사'} 사이트 하나로 고정돼 있지 않습니다.")
    site = sites[0]
    current = last_run(session, period)
    if not current:
        raise SohaAccessError(f"소하에 {period} 안에 끝난 분석이 없습니다. 다른 달의 값은 쓰지 않습니다.")
    previous = last_run(session, tables.shift(period, -1))
    # 지금 지운 질문도 그달에는 측정했을 수 있어 관리 목록과 최신 결과 목록을 합칩니다.
    ids = [str(item["id"]) for item in _pages(session, "soha_list_managed_prompts", "offset")]
    ids += [str(item["id"]) for item in _pages(session, "soha_list_prompts", "page") if str(item["id"]) not in ids]
    return {
        "expected_domain": wanted,
        "current": read_analysis(session, current, ids, site),
        "previous": read_analysis(session, previous, ids, site) if previous else None,
    }


def fetch(client: str, period: str, domain: str = "") -> dict[str, Any]:
    """노션에서 계정 행을 찾아 로그인하고 두 달치를 읽어 옵니다."""
    notion = notion_source.client()
    _, page = notion_source.find_project(notion, client)
    user, password = account(notion, page)
    return collect(login(user, password, domain), period, domain)
