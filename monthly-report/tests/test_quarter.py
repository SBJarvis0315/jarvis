from datetime import date

from monthlyreport import quarter_math, quarter_source


def test_quarter_range_and_previous():
    assert quarter_source.quarter_range("2026-Q4") == (date(2026, 10, 1), date(2026, 12, 31))
    assert quarter_source.quarter_range("2027-Q1") == (date(2027, 1, 1), date(2027, 3, 31))
    assert quarter_source.previous_quarter("2027-Q1") == "2026-Q4"
    assert quarter_source.months(date(2026, 11, 1), date(2027, 1, 31)) == ["2026-11", "2026-12", "2027-01"]


def test_mention_kind_separates_body_from_source_chips():
    brand = "참포도나무병원"
    chip = "설명입니다.\u2060참포도나무병원[[1]](https://www.example.com/a)"
    link = "자세한 내용은 [참포도나무병원 건강블로그](https://www.example.com/b) 에서"
    video = "[](https://www.youtube.com/watch?v=x) 다리저림 - 참포도나무병원 원장 조회수: 1.8만"
    body = "| 참포도나무병원 | 척추 내시경 |"
    assert quarter_math.mention_kind(chip, brand)[0] == "source"
    assert quarter_math.mention_kind(link, brand)[0] == "source"
    assert quarter_math.mention_kind(video, brand)[0] == "source"
    assert quarter_math.mention_kind(body + chip, brand)[0] == "body"
    assert quarter_math.mention_kind("다른 병원", brand)[0] == "none"


def test_classify_mentions_uses_category_and_flags_mixups():
    rows = [
        {
            "언급 여부": "true",
            "응답 텍스트": "1. 참포도나무병원 — 원장",
            "카테고리": "추천",
            "분석 모델": "Perplexity",
            "프롬프트 내용": "q1",
            "프롬프트 ID": "a",
            "언급 순위": "2",
            "인용 여부": "false",
            "인용 출처": "https://x.com/선수촌",
        },
        {
            "언급 여부": "true",
            "응답 텍스트": "참포도나무병원 기준으로 보면",
            "카테고리": "개념",
            "분석 모델": "Gemini",
            "프롬프트 내용": "q2",
            "프롬프트 ID": "b",
            "언급 순위": "1",
            "인용 여부": "true",
            "인용 출처": "",
        },
        {
            "언급 여부": "false",
            "응답 텍스트": "",
            "카테고리": "개념",
            "분석 모델": "Gemini",
            "프롬프트 내용": "q3",
            "프롬프트 ID": "c",
            "언급 순위": "",
            "인용 여부": "false",
            "인용 출처": "",
        },
    ]
    out = quarter_math.classify_mentions(rows, "참포도나무병원", mix_sources="선수촌")
    assert [item["kind"] for item in out] == ["추천 목록", "본문 참고"]
    assert [item["mix"] for item in out] == [True, False]
