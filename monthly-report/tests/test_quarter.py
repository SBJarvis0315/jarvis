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
    # 후보 목록에서 병원 이름에 링크를 건 답변은 출처 링크와 다릅니다
    assert quarter_math.mention_kind("- **[참포도나무병원](https://www.example.com/)** (서울 서초구)", brand)[0] == "name"
    # 유튜브 출처 링크 바로 뒤에 나온 본문은 영상 제목이 아닙니다
    after_video = "판단합니다.[[1]](https://www.youtube.com/watch?v=x)\n- **참포도나무병원 이동엽 병원장**\n  - 특징"
    assert quarter_math.mention_kind(after_video, brand)[0] == "body"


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


def _answer(text, category="추천", sources="", channel="Google AI Overview", prompt="p1"):
    return {
        "언급 여부": "true",
        "응답 텍스트": text,
        "카테고리": category,
        "분석 모델": channel,
        "프롬프트 내용": "q",
        "프롬프트 ID": prompt,
        "언급 순위": "1",
        "인용 여부": "false",
        "인용 출처": sources,
    }


def test_linked_name_in_recommend_answer_counts_and_is_marked_for_reading():
    brand = "참포도나무병원"
    listed = _answer("- **[참포도나무병원](https://www.example.com/)** (서울 서초구)")
    info = _answer("자세한 내용은 [참포도나무병원](https://www.example.com/) 에서", category="개념")
    items = quarter_math.classify_mentions([listed, info], brand)
    assert [item["kind"] for item in items] == ["추천 목록", "출처 표기"]
    assert [item["needs_read"] for item in items] == [True, False]
    # 원문을 읽고 정한 유형이 규칙보다 우선합니다
    key = quarter_math.judgment_key("2026-10-06", "Google AI Overview", "p1")
    read = quarter_math.classify_mentions([listed], brand, judged={key: "출처 표기"}, day="2026-10-06")
    assert read[0]["kind"] == "출처 표기" and read[0]["read"]


def test_mixup_answer_stays_aside_until_read():
    brand = "참포도나무병원"
    row = _answer("참포도나무병원을 살펴볼 수 있어요", sources="https://www.ikunkang.com/a", channel="Naver AI 탭")
    assert quarter_math.classify_mentions([row], brand, "선수촌", "ikunkang")[0]["kind"] == "확인 필요"
    key = quarter_math.judgment_key("2026-12-21", "Naver AI 탭", "p1")
    cleared = quarter_math.classify_mentions([row], brand, "선수촌", "ikunkang", {key: "추천 목록"}, "2026-12-21")
    assert cleared[0]["kind"] == "추천 목록"


def test_norm_url_keeps_board_post_numbers():
    norm = quarter_math._norm_url
    assert norm("http://www.example.com/blog/%EA%B8%80/#top") == norm("https://example.com/blog/글")
    assert norm("https://example.com/?p=22_view&idx=1358") != norm("https://example.com/?p=22_view&idx=1390")


def test_domain_counts_count_each_answer_once_and_notice_other_address():
    rows = [
        {"인용 출처": "https://a.rival.co.kr/x | https://rival.co.kr/y"},
        {"인용 출처": "https://www.rival.co.kr/z"},
        {"인용 출처": "https://www.other.co.kr/page"},
    ]
    brands = [
        {"name": "경쟁", "domain": "rival.co.kr", "exposureCount": 3,
         "domains": [{"domain": "rival.co.kr"}, {"domain": "a.rival.co.kr"}]},
        {"name": "다른", "domain": "other.com", "exposureCount": 0},
    ]
    counts, notes = quarter_math.domain_counts(rows, brands)
    assert counts[0]["name"] == "경쟁" and counts[0]["exposures"] == 2  # Soha 합계는 3
    assert notes == [{"name": "다른", "registered": "other.com", "cited": "other.co.kr", "count": 1}]


def test_collection_reports_missing_answers_and_source_shift(tmp_path):
    import csv

    folder = tmp_path
    (folder / "soha-csv").mkdir()
    days = [f"2026-10-{day:02d}" for day in range(1, 9)]
    for index, day in enumerate(days):
        with (folder / "soha-csv" / f"{day}.csv").open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, ["분석 모델", "응답 텍스트", "인용 출처"])
            writer.writeheader()
            for number in range(4):
                answered = not (index == 2 and number > 1)  # 셋째 회차는 응답 두 개가 빠짐
                sources = " | ".join(f"https://s.com/{n}" for n in range(10 if index < 4 else 4))
                writer.writerow({"분석 모델": "Perplexity", "응답 텍스트": "답" if answered else "", "인용 출처": sources if answered else ""})
    found = quarter_math.collection(folder, days, 4)
    assert [item["date"] for item in found["incomplete"]] == ["2026-10-03"]
    assert found["incomplete"][0]["channels"][0]["answered"] == 2
    assert found["shifts"] == [{"date": "2026-10-05", "channel": "Perplexity", "before": 10.0, "after": 4.0}]


def test_out_of_scope_words_are_found_in_prose():
    from monthlyreport import quarter_render

    prose = {"direction": {"items": [["기존 글 진단과 갱신", "클릭이 줄어든 글을 손봅니다."]]}, "plan": {"rows": [["정기 발행", 0, 3]]}}
    assert quarter_render.out_of_scope(prose) == ["direction.items.0.0: 갱신"]


def test_notion_part_separates_published_and_planned(tmp_path):
    import json

    data = {
        "start": "2026-06-01",
        "as_of": "2026-12-22",
        "published": {"2026-11": {"롱폼": 8, "숏폼": 20}, "2026-12": {"롱폼": 8}},
        "planned": {"2026-12": {"숏폼": 4}},
    }
    (tmp_path / "notion.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    part = quarter_math.notion_part(tmp_path, "2026-Q4")
    assert (part["quarter_total"], part["quarter_planned"], part["to_date"]) == (36, 4, 36)


def test_parse_quarter_reads_team_notations():
    today = date(2027, 1, 5)
    for text in ("2026-Q4", "2026 Q4", "2026년 4분기", "26.4Q", "26년 4분기", "4분기"):
        assert quarter_source.parse_quarter(text, today) == "2026-Q4", text
    assert quarter_source.parse_quarter("", today) == "2026-Q4"
    assert quarter_source.parse_quarter("1분기", today) == "2027-Q1"
    assert quarter_source.is_quarter("2026-Q4") and not quarter_source.is_quarter("2026-11")
    import pytest

    with pytest.raises(ValueError):
        quarter_source.parse_quarter("2027-Q2", today)


def test_queue_returns_a_quarter_row_alone():
    from monthlyreport import requests_queue

    month, quarter = {"row": "a"}, {"row": "q", "kind": "quarter"}
    assert requests_queue.batch([quarter, month, month], 2) == [quarter]
    assert requests_queue.batch([month, quarter, month], 2) == [month]
    assert requests_queue.batch([month, month, month], 2) == [month, month]


class _Planner:
    """플래너 행만 돌려주는 가짜 노션."""

    def __init__(self, months):
        self.months = months

    def rows(self, _):
        return [{"properties": {"진행 상황": {"type": "status", "status": {"name": "게재완료"}},
                                "발행 예정일": {"type": "date", "date": {"start": f"{month}-10"}}}} for month in self.months]


def _project(start):
    return {"id": "p", "properties": {"시작일": {"type": "date", "date": {"start": start}}}}


def test_quarter_is_skipped_until_there_is_something_to_compare(monkeypatch):
    from monthlyreport import notion_source, quarter_flow

    monkeypatch.setattr(notion_source, "find_planners", lambda notion, page, prefer_main=False: {"feedback": "f", "content": "c"})
    # 분기 안에 시작한 고객사는 다음 분기부터
    assert "다음 분기" in quarter_flow.omit(_Planner(["2026-11", "2026-12"]), _project("2026-10-05"), "2026-Q4")
    # 분기 끝 달에만 발행한 고객사도 다음 분기부터
    assert "1개월" in quarter_flow.omit(_Planner(["2026-12"]), _project("2026-09-01"), "2026-Q4")
    assert quarter_flow.omit(_Planner(["2026-11", "2026-12"]), _project("2026-09-01"), "2026-Q4") == ""


def test_draft_keeps_state_for_regeneration_and_neutral_wording():
    from monthlyreport import quarter_render

    state = {"client": "가", "quarter": "2026-Q4", "prose": {"summary": {"headline": "</script> 가 들어가도"}}}
    page = '<script type="application/json" id="quarter-state" data-tool>' + __import__("json").dumps(state, ensure_ascii=False).replace("</", "<\\/") + "</script>"
    assert page.count("</script>") == 1
    assert quarter_render.state_of(page) == state
    assert quarter_render.state_of("<html></html>") == {}
    assert quarter_render.neutral("병원명 언급: 비교 병원 17곳") == "브랜드명 언급: 경쟁사 17곳"


def test_brand_terms_drop_the_suffix():
    from monthlyreport import quarter_flow

    assert quarter_flow.brand_terms("참포도나무병원", "참포도나무병원", "www.champodonamu.com") == ["참포도나무", "champodonamu"]
    assert quarter_flow.settings("없는 필라테스")["config"]["hospital"] is False


def test_answer_name_follows_what_answers_actually_write(tmp_path):
    import csv

    from monthlyreport import quarter_flow

    (tmp_path / "soha-csv").mkdir()
    with (tmp_path / "soha-csv" / "2026-12-21.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, ["언급 여부", "응답 텍스트"])
        writer.writeheader()
        writer.writerow({"언급 여부": "true", "응답 텍스트": "1. 가나안과 (강남)"})
        writer.writerow({"언급 여부": "true", "응답 텍스트": "가나안과의원은"})
        writer.writerow({"언급 여부": "false", "응답 텍스트": "가나안과의원 가나안과의원"})
    assert quarter_flow.answer_name(tmp_path, "2026-12-21", ["가나안과의원", "가나안과", "가나안과"]) == "가나안과"
    assert quarter_flow.answer_name(tmp_path, "", ["가나안과의원", "가나안과"]) == "가나안과의원"


def test_report_kind_follows_the_type_column_then_the_period():
    import pytest

    from monthlyreport import requests_queue

    def row(kind, period):
        return {"유형": {"type": "select", "select": {"name": kind} if kind else None},
                "집계 월": {"type": "rich_text", "rich_text": [{"plain_text": period}] if period else []}}

    assert requests_queue.kind_of(row("", "2026-11")) == "month"
    assert requests_queue.kind_of(row("", "2026-Q4")) == "quarter"
    assert requests_queue.kind_of(row("", "")) == "month"
    assert requests_queue.kind_of(row("분기별 리포트", "")) == "quarter"
    assert requests_queue.kind_of(row("분기별 리포트", "2026년 4분기")) == "quarter"
    assert requests_queue.kind_of(row("월간 리포트", "11월")) == "month"
    with pytest.raises(ValueError, match="분기로 적거나"):
        requests_queue.kind_of(row("분기별 리포트", "2026-11"))
    with pytest.raises(ValueError, match="달로 적거나"):
        requests_queue.kind_of(row("월간 리포트", "2026-Q4"))
