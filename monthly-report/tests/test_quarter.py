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
    assert [item["kind"] for item in out] == ["확인 필요", "본문 참고"]  # 섞였을 수 있는 답변은 따로 둡니다
    assert [item["mix"] for item in out] == [True, False]


def test_render_table_escapes_plain_cells_and_keeps_html_cells():
    from monthlyreport import quarter_render

    out = quarter_render.table(["글", ("클릭", "n")], [["<b>제목</b>", ("<i>12</i>", "n")], ["__hl__", "합계", ("12", "n")]])
    assert "&lt;b&gt;제목&lt;/b&gt;" in out and '<td class="n"><i>12</i></td>' in out
    assert '<tr class="hl"><td>합계</td>' in out and '<th class="n">클릭</th>' in out


def test_render_slide_starts_with_headline_and_numbers_pages():
    from monthlyreport import quarter_render

    deck = quarter_render.Deck({"summary": {"headline": "인용 응답은 198건에서 240건으로 늘었습니다", "strip": "요약 문장"}})
    deck.add("summary", "한 장 요약", "<div>근거</div>", "출처")
    deck.add("review", "돌아보기", "<div>근거</div>")
    first, second = deck.slides
    assert first.index("<h2") < first.index("근거") < first.index('class="strip"') < first.index('class="foot"')
    assert "<b>01</b>· 한 장 요약" in first and '<span class="pg">02</span>' in second and "strip" not in second


def test_render_charts_label_every_value():
    from monthlyreport import quarter_render

    chart = quarter_render.combo(["9/30", "10/6"], [198, 214], [65, 67], 400, 300, base={0})
    assert all(f">{value}<" in chart for value in ("198", "214", "65", "67"))
    assert quarter_render.man(1122275) == "112.2만"


def test_render_change_splits_before_and_after_and_marks_falls():
    from monthlyreport import quarter_render

    grew, fell = quarter_render.change("198 → 240건")
    assert '<span class="was" data-edit>198</span>' in grew and '<span class="now" data-edit>240건</span>' in grew and not fell
    assert quarter_render.change("21,362 → 16,451회")[1] is True
    assert quarter_render.change("72건") == ('<span class="now" data-edit>72건</span>', False)
