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


def find_planners(notion: Client, page: str, prefer_main: bool = False) -> dict[str, Any]:
    """프로젝트 본문에서 콘텐츠 플래너와 피드백 플래너의 데이터 원본 ID 를 찾습니다.

    prefer_main: 같은 이름이 든 표가 여러 개면 제목이 '… 콘텐츠 플래너'로 끝나는 기본 플래너 하나를 씁니다
    (예: '… 블로그 콘텐츠 플래너 (숏폼 제작)' 같은 보조 플래너는 빼고, 뺀 표의 제목을 others 로 돌려줍니다).
    """
    found: dict[str, list[str]] = {"content": [], "feedback": [], "timeline": []}
    names: dict[str, str] = {}

    def walk(block: str, depth: int) -> None:
        for child in notion.children(block):
            kind = child["type"]
            if kind == "child_database":
                title = child[kind].get("title", "")
                for key, word in (("content", "콘텐츠 플래너"), ("feedback", "피드백 플래너"), ("timeline", "타임라인")):
                    if squash(word) in squash(title):
                        found[key].append(child["id"])
                        names[child["id"]] = title
            elif kind in CONTAINERS and child.get("has_children") and depth < 3:
                walk(child["id"], depth + 1)

    walk(page, 0)
    out: dict[str, Any] = {"others": []}
    for key, label in (("content", "콘텐츠 플래너"), ("feedback", "피드백 플래너")):
        main = [item for item in found[key] if squash(names[item]).endswith(squash(label))]
        if prefer_main and len(found[key]) > 1 and len(main) == 1:
            out["others"] += [names[item] for item in found[key] if item not in main]
            found[key] = main
        if len(found[key]) != 1:
            raise NotionError(f"프로젝트 본문에서 {label}를 {len(found[key])}개 찾았습니다. 하나여야 합니다.")
        sources = notion.call("GET", f"/databases/{found[key][0]}").get("data_sources", [])
        if len(sources) != 1:
            raise NotionError(f"{label}의 데이터 원본이 {len(sources)}개입니다.")
        out[key] = sources[0]["id"]
    out["timelines"] = found["timeline"]  # 없어도 되고 여러 개여도 됩니다(발행 전 양식의 참고 자료).
    return out


def project_facts(notion: Client, page: str) -> dict[str, str]:
    """프로젝트 표의 시작일(킥오프 시작)과 고객사 유형. 템플릿의 자리표시 날짜(1000-01-01)는 없는 것으로 봅니다."""
    props = notion.call("GET", f"/pages/{page}").get("properties", {})
    start = plain(props.get("시작일"))[:10]
    return {"start": start if start >= "2000" else "", "tier": plain(props.get("고객사 유형"))}


def published_ever(notion: Client, content: str, period: str) -> int:
    """집계 월 말까지 발행완료·게재완료가 된 글 수(누적). 0이면 '콘텐츠 발행 전' 단계입니다."""
    count = 0
    for row in notion.rows(content):
        props = row["properties"]
        month = work_month(plain(props.get("작업년월")))
        if plain(props.get("진행 상황")) in DONE and (not month or month <= period):
            count += 1
    return count


def timeline(notion: Client, databases: list[str]) -> list[dict[str, str]]:
    """고객사 타임라인의 단계 이름·상태·날짜. 문안을 쓸 때 참고만 하는 내부 자료이고 리포트에 그대로 싣지 않습니다."""
    out = []
    for database in databases:
        for source in notion.call("GET", f"/databases/{database}").get("data_sources", []):
            for row in notion.rows(source["id"]):
                props = row["properties"]
                name, status = plain(props.get("이름")), plain(props.get("상태"))
                if not name or "필독" in name or status not in ("진행 중", "완료"):
                    continue
                notes = []
                for block in notion.children(row["id"]):
                    kind = block["type"]
                    if kind in ("paragraph", "bulleted_list_item", "numbered_list_item", "to_do"):
                        text = "".join(part.get("plain_text", "") for part in block[kind].get("rich_text", [])).strip()
                        if text:
                            notes.append(text[:300])
                out.append({"name": name, "status": status, "date": plain(props.get("날짜"))[:10], "notes": notes[:12]})
    return out


def no_rank(text: str) -> str:
    """노출내역 칸의 '-'(줄표 종류 포함)·'없음' 같은 표시는 순위가 없다는 뜻입니다. 빈 값으로 돌려줍니다."""
    value = text.strip()
    return "" if not value.strip("-–—−ㅡxX· ") or value in ("없음", "미노출", "순위 없음", "N/A", "n/a") else value


def plan_kind(label: str) -> str:
    """'롱폼 콘텐츠'·'네이버 OSMU' 같은 기본정보의 표기를 리포트 유형으로 바꿉니다."""
    text = squash(label)
    for word, kind in (("롱폼", "롱폼"), ("숏폼", "숏폼"), ("ugc", "네이버 UGC"), ("네이버", "네이버"), ("뉴스레터", "뉴스레터")):
        if word in text:
            return kind
    return ""


def parse_quota(text: str) -> dict[str, int]:
    """'롱폼 콘텐츠 : 월 8건 (설명)' 줄에서 유형별 고정 건수를 읽습니다. 건수가 비어 있는 줄은 넘어갑니다."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        match = re.match(r"\s*(.+?)\s*[:：]\s*(?:월|매월|매달)?\s*(\d+)\s*(?:건|개|편)", line)
        kind = plan_kind(match.group(1)) if match else ""
        if kind:
            out[kind] = out.get(kind, 0) + int(match.group(2))
    return out


def find_quota(notion: Client, page: str) -> dict[str, int] | None:
    """프로젝트 → 아카이브 → '고객사 기본정보' → '콘텐츠 건수'. 그 칸을 찾지 못하면 None 입니다."""

    def text_of(block: dict[str, Any]) -> str:
        return "".join(part["plain_text"] for part in block[block["type"]].get("rich_text", []))

    def archive(block: str, depth: int) -> str:
        for child in notion.children(block):
            kind = child["type"]
            if kind == "child_database" and "아카이브" in child[kind].get("title", ""):
                return child["id"]
            if kind in CONTAINERS and child.get("has_children") and depth < 3:
                found = archive(child["id"], depth + 1)
                if found:
                    return found
        return ""

    database = archive(page, 0)
    if not database:
        return None
    for source in notion.call("GET", f"/databases/{database}").get("data_sources", []):
        for row in notion.rows(source["id"]):
            title = next((plain(prop) for prop in row["properties"].values() if prop["type"] == "title"), "")
            if squash(title) != "고객사기본정보":
                continue
            for block in notion.children(row["id"]):
                if not block.get("has_children") or block["type"] not in CONTAINERS:
                    continue
                parts = notion.children(block["id"])
                heads = [text_of(part) for part in parts if part["type"].startswith("heading")]
                if any("콘텐츠건수" in squash(head) for head in heads):
                    body = "\n".join(text_of(part) for part in parts if not part["type"].startswith("heading"))
                    return parse_quota(body)
    return None


def plan_rows(quota: dict[str, int] | None, planned: dict[str, int], label: str) -> tuple[list[list[str]], list[str]]:
    """유형별 [유형, 건수, 안내 문구]. 기획 전인 유형은 고정 건수와 안내 문구로 채웁니다."""
    rows: list[list[str]] = []
    notes: list[str] = []
    for kind in tables.PLAN_KINDS:
        fixed, count = (quota or {}).get(kind, 0), planned.get(kind, 0)
        if not fixed and not count:
            continue
        note = ""
        if kind not in tables.CONTENT_TYPES:
            note = tables.UNLISTED_NOTE
        elif count == 0:
            note = tables.unplanned_note(kind)
            notes.append(f"발행 예정: {label} {kind} 예정 글이 플래너에 없어 고정 건수({fixed}건)와 안내 문구로 채웠습니다. "
                         "건수와 문구가 맞는지 확인하세요.")
        elif count < fixed:
            note = f"나머지 {fixed - count}건은 " + tables.unplanned_note(kind)
            notes.append(f"발행 예정: {label} {kind} 예정 글이 {count}건으로 고정 건수({fixed}건)보다 적어 "
                         "나머지는 안내 문구로 채웠습니다.")
        elif fixed and count > fixed:
            notes.append(f"발행 예정: {label} {kind} 예정 글이 {count}건으로 기본정보의 고정 건수({fixed}건)보다 많습니다. "
                         "어느 쪽이 맞는지 확인하세요.")
        rows.append([kind, str(max(fixed, count)), note])
    if quota is None:
        notes.append("발행 예정: 고객사 기본정보의 ‘콘텐츠 건수’를 찾지 못해 플래너의 예정 글 수만 적었습니다.")
    return rows, notes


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


def collect(notion: Client, name: str, period: str, form: str = "auto") -> dict[str, Any]:
    """발행 글(당월)과 예정 글(익월). 권한 거절·한도 초과는 예외로 올라가 '계획 없음'이 되지 않습니다.

    form: auto(누적 발행 0건이면 '콘텐츠 발행 전' 양식) · setup · regular(요청 메모로 정한 경우)
    """
    official, page = find_project(notion, name)
    planners = find_planners(notion, page)
    facts = project_facts(notion, page)
    ever = published_ever(notion, planners["content"], period)
    setup = form == "setup" or (form == "auto" and ever == 0)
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
            continue  # 엔티티 등은 발행 목록에 넣지 않습니다.
        status, url = plain(props.get("진행 상황")), plain(props.get("URL"))
        if status not in DONE:
            if setup:
                continue  # 발행 전 양식에서는 기획·제작 현황 표에 그대로 나옵니다.
            warnings.append(f"콘텐츠 플래너: ‘{title}’은 진행 상황이 ‘{status or '없음'}’이라 발행 목록에서 뺐습니다.")
            continue
        if not url:
            warnings.append(f"콘텐츠 플래너: ‘{title}’은 발행완료인데 공개 URL이 없어 목록에서 뺐습니다. 내부 확인이 필요합니다.")
            continue
        planned = plain(props.get("발행 예정일"))[:10]
        if planned and not start.isoformat() <= planned <= end.isoformat():
            warnings.append(f"콘텐츠 플래너: ‘{title}’의 발행 예정일({planned})이 {period} 밖입니다. 실제 발행일을 확인하세요.")
        rank, capture = no_rank(plain(props.get("노출내역"))), ""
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

    planned: dict[str, int] = {}
    for kind, _ in upcoming:
        planned[kind] = planned.get(kind, 0) + 1
    plan, notes = plan_rows(find_quota(notion, page), planned, f"{int(following[5:])}월")
    warnings += notes

    data = {
        "published": tables.serialize(published, trim_tail=True),
        "upcoming": tables.serialize(upcoming),
        "upcomingPlan": tables.serialize(plan),
        "mode": tables.SETUP if setup else "",
        "startDate": facts["start"],
    }
    out: dict[str, Any] = {
        "client": official, "data": data, "assets": assets, "warnings": warnings,
        "counts": {"published": len(published), "upcoming": len(upcoming), "published_ever": ever},
        "planners": planners, "tier": facts["tier"],
    }
    if setup:
        topics = []
        for row in notion.rows(planners["content"]):
            props = row["properties"]
            title, status = plain(props.get("제목")), plain(props.get("진행 상황"))
            if not title or "템플릿" in title or any(word in status for word in DROPPED):
                continue
            due = plain(props.get("발행 예정일"))[:10]
            shown = f"{int(due[5:7])}월 {int(due[8:10])}일" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due) else ""
            topics.append((due or "9999", [plain(props.get("유형")) or "기타", title, status, shown]))
        data["planning"] = tables.serialize([cells for _, cells in sorted(topics, key=lambda item: item[0])])
        out["timeline"] = timeline(notion, planners["timelines"])
        out["counts"]["planning"] = len(topics)
        reason = "요청에 따라" if form == "setup" else "발행완료·게재완료가 누적 0건이라"
        warnings.append(f"양식: {reason} ‘콘텐츠 발행 전’ 양식으로 만들었습니다. 작업 내역은 초안에서 직접 채워 주세요. "
                        "정규 양식이 맞으면 요청 메모에 ‘정규 양식’이라고 적고 다시 생성하세요.")
        if facts["start"] and facts["start"][:7] > period:
            warnings.append(f"양식: 프로젝트 시작일({facts['start']})이 집계 월({period})보다 뒤입니다. "
                            "이 달 리포트가 필요한지 확인하세요.")
    elif form == "regular" and ever == 0:
        warnings.append("양식: 요청에 따라 정규 양식으로 만들었습니다(발행완료·게재완료는 누적 0건입니다).")
    return out
