"""분기 리뷰 흐름 — 대상 고르기, 요청 행 받기, 수집, 읽을 응답 목록, 답변 화면 캡처, 초안 전달.

분기 리뷰도 노션 'Client Report' 표를 씁니다. '집계 월' 칸에 2026-Q4 처럼 분기를 적은 행이 분기 리뷰 행입니다.
계산은 `quarter_math`, 화면은 `quarter_render` 가 하고, 여기서는 순서만 잇습니다.
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests

from . import notion_source, quarter_math, quarter_render, quarter_source, requests_queue, soha_source, tables
from .notion_source import Client, NotionError, plain

MIN_MONTHS = 2  # 분기 안에 글을 발행한 달이 이보다 적으면 다음 분기부터 만듭니다
MAX_CASES = 4
READ_LIMIT = 2600  # 읽을 응답 한 건에서 보여 줄 글자 수(병원 이름이 나온 자리 앞뒤)
HOSPITAL = re.compile(r"병원|의원|치과|안과|외과|내과|피부과|한의원|클리닉|메디")
SUFFIX = re.compile(r"(한방병원|한의원|병원|의원|치과|안과|클리닉|센터)$")


# ── 고객사 설정 ─────────────────────────────────────────────────────────────


def settings(client: str, folder: Path | None = None) -> dict[str, Any]:
    """clients.json 의 예외 설정과, 없을 때 쓰는 기본값(병원 이름, 병원명 검색어)."""
    path = Path(__file__).resolve().parents[2] / "clients.json"
    entry = (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}).get(client, {})
    config = dict(entry.get("quarter") or {})
    mixups = entry.get("mixups") or {}
    brand, domain = client, ""
    if folder:
        latest = quarter_math._read_json(folder, "soha-latest.json") or {}
        brands = ((latest.get("competitors") or {}).get("share") or {}).get("brands") or []
        registered = next((str(item["name"]) for item in brands if item.get("isOwn") and item.get("name")), client)
        runs = quarter_math._read_json(folder, "soha-runs.json") or {}
        domain = str((runs.get("site") or {}).get("domain", ""))
        days = [run["analysisDate"] for run in runs.get("runs", [])]
        brand = config.get("brand") or answer_name(folder, days[-1] if days else "", [registered, client, client.replace(" ", "")])
    terms = config.get("brand_terms") or brand_terms(client, brand, domain)
    config.setdefault("hospital", bool(HOSPITAL.search(client)))
    return {"brand": brand, "terms": terms, "config": config,
            "mix": {"text": mixups.get("text", ""), "sources": mixups.get("sources", "")}}


def logic_from(config: dict[str, Any]) -> str:
    return config.get("compare_from") or config.get("mention_logic_from", "")


def answer_name(folder: Path, day: str, names: list[str]) -> str:
    """AI 답변에 실제로 적히는 이름. Soha AI 에 등록한 이름('○○안과의원')과 답변에 나오는 이름('○○안과')이 다를 수 있어,
    마지막 회차에서 언급된 응답에 가장 많이 나온 이름을 씁니다. 같으면 긴 이름입니다."""
    texts = [row.get("응답 텍스트", "") for row in quarter_math._rows(folder, day) if quarter_math._true(row.get("언급 여부", ""))] if day else []
    unique = [name for index, name in enumerate(names) if name and name not in names[:index]]
    return max(unique, key=lambda name: (sum(name in text for text in texts), len(name)))


def brand_terms(client: str, brand: str = "", domain: str = "") -> list[str]:
    """검색어를 병원명 검색어와 그 밖으로 나눌 때 쓰는 낱말. 이름에서 '병원' 같은 끝말을 뗀 것과 도메인 이름입니다."""
    found = []
    for name in (client, brand):
        core = SUFFIX.sub("", notion_source.squash(name))
        if len(core) >= 2 and core not in found:
            found.append(core)
    label = tables.bare_domain(domain).split(".")[0] if domain else ""
    if len(label) >= 4:
        found.append(label)
    return found


# ── 대상 고르기 ─────────────────────────────────────────────────────────────


def omit(notion: Client, project: dict[str, Any], quarter: str) -> str:
    """이번 분기 리뷰를 만들지 않는 사유. 판단할 수 없으면 빼지 않습니다."""
    start, end = quarter_source.quarter_range(quarter)
    began = plain(project["properties"].get("시작일"))[:10]
    if began >= "2000" and began >= start.isoformat():
        return f"시작일({began})이 분기 시작({start.isoformat()}) 이후라 비교할 이전 기록이 없습니다. 다음 분기부터 만듭니다."
    try:
        months = quarter_source.published_months(notion, project["id"])
    except (NotionError, KeyError):
        return ""
    active = [month for month in quarter_source.months(start, end) if month in months]
    if len(active) < MIN_MONTHS:
        return f"이 분기에 콘텐츠를 발행한 달이 {len(active)}개월이라 다음 분기부터 만듭니다."
    return ""


def enqueue(notion: Client, quarter: str = "", dry: bool = False, today: date | None = None) -> dict[str, Any]:
    """진행 중인 Medical 고객사마다 그 분기의 요청 행을 만듭니다. 같은 고객사·같은 분기 행이 있으면 만들지 않습니다."""
    today = today or datetime.now(requests_queue.KST).date()
    quarter = quarter_source.parse_quarter(quarter, today)
    if quarter_source.quarter_range(quarter)[1] >= today:
        raise ValueError(f"{quarter}은 아직 끝나지 않았습니다. 끝난 분기만 자동으로 만듭니다.")
    existing: set[tuple[str, str]] = set()
    for row in notion.rows(requests_queue.DATA_SOURCE):
        text = plain(row["properties"].get("집계 월"))
        try:
            if requests_queue.kind_of(row["properties"]) == "quarter":
                existing.add((notion_source.squash(plain(row["properties"].get("고객사"))), quarter_source.parse_quarter(text, today)))
        except ValueError:
            continue
    owner_column = requests_queue.columns(notion).get("담당자", {}).get("type") == "people"
    created, already, omitted = [], [], []
    for row in notion.rows(notion_source.PROJECTS):
        props = row["properties"]
        name = plain(props.get("프로젝트 이름"))
        teams = [item["name"] for item in props.get("팀", {}).get("multi_select", [])]
        if not name or "템플릿" in name or plain(props.get("상태")) != "진행 중" or "Medical" not in teams:
            continue
        if (notion_source.squash(name), quarter) in existing:
            already.append(name)
            continue
        reason = omit(notion, row, quarter)
        if reason:  # 사람이 표에 직접 요청 행을 만들면 그때는 만듭니다.
            omitted.append({"client": name, "reason": reason})
            continue
        if not dry:
            fields = {"고객사": {"title": [{"type": "text", "text": {"content": name}}]},
                      "집계 월": requests_queue._text(quarter), "상태": {"select": {"name": "요청"}},
                      "요청 메모": requests_queue._text("분기 리뷰 자동 생성")}
            if "유형" in requests_queue.columns(notion):
                fields.update(requests_queue.kind_field("quarter"))
            owners = [{"object": "user", "id": person["id"]} for person in props.get("담당자", {}).get("people", [])]
            if owner_column and owners:
                fields["담당자"] = {"people": owners}
            notion.call("POST", "/pages", json={
                "parent": {"type": "data_source_id", "data_source_id": requests_queue.DATA_SOURCE}, "properties": fields})
        existing.add((notion_source.squash(name), quarter))
        created.append(name)
    return {"quarter": quarter, "created": created, "already": already, "omitted": omitted}


# ── 요청 행 ────────────────────────────────────────────────────────────────


def start(notion: Client, row: str) -> dict[str, Any]:
    """행을 '생성 중'으로 잡고, 앞서 만든 초안이 붙어 있으면 그때의 문안·판정·캡처 목록을 작업 폴더에 되돌려 놓습니다."""
    props = notion.call("GET", f"/pages/{row}")["properties"]
    if requests_queue.kind_of(props) != "quarter":
        raise ValueError("분기별 리포트 행이 아닙니다. 월간 리포트 행은 monthly-report 스킬의 start 로 처리합니다.")
    quarter = quarter_source.parse_quarter(plain(props.get("집계 월")))
    client, _ = notion_source.find_project(notion, plain(props.get("고객사")))
    folder = quarter_source.folder(client, quarter)
    folder.mkdir(parents=True, exist_ok=True)
    info: dict[str, Any] = {"row": row, "client": client, "quarter": quarter, "memo": plain(props.get("요청 메모")),
                            "folder": str(folder), "restored": []}
    files = props.get("고친 편집본", {}).get("files") or props.get(requests_queue.draft_column(notion), {}).get("files") or []
    if files:
        latest = files[-1]
        response = requests.get(latest[latest["type"]]["url"], timeout=120)
        response.raise_for_status()
        state = quarter_render.state_of(response.content.decode("utf-8-sig"))
        if state and (notion_source.squash(state.get("client", "")) != notion_source.squash(client) or state.get("quarter") != quarter):
            raise ValueError(f"붙어 있는 초안은 ‘{state.get('client')}’ {state.get('quarter')} 것입니다. 이 행과 다릅니다.")
        for name in ("prose", "judgments", "captures"):
            if state.get(name):
                (folder / f"{name}.json").write_text(json.dumps(state[name], ensure_ascii=False, indent=1), encoding="utf-8")
                info["restored"].append(name)
    requests_queue.update(notion, row, **{"상태": {"select": {"name": "생성 중"}}, "확인할 항목": requests_queue._text("")})
    return info


def deliver(notion: Client, row: str, client: str, quarter: str, memo_notes: list[str] | None = None) -> dict[str, Any]:
    """초안을 만들어 행에 붙이고 '검수 대기'로 바꿉니다. 담당자가 먼저 볼 것은 '확인할 항목'에 적습니다."""
    folder = quarter_source.folder(client, quarter)
    chosen = settings(client, folder)
    path = quarter_render.build(folder, quarter, client, chosen["brand"], chosen["mix"], chosen["config"])
    notes = [f"[요청 메모 확인] {item.strip()}" for item in memo_notes or [] if item.strip()]
    notes += json.loads((folder / "notes.json").read_text(encoding="utf-8"))
    upload_id = requests_queue.upload(notion, path, path.name)
    extra: dict[str, Any] = {}
    if requests_queue.columns(notion).get("담당자", {}).get("type") == "people":
        current = notion.call("GET", f"/pages/{row}")["properties"].get("담당자", {}).get("people", [])
        people = [] if current else requests_queue.owners(notion, client)
        if people:
            extra["담당자"] = {"people": people}
    requests_queue.update(notion, row, **extra, **{
        requests_queue.draft_column(notion): {"files": [{"type": "file_upload", "file_upload": {"id": upload_id}, "name": path.name}]},
        "고친 편집본": {"files": []},
        "상태": {"select": {"name": "검수 대기"}},
        "검사 결과": {"select": {"name": "확인 필요" if notes else "통과"}},
        "확인할 항목": requests_queue._text("\n".join(f"· {item}" for item in notes)),
        "집계 월": requests_queue._text(quarter),
        **requests_queue.kind_field("quarter"),
        "생성 시각": {"date": {"start": datetime.now(requests_queue.KST).isoformat(timespec="minutes")}},
    })
    return {"row": row, "file": str(path), "size": path.stat().st_size, "notes": notes}


# ── 수집과 읽을 응답 ─────────────────────────────────────────────────────────


def collect(client: str, quarter: str) -> dict[str, Any]:
    folder = quarter_source.folder(client, quarter)
    folder.mkdir(parents=True, exist_ok=True)
    terms = settings(client)["terms"]
    report = quarter_source.collect(client, quarter, folder, terms)
    report.update({"folder": str(folder), "brand": settings(client, folder)["brand"], "brand_terms": terms})
    report["to_read"] = reading_list(client, quarter)
    return report


def _excerpt(text: str, brand: str) -> str:
    """병원 이름이 나온 자리 앞뒤만. 링크 주소는 줄입니다."""
    text = re.sub(r"\]\((https?://[^)\s]+)\)", lambda found: f"]({quarter_math._host(found[1])})", text)
    spots = [found.start() for found in re.finditer(re.escape(brand), text)]
    if len(text) <= READ_LIMIT or not spots:
        return text[:READ_LIMIT]
    first, last = max(0, spots[0] - 900), min(len(text), spots[-1] + 900)
    if last - first > READ_LIMIT:
        last = first + READ_LIMIT
    return ("… " if first else "") + text[first:last] + (" …" if last < len(text) else "")


def reading_list(client: str, quarter: str) -> dict[str, Any]:
    """추천 질문 응답 가운데 규칙만으로 유형을 정하기 어려운 것을 to-read.md 로 적습니다. 읽고 judgments.json 에 유형을 적습니다."""
    folder = quarter_source.folder(client, quarter)
    chosen = settings(client, folder)
    before, inside, _ = quarter_math.compare_days(folder, quarter, logic_from(chosen["config"]))
    items = quarter_math.unread(folder, [*before, *inside], chosen["brand"], chosen["mix"])
    lines = [
        f"# 읽고 유형을 정할 응답 {len(items)}건",
        "",
        "응답마다 judgments.json 에 `\"키\": \"유형\"` 한 줄을 적습니다. 유형은 추천 목록 / 본문 참고 / 출처 표기 / 확인 필요 중 하나입니다.",
        "",
    ]
    for item in items:
        row = next(row for row in quarter_math._rows(folder, item["day"])
                   if row["분석 모델"] == item["channel"] and row["프롬프트 ID"] == item["prompt_id"])
        mixed = ""
        if item["mix"]:
            pattern = chosen["mix"].get("sources")
            hosts = sorted({quarter_math._host(url) for url in row.get("인용 출처", "").split(" | ")
                            if pattern and re.search(pattern, url)})
            mixed = "다른 병원 신호: " + ("출처 " + ", ".join(hosts) if hosts else "본문")
        lines += [
            f"## {quarter_math.judgment_key(item['day'], item['channel'], item['prompt_id'])}",
            f"- 질문: {item['question']}",
            f"- 규칙으로 정한 유형: {item['kind']}" + (f" · {mixed}" if mixed else ""),
            "",
            _excerpt(row.get("응답 텍스트", ""), chosen["brand"]),
            "",
        ]
    path = folder / "to-read.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return {"count": len(items), "file": str(path), "judgments": str(folder / "judgments.json")}


def facts(client: str, quarter: str) -> dict[str, Any]:
    """문안을 쓰기 전에 볼 수치. 지금 문안으로 초안을 한 번 만들고, 장마다 화면에 나온 글자를 facts.txt 로 적습니다."""
    folder = quarter_source.folder(client, quarter)
    chosen = settings(client, folder)
    path = quarter_render.build(folder, quarter, client, chosen["brand"], chosen["mix"], chosen["config"])
    page = path.read_text(encoding="utf-8")
    out = []
    for key, body in re.findall(r'<section class="slide" data-key="([^"]+)">(.*?)</section>', page, re.S):
        body = re.sub(r'src="data:[^"]+"', "", body)
        body = re.sub(r"</(tr|p|h2|h3|li|div|article|text)>", "\n", body)
        body = re.sub(r"</t[dh]>", " | ", body)
        text = re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", body)))
        out.append(f"=== {key}\n" + "\n".join(line.strip() for line in text.splitlines() if line.strip(" |")))
    more = quarter_math.soha_more(folder, quarter, chosen["brand"], chosen["mix"], logic_from(chosen["config"]))
    extra = {
        "추천 목록에 한 번도 오르지 못한 추천 질문": more["recommend_never"],
        "추천 목록에 10회 이상 오른 추천 질문 수": more["recommend_often"],
        "회차별 추천 목록 건수": {day: more["kinds_by_run"][day].get("추천 목록", 0) for day in [*more["runs_before"], *more["runs_inside"]]},
        "수집 점검": more["collection"],
    }
    out.append("=== 그 밖의 수치\n" + json.dumps(extra, ensure_ascii=False, indent=1))
    target = folder / "facts.txt"
    target.write_text("\n\n".join(out), encoding="utf-8")
    return {"facts": str(target), "draft": str(path), "notes": json.loads((folder / "notes.json").read_text(encoding="utf-8")),
            "candidates": candidates(client, quarter)}


# ── 답변 화면 캡처 ───────────────────────────────────────────────────────────


def candidates(client: str, quarter: str, limit: int = 12) -> list[dict[str, Any]]:
    """답변 사례로 찍을 만한 응답: 최근 회차부터, 추천 목록에 오른 응답을 AI 가 겹치지 않게."""
    folder = quarter_source.folder(client, quarter)
    chosen = settings(client, folder)
    data = quarter_math._read_json(folder, "soha-runs.json")
    start, end = quarter_source.quarter_range(quarter)
    days = [run["analysisDate"] for run in data["runs"] if start.isoformat() <= run["analysisDate"] <= end.isoformat()]
    judged = quarter_math.judgments(folder)
    picked: list[dict[str, Any]] = []
    for day in reversed(days[-3:]):
        rows = quarter_math._rows(folder, day)
        for item in quarter_math.classify_mentions(rows, chosen["brand"], chosen["mix"]["text"], chosen["mix"]["sources"], judged, day,
                                                   quarter_math._domain(folder)):
            if item["kind"] != "추천 목록" or (item["needs_read"] and not item["read"]):
                continue
            picked.append({"key": quarter_math.judgment_key(day, item["channel"], item["prompt_id"]),
                           "question": item["question"], "rank": item["rank"], "cited": item["cited"]})
    first: dict[str, dict[str, Any]] = {}
    for item in picked:  # AI 마다 가장 최근 응답 하나를 앞에 둡니다
        first.setdefault(item["key"].split("|")[1], item)
    return ([*first.values()] + [item for item in picked if item not in first.values()])[:limit]


def capture(client: str, quarter: str, keys: list[str]) -> dict[str, Any]:
    """Soha AI '프롬프트 상세' 화면을 그대로 찍습니다. 키가 없으면 captures.json 에 적힌 사례 중 화면이 없는 것을 다시 찍습니다."""
    folder = quarter_source.folder(client, quarter)
    chosen = settings(client, folder)
    shots_dir = folder / "captures"
    shots_dir.mkdir(parents=True, exist_ok=True)
    path = folder / "captures.json"
    cases = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    known = {item.get("key") for item in cases}
    for key in keys:
        day, channel, prompt_id = key.split("|", 2)
        row = next((row for row in quarter_math._rows(folder, day)
                    if row["분석 모델"] == channel and row["프롬프트 ID"] == prompt_id), None)
        if not row:
            raise ValueError(f"이 응답을 찾지 못했습니다: {key}")
        if key not in known:
            stem = f"case-{re.sub(r'[^0-9a-zA-Z]+', '-', key)[:60]}"
            cases.append({"key": key, "channel": channel, "date": day, "question": row["프롬프트 내용"],
                          "shots": [{"file": f"{stem}-top.jpg"}, {"file": f"{stem}.jpg"}], "headline": "", "points": []})
    if len(cases) > MAX_CASES:
        raise ValueError(f"답변 사례는 {MAX_CASES}개까지입니다. captures.json 에서 쓰지 않을 사례를 지운 뒤 다시 실행하세요.")
    jobs = []
    for item in cases:
        if not item.get("key") or quarter_render._shots(folder, item):
            continue
        day, channel, prompt_id = item["key"].split("|", 2)
        jobs.append({"id": prompt_id, "channel": channel, "date": day, "question": item["question"],
                     "top": str(shots_dir / item["shots"][0]["file"]), "file": str(shots_dir / item["shots"][-1]["file"])})
    problems: list[str] = []
    if jobs:
        notion = notion_source.client()
        _, page = notion_source.find_project(notion, client)
        user, password = soha_source.account(notion, page)
        domain = quarter_math._read_json(folder, "soha-runs.json")["site"]["domain"]
        env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, DOMAIN=tables.bare_domain(domain), BRAND=chosen["brand"],
                   JOBS=json.dumps(jobs, ensure_ascii=False))
        try:
            run = subprocess.run(["node", str(soha_source.CAPTURE_SCRIPT)], env=env, capture_output=True, text=True, timeout=900)
            for line in run.stdout.splitlines():
                if line.startswith("STOP "):
                    problems.append(line[5:].strip())
                elif line.startswith("SKIP "):
                    skipped = json.loads(line[5:])
                    problems.append(f"{Path(skipped.get('file', '')).name}: {skipped.get('reason', '')}")
        except subprocess.TimeoutExpired:
            problems.append("답변 화면 캡처가 제한 시간 안에 끝나지 않았습니다.")
    path.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"captures": str(path),
            "cases": [{"key": item.get("key"), "shots": [str(shots_dir / part["file"]) for part in item["shots"]],
                       "ready": quarter_render._shots(folder, item), "headline": bool(item.get("headline"))} for item in cases],
            "problems": problems}
