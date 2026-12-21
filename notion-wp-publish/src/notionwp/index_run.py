"""색인 요청 루틴 — 서버(leadgen-automation)에서 하루 세 번(09·20·22시) 돕니다.

aside(맥북) 루틴의 규칙을 그대로 옮겼습니다.

  · 대상: 위키 프로젝트 표의 Medical·진행 중 고객사 → 피드백 플래너 → 색인 요청 '대기'
    (지난 회차에 할당량에 막힌 '개수 제한' 행이 먼저)  ※ index_targets.py
  · 한 회차 최대 20행(두 계정 합산), 요청 사이 최소 120초
  · 먼저 URL 검사. 이미 등록돼 있으면 재요청하지 않고 '완료'
  · 할당량 초과면 3분 → 5분 뒤 같은 URL 재시도(총 3번). 그래도 안 되면 '개수 제한'
    세 URL 연속으로 막히면 그 계정은 이번 회차 중단, 남은 행은 '개수 제한'
    다른 계정으로 돌려서 요청하지 않습니다.
  · 두 계정 어디에도 속성이 없으면 '오류' + "속성 없음" 댓글
    로그인 문제는 속성 없음이 아닙니다 — 행을 건드리지 않고 다음 회차에 다시 합니다.
  · 노션에는 댓글(+스크린샷) → 상태 → 다시 읽어 확인 순서로 씁니다.
    쓰기 직전에 행을 다시 읽어 사람이 바꿨으면 손대지 않습니다.
  · 마지막에 한 번 더 훑어 실행 중 새로 생긴 행도 처리합니다.

같은 URL 을 두 번 요청하지 않도록 상태 파일($LG_HOME/state/index-request.json)에
요청 기록·찾은 속성·마지막 요청 시각을 남깁니다.

실행:
  python -m notionwp.index_run              # 실제 실행
  python -m notionwp.index_run --dry-run    # 브라우저 없이 대상만 보기
  python -m notionwp.index_run --check      # 로그인·URL 검사까지만 (요청·노션 쓰기 없음)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import index_targets as it
from .gsc import ACCOUNTS, Console, Inspection, LoginError, lg_home
from .notion_api import NotionError
from .runlog import KST, Summary

log = logging.getLogger(__name__)

MAX_ROWS = 20
SPACING = 120
QUOTA_WAITS = (180, 300)  # 첫 시도 뒤 3분, 두 번째 뒤 5분
QUOTA_STOP = 3  # 연속으로 막힌 URL 수
#: 이 시간이 지나면 새 행을 시작하지 않습니다. 남은 행은 '대기' 그대로 다음 회차가 합니다.
BUDGET_MIN = 110
#: 검사 화면을 못 읽는 일이 회차를 넘어 이만큼 반복되면 '오류' 로 둡니다.
FLAKY_LIMIT = 3
#: 이 기간 안에 이미 요청한 URL 은 다시 요청하지 않습니다(노션 기록만 맞춥니다).
EVIDENCE_DAYS = 14

STAGE = "색인 요청"
ACCOUNT_ORDER = ("growth", "medical")

#: aside 가 쓰던 계정·속성 (MEMORY.md). 새 도메인은 실행 중에 찾아 상태 파일에 더합니다.
KNOWN_PROPERTIES: list[tuple[str, str]] = [
    ("growth", "sc-domain:champodonamu.com"),
    ("growth", "sc-domain:clearseouleye.com"),
    ("growth", "https://www.shesmedi.co.kr/blog/"),
    ("growth", "https://becomeps.com/"),
    ("growth", "sc-domain:cheongdam.group"),
    ("medical", "https://peakpilateskr.com/"),
    ("medical", "https://corp.daese.co.kr/"),
]

#: 'co.kr' 처럼 두 칸짜리 최상위 도메인.
_SECOND_LEVEL = {"co", "or", "ac", "go", "ne", "re", "pe", "com", "net", "org"}


def _host(url: str) -> str:
    m = re.match(r"^https?://([^/?#]+)", url.strip(), re.I)
    return re.sub(r":\d+$", "", m.group(1).lower()) if m else ""


def root_domain(host: str) -> str:
    parts = host.removeprefix("www.").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def covers(resource: str, url: str) -> bool:
    """속성이 이 URL 을 담는가 (서치콘솔 규칙: 도메인 속성은 하위 도메인까지, URL 접두어는 그대로)."""
    if resource.startswith("sc-domain:"):
        domain = resource.removeprefix("sc-domain:").lower()
        host = _host(url)
        return host == domain or host.endswith("." + domain)
    return url.startswith(resource) or url.rstrip("/") + "/" == resource


def candidates(url: str) -> list[str]:
    """속성을 모를 때 두드려 볼 후보 — 좁은 것부터."""
    host = _host(url)
    if not host:
        return []
    scheme = "http" if url.lower().startswith("http://") else "https"
    out = []
    path = re.sub(r"^https?://[^/]+", "", url).split("?")[0]
    first = path.strip("/").split("/")[0] if path.strip("/") else ""
    if first and "/" in path.strip("/"):
        out.append(f"{scheme}://{host}/{first}/")
    out.append(f"{scheme}://{host}/")
    bare = host.removeprefix("www.")
    alt = bare if host.startswith("www.") else "www." + host
    if alt.count(".") >= 1 and host.count(".") >= 1:
        out.append(f"{scheme}://{alt}/")
    out.append(f"sc-domain:{root_domain(host)}")
    seen: set[str] = set()
    return [c for c in out if not (c in seen or seen.add(c))]


# ── 상태 파일 ──────────────────────────────────────────────────────────────


class State:
    def __init__(self, path: Path):
        self.path = path
        try:
            self.data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("properties", [])
        self.data.setdefault("evidence", {})
        self.data.setdefault("flaky", {})
        self.data.setdefault("last_request_at", 0)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    # 속성
    def properties(self) -> list[tuple[str, str]]:
        learned = [(p["account"], p["resource"]) for p in self.data["properties"]]
        return learned + [p for p in KNOWN_PROPERTIES if p not in learned]

    def learn(self, account: str, resource: str) -> None:
        entry = {"account": account, "resource": resource}
        if entry not in self.data["properties"]:
            self.data["properties"].append(entry)
            self.save()

    def forget(self, account: str, resource: str) -> None:
        self.data["properties"] = [
            p for p in self.data["properties"] if (p["account"], p["resource"]) != (account, resource)
        ]
        self.data.setdefault("forgotten", [])
        if [account, resource] not in self.data["forgotten"]:
            self.data["forgotten"].append([account, resource])
        self.save()

    def lookup(self, url: str) -> tuple[str, str] | None:
        forgotten = {tuple(x) for x in self.data.get("forgotten", [])}
        hits = [p for p in self.properties() if p not in forgotten and covers(p[1], url)]
        if not hits:
            return None
        # URL 접두어 속성(더 좁은 것)이 먼저, 그다음 계정 순서
        hits.sort(key=lambda p: (p[1].startswith("sc-domain:"), -len(p[1]), ACCOUNT_ORDER.index(p[0])))
        return hits[0]

    # 요청 기록
    @staticmethod
    def key(page_id: str, url: str) -> str:
        return f"{page_id}|{url}"

    def requested_recently(self, page_id: str, url: str, now: float) -> dict[str, Any] | None:
        ev = self.data["evidence"].get(self.key(page_id, url))
        if ev and ev.get("state") == "requested" and now - ev.get("at", 0) < EVIDENCE_DAYS * 86400:
            return ev
        return None

    def remember(self, page_id: str, url: str, state: str, account: str, now: float) -> None:
        self.data["evidence"][self.key(page_id, url)] = {"state": state, "account": account, "at": now}
        cutoff = now - 60 * 86400
        self.data["evidence"] = {k: v for k, v in self.data["evidence"].items() if v.get("at", 0) >= cutoff}
        self.save()

    def mark_recorded(self, page_id: str, url: str) -> None:
        ev = self.data["evidence"].get(self.key(page_id, url))
        if ev is not None and not ev.get("recorded"):
            ev["recorded"] = True
            self.save()

    def flaky(self, page_id: str, url: str) -> int:
        key = self.key(page_id, url)
        self.data["flaky"][key] = self.data["flaky"].get(key, 0) + 1
        self.save()
        return self.data["flaky"][key]

    def clear_flaky(self, page_id: str, url: str) -> None:
        if self.data["flaky"].pop(self.key(page_id, url), None) is not None:
            self.save()


# ── 결과 ───────────────────────────────────────────────────────────────────

DONE_REQUESTED = "요청 완료"
DONE_ALREADY = "이미 색인"
LIMITED = "개수 제한"
MISSING = "속성 없음"
ERROR = "오류"
AUTH = "계정 인증 필요"
DEFERRED = "다음 회차로 이월"
SKIPPED = "건너뜀"


@dataclass
class Outcome:
    row: it.Row
    result: str
    note: str = ""
    warnings: list[str] = field(default_factory=list)
    #: 일시 오류일 때 서치콘솔 화면. 실행 로그에 붙여 서버 밖에서도 어디서 멈췄는지 보게 합니다.
    shot: str = ""

    @property
    def done(self) -> bool:
        return self.result in (DONE_REQUESTED, DONE_ALREADY)


# ── 노션 쓰기 ──────────────────────────────────────────────────────────────


#: aside·서버가 남긴 색인 댓글 머리말. aside 는 문구를 여러 번 바꿔 왔으므로 머리말로 알아봅니다.
ROUTINE_COMMENT = re.compile(r"\[(?:Aside|서버) 자동 색인 (?:요청|확인)\]")
NOT_DONE_COMMENT = re.compile(r"\]\s*(?:오류|개수 제한)|속성 없음|할당량")


def is_done_comment(text: str) -> bool:
    """루틴이 이 행을 '완료' 처리하며 남긴 댓글인가 (요청함·이미 색인 등). 오류·개수 제한 댓글은 아님."""
    return bool(ROUTINE_COMMENT.search(text)) and not NOT_DONE_COMMENT.search(text)


COMMENT_HEAD = "[서버 자동 색인 요청]"


class Recorder:
    """댓글(+스크린샷) → 상태 → 다시 읽어 확인."""

    def __init__(self, notion, *, write: bool = True, now: Callable[[], float] = time.time):
        self.notion = notion
        self.write = write
        self.now = now

    def done_before(self, page_id: str, url: str) -> bool:
        """이 URL 을 루틴(aside·서버)이 이미 '완료' 처리한 댓글이 있는가."""
        target = url.rstrip("/")
        cursor = None
        while True:
            params = {"block_id": page_id, "page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            try:
                data = self.notion._request("GET", "/comments", params=params)
            except NotionError as exc:
                log.warning("댓글을 읽지 못해 되돌림 여부를 모릅니다: %s", str(exc)[:150])
                return False
            for c in data.get("results", []):
                text = "".join(x.get("plain_text") or (x.get("text") or {}).get("content", "") for x in c.get("rich_text", []))
                if is_done_comment(text) and target in text:
                    return True
            if not data.get("has_more"):
                return False
            cursor = data.get("next_cursor")

    def head(self, row: it.Row, value: str, account: str = "", resource: str = "") -> str:
        when = datetime.fromtimestamp(self.now(), KST).replace(microsecond=0).isoformat()
        parts = [f"{COMMENT_HEAD} {value}", f"처리시각: {when}"]
        if account:
            parts.append(f"계정: {ACCOUNTS.get(account, account)}")
        if resource:
            parts.append(f"속성: {resource}")
        parts.append(f"URL: {row.url}")
        return " / ".join(parts)

    def comment(self, page_id: str, text: str, shot: str = "") -> str:
        """남긴 댓글 방식을 돌려줍니다 (경고문 또는 빈 문자열)."""
        body: dict[str, Any] = {
            "parent": {"page_id": page_id},
            "rich_text": [{"type": "text", "text": {"content": text[:1900]}}],
        }
        if shot and Path(shot).is_file():
            try:
                uid = self.notion.upload_file(Path(shot).read_bytes(), Path(shot).name, "image/png")
                self.notion._request(
                    "POST", "/comments",
                    json={**body, "attachments": [{"type": "file_upload", "file_upload_id": uid}]},
                )
                return ""
            except NotionError as exc:
                log.warning("스크린샷 댓글 실패, 글만 남깁니다: %s", exc)
            body["rich_text"][0]["text"]["content"] = (text + " (스크린샷 첨부 실패)")[:1900]
        try:
            self.notion._request("POST", "/comments", json=body)
            return ""
        except NotionError as exc:
            log.warning("댓글을 남기지 못했습니다: %s", exc)
            if "403" in str(exc) or "restricted" in str(exc):
                return "노션 연결에 '댓글 삽입' 권한이 없어 댓글을 못 남김"
            return f"댓글 실패: {str(exc)[:120]}"

    def record(self, row: it.Row, kind: str, value: str, text: str, shot: str = "", *,
               account: str = "", resource: str = "") -> list[str]:
        """행에 결과를 남깁니다. 경고 목록을 돌려줍니다."""
        text = f"{self.head(row, value, account, resource)}\n{text}"
        if not self.write:
            log.info("(쓰기 생략) %s → %s · %s", row.url, value, text)
            return []
        url, current, _ = it.read_row(self.notion, row.page_id)
        if url != row.url or current not in it.RETRY_VALUES:
            msg = f"처리 중 사람이 행을 바꿔서 기록하지 않음 (지금: URL {'같음' if url == row.url else '바뀜'}, 색인 요청 '{current}')"
            log.warning("%s — %s", row.url, msg)
            return [msg]
        warnings = []
        warn = self.comment(row.page_id, text, shot)
        if warn:
            warnings.append(warn)
        shape = {"status": {"status": {"name": value}}}.get(kind, {"select": {"name": value}})
        self.notion.update_page(row.page_id, {it.INDEX_PROP: shape})
        _, after, _ = it.read_row(self.notion, row.page_id)
        if after != value:
            warnings.append(f"상태를 '{value}' 로 바꿨는데 다시 읽으니 '{after}'")
        return warnings


# ── 실행 ───────────────────────────────────────────────────────────────────


class Runner:
    def __init__(
        self,
        notion,
        console_factory: Callable[[str], Any] = Console,
        state: State | None = None,
        *,
        request: bool = True,
        write: bool = True,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
        max_rows: int = MAX_ROWS,
        budget_min: float = BUDGET_MIN,
    ):
        self.notion = notion
        self.factory = console_factory
        self.state = state or State(lg_home() / "state" / "index-request.json")
        self.request = request
        self.recorder = Recorder(notion, write=write, now=now)
        self.sleep = sleep
        self.now = now
        self.max_rows = max_rows
        self.deadline = now() + budget_min * 60
        self.stack = ExitStack()
        self.consoles: dict[str, Any] = {}
        self.auth_failed: dict[str, str] = {}
        self.stopped: set[str] = set()
        self.quota_streak = {k: 0 for k in ACCOUNTS}
        self.outcomes: list[Outcome] = []
        self.projects: list[it.Project] = []
        self.attempted = 0

    # 브라우저
    def console(self, key: str):
        if key in self.auth_failed:
            raise LoginError(self.auth_failed[key])
        if key not in self.consoles:
            # 로그인에 실패한 계정의 브라우저는 바로 닫습니다(엔진·프로필을 붙잡고 있지 않게).
            with ExitStack() as attempt:
                try:
                    c = attempt.enter_context(self.factory(key))
                    c.ensure_login()
                except LoginError as exc:
                    self.auth_failed[key] = str(exc)
                    log.error("[%s] %s", key, exc)
                    raise
                self.stack.push(attempt.pop_all())
            self.consoles[key] = c
        return self.consoles[key]

    def relogin(self, key: str) -> bool:
        """검사 화면이 로그인 화면으로 넘어갔을 때. 첫 화면만 보는 판정(ensure_login)은 통과할 수 있어,
        판정을 건너뛰고 로그인 절차를 직접 밟습니다(이미 로그인돼 있으면 바로 끝납니다)."""
        try:
            self.consoles[key].login()
            return True
        except LoginError as exc:
            self.auth_failed[key] = str(exc)
            log.error("[%s] %s", key, exc)
            return False

    def inspect(self, key: str, resource: str, url: str) -> Inspection:
        c = self.console(key)
        try:
            return c.inspect(resource, url)
        except LoginError as first:
            log.warning("[%s] %s — 다시 로그인합니다", key, first)
            # 실행 중에 로그인이 풀렸으면 한 번 다시 로그인합니다.
            if not self.relogin(key):
                raise LoginError(self.auth_failed[key])
            try:
                return c.inspect(resource, url)
            except LoginError as exc:
                # 로그인 절차는 통과하는데 검사 화면이 또 막혔습니다. 행마다 되풀이하지 않고,
                # 이 계정은 이번 회차에 멈추고 사람에게 알립니다(실행 로그 🔑).
                self.auth_failed[key] = f"로그인 절차는 통과했지만 URL 검사 화면이 열리지 않습니다 — {exc}"
                log.error("[%s] %s", key, self.auth_failed[key])
                raise LoginError(self.auth_failed[key]) from exc

    # 속성 찾기
    def probe(self, url: str) -> tuple[str, str, Inspection] | str:
        """(계정, 속성, 검사 결과) 또는 MISSING / AUTH."""
        auth_unknown = False
        for key in ACCOUNT_ORDER:
            try:
                self.console(key)
            except LoginError:
                auth_unknown = True
                continue
            for resource in candidates(url):
                try:
                    result = self.inspect(key, resource, url)
                except LoginError:
                    auth_unknown = True
                    break
                if result.state in ("indexed", "not_indexed"):
                    log.info("속성 찾음: %s → %s (%s)", url, resource, key)
                    self.state.learn(key, resource)
                    return key, resource, result
        return AUTH if auth_unknown else MISSING

    # 행 하나
    def process(self, row: it.Row, kind: str) -> Outcome:
        url, current, type_value = it.read_row(self.notion, row.page_id)
        if url != row.url or not it.is_eligible(url, current, type_value):
            return Outcome(row, SKIPPED, "처리 전에 행이 바뀜")
        row.index_value = current

        # 이미 '완료' 처리했던 행이 다시 '대기' 면, 글을 고쳐 재색인을 받으려고 사람이 되돌린 것입니다.
        # 이때는 구글에 이미 등록돼 있어도 다시 요청합니다.
        reverted = current == it.WAITING and self.recorder.done_before(row.page_id, row.url)

        ev = self.state.requested_recently(row.page_id, row.url, self.now())
        # 요청은 했는데 노션 기록이 끝나지 않았던 행(recorded 없음)은 되돌림이 아니라 기록 마무리만 합니다.
        if ev and (not reverted or not ev.get("recorded")):
            day = datetime.fromtimestamp(ev["at"], KST).strftime("%Y-%m-%d")
            warns = self.recorder.record(
                row, kind, it.DONE, f"{day}에 이미 색인 생성을 요청한 기록이 있어 재요청 생략", account=ev["account"]
            )
            self.state.mark_recorded(row.page_id, row.url)
            return Outcome(row, DONE_ALREADY, "요청 기록 있음", warns)

        found = self.state.lookup(row.url)
        inspection: Inspection | None = None
        for _ in range(2):
            if found is None:
                probed = self.probe(row.url)
                if probed == MISSING:
                    domain = _host(row.url).removeprefix("www.")
                    text = (f"속성 없음: {domain}이 growth@lead-gen.team 및 medical@lead-gen.team 계정 "
                            "Search Console에 미등록. 속성 추가 및 소유권 확인 필요")
                    return Outcome(row, MISSING, domain, self.recorder.record(row, kind, it.ERROR, text))
                if probed == AUTH:
                    return Outcome(row, AUTH, "속성을 찾으려면 로그인이 필요함")
                key, resource, inspection = probed
            else:
                key, resource = found

            if key in self.stopped:
                return self.limited(row, kind, key, "", "이 계정은 이번 회차에 할당량이 계속 막혀 중단")
            try:
                inspection = inspection or self.inspect(key, resource, row.url)
            except LoginError:
                return Outcome(row, AUTH, ACCOUNTS[key])
            if inspection.state in ("no_access", "not_in_property") and found is not None:
                # 저장해 둔 속성이 더 이상 맞지 않습니다(권한 해제·속성 삭제). 다시 찾습니다.
                log.warning("%s 속성 %s 가 맞지 않아 다시 찾습니다 (%s)", key, resource, inspection.state)
                self.state.forget(key, resource)
                found, inspection = None, None
                continue
            break

        if inspection.state not in ("indexed", "not_indexed"):
            return self.flaky(row, kind, inspection, "URL 검사")
        # 일시 오류 횟수는 여기서 지우지 않습니다. URL 검사는 되는데 '색인 생성 요청' 단계에서 계속
        # 막히는 경우(대세, 2026-12)에 매 회차 1/3 으로만 찍혀 횟수가 쌓이지 않았습니다.
        # 요청이 끝나거나(완료·이미 색인·할당량) 할 때만 run() 에서 지웁니다.

        email = ACCOUNTS[key]
        if inspection.state == "indexed" and not reverted:
            warns = self.recorder.record(row, kind, it.DONE, "이미 색인된 상태 확인, 재요청 생략", inspection.screenshot,
                                         account=key, resource=resource)
            return Outcome(row, DONE_ALREADY, email, warns)

        if not self.request:
            what = "재요청 예정(대기로 되돌린 행)" if reverted else "요청하지 않음"
            return Outcome(row, DEFERRED, f"{what}(--check) · {email} · {resource}")
        try:
            return self.request_indexing(row, kind, key, resource, reverted=reverted)
        except LoginError:
            return Outcome(row, AUTH, f"{email} 요청 중 로그인이 풀림")

    def request_indexing(self, row: it.Row, kind: str, key: str, resource: str, *, reverted: bool = False) -> Outcome:
        c = self.console(key)
        email = ACCOUNTS[key]
        waits = (0,) + QUOTA_WAITS
        transient_used = False
        last = None
        attempt = 0
        while attempt < len(waits):
            if waits[attempt]:
                log.info("할당량 초과 — %d분 뒤 같은 URL 재시도", waits[attempt] // 60)
                self.sleep(waits[attempt])
            gap = self.state.data["last_request_at"] + SPACING - self.now()
            if gap > 0:
                self.sleep(gap)
            if attempt or transient_used:
                inspection = self.inspect(key, resource, row.url)  # 결과 창이 닫혔으니 다시 엽니다
                if inspection.state == "indexed" and not reverted:
                    warns = self.recorder.record(row, kind, it.DONE, "이미 색인된 상태 확인, 재요청 생략",
                                                 inspection.screenshot, account=key, resource=resource)
                    return Outcome(row, DONE_ALREADY, email, warns)
            last = c.request_indexing()
            self.state.data["last_request_at"] = self.now()
            self.state.save()

            if last.state == "requested":
                self.quota_streak[key] = 0
                self.state.remember(row.page_id, row.url, "requested", key, self.now())
                text = ("색인 생성 재요청 완료 — '대기'로 되돌린 행이라 이미 등록된 URL도 다시 요청했습니다"
                        if reverted else "색인 생성 요청 완료")
                warns = self.recorder.record(row, kind, it.DONE, text, last.screenshot, account=key, resource=resource)
                if not any("사람이 행을 바꿔서" in w for w in warns):
                    self.state.mark_recorded(row.page_id, row.url)
                return Outcome(row, DONE_REQUESTED, email + (" · 재요청" if reverted else ""), warns)
            if last.state in ("transient", "error") and not transient_used:
                transient_used = True  # '문제가 발생했습니다' 는 한 번 더
                continue
            if last.state != "quota":
                break
            attempt += 1

        if last is not None and last.state == "quota":
            self.quota_streak[key] += 1
            if self.quota_streak[key] >= QUOTA_STOP:
                log.warning("[%s] %d개 URL 연속 할당량 초과 — 이번 회차는 이 계정을 멈춥니다", email, QUOTA_STOP)
                self.stopped.add(key)
            return self.limited(row, kind, key, last.screenshot, "할당량 초과 — 3번 시도 후 다음 회차에 다시 요청")
        return self.flaky(row, kind, last, "색인 생성 요청")

    def limited(self, row: it.Row, kind: str, key: str, shot: str, why: str) -> Outcome:
        if row.index_value == it.LIMITED:
            return Outcome(row, LIMITED, why)  # 이미 '개수 제한' — 댓글을 또 달지 않습니다
        warns = self.recorder.record(row, kind, it.LIMITED, why, shot, account=key)
        return Outcome(row, LIMITED, why, warns)

    def flaky(self, row: it.Row, kind: str, result: Any, stage: str = "") -> Outcome:
        text = getattr(result, "text", "") or getattr(result, "state", "")
        shot = getattr(result, "screenshot", "") or ""
        where = f"{stage} 단계" if stage else "서치콘솔 화면"
        count = self.state.flaky(row.page_id, row.url)
        if count >= FLAKY_LIMIT:
            warns = self.recorder.record(
                row, kind, it.ERROR,
                f"{where}에서 {count}회 연속 막혀 멈춤: {text[:200]}",
                shot,
            )
            return Outcome(row, ERROR, f"{where}에서 {count}회 연속 실패: {text[:180]}", warns, shot=shot)
        return Outcome(row, ERROR, f"일시 오류({where}) — 다음 회차 재시도 ({count}/{FLAKY_LIMIT}): {text[:150]}",
                       shot=shot)

    # 회차
    def targets(self) -> list[tuple[it.Row, str]]:
        self.projects = it.scan(self.notion)
        rows = []
        for project in self.projects:
            for planner in project.planners:
                rows += [(r, planner.index_kind) for r in planner.eligible]
        # 지난 회차에 막힌 행이 먼저
        rows.sort(key=lambda rk: rk[0].index_value != it.LIMITED)
        return rows

    def run(self) -> list[Outcome]:
        seen: set[str] = set()
        with self.stack:
            for rescan in (False, True):
                todo = [(r, k) for r, k in self.targets() if r.page_id not in seen]
                if rescan and todo:
                    log.info("마지막 확인에서 새 대상 %d개", len(todo))
                for row, kind in todo:
                    seen.add(row.page_id)
                    if self.attempted >= self.max_rows:
                        self.outcomes.append(Outcome(row, DEFERRED, f"한 회차 {self.max_rows}행 상한"))
                        continue
                    if self.now() > self.deadline:
                        self.outcomes.append(Outcome(row, DEFERRED, "회차 시간 초과"))
                        continue
                    try:
                        outcome = self.process(row, kind)
                    except NotionError as exc:
                        outcome = Outcome(row, ERROR, f"노션 오류: {str(exc)[:200]}")
                    except Exception as exc:  # noqa: BLE001 - 한 행 때문에 회차 전체를 버리지 않습니다
                        log.exception("처리 실패: %s", row.url)
                        outcome = Outcome(row, ERROR, f"{type(exc).__name__}: {str(exc)[:200]}")
                    if outcome.result in (DONE_REQUESTED, DONE_ALREADY, LIMITED):
                        self.state.clear_flaky(row.page_id, row.url)
                    if outcome.result != SKIPPED:
                        self.attempted += 1
                    log.info("%s · %s → %s %s", row.client, row.url, outcome.result, outcome.note)
                    self.outcomes.append(outcome)
        return self.outcomes


# ── 요약 ───────────────────────────────────────────────────────────────────


def summarize(runner: Runner) -> tuple[str, Summary]:
    outs = [o for o in runner.outcomes if o.result != SKIPPED]
    done = [o for o in outs if o.done]
    pending = [o for o in outs if not o.done]
    by = lambda name: sum(1 for o in pending if o.result == name)  # noqa: E731

    lines = [f"당일 총 색인 필요 링크 수: {len(outs)}개"]
    for project in runner.projects:
        n = sum(1 for o in outs if o.row.client == project.name)
        lines.append(f"- {project.name}: {n}개")
    lines.append(f"당일 총 색인 완료 링크 수: {len(done)}개"
                 + (f" (요청 {sum(o.result == DONE_REQUESTED for o in done)}개 / 이미 색인 {sum(o.result == DONE_ALREADY for o in done)}개)" if done else ""))
    detail = f"개수 제한 {by(LIMITED)}개 / 오류 {by(ERROR)}개 / 속성 없음 {by(MISSING)}개"
    extra = [(AUTH, by(AUTH)), (DEFERRED, by(DEFERRED))]
    detail += "".join(f" / {name} {n}개" for name, n in extra if n)
    lines.append(f"당일 총 색인 미완료 링크 수: {len(pending)}개 ({detail})")

    notes = []
    for key, msg in runner.auth_failed.items():
        notes.append(f"🔑 {ACCOUNTS[key]} 로그인 실패 — {msg[:300]}")
    for key in runner.stopped:
        notes.append(f"⛔ {ACCOUNTS[key]} 할당량이 계속 막혀 이번 회차 중단")
    for project in runner.projects:
        if project.problem:
            notes.append(f"⚠️ {project.name}: {project.problem}")
        for planner in project.planners:
            if planner.problem and "칸 없음" not in planner.problem:
                notes.append(f"⚠️ {project.name} · {planner.title}: {planner.problem}")
    for o in outs:
        mark = "✅" if o.done else "⏸"
        lines_note = f"{mark} {o.row.client} · {o.row.url} — {o.result}"
        if o.note and not o.done:
            lines_note += f" ({o.note[:150]})"
        notes.append(lines_note)
        notes += [f"⚠️ {o.row.url} — {w}" for w in o.warnings]

    text = "\n".join(lines + ([""] + notes if notes else []))
    if runner.auth_failed and not done:
        result = "실패"
    elif pending and done:
        result = "부분 성공"
    elif pending:
        result = "실패" if any(o.result in (ERROR, MISSING, AUTH) for o in pending) else "부분 성공"
    elif done:
        result = "성공"
    else:
        result = "실패" if runner.auth_failed else "대상 없음"
    return text, Summary(result=result, count=len(done), detail=text)


LOGIN_HELP = """\
{email} 로그인 다시 하는 법 (한 번만 하면 됩니다)
  1) 맥북 터미널:  ssh -L 6080:localhost:6080 root@158.247.222.238
  2) 그 창에서:    sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/gsc-screen-login.sh {account}
  3) 맥북 브라우저: http://localhost:6080/vnc.html → 연결 → 구글이 묻는 확인만 마치기
로그인이 막힌 동안 행은 건드리지 않았으니, 로그인 후 다음 회차가 이어서 처리합니다."""


def log_title(when: str, *, auth_failed=(), check: bool = False, aborted: bool = False) -> str:
    parts = [when, STAGE]
    if check:
        parts.append("(시험)")
    if auth_failed:
        parts.append("🔑 로그인 필요 — " + ", ".join(ACCOUNTS[k] for k in auth_failed))
    elif aborted:
        parts.append("❌ 실행 중단")
    return " ".join(parts)


def _units(ch: str) -> int:
    """노션은 글자 수를 UTF-16 단위로 셉니다. 이모지 같은 글자는 2로 셉니다."""
    return 2 if ord(ch) > 0xFFFF else 1


def _chunks(text: str, size: int = 1900) -> list[str]:
    """노션 글 칸 한 개 한도(2000)를 넘지 않게 나눕니다."""
    out, cur, n = [], [], 0
    for ch in text:
        u = _units(ch)
        if n + u > size:
            out.append("".join(cur))
            cur, n = [], 0
        cur.append(ch)
        n += u
    if cur:
        out.append("".join(cur))
    return out or [""]


def _rich(text: str, max_items: int = 20) -> list[dict[str, Any]]:
    """속성 칸용 글. 길면 여러 조각으로 나눠 넣습니다(조각마다 2000 한도)."""
    return [{"type": "text", "text": {"content": c}} for c in _chunks(text)[:max_items]]


def _para(text: str) -> dict[str, Any]:
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}}


def log_blocks(text: str, auth_failed=(), mention_ids=()) -> list[dict[str, Any]]:
    """실행 로그 행의 본문. 로그인 문제면 맨 위에 @멘션 — 노션 알림이 갑니다."""
    blocks: list[dict[str, Any]] = []
    if auth_failed:
        rich: list[dict[str, Any]] = [
            {"type": "mention", "mention": {"type": "user", "user": {"id": i}}} for i in mention_ids
        ]
        rich.append({"type": "text", "text": {"content": " 구글 로그인이 풀려 색인 요청을 못 했습니다. 아래 방법으로 다시 로그인해 주세요."}})
        blocks.append({"object": "block", "type": "callout", "callout": {
            "rich_text": rich, "icon": {"type": "emoji", "emoji": "🔑"}, "color": "red_background"}})
        for key in auth_failed:
            blocks.append(_para(LOGIN_HELP.format(email=ACCOUNTS[key], account=key)))
    blocks += [_para(c) for c in _chunks(text)]
    return blocks[:90]


def notion_user_ids(notion, emails: list[str]) -> list[str]:
    """알림 받을 사람(MAIL_TO)의 노션 사용자 id. 못 찾으면 빈 목록."""
    wanted = {e.lower() for e in emails}
    if not wanted:
        return []
    users, cursor = [], None
    try:
        while True:
            data = notion._request("GET", "/users", params={"page_size": 100, **({"start_cursor": cursor} if cursor else {})})
            users += data.get("results", [])
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
    except NotionError as exc:
        log.warning("노션 사용자 목록을 못 읽어 @멘션을 생략합니다: %s", str(exc)[:150])
        return []
    return [u["id"] for u in users if ((u.get("person") or {}).get("email") or "").lower() in wanted]


SHORT_NOTE = "상세 기록을 노션이 받지 않아 앞부분만 남겼습니다. 전체는 서버 기록 파일을 보세요.\n\n"


def shot_blocks(notion, shots, limit: int = 5) -> list[dict[str, Any]]:
    """일시 오류 화면을 실행 로그 본문에 붙입니다. 서버에 들어가지 않고도 어디서 막혔는지 봅니다."""
    blocks: list[dict[str, Any]] = []
    for caption, path in [(c, p) for c, p in shots if p and Path(p).is_file()][:limit]:
        try:
            uid = notion.upload_file(Path(path).read_bytes(), Path(path).name, "image/png")
        except Exception as exc:  # noqa: BLE001 - 화면을 못 붙여도 로그는 남깁니다
            log.warning("오류 화면을 올리지 못했습니다: %s", str(exc)[:150])
            continue
        blocks.append({"object": "block", "type": "image", "image": {
            "type": "file_upload", "file_upload": {"id": uid},
            "caption": [{"type": "text", "text": {"content": caption[:1900]}}]}})
    if blocks:
        blocks.insert(0, {"object": "block", "type": "heading_3", "heading_3": {
            "rich_text": [{"type": "text", "text": {"content": "오류 화면 (서치콘솔)"}}]}})
    return blocks


def write_runlog(notion, summary: Summary, minutes: float | None, *, auth_failed=(), check: bool = False,
                 aborted: bool = False, title: str = "", shots=()) -> None:
    """자동화 운영센터 › '발행 URL 자동 색인 요청 실행 로그' 에 회차마다 한 줄."""
    defaults = json.loads((Path(__file__).resolve().parents[2] / "config" / "defaults.json").read_text(encoding="utf-8"))
    db = defaults.get("index_run_log", {}).get("database_id", "")
    if not db:
        return
    now = datetime.now(KST).replace(microsecond=0)
    title = title or log_title(f"{now:%Y-%m-%d %H:%M}", auth_failed=auth_failed, check=check, aborted=aborted)
    emails = [a.strip() for a in os.environ.get("MAIL_TO", "").split(",") if a.strip()]
    mentions = notion_user_ids(notion, emails) if auth_failed else []
    props: dict[str, Any] = {
        "실행": {"title": [{"type": "text", "text": {"content": title[:200]}}]},
        "실행일시": {"date": {"start": now.isoformat()}},
        "고객사": {"rich_text": [{"type": "text", "text": {"content": "전체"}}]},
        "처리 건수": {"number": summary.count},
        "결과": {"select": {"name": summary.result}},
        "상세": {"rich_text": _rich(summary.detail)},
        "단계": {"select": {"name": STAGE}},
    }
    if minutes is not None:
        props["소요 시간(분)"] = {"number": round(minutes, 2)}
    try:
        notion._request("POST", "/pages", json={
            "parent": {"database_id": db}, "properties": props,
            "children": (log_blocks(summary.detail, auth_failed, mentions) + shot_blocks(notion, shots))[:100],
        })
        log.info("실행 로그를 남겼습니다 (%s)", summary.result)
        return
    except NotionError as exc:
        log.warning("실행 로그를 남기지 못했습니다: %s — 줄여서 다시 남깁니다", str(exc)[:300])
    # 상세가 어떤 이유로 거절돼도 회차 한 줄은 반드시 남깁니다(본문·상세를 줄여 다시).
    props["상세"] = {"rich_text": _rich(summary.detail, max_items=1)}
    known = ("성공", "부분 성공", "대상 없음", "실패")
    props["결과"] = {"select": {"name": summary.result if summary.result in known else "실패"}}
    try:
        notion._request("POST", "/pages", json={
            "parent": {"database_id": db}, "properties": props,
            "children": log_blocks(SHORT_NOTE + summary.detail[:1500], auth_failed, mentions),
        })
        log.info("실행 로그를 남겼습니다 (줄인 기록, %s)", summary.result)
    except NotionError as exc:
        log.warning("실행 로그 기록 실패: %s", str(exc)[:300])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m notionwp.index_run", description="서치콘솔 색인 요청 루틴")
    parser.add_argument("--dry-run", action="store_true", help="브라우저 없이 대상만 출력")
    parser.add_argument("--check", action="store_true", help="로그인·URL 검사까지만 (요청·플래너 쓰기 없음)")
    parser.add_argument("--max-rows", type=int, default=MAX_ROWS)
    parser.add_argument("--no-log", action="store_true", help="노션 실행 로그를 남기지 않음")
    parser.add_argument("--log-failure", action="store_true", help="표준입력의 기록을 '서버 실행 오류' 로그로 남김")
    parser.add_argument("--log-skip", action="store_true", help="이전 회차가 아직 실행 중이라 건너뛴 회차를 로그로 남김")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-7s %(message)s", datefmt="%H:%M:%S")

    token = os.environ.get("NOTION_TOKEN", "")
    if not token:
        print("NOTION_TOKEN 이 없습니다")
        return 2
    notion = it.client(token)
    started = time.time()

    if args.log_failure:
        import sys

        when = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
        write_runlog(notion, Summary(result="실패", count=0, detail=sys.stdin.read()[-3500:]), None,
                     title=f"{when} {STAGE} ❌ 서버 실행 오류")
        return 0

    if args.log_skip:
        import sys

        when = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
        write_runlog(notion, Summary(result="건너뜀", count=0, detail=sys.stdin.read()[-3500:]), None,
                     title=f"{when} {STAGE} ⏭ 건너뜀 — 이전 회차가 아직 실행 중")
        return 0

    if args.dry_run:
        try:
            projects = it.scan(notion)
        except NotionError as exc:
            print(f"프로젝트 표를 읽지 못했습니다: {exc}")
            return 1
        for p in projects:
            print(f"■ {p.name}" + (f"  ⚠️ {p.problem}" if p.problem else ""))
            for pl in p.planners:
                print(f"   - {pl.title}: 행 {pl.rows_total}개, 대상 {len(pl.eligible)}개" + (f"  ⚠️ {pl.problem}" if pl.problem else ""))
                for r in pl.eligible:
                    print(f"       [{r.index_value}] {r.url}")
        return 0

    runner = Runner(notion, request=not args.check, write=not args.check, max_rows=args.max_rows)
    try:
        runner.run()
    except Exception as exc:  # noqa: BLE001 - 어떤 이유로 멈춰도 로그는 남깁니다
        log.exception("실행 중단")
        summary = Summary(result="실패", count=0, detail=f"❌ 실행 중단 — {type(exc).__name__}: {str(exc)[:800]}")
        print(summary.detail)
        if not args.no_log:
            write_runlog(notion, summary, (time.time() - started) / 60,
                         auth_failed=sorted(runner.auth_failed), check=args.check, aborted=True)
        return 1
    text, summary = summarize(runner)
    print("\n" + text)
    if not args.no_log:
        shots = [(f"{o.row.client} · {o.row.url} — {o.note}", o.shot) for o in runner.outcomes if o.shot]
        write_runlog(notion, summary, (time.time() - started) / 60,
                     auth_failed=sorted(runner.auth_failed), check=args.check, shots=shots)
    return 0 if summary.result in ("성공", "대상 없음", "부분 성공") else 1


if __name__ == "__main__":
    raise SystemExit(main())
