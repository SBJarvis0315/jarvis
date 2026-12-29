"""Notion 'Client Report' 표 — 팀원의 요청을 받고 편집본을 돌려줍니다.

팀원은 Claude 도 저장소도 쓰지 않습니다. 표에 고객사를 적고 상태를 '요청'으로 두면
루틴이 편집본 HTML 을 만들어 그 행에 첨부하고 상태를 '검수 대기'로 바꿉니다.
고친 편집본을 올리고 '다시 생성'으로 바꾸면, 사람이 고친 문구는 남기고 다시 만듭니다.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from . import quarter_source, render, tables, validate, workspace
from .notion_source import API, Client, NotionError, plain

#: Medical AEO/GEO Wiki > Client Report
DATA_SOURCE = "43668fa2-06ff-8115-9521-000bfdabd3a5"
PENDING = ("요청", "다시 생성")
KST = timezone(timedelta(hours=9))
VERDICT = {"PASS": "통과", "REVIEW": "확인 필요", "FAIL": "내보내기 불가"}
TEXT_LIMIT = 1900
QUARTER_GUIDE = ("분기 리뷰 행입니다. 월간 명령(start·notion·soha·google·web·deliver)을 쓰지 말고 "
                 ".claude/skills/quarter-report 스킬의 순서(quarter-start → quarter-collect → … → quarter-deliver)를 따르세요.")


#: '유형' 칸의 값. 자동 생성과 전달 때 프로그램이 채우고, 팀원이 직접 요청할 때는 팀원이 고릅니다.
KINDS = {"month": "월간 리포트", "quarter": "분기별 리포트"}


def kind_of(props: dict[str, Any]) -> str:
    """행이 월간 리포트인지 분기별 리포트인지('month' / 'quarter').

    '유형' 칸에 고른 값이 먼저이고, 비어 있으면 '집계 월'에 적힌 모양(2026-11 / 2026-Q4)으로 정합니다.
    유형과 집계 월이 어긋나면 어느 쪽이 맞는지 알 수 없으므로 만들지 않고 사유를 돌려줍니다.
    """
    chosen, written = plain(props.get("유형")), plain(props.get("집계 월")).strip()
    quarter = quarter_source.is_quarter(written)
    if chosen == KINDS["quarter"] and written and not quarter:
        raise ValueError(f"유형은 ‘분기별 리포트’인데 집계 월이 ‘{written}’ 입니다. 2026-Q4 처럼 분기로 적거나 유형을 ‘월간 리포트’로 바꿔 주세요.")
    if chosen == KINDS["month"] and quarter:
        raise ValueError(f"유형은 ‘월간 리포트’인데 집계 월이 ‘{written}’ 입니다. 2026-11 처럼 달로 적거나 유형을 ‘분기별 리포트’로 바꿔 주세요.")
    return "quarter" if quarter or chosen == KINDS["quarter"] else "month"


def kind_field(kind: str) -> dict[str, Any]:
    return {"유형": {"select": {"name": KINDS[kind]}}}


def parse_period(text: str, today: datetime | None = None) -> str:
    """'2026-11', '2026.11', '26.11', '2026년 11월', '11월' 을 읽습니다. 비어 있으면 지난달입니다."""
    now = today or datetime.now(KST)
    current = f"{now.year:04d}-{now.month:02d}"
    text = (text or "").strip()
    if not text:
        return tables.shift(current, -1)
    match = re.fullmatch(r"(\d{2}|\d{4})\s*[.\-/년]\s*(\d{1,2})\s*월?", text)
    if match:
        year = int(match.group(1))
        period = f"{year + 2000 if year < 100 else year:04d}-{int(match.group(2)):02d}"
    else:
        match = re.fullmatch(r"(\d{1,2})\s*월", text)
        if not match:
            raise ValueError(f"집계 월을 읽을 수 없습니다: {text!r} (예: 2026-11)")
        month = int(match.group(1))
        period = f"{now.year if month <= now.month else now.year - 1:04d}-{month:02d}"
    tables.split_period(period)
    if period > current:
        raise ValueError(f"{period}은 아직 오지 않은 달입니다.")
    return period


def _text(value: str) -> dict[str, Any]:
    return {"rich_text": [{"type": "text", "text": {"content": value[:TEXT_LIMIT]}}] if value else []}


def enqueue(notion: Client, period: str = "", dry: bool = False) -> dict[str, Any]:
    """위키 프로젝트 중 상태가 '진행 중'이고 팀이 Medical 인 고객사마다 그 달의 요청 행을 만듭니다.

    같은 고객사·같은 달의 행이 이미 있으면 만들지 않습니다(두 번 돌려도 안전).
    """
    from . import notion_source

    period = parse_period(period)
    existing: set[tuple[str, str]] = set()
    for row in notion.rows(DATA_SOURCE):
        props = row["properties"]
        try:
            if kind_of(props) == "month":
                existing.add((notion_source.squash(plain(props.get("고객사"))), parse_period(plain(props.get("집계 월")))))
        except ValueError:
            continue
    # 표에 '담당자'(사람) 칸이 있으면 프로젝트의 담당자를 그대로 옮겨 적습니다. 칸이 없으면 아무것도 하지 않습니다.
    owner_column = columns(notion).get("담당자", {}).get("type") == "people"
    kind_column = "유형" in columns(notion)
    created, skipped, omitted = [], [], []
    _, month_end = tables.month_range(period)
    for row in notion.rows(notion_source.PROJECTS):
        props = row["properties"]
        name = plain(props.get("프로젝트 이름"))
        teams = [item["name"] for item in props.get("팀", {}).get("multi_select", [])]
        if not name or "템플릿" in name or plain(props.get("상태")) != "진행 중" or "Medical" not in teams:
            continue
        if (notion_source.squash(name), period) in existing:
            skipped.append(name)
            continue
        reason = _omit(notion, row, period, month_end.isoformat())
        if reason:  # 사람이 표에 직접 요청 행을 만들면 그때는 만듭니다.
            omitted.append({"client": name, "reason": reason})
            continue
        if not dry:
            fields = {"고객사": {"title": [{"type": "text", "text": {"content": name}}]},
                      "집계 월": _text(period), "상태": {"select": {"name": "요청"}},
                      "요청 메모": _text("매월 자동 생성")}
            owners = [{"object": "user", "id": person["id"]} for person in props.get("담당자", {}).get("people", [])]
            if owner_column and owners:
                fields["담당자"] = {"people": owners}
            if kind_column:
                fields.update(kind_field("month"))
            notion.call("POST", "/pages", json={
                "parent": {"type": "data_source_id", "data_source_id": DATA_SOURCE}, "properties": fields})
        existing.add((notion_source.squash(name), period))
        created.append(name)
    return {"period": period, "created": created, "already": skipped, "omitted": omitted}


def _omit(notion: Client, project: dict[str, Any], period: str, month_end: str) -> str:
    """자동 생성에서 빼는 사유. 착수 전인 달, 저단가 고객사의 콘텐츠 발행 전 달. 판단할 수 없으면 빼지 않습니다."""
    from . import notion_source

    props = project["properties"]
    start = plain(props.get("시작일"))[:10]
    if start >= "2000" and start > month_end:
        return f"시작일({start})이 집계 월보다 뒤입니다."
    if plain(props.get("고객사 유형")) != "저단가":
        return ""
    try:
        planners = notion_source.find_planners(notion, project["id"])
        if notion_source.published_ever(notion, planners["content"], period) == 0:
            return "저단가 고객사는 콘텐츠 발행 전 리포트를 만들지 않습니다."
    except NotionError:
        pass
    return ""


def pending(notion: Client) -> list[dict[str, Any]]:
    out = []
    for row in notion.rows(DATA_SOURCE):
        props = row["properties"]
        status = plain(props.get("상태"))
        if status not in PENDING:
            continue
        item: dict[str, Any] = {
            "row": row["id"], "client": plain(props.get("고객사")), "status": status,
            "memo": plain(props.get("요청 메모")), "edited": bool(props.get("고친 편집본", {}).get("files")),
        }
        written = plain(props.get("집계 월"))
        try:
            if kind_of(props) == "quarter":  # 분기 리뷰 행. 월간 절차가 아니라 분기 절차로 처리합니다.
                item.update({"kind": "quarter", "period": quarter_source.parse_quarter(written), "guide": QUARTER_GUIDE})
            else:
                item["period"] = parse_period(written)
        except ValueError as exc:
            item["error"] = str(exc)
        if not item["client"]:
            item["error"] = "고객사 이름이 비어 있습니다."
        out.append(item)
    # 팀원이 기다리는 '다시 생성'을 먼저 처리합니다(같은 상태끼리는 표의 순서 그대로).
    return sorted(out, key=lambda item: item["status"] != "다시 생성")


def batch(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """이번 실행에서 처리할 행. 분기 리뷰는 한 건이 오래 걸려, 맨 앞이 분기 행이면 그 한 건만 돌려줍니다."""
    picked: list[dict[str, Any]] = []
    for row in rows:
        if row.get("kind") == "quarter":
            return picked or [row]
        picked.append(row)
        if len(picked) >= limit:
            break
    return picked


def columns(notion: Client) -> dict[str, Any]:
    """표의 칸 목록. 팀이 칸을 더하거나 지워도 되도록, 쓰기 전에 실제로 있는 칸만 고릅니다."""
    cached = getattr(notion, "_report_columns", None)
    if cached is None:
        cached = notion.call("GET", f"/data_sources/{DATA_SOURCE}").get("properties", {})
        try:
            notion._report_columns = cached
        except AttributeError:
            pass
    return cached


def draft_column(notion: Client) -> str:
    """편집본 파일을 두는 칸. 표에서 이름을 '초안'으로 바꿨으면 그 칸을, 아니면 예전 이름('편집본')을 씁니다."""
    return "초안" if "초안" in columns(notion) else "편집본"


def update(notion: Client, row: str, **props: Any) -> None:
    known = columns(notion)
    notion.call("PATCH", f"/pages/{row}", json={"properties": {name: value for name, value in props.items() if name in known}})


def owners(notion: Client, client: str) -> list[dict[str, str]]:
    """위키 프로젝트 표에 적힌 그 고객사의 담당자. 못 찾으면 빈 목록입니다(담당자 때문에 리포트를 멈추지 않습니다)."""
    from . import notion_source

    want = notion_source.squash(client)
    for row in notion.rows(notion_source.PROJECTS):
        if notion_source.squash(plain(row["properties"].get("프로젝트 이름"))) == want:
            return [{"object": "user", "id": person["id"]} for person in row["properties"].get("담당자", {}).get("people", [])]
    return []


def last_targets(notion: Client, client: str, period: str) -> list[list[str]]:
    """지난달 리포트의 목표 표에서 '다음 달 목표' 칸을 읽어 [[지표, 목표], …] 로 돌려줍니다.

    지난달 행의 '최종본'(고객용 HTML)이 먼저이고, 없으면 '초안'입니다. 읽을 것이 없으면 빈 목록입니다."""
    year, month = (int(part) for part in period.split("-"))
    before = f"{year - (month == 1)}-{12 if month == 1 else month - 1:02d}"
    squash = lambda text: re.sub(r"\s+", "", text)  # noqa: E731
    for row in notion.rows(DATA_SOURCE):
        props = row["properties"]
        if kind_of(props) == "quarter" or squash(plain(props.get("고객사"))) != squash(client):
            continue
        try:
            if parse_period(plain(props.get("집계 월"))) != before:
                continue
        except ValueError:
            continue
        for column in ("최종본", draft_column(notion)):
            files = [item for item in props.get(column, {}).get("files") or []
                     if str(item.get("name", "")).lower().endswith((".html", ".htm"))]
            for item in reversed(files):
                response = requests.get(item[item["type"]]["url"], timeout=120)
                response.raise_for_status()
                goals = render.goals_of(response.content.decode("utf-8-sig"))
                found = [[row[0], row[4]] for row in goals if len(row) > 4 and row[0] and row[4]]
                if found:
                    return found
    return []


def start(notion: Client, row: str) -> dict[str, Any]:
    """행을 '생성 중'으로 잡고, 올려 둔 고친 편집본이 있으면 작업 폴더에 되돌려 놓습니다."""
    page = notion.call("GET", f"/pages/{row}")
    props = page["properties"]
    if kind_of(props) == "quarter":
        raise ValueError(QUARTER_GUIDE)
    client, period = plain(props.get("고객사")), parse_period(plain(props.get("집계 월")))
    info: dict[str, Any] = {"row": row, "client": client, "period": period,
                            "memo": plain(props.get("요청 메모")), "adopted": False}
    # 팀원이 고친 파일은 '초안' 칸의 파일을 바꿔 올리면 됩니다(예전 '고친 편집본' 칸이 남아 있고 파일이 있으면 그것이 먼저).
    # '최종본' 칸은 기획 매니저가 고객용 HTML 을 넣는 칸이라 읽지도 쓰지도 않습니다.
    files = props.get("고친 편집본", {}).get("files") or props.get(draft_column(notion), {}).get("files") or []
    files = [item for item in files if str(item.get("name", "")).lower().endswith((".html", ".htm"))] or files[-1:]
    if files:  # 초안 칸에는 답변 원자료 같은 다른 파일도 함께 있을 수 있습니다. 초안은 HTML 입니다.
        latest = files[-1]
        url = latest[latest["type"]]["url"]
        response = requests.get(url, timeout=120)
        response.raise_for_status()
        work = render.extract_work(response.content.decode("utf-8-sig"))
        if re.sub(r"\s+", "", work["data"].get("client", "")) != re.sub(r"\s+", "", client) \
                and re.sub(r"\s+", "", client) not in re.sub(r"\s+", "", work["data"].get("client", "")):
            raise ValueError(f"올린 편집본은 ‘{work['data'].get('client')}’ 것입니다. 이 행의 고객사와 다릅니다.")
        if work["data"].get("period") != period:
            raise ValueError(f"올린 편집본은 {work['data'].get('period')} 것입니다. 이 행의 집계 월({period})과 다릅니다.")
        workspace.adopt(work)
        info["adopted"] = True
        info["client"] = work["data"]["client"]
    update(notion, row, **{"상태": {"select": {"name": "생성 중"}}, "확인할 항목": _text("")})
    return info


def upload(notion: Client, path: Path, name: str, kind: str = "text/html") -> str:
    created = notion.call("POST", "/file_uploads", json={"filename": name, "content_type": kind})
    response = notion.session.post(
        f"{API}/file_uploads/{created['id']}/send",
        files={"file": (name, path.read_bytes(), kind)},
        headers={"Content-Type": None}, timeout=300,
    )
    if not response.ok:
        raise NotionError(f"편집본을 Notion 에 올리지 못했습니다: {response.status_code} {response.text[:200]}")
    return created["id"]


def deliver(notion: Client, row: str, client: str, period: str,
            memo_notes: list[str] | None = None) -> dict[str, Any]:
    """소스를 합쳐 편집본을 만들고 행에 첨부합니다. FAIL 이어도 무엇이 빠졌는지 보이도록 올립니다."""
    work, home = workspace.assemble(client, period)
    result = validate.validate(work)
    name = tables.output_name(work["data"]["client"], period) + " (초안).html"
    import json

    (home / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    target = home / name
    target.write_text(render.studio_html(work), encoding="utf-8")
    upload_id = upload(notion, target, name)
    attached = [{"type": "file_upload", "file_upload": {"id": upload_id}, "name": name}]
    notes = [f"[요청 메모 확인] {item.strip()}" for item in memo_notes or [] if item.strip()]
    answers = workspace.answer_file(work, home)  # 답변 원자료를 함께 받는 고객사만
    if answers:
        attached.append({"type": "file_upload", "file_upload": {"id": upload(notion, answers, answers.name, "text/csv")},
                         "name": answers.name})
        notes.append("답변 원자료 파일을 초안 칸에 함께 첨부했습니다. 고객사에 보내기 전에 다른 곳과 혼동한 답변이 없는지 훑어봐 주세요.")
    notes += [f"[내보내기 불가] {item}" for item in result.fails] + list(result.reviews) + workspace.override_notes(work)
    extra: dict[str, Any] = {}
    if columns(notion).get("담당자", {}).get("type") == "people":  # 비어 있을 때만 프로젝트 담당자를 적습니다.
        current = notion.call("GET", f"/pages/{row}")["properties"].get("담당자", {}).get("people", [])
        people = [] if current else owners(notion, work["data"]["client"])
        if people:
            extra["담당자"] = {"people": people}
    update(notion, row, **extra, **{
        draft_column(notion): {"files": attached},
        "고친 편집본": {"files": []},
        "상태": {"select": {"name": "내보내기 불가" if result.fails else "검수 대기"}},
        "검사 결과": {"select": {"name": VERDICT[result.status]}},
        "확인할 항목": _text("\n".join(f"· {item}" for item in notes)),
        "집계 월": _text(period),
        **kind_field("month"),
        "생성 시각": {"date": {"start": datetime.now(KST).isoformat(timespec="minutes")}},
    })
    return {"row": row, "status": result.status, "file": str(target), "size": target.stat().st_size,
            **({"answers": str(answers)} if answers else {}),
            "fails": result.fails, "reviews": result.reviews}


def fail(notion: Client, row: str, message: str) -> None:
    update(notion, row, **{"상태": {"select": {"name": "오류"}}, "확인할 항목": _text(message)})
