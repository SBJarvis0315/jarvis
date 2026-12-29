"""작업 파일 → 렌더러가 읽는 값(report·publishedPosts·upcomingPosts).

고객용 HTML 에는 여기서 고른 값만 들어갑니다. warnings 와 내부 필드
(searchSource·gaSource·sohaSource)는 이 함수의 결과에 없습니다.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from . import tables

TITLES = ("이번 달 성과", "개선할 부분", "다음 달에 할 일")
#: 콘텐츠 발행 전 양식의 요약 세 칸
SETUP_TITLES = ("이번 달 완료한 작업", "진행 중인 작업", "다음 달에 할 일")
HOSPITAL = re.compile(r"병원|의원|클리닉|치과|한의원|외과|내과|안과|피부과")


def _type_rates(rows: list[list[str]]) -> list[list[Any]]:
    grouped: dict[str, list[Any]] = {}
    for kind, channel, questions, *cells in rows:
        entry = grouped.setdefault(kind, [kind, 0, []])
        if channel == tables.ALL_CHANNELS:
            entry[1] = int(tables.number(questions) or 0)
        entry[2].append([channel, *cells])
    return list(grouped.values())


def terms(client: str, industry: str = "", grouped: bool = False) -> dict[str, Any]:
    """업종에 맞는 표현. 병원이 아닌 고객사에 '병원·환자·내원'이 남지 않게 합니다.

    grouped: 경쟁 비교를 그룹으로 나눠 보는 고객사."""
    kind = industry.strip() or ("병원" if HOSPITAL.search(client) else "")
    if kind in ("병원", "의원", "의료"):
        name, content, competitors = "병원명", "병원 콘텐츠", "경쟁 병원별 브랜드 언급률"
        share = "추적 중인 병원들의 전체 언급 중 우리 병원이 차지한 비율입니다."
        mention = "전체 AI 답변 중 우리 병원 이름이 등장한 답변의 비율입니다."
        citation = "전체 AI 답변 중 우리 병원 웹사이트를 출처로 인용한 답변의 비율입니다."
        rank = "추적 중인 병원을 브랜드 언급률 기준으로 비교한 순위입니다."
    else:
        name, content, competitors = "브랜드명", "자사 콘텐츠", "경쟁사별 브랜드 언급률"
        share = "추적 중인 브랜드의 전체 언급 중 우리 브랜드가 차지한 비율입니다."
        mention = "전체 AI 답변 중 우리 브랜드 이름이 등장한 답변의 비율입니다."
        citation = "전체 AI 답변 중 자사 웹사이트를 출처로 인용한 답변의 비율입니다."
        rank = "추적 중인 브랜드를 브랜드 언급률 기준으로 비교한 순위입니다."
    if grouped:
        many = "병원" if name == "병원명" else "브랜드"
        share = (f"비교 그룹에 든 {many}들의 전체 언급 중 우리 {many}이 차지한 비율입니다. "
                 "그룹마다 기준이 달라 서로 비교하지 않습니다.")
        rank = f"비교 그룹 안에서 {many}을 브랜드 언급 수 기준으로 비교한 순위입니다."
    return {
        "name": name,
        "comparisonNote": f"{name}이 언급되거나 {content}가 인용된 응답 비율",
        "newQuestionsNote": f"전월에 노출되지 않았던 질문에서 {name}이 언급되거나 {content}가 인용됐습니다.",
        "competitorsTitle": competitors,
        "mentionBadge": f"{name} 언급",
        "definitions": [
            ["질문 커버리지율",
             f"추적 질문 중 하나 이상의 AI 채널에서 {name}이 언급되거나 {content}가 인용된 질문의 비율입니다."],
            ["브랜드 점유율", share],
            ["브랜드 언급률", mention],
            ["우리 사이트 인용률", citation],
            ["브랜드 순위", rank],
        ],
    }


def _type_key(kind: str) -> str:
    return {"롱폼": "long", "숏폼": "short", "네이버": "naver"}[kind]


def build(data: dict[str, str]) -> dict[str, Any]:
    """검증을 통과한 data → 바인딩. 형식 오류는 validate 가 먼저 잡습니다."""
    year, month = tables.split_period(data["period"])
    rows = {field: tables.parse(field, data.get(field, "")) for field in tables.COLUMNS}

    setup = data.get("mode") == tables.SETUP
    brief = data.get("mode") == tables.BRIEF
    summary = [] if brief else [
        [title, data.get(field, "").strip(), field]
        for title, field in zip(SETUP_TITLES if setup else TITLES, tables.PROSE_FIELDS, strict=True)
        if data.get(field, "").strip()
    ]
    plans = [] if brief else [
        [[*row, "", "", ""][i] for i in range(3)]
        for row in rows["plans"] if any(cell for cell in row)
    ]

    metrics = []
    for row in rows["metrics"]:
        label, before, after = row[0], tables.number(row[1]), tables.number(row[2])
        rank = label.split(tables.GROUP_MARK)[0] == "브랜드 순위"
        if rank:
            before, after = (None if before is None else int(before)), int(after)
        note = row[3] if len(row) > 3 and row[3] else ""
        metrics.append([label, before, after, [note] if note else [],
                        "rank" if rank else "coverage" if label == "질문 커버리지율" else ""])

    newly: dict[str, list[str]] = {}
    covered = previous_covered = comparable = 0
    for question, category, before, after in rows["prompts"]:
        now = after == "1"
        was = None if before in tables.EMPTY else before == "1"
        covered += now
        comparable += was is not None
        previous_covered += bool(was)
        if now and was is False:  # 전월 미측정(None)은 신규가 아닙니다.
            newly.setdefault(category or "기타", []).append(question)
    total = len(rows["prompts"])
    if total and not any(metric[4] == "coverage" for metric in metrics):
        before = previous_covered / total * 100 if comparable == total else None
        metrics.insert(0, ["질문 커버리지율", before, covered / total * 100,
                           [f"{total}개 질문 중 {covered}개에서 노출"], "coverage"])

    def pairs(field: str, percent: bool = False) -> list[list[Any]]:
        out = []
        for label, before, after in rows[field]:
            values = [tables.number(before), tables.number(after)]
            out.append([label, *([f"{_trim(v)}%" for v in values] if percent else values)])
        return out

    evidence = {}
    for field, key in (("soha", "sohaEvidence"), ("web", "webEvidence")):
        evidence[key] = [
            {"platform": row[0], "question": row[1], "observedOn": row[2], "image": row[3],
             "mentioned": row[4] == "1", "citedUrl": (row[5] if len(row) > 5 and row[5] else None)}
            for row in rows[field][:tables.EVIDENCE_LIMIT[field]]
        ]

    report: dict[str, Any] = {
        "client": data["client"].strip(), "year": year, "month": month,
        "previousMonth": 12 if month == 1 else month - 1, "nextMonth": 1 if month == 12 else month + 1,
        "summary": summary, "plans": plans, "remarks": str(data.get("remarks", "")).strip(), "aiMetrics": metrics,
        "newQuestions": [[topic, questions] for topic, questions in newly.items()],
        "channels": pairs("channels"), "categories": pairs("categories"),
        # 질문 유형을 따로 정한 고객사만: [유형, 질문 수, [[채널, 답변 수, 인용 수, 인용률, 전월 인용률, 언급 수, 언급률, 전월 언급률]]]
        "typeRates": _type_rates(rows["typeRates"]),
        "competitors": pairs("competitors", percent=True),
        # 경쟁 비교를 그룹으로 나눠 보는 고객사만: [그룹 이름, [구성]] 과 안내 문구
        "competitorGroups": [[row[0], row[1].split("|")] for row in rows["competitorGroups"]],
        "competitorNote": data.get("competitorNote", "").strip(),
        **evidence,
        "search": {"rows": rows["search"], "note": data.get("searchNote", "").strip()} if rows["search"] else None,
        "analytics": ({"rows": rows["ga"], "channels": rows["gaChannels"], "note": data.get("gaNote", "").strip()}
                      if rows["ga"] or rows["gaChannels"] else None),
        "terms": terms(data["client"], data.get("industry", ""), grouped=bool(rows["competitorGroups"])),
        # 기획 매니저가 초안에서 ×로 뺀 칸의 열쇠
        "hidden": [row[0] for row in tables.parse("hiddenBoxes", data.get("hiddenBoxes", "")) if row and row[0]],
        # 콘텐츠 발행 전 양식일 때만: 착수일, 작업 내역 카드, 기획·제작 현황, 지금 노출되고 있는 질문
        "setup": {
            "startDate": data.get("startDate", ""),
            "work": tables.setup_cards(data.get("setupWork", "")),
            "planning": [[*row, "", "", ""][:4] for row in rows["planning"]],
            "cited": [row[0] for row in rows["prompts"] if row[3] == "1"],
        } if setup else None,
        # 성과·운영계획 양식일 때만: 요약, 본문 네 장, 목표 표, 요청사항
        "brief": _brief(data, month) if brief else None,
    }
    if brief:
        report["terms"] = brief_terms(report["terms"], data["client"], bool(rows["sourceRank"]))
        checked = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", data.get("searchChecked", "").strip())
        if report["search"] and checked:  # 며칠 뒤 다시 조회하면 값이 조금 달라지므로 조회일을 함께 적습니다.
            before = (date(year, month, 1) - timedelta(days=1))
            last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
            report["search"]["note"] = (f"{report['search']['note']} {before.month}월 1~{before.day}일과 {month}월 1~{last}일을 비교했고, "
                                        f"{int(checked[2])}월 {int(checked[3])}일에 조회한 값입니다.").strip()

    published: dict[str, list[list[Any]]] = {"long": [], "short": [], "naver": []}
    for row in rows["published"]:
        row = row + [""] * (5 - len(row))
        published[_type_key(row[0])].append([row[1], row[2], row[3], row[4] or None])

    return {
        "report": report, "publishedPosts": published, "upcomingPosts": upcoming(rows["upcoming"], rows["upcomingPlan"]),
        "outputTitle": tables.output_name(data["client"], data["period"]),
    }


def _brief(data: dict[str, str], month: int) -> dict[str, Any]:
    body = tables.brief(data.get("brief", ""))
    following = 1 if month == 12 else month + 1
    dates = (tables.parse("sohaSource", data.get("sohaSource", "")) or [["", ""]])[0]
    groups = tables.parse("competitorGroups", data.get("competitorGroups", ""))
    brands = tables.parse("brandTable", data.get("brandTable", ""))
    # 병원별 비교표는 가장 큰 비교 그룹(없으면 등록 브랜드 전체)을 보여 줍니다.
    widest = max(groups, key=lambda row: len(row[1].split("|")), default=None)
    members = widest[1].split("|") if widest else [row[0] for row in brands]
    stats = tables.parse("naverStats", data.get("naverStats", ""))
    return {
        "summary": body["summary"],
        "sections": [[key, title.format(next=following), body["sections"][key]] for key, title in tables.BRIEF_SECTIONS],
        "requests": body["requests"],
        "goals": [[*row, "", "", "", "", ""][:5] for row in tables.parse("goals", data.get("goals", ""))],
        "goalsNote": body["goalsNote"], "publishedNote": body["publishedNote"],
        "notes": body["sections"][tables.BRIEF_NOTES],
        # Soha AI 측정일(전월 기준, 당월 기준). 캡처와 비교표의 안내 문구에 씁니다.
        "measured": [dates[0] if dates else "", dates[1] if len(dates) > 1 else ""],
        # [이름, 구분, 전월 언급 답변, 당월 언급 답변, 당월 언급률, 전월 인용 답변, 당월 인용 답변, 당월 언급 채널 수]
        "brands": {"title": f"{widest[0]} {len(members)}곳 비교" if widest else "병원별 비교",
                   "rows": [row[:8] for row in brands if row[0] in members]} if brands else None,
        "labels": dict(tables.BRIEF_LABELS),
        # 네이버 블로그 전체 통계: 요약 글과 캡처(기획 매니저가 초안에서 넣습니다)
        "naver": {"summary": stats[0][0] if stats else "", "images": [row[0] for row in stats[1:1 + tables.NAVER_STATS_LIMIT]]},
    }


def brief_terms(base: dict[str, Any], client: str, ranked: bool) -> dict[str, Any]:
    """성과·운영계획 양식의 지표 설명. 고객사가 써 온 이름(SoV, Visibility Score, GEO 출처 순위)을 함께 적습니다."""
    name = terms(client)["name"]
    notes = {
        "브랜드 점유율": f"브랜드 점유율(SoV)은 그룹 안의 전체 {name} 언급 수 중 {client.strip()}의 비율입니다. "
                    f"실제 시장 점유율이나 {'환자' if name == '병원명' else '고객'} 유입과는 다릅니다.",
        "브랜드 언급률": f"전체 AI 답변 중 {name}이 나온 답변의 비율입니다(Visibility Score). "
                    "이 중 첫 번째로 언급된 답변의 비율이 1순위 언급 비율입니다.",
        "우리 사이트 인용률": "전체 AI 답변 중 홈페이지를 출처로 인용한 답변의 비율입니다. "
                       "같은 답변에서 여러 주소를 인용해도 응답 수는 1건입니다.",
    }
    definitions = [[title, notes.get(title, text)] for title, text in base["definitions"]]
    if ranked:
        definitions.append(["GEO 출처 순위", "AI 답변에 인용된 주소 수를 기준으로 도메인별 순위를 봅니다. "
                                         "하나의 답변에서 여러 주소가 인용될 수 있어 홈페이지 인용 응답 수 순위와 다릅니다."])
    return {**base, "definitions": definitions}


def upcoming(titles: list[list[str]], plan: list[list[str]]) -> list[list[Any]]:
    """익월 발행 예정: 유형마다 [유형, 건수, 글 제목들, 안내 문구]. 건수는 적어 둔 값이 먼저이고, 없으면 글 수입니다."""
    out = []
    planned = {row[0]: row for row in plan}
    for kind in tables.PLAN_KINDS:
        names = [title for found, title in titles if found == kind]
        row = [*planned.get(kind, [kind]), "", ""]
        count = int(row[1]) if row[1].strip().isdigit() else len(names)
        if count or names or row[2].strip():
            out.append([kind, count, names, row[2].strip()])
    return out


def _trim(value: float | None) -> str:
    """비율은 딱 떨어지는 값도 소수 첫째 자리까지 적습니다(5 → 5.0)."""
    return f"{value:.1f}" if value is not None else ""


def used_images(bindings: dict[str, Any]) -> list[str]:
    """실제 화면에 쓰는 이미지 파일명. 고객용 HTML 에는 이것만 넣습니다."""
    names = [item["image"] for key in ("sohaEvidence", "webEvidence") for item in bindings["report"][key]]
    names += ((bindings["report"].get("brief") or {}).get("naver") or {}).get("images", [])
    names += [row[3] for key in ("long", "short", "naver") for row in bindings["publishedPosts"][key] if row[3]]
    return list(dict.fromkeys(names))
