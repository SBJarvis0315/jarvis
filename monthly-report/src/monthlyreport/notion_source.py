"""Notion — 팀 위키의 프로젝트에서 두 플래너를 찾아 발행 글과 예정 글을 읽습니다.

경로: 프로젝트 목록(데이터 원본) → 고객사 프로젝트 페이지 → 본문의 두 데이터베이스.
링크에 저장된 보기('완료' 등)는 쓰지 않고, 원본의 그 달 행 전체를 읽습니다.
프로젝트 페이지의 '계정' 표처럼 표 안의 내용은 읽지 않습니다.
"""

from __future__ import annotations

import base64
import io
import os
import re
import time
from typing import Any

import requests

from . import tables

API = "https://api.notion.com/v1"
VERSION = "2025-09-03"
#: Medical GEO/AEO Wiki 의 '프로젝트' 데이터 원본
PROJECTS = "2a368fa2-06ff-8044-9b94-000b9ae2aca8"
DONE = ("발행완료", "게재완료")
DROPPED = ("취소", "중지", "보류", "삭제")
CONTAINERS = ("synced_block", "callout", "toggle", "column_list", "column")
MAX_IMAGE = 450_000
MAX_WIDTH = 1600


class NotionError(RuntimeError):
    pass


class Client:
    def __init__(self, token: str, session: requests.Session | None = None):
        self.session = session or requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Notion-Version": VERSION,
                                     "Content-Type": "application/json"})

    def call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        delay = 2.0
        for attempt in range(5):
            response = self.session.request(method, API + path, timeout=30, **kwargs)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 4:
                    break
                time.sleep(float(response.headers.get("Retry-After", delay)))
                delay *= 2
                continue
            if response.status_code in (401, 403):
                raise NotionError(f"Notion 권한 거절({response.status_code}): {path}")
            if not response.ok:
                raise NotionError(f"Notion 조회 실패 {response.status_code}: {path} {response.text[:200]}")
            return response.json()
        raise NotionError(f"Notion 조회 한도 초과 또는 서버 오류: {path}")

    def rows(self, data_source: str) -> list[dict[str, Any]]:
        """다음 페이지가 남아 있는 동안 끝까지 읽습니다."""
        out, cursor = [], None
        while True:
            body: dict[str, Any] = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            page = self.call("POST", f"/data_sources/{data_source}/query", json=body)
            out += page["results"]
            if not page.get("has_more"):
                return out
            cursor = page["next_cursor"]

    def children(self, block: str) -> list[dict[str, Any]]:
        out, cursor = [], None
        while True:
            params: dict[str, Any] = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            page = self.call("GET", f"/blocks/{block}/children", params=params)
            out += page["results"]
            if not page.get("has_more"):
                return out
            cursor = page["next_cursor"]


def client() -> Client:
    token = os.environ.get("NOTION_TOKEN")
    if not token:
        raise NotionError("NOTION_TOKEN 환경변수가 없습니다.")
    return Client(token)


def plain(prop: dict[str, Any] | None) -> str:
    if not prop:
        return ""
    kind = prop["type"]
    value = prop[kind]
    if kind in ("title", "rich_text"):
        return "".join(part["plain_text"] for part in value).strip()
    if kind in ("select", "status"):
        return value["name"] if value else ""
    if kind == "url":
        return value or ""
    if kind == "date":
        return value["start"] if value else ""
    return ""


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def projects(notion: Client) -> list[tuple[str, str]]:
    out = []
    for row in notion.rows(PROJECTS):
        name = plain(row["properties"].get("프로젝트 이름"))
        if name:
            out.append((name, plain(row["properties"].get("상태"))))
    return out


def find_project(notion: Client, name: str) -> tuple[str, str]:
    """띄어쓰기 차이는 허용합니다. 약칭은 한 곳으로만 식별될 때 씁니다."""
    named = [(plain(row["properties"].get("프로젝트 이름")), row["id"]) for row in notion.rows(PROJECTS)]
    named = [item for item in named if item[0]]
    exact = [item for item in named if squash(item[0]) == squash(name)]
    if len(exact) == 1:
        return exact[0]
    partial = exact or [item for item in named if squash(name) in squash(item[0])]
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise NotionError(f"프로젝트 목록에서 ‘{name}’을 찾지 못했습니다.")
    raise NotionError(f"‘{name}’에 해당하는 프로젝트가 여러 개입니다: {', '.join(item[0] for item in partial)}")


def find_planners(notion: Client, page: str) -> dict[str, str]:
    """프로젝트 본문에서 콘텐츠 플래너와 피드백 플래너의 데이터 원본 ID 를 찾습니다."""
    found: dict[str, list[str]] = {"content": [], "feedback": []}

    def walk(block: str, depth: int) -> None:
        for child in notion.children(block):
            kind = child["type"]
            if kind == "child_database":
                title = child[kind].get("title", "")
                for key, word in (("content", "콘텐츠 플래너"), ("feedback", "피드백 플래너")):
                    if squash(word) in squash(title):
                        found[key].append(child["id"])
            elif kind in CONTAINERS and child.get("has_children") and depth < 3:
                walk(child["id"], depth + 1)

    walk(page, 0)
    out = {}
    for key, label in (("content", "콘텐츠 플래너"), ("feedback", "피드백 플래너")):
        if len(found[key]) != 1:
            raise NotionError(f"프로젝트 본문에서 {label}를 {len(found[key])}개 찾았습니다. 하나여야 합니다.")
        sources = notion.call("GET", f"/databases/{found[key][0]}").get("data_sources", [])
        if len(sources) != 1:
            raise NotionError(f"{label}의 데이터 원본이 {len(sources)}개입니다.")
        out[key] = sources[0]["id"]
    return out


def work_month(text: str) -> str:
    """'2026.1' 과 '2026.01' 을 같은 달로 읽습니다."""
    match = re.fullmatch(r"\s*(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*월?\s*", text or "")
    return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}" if match else ""


def _images(notion: Client, page: str) -> list[str]:
    """페이지 본문의 이미지 주소. 블록 수에 제한을 두지 않습니다."""
    urls: list[str] = []

    def walk(block: str, depth: int) -> None:
        for child in notion.children(block):
            if child["type"] == "image":
                image = child["image"]
                urls.append(image[image["type"]]["url"])
            elif child.get("has_children") and depth < 3 and child["type"] != "child_page":
                walk(child["id"], depth + 1)

    walk(page, 0)
    return urls


def _fetch_image(url: str) -> tuple[str, str] | None:
    """(확장자, data URL). 큰 이미지는 글자가 읽히는 선에서 줄입니다. 만료 링크는 저장하지 않습니다."""
    from PIL import Image

    response = requests.get(url, timeout=60)
    if not response.ok:
        return None
    raw = response.content
    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception:
        return None
    kind = {"PNG": "png", "JPEG": "jpeg", "WEBP": "webp"}.get(image.format or "")
    if kind is None or len(raw) > MAX_IMAGE:
        if image.width > MAX_WIDTH:
            image = image.resize((MAX_WIDTH, round(image.height * MAX_WIDTH / image.width)), Image.LANCZOS)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
        buffer = io.BytesIO()
        image.save(buffer, "WEBP", quality=82, method=6)
        raw, kind = buffer.getvalue(), "webp"
    return kind.replace("jpeg", "jpg"), f"data:image/{kind};base64," + base64.b64encode(raw).decode("ascii")


def collect(notion: Client, name: str, period: str) -> dict[str, Any]:
    """발행 글(당월)과 예정 글(익월). 권한 거절·한도 초과는 예외로 올라가 '계획 없음'이 되지 않습니다."""
    official, page = find_project(notion, name)
    planners = find_planners(notion, page)
    following = tables.shift(period, 1)
    warnings: list[str] = []
    assets: dict[str, str] = {}
    stamp = period.replace("-", "")

    published: list[list[str]] = []
    start, end = tables.month_range(period)
    for row in notion.rows(planners["content"]):
        props = row["properties"]
        if work_month(plain(props.get("작업년월"))) != period:
            continue
        kind, title = plain(props.get("유형")), plain(props.get("제목"))
        if kind not in tables.CONTENT_TYPES:
            continue  # 엔티티 등은 롱폼·숏폼 목록에 넣지 않습니다.
        status, url = plain(props.get("진행 상황")), plain(props.get("URL"))
        if status not in DONE:
            warnings.append(f"콘텐츠 플래너: ‘{title}’은 진행 상황이 ‘{status or '없음'}’이라 발행 목록에서 뺐습니다.")
            continue
        if not url:
            warnings.append(f"콘텐츠 플래너: ‘{title}’은 발행완료인데 공개 URL이 없어 목록에서 뺐습니다. 내부 확인이 필요합니다.")
            continue
        planned = plain(props.get("발행 예정일"))[:10]
        if planned and not start.isoformat() <= planned <= end.isoformat():
            warnings.append(f"콘텐츠 플래너: ‘{title}’의 발행 예정일({planned})이 {period} 밖입니다. 실제 발행일을 확인하세요.")
        rank, capture = plain(props.get("노출내역")), ""
        urls = _images(notion, row["id"])
        if urls:
            fetched = _fetch_image(urls[0])
            if fetched:
                capture = f"rank-{stamp}-{row['id'].replace('-', '')}.{fetched[0]}"
                assets[capture] = fetched[1]
            else:
                warnings.append(f"콘텐츠 플래너: ‘{title}’의 순위 캡처를 내려받지 못했습니다.")
            if len(urls) > 1:
                warnings.append(f"콘텐츠 플래너: ‘{title}’에 이미지가 {len(urls)}장 있어 첫 장만 썼습니다.")
        if rank and not capture:
            warnings.append(f"콘텐츠 플래너: ‘{title}’은 순위({rank})는 있는데 캡처가 없습니다.")
        published.append([kind, title, url, rank, capture])

    upcoming: list[list[str]] = []
    seen: dict[str, str] = {}
    candidates = []
    for row in notion.rows(planners["feedback"]):
        props = row["properties"]
        if work_month(plain(props.get("작업년월"))) != following:
            continue
        kind, title, status = plain(props.get("유형")), plain(props.get("제목")), plain(props.get("진행 상황"))
        if kind not in tables.CONTENT_TYPES or not title or "템플릿" in title:
            continue
        if any(word in status for word in DROPPED):
            continue
        candidates.append((plain(props.get("발행 예정일")) or "9999", kind, title, row["id"]))
    for _, kind, title, row_id in sorted(candidates):
        if squash(title) in seen:
            warnings.append(f"피드백 플래너: ‘{title}’이 두 번 있어(원본 ID가 다름) 한 번만 넣었습니다. 중복인지 확인하세요.")
            continue
        seen[squash(title)] = row_id
        upcoming.append([kind, title])

    data = {
        "published": tables.serialize(published, trim_tail=True),
        "upcoming": tables.serialize(upcoming),
    }
    return {
        "client": official, "data": data, "assets": assets, "warnings": warnings,
        "counts": {"published": len(published), "upcoming": len(upcoming)},
        "planners": planners,
    }
