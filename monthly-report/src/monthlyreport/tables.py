"""작업 파일(v8 호환)의 표 규격과 읽기·쓰기.

작업 파일의 data 값은 전부 문자열이고, 표는 머리글 없는 TSV 입니다.
실제 탭이 열, 실제 줄바꿈이 행을 나눕니다. 글 제목의 세로줄(|)은 구분자가 아닙니다.

v8 생성기는 입력 전체에 trim 을 걸어 마지막 행의 끝 빈 열이 사라졌습니다.
여기서는 행 단위로만 다루고, 모자란 끝 열은 빈 칸으로 채웁니다. 빈 칸과 숫자 0 은 다릅니다.
"""

from __future__ import annotations

import re
from datetime import date

#: 캡처 장수 상한. 자동 수집은 3장까지이고, AI 웹 답변은 기획 매니저가 편집본에서 더 넣을 수 있습니다.
EVIDENCE_LIMIT = {"soha": 3, "web": 10}
AUTO_EVIDENCE = 3

#: 표 필드 → (최소 열, 최대 열)
COLUMNS: dict[str, tuple[int, int]] = {
    "metrics": (3, 4),
    "prompts": (4, 4),
    "channels": (3, 3),
    "categories": (3, 3),
    "competitors": (3, 3),
    "competitorGroups": (2, 2),
    "search": (4, 4),
    "ga": (4, 4),
    "gaChannels": (5, 5),
    "plans": (3, 3),
    "soha": (5, 6),
    "web": (5, 6),
    "published": (3, 5),
    "upcoming": (2, 2),
    "upcomingPlan": (3, 3),
    "planning": (2, 4),
    "goals": (1, 5),
    "typeRates": (10, 10),
    "brandTable": (11, 11),
    "sourceRank": (4, 4),
    "naverStats": (1, 1),
}

#: 끝 열이 비어도 되는 표 → 꼭 있어야 하는 앞쪽 열 수
REQUIRED: dict[str, int] = {"search": 3, "ga": 3, "gaChannels": 3, "prompts": 2, "plans": 1, "upcomingPlan": 1, "planning": 2, "goals": 1, "typeRates": 4}

PROSE_FIELDS = ("achievement", "improvement", "next")
NOTE_FIELDS = ("searchNote", "gaNote")
#: 네이버 블로그 전체 통계(성과·운영계획 양식의 참고자료): 첫 줄은 요약 글, 그 아래는 한 줄에 캡처 파일 이름 하나
NAVER_STATS_LIMIT = 3
#: 고객용 HTML 에 절대 넣지 않는 내부 필드
INTERNAL_FIELDS = ("searchSource", "gaSource", "sohaSource", "industry", "briefFacts")

SOHA_FIELDS = ("metrics", "prompts", "channels", "categories", "competitors", "soha", "typeRates", "brandTable", "sourceRank")
#: 고객사가 정한 질문 유형(clients.json 의 question_types)에 없는 질문
UNTYPED = "미분류"
#: 유형별 표에서 채널을 합친 줄
ALL_CHANNELS = "전체"
#: 지표 이름 뒤에 비교 그룹을 붙일 때의 구분 기호(예: "브랜드 점유율 · 모니터링 그룹")
GROUP_MARK = " · "
METRIC_NAMES = ("질문 커버리지율", "브랜드 점유율", "브랜드 언급률", "우리 사이트 인용률", "브랜드 순위")
CITATION_KPI = "우리 사이트 인용률"
CONTENT_TYPES = ("롱폼", "숏폼", "네이버")
#: 익월 발행 예정에 적는 유형. 뒤의 둘은 플래너에 글 목록이 없어 건수와 안내 문구만 나옵니다.
PLAN_KINDS = (*CONTENT_TYPES, "네이버 UGC", "뉴스레터")
UNPLANNED_NOTE = "로드맵의 주력 분야와 아직 노출되지 않은 주제를 중심으로 구성해 발행할 예정입니다."
#: 월별 로드맵을 두지 않는 고객사(clients.json 의 "roadmap": false)에 쓰는 문구
NO_ROADMAP_NOTE = "아직 노출되지 않은 주제를 중심으로 구성해 발행할 예정입니다."
#: 네이버 글은 월별 로드맵이 아니라 그달 롱폼 주제에 맞춰 키워드를 고릅니다.
NAVER_UNPLANNED_NOTE = "롱폼 주제와 적합한 네이버용 키워드를 선별하여 순차적으로 발행하겠습니다."


def unplanned_note(kind: str) -> str:
    """익월 글이 아직 기획 전인 유형에 넣는 기본 안내 문구."""
    return NAVER_UNPLANNED_NOTE if kind == "네이버" else UNPLANNED_NOTE
UNLISTED_NOTE = "세부 주제는 확정되는 대로 공유드리겠습니다."

EMPTY = ("", "—")

#: 콘텐츠 발행 전(세팅 월) 양식 — data["mode"] 값
SETUP = "setup"
#: 성과·운영계획 양식 — data["mode"] 값. 글로 쓴 해석과 계획이 본문이고, 지표·발행 목록은 참고자료로 뒤에 붙습니다.
BRIEF = "brief"
#: 본문 네 장(열쇠, 제목). {next} 는 다음 달 숫자로 바뀝니다. 목표 표와 요청사항은 그 뒤에 따로 붙습니다.
BRIEF_SECTIONS = (
    ("results", "이번 달 성과와 해석"),
    ("gaps", "미진했던 점과 보완이 필요한 이유"),
    ("work", "주요 작업 및 특이사항"),
    ("next", "{next}월 운영 방향과 제안"),
)
#: 참고자료에 접어 두는 보충 자료(본문의 근거가 되는 긴 목록 등)의 열쇠
BRIEF_NOTES = "notes"
#: 성과·운영계획 양식에서 고객사에 보이는 지표 이름(자료의 이름 → 화면의 이름)
BRIEF_LABELS = {"우리 사이트 인용률": "홈페이지 인용률"}
#: 목표 표의 결과 칸에 쓰는 말
GOAL_STATES = ("달성", "근접", "미달", "신규")
#: 작업 내역 기본 카드(제목, 설명). 줄이 하나도 없는 카드는 고객용에 나오지 않습니다.
SETUP_CARDS = (
    ("발행 채널 결정",
     "콘텐츠가 쌓일 공간과 주소 구조를 정하는 단계입니다. 구조에 따라 성과가 귀사 도메인에 누적되는 방식이 달라집니다."),
    ("기본 테크니컬 SEO·GEO 진단",
     "콘텐츠를 발행하기 전에, 현재 웹사이트가 검색엔진과 AI에게 ‘잘 읽히는 상태’인지 먼저 진단합니다."),
    ("콘텐츠 업로드 환경 구축",
     "진단 결과를 실제 페이지에 반영해, 콘텐츠를 올렸을 때 제대로 노출되는 환경을 완성하는 단계입니다."),
    ("워드프레스 개설", "귀사 콘텐츠를 도메인 자산으로 누적하기 위한 별도 발행 공간을 구축합니다."),
    ("인블로그 개설", "인블로그를 발행 채널로 쓰는 경우입니다. 귀사 도메인에 연결하는 구조를 설계합니다."),
    ("개발사 협조 / 권한 확보", "태그 적용이나 스키마 코드 삽입에 기존 개발사의 협조가 필요한 경우 진행합니다."),
)
#: 참고 자료로 고객에게 보여도 되는 문서 주소(기획 매니저가 직접 넣은 것만)
DOC_HOSTS = ("docs.google.com", "drive.google.com")


def setup_cards(text: str) -> list[dict[str, object]]:
    """작업 내역 카드 목록. 깨진 값은 빈 목록입니다(검사가 따로 알립니다)."""
    import json

    try:
        raw = json.loads(text) if text and text.strip() else []
    except ValueError:
        return []
    cards = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        docs = [[clean_cell(d[0]), clean_cell(d[1])] for d in item.get("docs") or []
                if isinstance(d, (list, tuple)) and len(d) >= 2]
        cards.append({"title": clean_cell(item.get("title")), "state": clean_cell(item.get("state")),
                      "why": clean_cell(item.get("why")),
                      "items": [clean_cell(line) for line in item.get("items") or [] if clean_cell(line)],
                      "docs": [d for d in docs if d[0] or d[1]]})
    return cards


def clean_text(value: object) -> str:
    """여러 줄 글. 탭만 공백으로 바꾸고 줄바꿈은 둡니다(빈 줄은 하나로)."""
    text = re.sub(r"[\t\r]+", " ", "" if value is None else str(value))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(line.strip() for line in text.split("\n"))).strip()


def brief(text: str) -> dict[str, object]:
    """성과·운영계획 양식의 본문. 깨진 값은 빈 본문입니다(검사가 따로 알립니다).

    {"summary": 글, "sections": {열쇠: [[소제목, 본문], …]}, "requests": 글(한 줄에 하나),
     "goalsNote": 목표 표 위에 적는 평가 기준(글), "publishedNote": 발행 목록 위에 적는 안내(글)}
    sections 의 "notes" 는 본문 장이 아니라 참고자료에 접어 두는 보충 자료([[제목, 본문], …])입니다."""
    import json

    try:
        raw = json.loads(text) if text and text.strip() else {}
    except ValueError:
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    given = raw.get("sections") if isinstance(raw.get("sections"), dict) else raw
    sections = {}
    for key in (*(name for name, _ in BRIEF_SECTIONS), BRIEF_NOTES):
        items = []
        for item in given.get(key) if isinstance(given.get(key), list) else []:
            if isinstance(item, (list, tuple)) and item:
                title, body = clean_cell(item[0]), clean_text(item[1] if len(item) > 1 else "")
                if title or body:
                    items.append([title, body])
        sections[key] = items
    return {"summary": clean_text(raw.get("summary")), "sections": sections, "requests": clean_text(raw.get("requests")),
            "goalsNote": clean_text(raw.get("goalsNote")), "publishedNote": clean_text(raw.get("publishedNote"))}


def merge_setup(provided: list[dict[str, object]]) -> list[dict[str, object]]:
    """기본 카드 위에 써 온 카드를 얹습니다. 제목이 같으면 그 카드를 바꾸고, 없던 제목은 뒤에 붙입니다."""
    def squash(text: object) -> str:
        return re.sub(r"[\s·/]+", "", str(text))

    cards = [{"title": title, "state": "", "why": why, "items": [], "docs": []} for title, why in SETUP_CARDS]
    for card in provided:
        if not card["title"]:
            continue
        at = next((i for i, base in enumerate(cards) if squash(base["title"]) == squash(card["title"])), None)
        if at is None:
            cards.append(card)
        else:
            cards[at] = {**card, "why": card["why"] or cards[at]["why"]}
    return cards


def doc_urls(text: str) -> list[str]:
    """작업 내역의 참고 자료 중 고객에게 보여도 되는 문서 주소."""
    from urllib.parse import urlsplit

    return [str(d[1]) for card in setup_cards(text) for d in card["docs"]
            if (urlsplit(str(d[1])).hostname or "") in DOC_HOSTS]


def clean_cell(value: object) -> str:
    """셀 안의 탭·개행만 공백으로 바꿉니다. 세로줄과 문장부호는 그대로 둡니다."""
    return re.sub(r"[\r\n\t]+", " ", "" if value is None else str(value)).strip()


def percent_text(text: str) -> str:
    """문장 속 비율을 소수 첫째 자리로 맞춥니다(28% → 28.0%, 3%p → 3.0%p). 이미 소수가 있으면 그대로 둡니다."""
    return re.sub(r"(?<![\d.,])(\d[\d,]*)(?=(?:\s*[~–]\s*\d[\d,]*)?%)", r"\1.0", text)


def parse(field: str, text: str) -> list[list[str]]:
    """표 문자열 → 행 목록. 열 수 검사는 validate 가 합니다."""
    rows = []
    for line in re.split(r"\r?\n", text or ""):
        if not line.strip():
            continue
        cells = [cell.strip() for cell in line.split("\t")]
        _, maximum = COLUMNS.get(field, (1, len(cells)))
        if REQUIRED.get(field, maximum) <= len(cells) < maximum and field in REQUIRED:
            cells += [""] * (maximum - len(cells))
        rows.append(cells)
    return rows


def serialize(rows: list[list[object]], *, trim_tail: bool = False) -> str:
    lines = []
    for row in rows:
        cells = [clean_cell(cell) for cell in row]
        if trim_tail:
            while len(cells) > 3 and not cells[-1]:
                cells.pop()
        lines.append("\t".join(cells))
    return "\n".join(lines)


def number(text: str | None) -> float | None:
    """빈 칸은 None(미측정), '0' 은 0.0 입니다."""
    if text is None or text.strip() in EMPTY:
        return None
    value = float(text.replace(",", "").replace("%", "").replace("위", "").strip())
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("유한한 숫자가 필요합니다.")
    return value


def split_period(period: str) -> tuple[int, int]:
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period or ""):
        raise ValueError("집계 월은 YYYY-MM 형식이어야 합니다.")
    year, month = period.split("-")
    return int(year), int(month)


def shift(period: str, months: int) -> str:
    year, month = split_period(period)
    index = year * 12 + (month - 1) + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_range(period: str) -> tuple[date, date]:
    year, month = split_period(period)
    following = shift(period, 1)
    next_year, next_month = split_period(following)
    last = date(next_year, next_month, 1).toordinal() - 1
    return date(year, month, 1), date.fromordinal(last)


def parse_day(text: str, period: str) -> date:
    """11/1, 11월 1일, 2026-11-01 → 날짜. 연도가 없으면 집계 월에 가장 가까운 해로 읽습니다."""
    found = re.fullmatch(r"\s*(?:(\d{4})\s*[-./년]\s*)?(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?\s*", text or "")
    if not found:
        raise ValueError(f"날짜를 읽을 수 없습니다: {text!r} (예: 11/1, 2026-11-01)")
    month, day = int(found[2]), int(found[3])
    _, end = month_range(period)
    years = [int(found[1])] if found[1] else [end.year - 1, end.year, end.year + 1]
    options = []
    for year in years:
        try:
            options.append(date(year, month, day))
        except ValueError:
            continue
    if not options:
        raise ValueError(f"없는 날짜입니다: {text!r}")
    return min(options, key=lambda item: abs((item - end).days))


def output_name(client: str, period: str) -> str:
    """`YY.MM 고객사명 리포트` — 파일명과 문서 제목에 씁니다."""
    year, month = split_period(period)
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", client).strip()
    return f"{year % 100:02d}.{month:02d} {safe} 리포트"


def bare_domain(domain: str) -> str:
    """https://www.example.com/blog/ → example.com"""
    host = domain.strip().lower().split("//")[-1].split("/")[0]
    return host[4:] if host.startswith("www.") else host
