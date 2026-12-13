"""색인 요청 대상 찾기 — 위키 '프로젝트' 표에서 출발합니다.

예전(aside)에는 고객사가 들어올 때마다 사람이 플래너 주소를 루틴에 적어 줬습니다.
이제는 위키의 프로젝트 표를 매회 읽습니다.

  1. 프로젝트 표에서 팀 = Medical, 상태 = 진행 중 인 행만 고릅니다.
     (위키의 '진행중 프로젝트' 보기와 같은 조건. '시작 전' 템플릿은 빠집니다.)
  2. 그 프로젝트 페이지 안에서 제목에 '피드백 플래너' 가 들어간 표를 찾습니다.
     '(자동화용)' 처럼 꼬리말이 붙어도 됩니다. '콘텐츠 플래너' 는 보지 않습니다.
  3. 플래너의 모든 행 중 아래를 모두 만족하는 행이 대상입니다.
       URL 있음 + 색인 요청 = 대기(또는 지난 회차 '개수 제한') + 유형에 '네이버' 없음
       + 네이버·티스토리 계열 주소 아님

계약이 끝나 프로젝트를 '완료' 로 바꾸면 그 고객사는 저절로 빠집니다.
노션은 공식 API 로만 읽습니다. 쓰기는 index_run.py 가 합니다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from . import notion_api as napi
from .config import NotionConfig
from .notion_api import NotionClient, NotionError

log = logging.getLogger(__name__)

#: 위키 '프로젝트' 표 (Company Home › 프로젝트). 위키의 '진행중 프로젝트' 는 이 표의 보기입니다.
PROJECTS_DB = "2a368fa206ff80c99055e8de5011b24b"
TEAM = "Medical"
ACTIVE_STATUS = "진행 중"

PLANNER_MARK = "피드백 플래너"
INDEX_PROP = "색인 요청"
URL_PROP = "URL"
TYPE_PROP = "유형"
#: 게시판이 '네이버' 인 행도 서치콘솔 대상이 아닙니다(운영 가이드 기준). 유형과 함께 봅니다.
BOARD_PROP = "게시판"
WAITING = "대기"
#: 지난 회차에 구글 할당량에 막힌 행. 다음 회차에 다시 시도합니다(상태 파일이 없어져도 이어지게
#: 노션 값 자체를 기준으로 삼습니다).
LIMITED = "개수 제한"
DONE = "완료"
ERROR = "오류"
RETRY_VALUES = (WAITING, LIMITED)

#: 서치콘솔에 넣을 수 없는 플랫폼. 유형이 비었거나 잘못 적힌 행을 잡는 안전장치입니다.
EXCLUDED_DOMAINS = ("naver.com", "tistory.com", "brunch.co.kr", "story.kakao.com", "blog.me")

#: 프로젝트 페이지 안에서 플래너를 찾을 때 들어가 볼 깊이 (콜아웃·토글·단 안쪽).
SEARCH_DEPTH = 3


def host_of(url: str) -> str:
    m = re.match(r"^https?://([^/?#]+)", (url or "").strip(), re.I)
    host = m.group(1) if m else (url or "").split("/")[0]
    return re.sub(r":\d+$", "", host.lower()).removeprefix("www.")


def excluded_domain(url: str) -> bool:
    host = host_of(url)
    return bool(host) and any(host == d or host.endswith("." + d) for d in EXCLUDED_DOMAINS)


@dataclass
class Row:
    client: str
    planner_id: str
    page_id: str
    title: str
    url: str
    type: str
    index_value: str


@dataclass
class Planner:
    client: str
    database_id: str
    title: str
    #: '색인 요청' 칸의 종류 (select / status). 쓸 때 모양이 다릅니다.
    index_kind: str = ""
    rows_total: int = 0
    eligible: list[Row] = field(default_factory=list)
    problem: str = ""


@dataclass
class Project:
    name: str
    page_id: str
    planners: list[Planner] = field(default_factory=list)
    problem: str = ""


def client(token: str) -> NotionClient:
    return NotionClient(token, NotionConfig(database_id=""))


# ── 1. 프로젝트 ────────────────────────────────────────────────────────────


def active_projects(notion: NotionClient) -> list[Project]:
    try:
        rows = notion._request(
            "POST",
            f"/databases/{PROJECTS_DB}/query",
            json={
                "page_size": 100,
                "filter": {
                    "and": [
                        {"property": "팀", "multi_select": {"contains": TEAM}},
                        {"property": "상태", "status": {"equals": ACTIVE_STATUS}},
                    ]
                },
            },
        )
    except NotionError as exc:
        if "object_not_found" in str(exc) or " 404 " in str(exc):
            raise NotionError(
                "노션 연결이 원본 '프로젝트' 표에 없습니다. 위키의 '프로젝트 보기'(링크된 보기)가 아니라 "
                "원본 표(리드젠랩 홈페이지 › 프로젝트)의 ⋯ → 연결 에서 '노션-워드프레스 자동화' 를 추가하세요"
            ) from exc
        raise
    out = []
    for row in rows.get("results", []):
        name = napi.read_text(row["properties"].get("프로젝트 이름")).strip()
        out.append(Project(name=name, page_id=row["id"]))
    if rows.get("has_more"):
        # 진행 중 고객사가 100곳을 넘을 일은 없지만, 넘으면 조용히 빠뜨리지 않습니다.
        raise NotionError("진행 중 프로젝트가 100곳을 넘습니다 — 페이지 나눠 읽기가 필요합니다")
    return out


# ── 2. 플래너 찾기 ─────────────────────────────────────────────────────────


def _children(notion: NotionClient, block_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cursor = None
    while True:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        data = notion._request("GET", f"/blocks/{block_id}/children", params=params)
        out += data.get("results", [])
        if not data.get("has_more"):
            return out
        cursor = data.get("next_cursor")


def find_planners(notion: NotionClient, page_id: str, depth: int = 0) -> list[tuple[str, str]]:
    """(데이터베이스 id, 제목). 하위 페이지로는 들어가지 않습니다 — 그 고객사 것이 아닐 수 있습니다."""
    found: list[tuple[str, str]] = []
    for block in _children(notion, page_id):
        kind = block.get("type")
        if kind == "child_database":
            title = (block.get("child_database") or {}).get("title", "")
            if PLANNER_MARK.replace(" ", "") in title.replace(" ", ""):
                found.append((block["id"], title))
        elif block.get("has_children") and kind not in ("child_page", "child_database") and depth < SEARCH_DEPTH:
            found += find_planners(notion, block["id"], depth + 1)
    return found


# ── 3. 대상 행 ─────────────────────────────────────────────────────────────


def _value(prop: dict[str, Any] | None) -> str:
    if not prop:
        return ""
    kind = prop.get("type")
    if kind == "url":
        return (prop.get("url") or "").strip()
    if kind in ("select", "status"):
        return ((prop.get(kind) or {}).get("name") or "").strip()
    if kind == "multi_select":
        return ", ".join(o.get("name", "") for o in prop.get("multi_select") or [])
    return napi.read_text(prop).strip()


def _kind(props: dict[str, Any]) -> str:
    """유형과 게시판을 함께 — 둘 중 하나라도 '네이버' 면 대상이 아닙니다."""
    return " / ".join(v for v in (_value(props.get(TYPE_PROP)), _value(props.get(BOARD_PROP))) if v)


def is_eligible(url: str, index_value: str, type_value: str) -> bool:
    return (
        bool(url)
        and index_value in RETRY_VALUES
        and "네이버" not in type_value
        and not excluded_domain(url)
    )


def scan_planner(notion: NotionClient, project: str, db_id: str, title: str) -> Planner:
    planner = Planner(client=project, database_id=db_id, title=title)
    try:
        db = notion._request("GET", f"/databases/{db_id}")
    except NotionError as exc:
        planner.problem = f"플래너를 읽지 못함: {exc}"
        return planner

    schema = db.get("properties") or {}
    index = schema.get(INDEX_PROP)
    if not index or URL_PROP not in schema:
        # aside 와 같은 규칙: 색인 요청 칸이 없는 플래너는 조용히 건너뜁니다.
        planner.problem = "색인 요청 또는 URL 칸 없음"
        return planner
    planner.index_kind = index.get("type", "")

    for row in notion.query_database(db_id):
        planner.rows_total += 1
        props = row.get("properties") or {}
        url = _value(props.get(URL_PROP))
        value = _value(props.get(INDEX_PROP))
        kind = _kind(props)
        if not is_eligible(url, value, kind):
            continue
        title_prop = next((p for p in props.values() if p.get("type") == "title"), None)
        planner.eligible.append(
            Row(
                client=project,
                planner_id=db_id,
                page_id=row["id"],
                title=napi.read_text(title_prop).strip(),
                url=url,
                type=kind,
                index_value=value,
            )
        )
    return planner


def scan(notion: NotionClient) -> list[Project]:
    projects = active_projects(notion)
    for project in projects:
        try:
            planners = find_planners(notion, project.page_id)
        except NotionError as exc:
            project.problem = f"프로젝트 페이지를 읽지 못함: {exc}"
            continue
        if not planners:
            project.problem = "프로젝트 페이지에 '피드백 플래너' 표가 없음"
            continue
        for db_id, title in planners:
            project.planners.append(scan_planner(notion, project.name, db_id, title))
    return projects


def read_row(notion: NotionClient, page_id: str) -> tuple[str, str, str]:
    """처리 직전에 다시 읽습니다 — (URL, 색인 요청 값, 유형). 사람이 바꿨으면 손대지 않습니다."""
    page = notion._request("GET", f"/pages/{page_id}")
    props = page.get("properties") or {}
    if page.get("archived") or page.get("in_trash"):
        return "", "", ""
    return _value(props.get(URL_PROP)), _value(props.get(INDEX_PROP)), _kind(props)
