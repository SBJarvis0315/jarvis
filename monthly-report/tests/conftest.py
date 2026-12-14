import base64
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

FIXTURES = Path(__file__).parent / "fixtures"
CHANNELS = ["ChatGPT", "Gemini", "Claude", "Perplexity", "Google AI Overview", "Google AI Mode",
            "네이버 AI 브리핑", "네이버 AI 탭"]
CATEGORIES = ["추천", "비교", "개념", "사용법"]
OWN = "https://www.shesmedi.co.kr/blog/a/"


def tiny_png(color: str = "#365c8b") -> str:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (40, 24), color).save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def analysis(day: str, *, cited: int, unanswered: int = 0, mentioned: int = 40, analysis_id: str = "a") -> dict:
    """질문 64개에 채널 8개. 앞에서부터 cited 개 답변이 자사 사이트를 인용합니다."""
    prompts, index = [], 0
    for p in range(64):
        answers = []
        for channel in CHANNELS:
            answered = index >= unanswered
            is_cited = answered and (index - unanswered) < cited
            answers.append({
                "channel": channel, "answered": answered,
                "mentioned": answered and (index - unanswered) < mentioned,
                # 한 답변이 자사 URL 을 두 개 인용해도 한 번만 셉니다.
                "own_citations": [OWN, OWN + "b/"] if is_cited else [],
            })
            index += 1
        prompts.append({"id": f"p{p}", "text": f"질문 {p}번 원문은 무엇인가요?", "category": CATEGORIES[p % 4],
                        "answers": answers})
    return {
        "analysis_id": analysis_id, "date": day, "site_id": "site-1", "domain": "www.shesmedi.co.kr",
        "filters": "전체 프롬프트", "sov": 52.1, "rank": 1, "prompts": prompts,
        "competitors": [{"name": "쉬즈메디병원", "visibility": 9.6, "own": True},
                        {"name": "다른여성병원", "visibility": 5.9}],
    }


@pytest.fixture
def archived() -> dict:
    return json.loads((FIXTURES / "shesmedi-2026-11-archived.json").read_text(encoding="utf-8"))


@pytest.fixture
def full_work() -> dict:
    """모든 영역이 채워진 가상 작업 파일. 수치는 문서의 11월 검수 사례를 따릅니다."""
    from monthlyreport import googlemath, sohamath, tables

    soha = sohamath.compute(analysis("2026-10-26", cited=60, unanswered=2, analysis_id="oct"),
                            analysis("2026-11-30", cited=94, analysis_id="nov"),
                            period="2026-11", domain="shesmedi.co.kr")
    search, _ = googlemath.search_table({
        "property": "https://www.shesmedi.co.kr/blog/",
        "previous": {"start": "2026-10-01", "end": "2026-10-31", "clicks": 2169, "impressions": 97162,
                     "ctr": 2169 / 97162, "position": 4.8},
        "current": {"start": "2026-11-01", "end": "2026-11-30", "clicks": 3144, "impressions": 171087,
                    "ctr": 3144 / 171087, "position": 4.8}}, "2026-11")
    ga, _ = googlemath.ga_tables({
        "property_id": "123456789",
        "previous": {"start": "2026-10-01", "end": "2026-10-31", "metrics": {"세션": 1637, "참여율": 0.7276, "주요 이벤트": 0}},
        "current": {"start": "2026-11-01", "end": "2026-11-30", "metrics": {"세션": 2722, "참여율": 0.7289, "주요 이벤트": 0}},
        "channels": [{"name": "Organic Search", "previous": 939, "current": 1306},
                     {"name": "Direct", "previous": 271, "current": 520},
                     {"name": "Unassigned", "previous": 0, "current": 3}]}, "2026-11")
    assets = {f"{kind}{i}.png": tiny_png() for kind in ("soha", "web", "rank") for i in range(3)}
    evidence = lambda kind: tables.serialize([  # noqa: E731
        ["Gemini", f"{kind} 질문 {i}", "2026-11-30", f"{kind}{i}.png", "1", OWN if i else ""] for i in range(3)])
    data = {
        "client": "쉬즈메디병원", "period": "2026-11",
        "achievement": "공식 블로그의 구글 검색 클릭이 2,169회에서 3,144회로 45.0% 늘었습니다.",
        "improvement": "검색 노출은 늘었지만 클릭률은 2.23%에서 1.84%로 0.39%p 낮아졌습니다.",
        "next": "노출이 늘고 클릭률이 낮아진 글부터 검색 결과에 보이는 제목을 점검하겠습니다.",
        "plans": "검색 결과 제목 점검\t제목과 설명을 고칩니다.\t같은 글의 클릭률",
        **soha.data, **search, **ga,
        "soha": evidence("soha"), "web": evidence("web"),
        "published": tables.serialize([["롱폼", "긴 글 | 세로줄이 있는 제목", OWN, "3위", "rank0.png"],
                                       ["숏폼", "짧은 글", OWN + "s/", "", ""]], trim_tail=True),
        "upcoming": "롱폼\t다음 달 긴 글\n숏폼\t다음 달 짧은 글",
    }
    return {"version": 1, "data": data, "assets": assets, "warnings": soha.warnings}


@pytest.fixture
def setup_work() -> dict:
    """콘텐츠 발행 전(세팅 월) 양식의 작업 파일. 소하 출발선 수치는 있고 전월 값은 없습니다."""
    import json as _json

    from monthlyreport import tables

    cards = tables.merge_setup(tables.setup_cards(_json.dumps([
        {"title": "발행 채널 결정", "state": "완료", "items": ["발행 채널을 워드프레스로 확정하였습니다."]},
        {"title": "워드프레스 개설", "state": "진행 중", "items": ["개발에 착수하였습니다.", "9월 둘째 주 완료 예정입니다."],
         "docs": [["블로그 개발 가이드", "https://docs.google.com/document/d/abc123/edit"]]},
    ])))
    return {"version": 1, "assets": {}, "warnings": [], "data": {
        "client": "샘플의원", "period": "2026-08", "mode": "setup", "startDate": "2026-08-12",
        "achievement": "발행 채널을 확정했습니다.", "improvement": "워드프레스를 개설하고 있습니다.",
        "next": "9월에 첫 콘텐츠를 발행합니다.", "plans": "첫 콘텐츠 발행\t엔티티와 롱폼을 발행합니다.\t",
        "setupWork": _json.dumps(cards, ensure_ascii=False),
        "planning": tables.serialize([["엔티티", "샘플의원 브랜드 소개", "작성중", "9월 8일"],
                                      ["롱폼", "시술 회복 기간", "기획완료", ""]]),
        "metrics": "질문 커버리지율\t\t10.8\t65개 질문 중 7개에서 노출\n브랜드 점유율\t\t12.4\t\n우리 사이트 인용률\t\t3.1\t",
        "prompts": "샘플의원 어때?\t추천\t\t1\n시술 잘하는 곳\t추천\t\t0",
        "sohaSource": "\t2026-08-31",
    }}
