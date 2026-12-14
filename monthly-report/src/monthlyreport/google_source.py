"""Google 수집기 — 운영 계정(growth·medical)의 읽기 권한으로 Search Console·GA4 를 읽습니다.

비밀번호로 로그인하지 않습니다. 계정마다 한 번 동의해서 받은 **읽기 전용 연결 값**을 환경변수로 받습니다.

    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET       OAuth 클라이언트(데스크톱 앱)
    GOOGLE_REFRESH_GROWTH, GOOGLE_REFRESH_MEDICAL  계정별 연결 값(이름 뒷부분은 자유)

연결 값은 `tools/google_consent.py` 로 받습니다. 여기서는 값을 읽기만 하고 계산은 `googlemath` 가 합니다.
고객사가 어느 계정에 초대돼 있는지 몰라도 됩니다. 두 계정을 모두 훑어 도메인이 맞는 속성을 찾습니다.
"""

from __future__ import annotations

import os
import time
import urllib.parse
from datetime import date, timedelta
from typing import Any

import requests

from . import tables

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEARCH = "https://www.googleapis.com/webmasters/v3"
ADMIN = "https://analyticsadmin.googleapis.com/v1beta"
DATA = "https://analyticsdata.googleapis.com/v1beta"
SCOPES = ("https://www.googleapis.com/auth/webmasters.readonly", "https://www.googleapis.com/auth/analytics.readonly")
GA_METRICS = (("activeUsers", "활성 사용자"), ("totalUsers", "총 사용자"), ("newUsers", "신규 사용자"),
              ("sessions", "세션"), ("engagedSessions", "참여 세션"), ("engagementRate", "참여율"),
              ("keyEvents", "주요 이벤트"))
CHANNEL = "sessionDefaultChannelGroup"


class GoogleAccessError(RuntimeError):
    """연결·권한·조회 실패. 메시지에 연결 값이 들어가지 않게 씁니다."""


class Account:
    """읽기 전용 Google 연결 하나."""

    def __init__(self, label: str, token: str, http: requests.Session | None = None):
        self.label = label
        self._http = http or requests.Session()
        self._http.headers["Authorization"] = f"Bearer {token}"

    def call(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        delay = 2.0
        for attempt in range(4):
            response = self._http.request(method, url, timeout=60, **kwargs)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(delay)
                delay *= 2
                continue
            break
        if response.status_code in (401, 403):
            raise GoogleAccessError(f"권한 거절({response.status_code})")
        if not response.ok:
            raise GoogleAccessError(f"조회 실패({response.status_code})")
        return response.json()

    def pages(self, url: str, key: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        token = ""
        for _ in range(100):
            page = self.call("GET", url, params={"pageSize": 200, **({"pageToken": token} if token else {})})
            out += page.get(key, [])
            token = page.get("nextPageToken", "")
            if not token:
                return out
        raise GoogleAccessError("목록이 끝나지 않습니다")


def accounts(env: dict[str, str] | None = None) -> list[Account]:
    """환경변수의 연결 값마다 접근 토큰을 받아 옵니다. 만료된 계정은 건너뛰되 사유를 남깁니다."""
    env = dict(os.environ if env is None else env)
    client_id, secret = env.get("GOOGLE_CLIENT_ID", ""), env.get("GOOGLE_CLIENT_SECRET", "")
    names = sorted(name for name in env if name.startswith("GOOGLE_REFRESH_") and env[name])
    if not client_id or not secret or not names:
        raise GoogleAccessError("Google 연결 설정이 없습니다(GOOGLE_CLIENT_ID · GOOGLE_CLIENT_SECRET · GOOGLE_REFRESH_…).")
    out, problems = [], []
    for name in names:
        label = name.removeprefix("GOOGLE_REFRESH_").lower()
        response = requests.post(TOKEN_URL, timeout=30, data={
            "grant_type": "refresh_token", "refresh_token": env[name], "client_id": client_id, "client_secret": secret})
        if not response.ok:
            problems.append(f"{label} 계정 연결이 만료됐거나 취소됐습니다. 동의를 다시 받아야 합니다.")
            continue
        out.append(Account(label, response.json()["access_token"]))
    if not out:
        raise GoogleAccessError(" ".join(problems))
    out[0].problems = problems  # type: ignore[attr-defined]
    return out


def _month(period: str) -> dict[str, str]:
    start, end = tables.month_range(period)
    return {"start": start.isoformat(), "end": end.isoformat()}


def _site_domain(site: str) -> str:
    return tables.bare_domain(site.split(":", 1)[1] if site.startswith("sc-domain:") else site)


def search(found: list[Account], period: str, domain: str, wanted: str = "", today: date | None = None) -> dict[str, Any]:
    """Search Console. `wanted`(clients.json 의 search_property)가 있으면 그 속성만 씁니다."""
    domain = tables.bare_domain(domain)
    candidates: dict[str, Account] = {}
    errors = []
    for account in found:
        try:
            sites = account.call("GET", f"{SEARCH}/sites").get("siteEntry", [])
        except GoogleAccessError as exc:
            errors.append(f"{account.label}: {exc}")
            continue
        for site in sites:
            if site.get("permissionLevel") == "siteUnverifiedUser":
                continue
            url = site["siteUrl"]
            if (wanted and url == wanted) or (not wanted and _site_domain(url) == domain):
                candidates.setdefault(url, account)  # 두 계정에 같은 속성이 보여도 한 번만
    if not candidates:
        if not errors and not wanted:
            return {"absent": True}  # 두 계정을 끝까지 봤는데 없음 = 초대받지 않은 고객사. 그 영역을 비웁니다.
        reason = f"접근 가능한 Search Console 속성에서 {wanted or domain} 을 찾지 못했습니다(클릭 0건이 아니라 미확인)."
        return {"error": " ".join([reason, *errors])}
    if len(candidates) > 1:
        return {"error": "Search Console 속성이 여러 개입니다. clients.json 의 search_property 에 하나를 정해 주세요: "
                         + ", ".join(sorted(candidates))}
    prop, account = next(iter(candidates.items()))
    out: dict[str, Any] = {"property": prop}
    for key, month in (("previous", tables.shift(period, -1)), ("current", period)):
        span = _month(month)
        try:
            rows = account.call("POST", f"{SEARCH}/sites/{urllib.parse.quote(prop, safe='')}/searchAnalytics/query",
                                json={"startDate": span["start"], "endDate": span["end"], "dataState": "final"}).get("rows", [])
        except GoogleAccessError as exc:
            return {"error": f"Search Console {month}: {exc}"}
        if not rows:
            if key == "current":
                return {"error": f"Search Console 에 {month} 데이터가 없습니다(0건으로 적지 않습니다)."}
            continue  # 전월이 없으면 당월 값만 남깁니다.
        if key == "current" and (today or date.today()) <= date.fromisoformat(span["end"]) + timedelta(days=5):
            # 확정 데이터는 2~3일 늦게 들어옵니다. 말일까지 안 찼으면 한 달치인 것처럼 쓰지 않습니다.
            # (달이 끝난 지 오래면 보지 않습니다. 노출이 없던 날은 원래 행이 없기 때문입니다.)
            days = account.call("POST", f"{SEARCH}/sites/{urllib.parse.quote(prop, safe='')}/searchAnalytics/query",
                                json={"startDate": span["start"], "endDate": span["end"], "dataState": "final",
                                      "dimensions": ["date"], "rowLimit": 100}).get("rows", [])
            last = max((str(day["keys"][0]) for day in days), default="")
            if last < span["end"]:
                return {"error": f"Search Console 이 아직 {last or '첫날 이전'}까지만 집계됐습니다"
                                 "(말일 확정까지 2~3일 걸립니다). 며칠 뒤 '다시 생성'하면 들어갑니다."}
        row = rows[0]
        out[key] = {**span, "clicks": row["clicks"], "impressions": row["impressions"], "ctr": row["ctr"],
                    "position": row["position"]}
    return out


def _report(account: Account, prop: str, span: dict[str, str], *, channels: bool) -> list[dict[str, Any]]:
    body: dict[str, Any] = {"dateRanges": [{"startDate": span["start"], "endDate": span["end"]}], "limit": 100}
    if channels:
        body.update(dimensions=[{"name": CHANNEL}], metrics=[{"name": "sessions"}])
    else:
        body["metrics"] = [{"name": name} for name, _ in GA_METRICS]
    return account.call("POST", f"{DATA}/properties/{prop}:runReport", json=body).get("rows", [])


def ga(found: list[Account], period: str, domain: str, wanted: str = "") -> dict[str, Any]:
    """GA4. 웹 스트림 주소가 고객사 도메인인 속성을 찾습니다. `wanted` 는 숫자 속성 ID."""
    domain = tables.bare_domain(domain)
    candidates: dict[str, Account] = {}
    errors = []
    for account in found:
        try:
            summaries = account.pages(f"{ADMIN}/accountSummaries", "accountSummaries")
            for summary in summaries:
                for item in summary.get("propertySummaries", []):
                    prop = item["property"].split("/")[-1]
                    if prop in candidates:
                        continue
                    if wanted:
                        if prop == wanted:
                            candidates[prop] = account
                        continue
                    streams = account.pages(f"{ADMIN}/properties/{prop}/dataStreams", "dataStreams")
                    if any(tables.bare_domain(stream.get("webStreamData", {}).get("defaultUri", "")) == domain
                           for stream in streams):
                        candidates[prop] = account
        except GoogleAccessError as exc:
            errors.append(f"{account.label}: {exc}")
    if not candidates:
        if not errors and not wanted:
            return {"absent": True}
        reason = f"접근 가능한 GA4 속성에서 {wanted or domain} 을 찾지 못했습니다(방문 0명이 아니라 미확인)."
        return {"error": " ".join([reason, *errors])}
    if len(candidates) > 1:
        return {"error": "이 도메인의 GA4 속성이 여러 개입니다. clients.json 의 ga_property 에 하나를 정해 주세요: "
                         + ", ".join(sorted(candidates))}
    prop, account = next(iter(candidates.items()))
    out: dict[str, Any] = {"property_id": prop, "channel_dimension": CHANNEL}
    by_channel: dict[str, dict[str, float]] = {}
    for key, month in (("previous", tables.shift(period, -1)), ("current", period)):
        span = _month(month)
        try:
            rows = _report(account, prop, span, channels=False)
            channel_rows = _report(account, prop, span, channels=True)
        except GoogleAccessError as exc:
            return {"error": f"GA4 {month}: {exc}"}
        if not rows:
            if key == "current":
                return {"error": f"GA4 에 {month} 데이터가 없습니다(0명으로 적지 않습니다)."}
            continue
        values = [float(item["value"]) for item in rows[0]["metricValues"]]
        out[key] = {**span, "metrics": {label: value for (_, label), value in zip(GA_METRICS, values, strict=True)}}
        for row in channel_rows:
            by_channel.setdefault(row["dimensionValues"][0]["value"], {})[key] = float(row["metricValues"][0]["value"])
    # 전월을 읽었는데 그 채널이 없으면 0회(측정됨)이고, 전월 자체가 없으면 미측정입니다.
    out["channels"] = [{"name": name, "previous": values.get("previous", 0.0) if "previous" in out else None,
                        "current": values["current"]} for name, values in by_channel.items() if "current" in values]
    return out


def collect(found: list[Account], period: str, settings: dict[str, str]) -> dict[str, Any]:
    """`workspace.convert('google', …)` 에 그대로 넣는 원본."""
    domain = settings.get("domain", "")
    if not domain:
        raise ValueError("clients.json 에 이 고객사의 공식 도메인(domain)이 없습니다. 먼저 등록하세요.")
    scope = settings.get("google", "auto")
    raw: dict[str, Any] = {}
    if scope in ("auto", "search"):
        raw["search"] = search(found, period, domain, settings.get("search_property", ""))
    if scope in ("auto", "ga"):
        raw["ga"] = ga(found, period, domain, settings.get("ga_property", ""))
    problems = getattr(found[0], "problems", [])
    for name, label in (("search", "Search Console"), ("ga", "GA4")):
        service = raw.get(name)
        if not service or not problems:
            continue
        # 연결이 끊긴 계정이 있으면 '없음'으로 단정할 수 없습니다. 그 계정에 초대돼 있을 수 있습니다.
        if service.pop("absent", False):
            service["error"] = f"{label} 속성을 찾지 못했는데, 확인하지 못한 계정이 있습니다(미확인)."
        if service.get("error"):
            service["error"] = " ".join([service["error"], *problems])
    return raw
