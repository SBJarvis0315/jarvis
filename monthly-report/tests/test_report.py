"""인수 테스트(T01~T12) 가운데 브라우저 없이 확인할 수 있는 것."""

import copy
import json

import pytest

from conftest import OWN, analysis
from monthlyreport import googlemath, model, notion_source, render, requests_queue, sohamath, tables, validate, workspace
from monthlyreport.notion_source import work_month


# ── 11월 보관본: 누락을 잡아내는 실패 사례로 유지 ──────────────────────────
def test_archived_november_file_fails_on_missing_citation_rate(archived):
    result = validate.validate(archived)
    assert result.status == "FAIL"
    assert any("우리 사이트 인용률" in item for item in result.fails)


def test_archived_file_with_reason_becomes_partial_draft(archived):
    archived["warnings"] = ["우리 사이트 인용률: 11월 30일 분석, 전체 프롬프트 조회. 답변별 출처가 잘려 판정 불가."]
    result = validate.validate(archived)
    assert result.status == "REVIEW" and not result.fails


def test_bare_prefix_is_not_a_reason(archived):
    archived["warnings"] = ["우리 사이트 인용률:  "]
    assert validate.validate(archived).status == "FAIL"


def test_t06_counts_survive_round_trip(archived):
    archived["warnings"] = ["우리 사이트 인용률: 사유"]
    back = render.extract_work(render.studio_html(archived))
    assert back["data"] == archived["data"] and back["warnings"] == archived["warnings"]
    bindings = model.build(back["data"])
    published = bindings["publishedPosts"]
    assert (len(published["long"]), len(published["short"])) == (6, 20)
    assert [(row[0], row[1], len(row[2])) for row in bindings["upcomingPosts"]] == [("롱폼", 6, 6), ("숏폼", 20, 20)]
    assert len(model.used_images(bindings)) == 19
    assert "시험관 시술 과정 | 인공수정과의 차이와 내 상황에 맞는 선택 기준" in [row[0] for row in published["long"]]


def test_failed_file_is_never_exported(archived):
    with pytest.raises(ValueError, match="FAIL"):
        render.client_html(archived)


# ── T03 분석일 ──────────────────────────────────────────────────────────────
def test_t03_latest_analysis_returned_for_past_month_is_rejected():
    with pytest.raises(sohamath.SohaError, match="2026-12-07"):
        sohamath.compute(None, analysis("2026-12-07", cited=99), period="2026-11", domain="shesmedi.co.kr")


def test_t03_wrong_previous_analysis_is_dropped_but_current_kept():
    result = sohamath.compute(analysis("2026-11-05", cited=81), analysis("2026-11-30", cited=94),
                              period="2026-11", domain="shesmedi.co.kr")
    row = next(r for r in tables.parse("metrics", result.data["metrics"]) if r[0] == "우리 사이트 인용률")
    assert row[1] == "" and row[2] == "18.4"
    assert any("전월" in item for item in result.warnings)


def test_next_first_stands_in_for_missing_month_end():
    """말일 분석이 없으면 익월 1일 분석을 월말 값으로 쓰고, 확인할 항목에 적습니다."""
    result = sohamath.compute(analysis("2026-11-01", cited=60), analysis("2026-12-01", cited=94),
                              period="2026-11", domain="shesmedi.co.kr")
    row = next(r for r in tables.parse("metrics", result.data["metrics"]) if r[0] == "우리 사이트 인용률")
    assert row[1] and row[2]
    notes = [item for item in result.warnings if "기준일" in item]
    assert len(notes) == 2 and "익월 1일(11월 1일)" in notes[0] and "익월 1일(12월 1일)" in notes[1]
    assert "요청 메모" in notes[0]
    work = {"version": 1, "data": {"client": "쉬즈메디병원", "period": "2026-11", **result.data}, "assets": {}, "warnings": []}
    assert not any("분석일" in item for item in validate.validate(work).fails)
    # 말일 분석이면 아무 말도 붙지 않습니다.
    clean = sohamath.compute(analysis("2026-10-31", cited=60), analysis("2026-11-30", cited=94),
                             period="2026-11", domain="shesmedi.co.kr")
    assert not any("기준일" in item for item in clean.warnings)


def test_memo_can_set_the_basis_day():
    manual = {**analysis("2026-11-08", cited=60), "basis": "manual"}
    result = sohamath.compute(manual, analysis("2026-11-30", cited=94), period="2026-11", domain="shesmedi.co.kr")
    assert any("요청 메모에 따라 11월 8일" in item for item in result.warnings)
    assert tables.parse("sohaSource", result.data["sohaSource"])[0][4:6] == ["manual", ""]
    work = {"version": 1, "data": {"client": "쉬즈메디병원", "period": "2026-11", **result.data}, "assets": {}, "warnings": []}
    assert not any("분석일" in item for item in validate.validate(work).fails)
    assert tables.parse_day("11/1", "2026-10").isoformat() == "2026-11-01"
    assert tables.parse_day("1월 1일", "2026-12").isoformat() == "2027-01-01"
    assert tables.parse_day("2026-10-26", "2026-10").isoformat() == "2026-10-26"
    with pytest.raises(ValueError):
        tables.parse_day("십일월", "2026-10")


# ── 고객사별 설정: 경쟁 비교 그룹(참포도나무병원) ─────────────────────────────
CHAMP_1130 = {"참포도나무병원": 25, "우리들병원": 53, "서울척병원": 36, "나누리병원": 23, "고도일병원": 19,
              "청담해리슨병원": 7, "바른세상병원": 18, "윌스기념병원": 9, "21세기병원": 5, "튼튼병원": 4,
              "현명신경외과의원": 29, "제일정형외과병원": 17, "새기준병원": 2, "강남베드로병원": 6,
              "모커리한방병원": 5, "자생한방병원": 10, "달려라병원": 2}
#: 11/1 은 서울척병원과 신규 7곳이 Soha 에 등록되기 전이라 Soha 기록에는 0건입니다.
CHAMP_1101 = {"참포도나무병원": 23, "우리들병원": 49, "나누리병원": 10, "고도일병원": 19, "청담해리슨병원": 12,
              "바른세상병원": 7, "윌스기념병원": 5, "21세기병원": 4, "튼튼병원": 4}


def champ(day: str, counts: dict[str, int]) -> dict:
    out = analysis(day, cited=60)
    out["competitors"] = [{"name": name, "count": counts.get(name, 0), "visibility": 0.0, "own": name == "참포도나무병원"}
                          for name in CHAMP_1130]
    return out


def test_competitor_groups_match_the_delivered_november_report():
    """참포도나무병원 11월: 모니터링 12.6%(25/199) 3위, AEO 노출 9.6%(25/261) 4위 — 전월은 12.6% 3위, 8.6% 5위(제일정형외과병원 11월 1일 언급 24회)."""
    custom = workspace.profile("참포도나무병원")
    previous = champ("2026-11-01", CHAMP_1101)
    # 확인된 혼입 답변(설정에 적힌 것)을 원본에 그대로 둡니다. 계산할 때 빠져야 합니다.
    previous["prompts"][0]["text"] = custom["mixups"]["excluded"][0]["question"]
    previous["prompts"][0]["answers"][0].update(channel="Gemini", mentioned=True)
    before = sum(a["mentioned"] for p in previous["prompts"] for a in p["answers"])
    result = sohamath.compute(previous, champ("2026-11-30", CHAMP_1130), period="2026-11", domain="shesmedi.co.kr",
                              custom=custom)
    rows = {row[0]: row[1:] for row in tables.parse("metrics", result.data["metrics"])}
    assert rows["브랜드 점유율 · 모니터링 그룹"] == ["12.6", "12.6", "그룹 언급 199회 중 25회"]
    assert rows["브랜드 점유율 · AEO 노출 그룹"] == ["8.6", "9.6", "그룹 언급 261회 중 25회"]
    assert rows["브랜드 순위 · 모니터링 그룹"] == ["3", "3", "10곳 중"]
    assert rows["브랜드 순위 · AEO 노출 그룹"] == ["5", "4", "15곳 중"]
    assert "브랜드 점유율" not in rows and "브랜드 순위" not in rows
    groups = tables.parse("competitorGroups", result.data["competitorGroups"])
    assert [(name, len(members.split("|"))) for name, members in groups] == [("모니터링 그룹", 10), ("AEO 노출 그룹", 15)]
    chart = tables.parse("competitors", result.data["competitors"])
    assert chart[0][0] == "참포도나무병원" and len(chart) == 17
    assert any("혼입 제외" in item and "Gemini" in item for item in result.warnings)
    assert any("고정값" in item and "서울척병원" in item for item in result.warnings)
    # 원본은 그대로이고, 전월 브랜드 언급은 1건 줄어든 값으로 계산됩니다.
    assert sum(a["mentioned"] for p in previous["prompts"] for a in p["answers"]) == before
    work = {"version": 1, "data": {"client": "참포도나무병원", "period": "2026-11", **result.data}, "assets": {}, "warnings": []}
    assert not [item for item in validate.validate(work).fails if "metrics" in item or "순위" in item]
    report = model.build(work["data"])["report"]
    assert [row[4] for row in report["aiMetrics"] if row[0].startswith("브랜드 순위")] == ["rank", "rank"]
    assert report["competitorGroups"][1][0] == "AEO 노출 그룹" and "서로 비교하지" in report["competitorNote"]
    assert "비교 그룹" in dict(report["terms"]["definitions"])["브랜드 점유율"]


def test_competitor_groups_only_for_the_configured_client_and_months():
    custom = workspace.profile("참포도나무병원")
    args = (champ("2026-09-30", CHAMP_1101), champ("2026-10-31", CHAMP_1130))
    # 그룹 보고를 시작한 달(2026-11) 전에는 기본 양식 그대로입니다.
    early = sohamath.compute(*args, period="2026-10", domain="shesmedi.co.kr", custom=custom)
    names = [row[0] for row in tables.parse("metrics", early.data["metrics"])]
    assert "브랜드 점유율" in names and "브랜드 순위" in names and "competitorGroups" not in early.data
    # 설정이 없는 고객사도 그대로입니다.
    assert workspace.profile("쉬즈메디병원") == {}
    plain = sohamath.compute(champ("2026-10-31", CHAMP_1101), champ("2026-11-30", CHAMP_1130), period="2026-11",
                             domain="shesmedi.co.kr")
    assert "competitorGroups" not in plain.data
    # 그룹에 든 곳이 Soha 비교 브랜드에서 빠지면 지어내지 않고 Soha 전체 기준으로 돌아가며 사유를 남깁니다.
    short = champ("2026-12-31", CHAMP_1130)
    short["competitors"] = [item for item in short["competitors"] if item["name"] != "튼튼병원"]
    fallen = sohamath.compute(champ("2026-11-30", CHAMP_1130), short, period="2026-12", domain="shesmedi.co.kr",
                              custom=custom)
    assert "competitorGroups" not in fallen.data and any("튼튼병원" in item for item in fallen.warnings)


def test_confirmed_mixup_leaves_share_too_in_the_basic_format():
    """참포도나무병원 10월(기본 양식, 당월 기준일 11/1): 혼입 1건을 빼면 언급 22건, 점유율 22/132 = 16.7%."""
    custom = workspace.profile("참포도나무병원")
    registered = {**CHAMP_1101, "척병원": 0}  # 그때 Soha 에 등록돼 있던 10곳

    def month(day: str, sov: float) -> dict:
        out = analysis(day, cited=60)
        out["competitors"] = [{"name": name, "count": count, "visibility": 0.0, "own": name == "참포도나무병원"}
                              for name, count in registered.items()]
        out.update(sov=sov, rank=2)
        return out

    current = month("2026-11-01", 17.3)  # Soha 화면 값: 23/133
    current["prompts"][0]["text"] = custom["mixups"]["excluded"][0]["question"]
    current["prompts"][0]["answers"][0].update(channel="Gemini", mentioned=True)
    result = sohamath.compute(month("2026-09-30", 17.3), current, period="2026-10", domain="shesmedi.co.kr",
                              custom=custom)
    rows = {row[0]: row[1:] for row in tables.parse("metrics", result.data["metrics"])}
    assert rows["브랜드 점유율"][:2] == ["17.3", "16.7"] and rows["브랜드 순위"][:2] == ["2", "2"]
    assert current["sov"] == 17.3  # 원본은 그대로
    # 그룹으로 보기 전 달에는 등록 전 측정의 소급 집계값을 쓰지 않습니다(안내도 없음).
    assert not any("고정값" in item or "목록이 다릅니다" in item for item in result.warnings)
    assert "competitorGroups" not in result.data
    # Soha 점유율이 언급 수로 센 값과 다른 기준이면 다시 세지 않고 그대로 두며 사유를 남깁니다.
    odd = copy.deepcopy(current)
    odd["sov"] = 30.0
    kept = sohamath.compute(month("2026-09-30", 17.3), odd, period="2026-10", domain="shesmedi.co.kr", custom=custom)
    rows = {row[0]: row[1:] for row in tables.parse("metrics", kept.data["metrics"])}
    assert rows["브랜드 점유율"][1] == "30" and any("Soha 값 그대로" in item for item in kept.warnings)


def test_mixup_suspects_are_left_for_a_person_to_judge():
    settings = workspace.profile("참포도나무병원")
    known = settings["mixups"]["excluded"][0]
    fresh = {"date": "2026-11-30", "channel": "Claude", "question": "새 질문"}
    notes = workspace._mixup_notes({"mixups": [known, fresh]}, settings)
    assert len(notes) == 1 and "Claude" in notes[0] and "원문을 읽고" in notes[0]
    assert "직접 확인" in workspace._mixup_notes({"mixups_error": "로그인 실패"}, settings)[0]
    assert workspace._mixup_notes({"mixups": [fresh]}, {}) == []


def test_t03_validator_catches_out_of_month_basis(full_work):
    full_work["data"]["sohaSource"] = "2026-11-05\t2026-12-07\tsite-1\tshesmedi.co.kr"
    fails = validate.validate(full_work).fails
    assert any("2026-11-05" in item for item in fails) and any("2026-12-07" in item for item in fails)


def test_filter_left_on_is_rejected():
    current = analysis("2026-11-30", cited=94)
    current["filters"] = "추천"
    with pytest.raises(sohamath.SohaError, match="필터"):
        sohamath.compute(None, current, period="2026-11", domain="shesmedi.co.kr")


# ── T04 인용률 ──────────────────────────────────────────────────────────────
def test_t04_citation_rate_matches_reviewed_case(full_work):
    assert sohamath.rate(60, 510) == 11.8 and sohamath.rate(94, 512) == 18.4
    # 원래 값에서 한 번만 반올림합니다(두 번 반올림하면 3.0, 23.4 가 됩니다).
    assert sohamath.rate(25, 848) == 2.9 and sohamath.rate(198, 848) == 23.3
    assert sohamath.delta_pp((60, 510), (94, 512)) == 6.59  # 원시 비율로 계산한 뒤 반올림
    rows = tables.parse("metrics", full_work["data"]["metrics"])
    row = [r for r in rows if r[0] == "우리 사이트 인용률"]
    assert len(row) == 1 and row[0][1:3] == ["11.8", "18.4"]
    assert row[0][3] == "512개 AI 답변 중 94개에서 인용"


def test_t04_zero_citations_is_zero_and_zero_answers_is_unmeasured():
    assert sohamath.rate(0, 512) == 0.0
    assert sohamath.rate(0, 0) is None


def test_t04_duplicate_answers_counted_once():
    current = analysis("2026-11-30", cited=94)
    current["prompts"][0]["answers"].append(dict(current["prompts"][0]["answers"][0]))
    assert sohamath.citation_counts(current)[0] == (94, 512)


def test_t04_truncated_sources_are_not_counted_as_zero():
    current = analysis("2026-11-30", cited=94)
    current["prompts"][5]["answers"][0]["own_citations"] = None
    result = sohamath.compute(None, current, period="2026-11", domain="shesmedi.co.kr")
    assert "우리 사이트 인용률" not in [r[0] for r in tables.parse("metrics", result.data["metrics"])]
    assert any(item.startswith("우리 사이트 인용률:") for item in result.warnings)
    work = {"version": 1, "data": {"client": "쉬즈메디병원", "period": "2026-11", **result.data},
            "assets": {}, "warnings": result.warnings}
    assert validate.validate(work).status == "REVIEW"


def test_t04_summary_and_detail_disagreement_is_flagged():
    current = analysis("2026-11-30", cited=94)
    for summary in ({"answers": 500, "cited": 94}, {"answers": 512, "cited": 90}, {"answers": 520, "cited": 99}):
        current["summary"] = summary  # 답변 수가 다르거나 요약의 인용 수가 더 적으면 빠진 답변이 있을 수 있습니다.
        counts, reason = sohamath.citation_counts(current)
        assert counts is None and "다릅니다" in reason


def test_t04_summary_that_adds_up_site_addresses_gives_way_to_answer_counts():
    """사이트 주소가 둘이면 요약은 주소별 인용 답변 수를 더합니다(두 주소를 함께 인용한 답변이 두 번)."""
    current = analysis("2026-11-30", cited=94)
    current["summary"] = {"answers": 512, "cited": 99}
    assert sohamath.citation_counts(current) == ((94, 512), "")
    result = sohamath.compute(None, current, period="2026-11", domain="shesmedi.co.kr")
    row = next(r for r in tables.parse("metrics", result.data["metrics"]) if r[0] == "우리 사이트 인용률")
    assert row[2] == "18.4" and not any("다릅니다" in note for note in result.warnings)


def test_two_citation_rows_fail(full_work):
    full_work["data"]["metrics"] += "\n우리 사이트 인용률\t1\t2"
    assert any("두 번" in item for item in validate.validate(full_work).fails)


# ── T05 신규 질문 ───────────────────────────────────────────────────────────
def test_t05_only_measured_zero_to_one_prompts_are_new():
    previous, current = analysis("2026-10-26", cited=0, mentioned=0), analysis("2026-11-30", cited=0, mentioned=0)

    def expose(item, prompt):
        item["prompts"][prompt]["answers"][0]["own_citations"] = [OWN]

    expose(current, 0)                      # 0 → 1 : 신규
    expose(previous, 1), expose(current, 1)  # 이미 인용된 질문
    expose(current, 2)
    previous["prompts"][2]["answers"] = []   # 전월 미측정
    expose(current, 3)
    current["prompts"][3]["id"] = "renamed"  # ID 가 바뀜: 같은 질문인지 확인 불가
    result = sohamath.compute(previous, current, period="2026-11", domain="shesmedi.co.kr")
    data = {"client": "쉬즈메디병원", "period": "2026-11", **result.data}
    new = [q for _, questions in model.build(data)["report"]["newQuestions"] for q in questions]
    assert new == ["질문 0번 원문은 무엇인가요?"]
    assert any("ID가 바뀌어" in item for item in result.warnings)


# ── T02 다른 고객사 ─────────────────────────────────────────────────────────
def test_t02_other_site_domain_holds_the_source():
    current = analysis("2026-11-30", cited=94)
    current["domain"] = "other-clinic.co.kr"
    with pytest.raises(sohamath.SohaError, match="도메인"):
        sohamath.compute(None, current, period="2026-11", domain="shesmedi.co.kr")


def test_t02_sources_of_another_client_are_not_merged(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    workspace.save_source("법무법인 대세", "2026-11", "prose", {"data": {"achievement": "대세 문안"}})
    stray = workspace.folder("법무법인 대세", "2026-11") / "sources" / "notion.json"
    stray.write_text(json.dumps({"client": "쉬즈메디병원", "period": "2026-11", "assets": {"x.png": "y"},
                                 "data": {"published": "롱폼\t병원 글\thttps://a.kr/"}, "warnings": []}), encoding="utf-8")
    work, _ = workspace.assemble("법무법인 대세", "2026-11")
    assert "published" not in work["data"] and not work["assets"]
    assert any("다른 고객사" in item for item in work["warnings"])


# ── T07·T08 Google ──────────────────────────────────────────────────────────
SPAN = {"previous": {"start": "2026-10-01", "end": "2026-10-31"}, "current": {"start": "2026-11-01", "end": "2026-11-30"}}


def search(previous=None, **current):
    values = {"clicks": 3144, "impressions": 171087, "ctr": 3144 / 171087, "position": 4.8, **current}
    before = {"clicks": 2169, "impressions": 97162, "ctr": 2169 / 97162, "position": 4.8, **(previous or {})}
    return {"property": "https://www.shesmedi.co.kr/blog/",
            "previous": {**SPAN["previous"], **before}, "current": {**SPAN["current"], **values}}


def test_search_table_matches_november_numbers():
    fields, warnings = googlemath.search_table(search(), "2026-11")
    assert tables.parse("search", fields["search"]) == [
        ["검색 노출", "97,162", "171,087", "+76.1%"], ["검색 클릭", "2,169", "3,144", "+45.0%"],
        ["클릭률", "2.2%", "1.8%", "−0.4%p"], ["평균 게재 순위", "4.8위", "4.8위", "변동 없음"]]
    assert fields["searchNote"] == "검색 범위는 shesmedi.co.kr/blog/입니다." and not warnings


def test_t08_partial_previous_period_drops_changes():
    fields, warnings = googlemath.search_table(search(previous={"start": "2026-10-02"}), "2026-11")
    assert all(row[3] == "—" for row in tables.parse("search", fields["search"]))
    assert "10/2–10/31만 집계" in fields["searchNote"] and warnings


def test_t08_rolling_30_days_is_not_a_month():
    bad = search()
    bad["current"]["start"] = "2026-11-02"
    with pytest.raises(ValueError, match="전체가 아닙니다"):
        googlemath.search_table(bad, "2026-11")


def test_t08_previous_zero_has_no_relative_change_and_real_zero_is_kept(full_work):
    rows = {row[0]: row for row in tables.parse("gaChannels", full_work["data"]["gaChannels"])}
    assert rows["Unassigned"][1] == "0" and rows["Unassigned"][4] == "—"
    events = next(row for row in tables.parse("ga", full_work["data"]["ga"]) if row[0] == "주요 이벤트")
    assert events[1:] == ["0", "0", "—"]


def test_measurement_id_is_not_a_property_id():
    with pytest.raises(ValueError, match="속성 ID"):
        googlemath.ga_tables({"property_id": "G-ABC123", "current": {**SPAN["current"], "metrics": {}}}, "2026-11")


def test_t07_one_service_failing_keeps_the_other(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    source = workspace.convert("google", {"search": search(), "ga": {"error": "권한 만료"}}, "쉬즈메디병원", "2026-11")
    assert "search" in source["data"] and "ga" not in source["data"]
    assert source["warnings"] == ["GA4: 권한 만료"]


def test_google_scope_none_skips_everything(monkeypatch):
    monkeypatch.setattr(workspace, "profile", lambda client: {"google": "none"})
    assert workspace.convert("google", {"search": search()}, "x", "2026-11")["data"] == {}


# ── T08 측정 공백 / 빈 리포트 ───────────────────────────────────────────────
def test_empty_report_is_not_complete():
    work = {"version": 1, "data": {"client": "쉬즈메디병원", "period": "2026-11", "upcoming": "롱폼\t글"}, "assets": {}}
    assert any("빈 리포트" in item for item in validate.validate(work).fails)


def test_trailing_empty_column_and_zero_are_kept():
    assert tables.parse("search", "검색 클릭\t0\t3,144\t") == [["검색 클릭", "0", "3,144", ""]]
    assert tables.number("0") == 0.0 and tables.number("") is None and tables.number("—") is None
    assert tables.parse("published", "롱폼\t제목 | 부제\thttps://a.kr/\t\tcap.png")[0][3:] == ["", "cap.png"]


def test_work_month_spellings():
    assert work_month("2026.1") == work_month("2026.01") == "2026-01"


# ── T11 고객용 HTML ─────────────────────────────────────────────────────────
def test_t11_client_html_has_no_internal_information(full_work):
    full_work["warnings"].append("GA4: growth@lead-gen.team 권한 만료")
    full_work["data"]["gaSource"] = "123456789"
    html = render.client_html(full_work)
    assert not validate.leaks(html)
    for secret in ("lead-gen.team", "권한 만료", "123456789", "site-1", "warnings", "contenteditable"):
        assert secret not in html
    assert "analyticsExample" not in html and "webEvidencePreview" not in html and "비컴성형외과" not in html


def test_t11_unused_images_are_left_out(full_work):
    full_work["assets"]["unused.png"] = full_work["assets"]["rank0.png"]
    html = render.client_html(full_work)
    assert "unused.png" not in html and "rank1.png" not in html and "rank0.png" in html


def test_t11_leak_in_prose_blocks_export(full_work):
    full_work["data"]["next"] = "자세한 내용은 https://app.notion.com/p/abc 를 참고하세요."
    with pytest.raises(ValueError, match="내부 정보"):
        render.client_html(full_work)


def test_internal_words_and_unknown_numbers_need_review(full_work):
    full_work["data"]["improvement"] = "플래너 기준 911클릭으로 감소했습니다."
    reviews = validate.validate(full_work).reviews
    assert any("플래너" in item for item in reviews) and any("911" in item for item in reviews)


def test_full_work_passes(full_work):
    result = validate.validate(full_work)
    assert result.status == "PASS", result.fails + result.reviews


# ── T12 달과 업종 ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("period,previous,following", [("2026-12", 11, 1), ("2027-01", 12, 2)])
def test_t12_year_rollover(period, previous, following):
    report = model.build({"client": "쉬즈메디병원", "period": period})["report"]
    assert (report["previousMonth"], report["nextMonth"]) == (previous, following)
    assert tables.shift("2026-12", 1) == "2027-01" and tables.shift("2027-01", -1) == "2026-12"
    assert tables.output_name("쉬즈메디병원", "2026-11") == "26.11 쉬즈메디병원 리포트"


def test_t12_law_firm_has_no_hospital_wording(full_work):
    work = copy.deepcopy(full_work)
    work["data"]["client"] = "법무법인 대세"
    work["data"]["competitors"] = work["data"]["competitors"].replace("쉬즈메디병원", "법무법인 대세")
    work["data"]["achievement"] = work["data"]["achievement"].replace("블로그", "칼럼")
    terms = json.dumps(model.build(work["data"])["report"]["terms"], ensure_ascii=False)
    for word in ("병원", "환자", "내원"):
        assert word not in terms
    assert "병원명" in json.dumps(model.build(full_work["data"])["report"]["terms"], ensure_ascii=False)


# ── T10 편집과 복구 ─────────────────────────────────────────────────────────
def test_t10_human_edits_survive_recollection(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    name, period = "쉬즈메디병원", "2026-11"
    workspace.save_source(name, period, "prose", {"data": {"achievement": "AI 초안", "improvement": "초안 2"}})
    work, _ = workspace.assemble(name, period)
    work["data"]["achievement"] = "사람이 고친 문장"
    workspace.adopt(work)
    workspace.save_source(name, period, "prose", {"data": {"achievement": "새 AI 초안", "improvement": "새 초안 2"}})
    workspace.save_source(name, period, "google", workspace.convert("google", {"search": search()}, name, period))
    again, _ = workspace.assemble(name, period)
    assert again["data"]["achievement"] == "사람이 고친 문장"   # 승인된 문구 보존
    assert again["data"]["improvement"] == "새 초안 2"          # 손대지 않은 문구는 새 초안
    assert "search" in again["data"]                            # 다시 조회한 소스 반영


def test_requested_rewrite_replaces_even_an_edited_field(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    name, period = "쉬즈메디병원", "2026-11"
    first = workspace.convert("prose", {"achievement": "초안 1", "improvement": "초안 2"}, name, period)
    workspace.save_source(name, period, "prose", first)
    work, _ = workspace.assemble(name, period)
    work["data"]["achievement"], work["data"]["improvement"] = "사람 1", "사람 2"
    workspace.adopt(work)
    again = workspace.convert("prose", {"achievement": "새 1", "improvement": "더 짧게 쓴 2", "force": ["improvement"]},
                              name, period)
    workspace.save_source(name, period, "prose", again)
    merged, _ = workspace.assemble(name, period)
    assert merged["data"]["achievement"] == "사람 1" and merged["data"]["improvement"] == "더 짧게 쓴 2"


# ── Notion 요청 표 ──────────────────────────────────────────────────────────
def test_request_period_spellings():
    from datetime import datetime

    from monthlyreport.requests_queue import parse_period

    today = datetime(2026, 12, 14)
    for text in ("2026-11", "2026.11", "26.11", "2026년 11월", "11월", ""):
        assert parse_period(text, today) == "2026-11", text
    assert parse_period("", datetime(2027, 1, 3)) == "2026-12"       # 1월에 비워 두면 작년 12월
    assert parse_period("12월", datetime(2027, 1, 3)) == "2026-12"
    for bad in ("다음 달", "2027-03"):
        with pytest.raises(ValueError):
            parse_period(bad, today)


class FakeSoha:
    """소하 조회 도구 흉내. 질문 2개, 채널 2개, 10월·11월 분석."""

    def __init__(self):
        self.site = {"id": "site-1", "domain": "shesmedi.co.kr"}
        self.summary_cited: dict[str, int] = {}

    runs = ({"runId": "r-nov-early", "analysisDate": "2026-11-02", "finalizedAt": "2026-11-01T17:00:00+00:00"},
            {"runId": "r-nov", "analysisDate": "2026-11-30", "finalizedAt": "2026-11-29T17:00:00+00:00"},
            {"runId": "r-oct", "analysisDate": "2026-10-26", "finalizedAt": "2026-10-25T17:00:00+00:00"})
    cited = (("2026-10-26", "p1", "gemini"), ("2026-11-30", "p1", "gemini"), ("2026-11-30", "p2", "chatgpt"))

    def tool(self, name, **args):
        if name == "soha_list_sites":
            return {"pinnedSiteId": "site-1", "sites": [self.site]}
        if name == "soha_list_analysis_runs":
            return {"items": [r for r in self.runs if args["from"] <= r["analysisDate"] <= args["to"]], "hasMore": False}
        if name == "soha_list_managed_prompts":
            return {"items": [{"id": "p1"}, {"id": "p2"}, {"id": "p-new"}], "hasMore": False}
        if name == "soha_list_prompts":
            return {"items": [{"id": "p1"}], "hasMore": False}
        if name == "soha_get_overview":
            day = args["from"]
            cited = self.summary_cited.get(day, sum(item[0] == day for item in self.cited))
            return {"period": {"from": day, "to": args["to"]}, "siteDomain": "shesmedi.co.kr",
                    "stats": {"totalQueries": 4, "mentionCount": 1, "sov": 50, "rank": 1},
                    "sourceSummary": {"selfCitationCount": cited}}
        if name == "soha_get_prompt_detail":
            day, prompt = args["date"], args["promptId"]
            if prompt == "p-new":  # 그날 측정하지 않은 질문은 최신 분석일로 돌아옵니다.
                return {"selectedDate": "2026-12-14", "responses": [{"aiModel": "gemini"}]}
            return {"selectedDate": day, "brands": {"own": "쉬즈메디병원", "competitors": ["다른병원"]}, "responses": [
                {"aiModel": model, "prompt": f"{prompt} 질문", "category": "추천",
                 "isMentioned": model == "gemini" and prompt == "p1", "citedOwnDomain": (day, prompt, model) in self.cited,
                 "mentionedBrands": [{"name": "다른병원"}] if model == "chatgpt" else [{"name": "쉬즈메디병원"}]}
                for model in ("gemini", "chatgpt")]}
        if name == "soha_get_site_settings":
            return {"competitors": [{"name": "다른병원", "domain": "other.example/"}]}
        if name == "soha_list_competitors":
            return {"counts": {"brands": [{"name": "쉬즈메디병원", "domain": "shesmedi.co.kr"}]}}
        raise AssertionError(name)


def test_soha_collector_reads_last_run_of_each_month():
    from monthlyreport import soha_source, sohamath

    raw = soha_source.collect(FakeSoha(), "2026-11", "https://www.shesmedi.co.kr/")
    assert (raw["previous"]["date"], raw["current"]["date"]) == ("2026-10-26", "2026-11-30")
    assert raw["current"]["analysis_id"] == "r-nov"
    assert [p["id"] for p in raw["current"]["prompts"]] == ["p1", "p2"]  # 그날 없는 질문은 뺍니다
    result = sohamath.compute(raw["previous"], raw["current"], period="2026-11", domain="shesmedi.co.kr")
    rows = {row[0]: row for row in tables.parse("metrics", result.data["metrics"])}
    assert rows[tables.CITATION_KPI][1:3] == ["25", "50"]
    assert len(result.warnings) == 1 and "마지막 분석(10월 26일)" in result.warnings[0]


def test_soha_collector_prefers_month_end_then_next_first():
    from datetime import date

    from monthlyreport import soha_source

    class Later(FakeSoha):
        runs = (*FakeSoha.runs, {"runId": "r-nov1", "analysisDate": "2026-11-01", "finalizedAt": "2026-10-31T17:00:00+00:00"},
                {"runId": "r-dec1", "analysisDate": "2026-12-01", "finalizedAt": "2026-11-30T17:00:00+00:00"})

    raw = soha_source.collect(Later(), "2026-11", "https://www.shesmedi.co.kr/")
    # 11월은 말일(30일) 분석이 있어 그대로, 10월은 말일이 없어 11월 1일 분석을 씁니다.
    assert (raw["previous"]["date"], raw["current"]["date"]) == ("2026-11-01", "2026-11-30")
    assert (raw["previous"]["basis"], raw["current"]["basis"]) == ("next_first", "")
    october = soha_source.collect(Later(), "2026-10", "https://www.shesmedi.co.kr/")
    assert october["current"]["date"] == "2026-11-01" and october["previous"] is None
    # 요청 메모가 기준일을 정하면 그날 분석만 씁니다. 없는 날이면 멈춥니다.
    chosen = soha_source.collect(Later(), "2026-11", "https://www.shesmedi.co.kr/", previous_day=date(2026, 10, 26))
    assert (chosen["previous"]["date"], chosen["previous"]["basis"]) == ("2026-10-26", "manual")
    with pytest.raises(soha_source.SohaAccessError, match="2026-10-20"):
        soha_source.collect(Later(), "2026-11", "https://www.shesmedi.co.kr/", previous_day=date(2026, 10, 20))


def test_soha_collector_holds_citation_rate_when_summary_disagrees():
    from monthlyreport import soha_source, sohamath

    fake = FakeSoha()
    fake.summary_cited = {"2026-11-30": 1}  # 요약이 답변별 집계(2건)보다 적으면 빠뜨린 답변이 있을 수 있습니다.
    raw = soha_source.collect(fake, "2026-11", "shesmedi.co.kr")
    result = sohamath.compute(raw["previous"], raw["current"], period="2026-11", domain="shesmedi.co.kr")
    assert tables.CITATION_KPI not in result.data["metrics"]
    assert any("다릅니다" in warning for warning in result.warnings)


def test_soha_collector_refuses_other_month_and_unpinned_site():
    from monthlyreport import soha_source

    with pytest.raises(soha_source.SohaAccessError, match="2026-09"):
        soha_source.collect(FakeSoha(), "2026-09", "shesmedi.co.kr")
    fake = FakeSoha()
    fake.site = {"id": "site-1", "domain": "other.co.kr"}
    with pytest.raises(soha_source.SohaAccessError, match="고정"):
        soha_source.collect(fake, "2026-11", "shesmedi.co.kr")


def test_soha_collector_learns_domain_from_the_account():
    from monthlyreport import soha_source

    raw = soha_source.collect(FakeSoha(), "2026-11")  # 도메인을 정해 두지 않은 고객사
    assert raw["expected_domain"] == "shesmedi.co.kr"
    source = workspace.convert("soha", raw, "어느병원", "2026-11")
    assert source["domain"] == "shesmedi.co.kr" and "metrics" in source["data"]


class FakeGoogle:
    """Google API 흉내. 계정마다 보이는 Search Console 속성과 GA4 속성이 다릅니다."""

    def __init__(self, label, sites=(), properties=None, empty_previous=False, last_day="2026-11-30"):
        self.label, self.sites, self.properties, self.empty_previous = label, sites, properties or {}, empty_previous
        self.last_day = last_day
        self.queries = []

    def call(self, method, url, **kwargs):
        if url.endswith("/sites"):
            return {"siteEntry": [{"siteUrl": site, "permissionLevel": "siteFullUser"} for site in self.sites]}
        if "searchAnalytics" in url:
            body = kwargs["json"]
            if "dimensions" in body:
                return {"rows": [{"keys": [self.last_day]}]}
            self.queries.append((body["startDate"], body["endDate"]))
            if body["startDate"] == "2026-10-01":
                return {} if self.empty_previous else {"rows": [{"clicks": 2169, "impressions": 97162,
                                                                    "ctr": 2169 / 97162, "position": 4.8}]}
            return {"rows": [{"clicks": 3144, "impressions": 171087, "ctr": 3144 / 171087, "position": 4.8}]}
        if url.endswith(":runReport"):
            body = kwargs["json"]
            october = body["dateRanges"][0]["startDate"] == "2026-10-01"
            if "dimensions" in body:
                names = ["Organic Search"] if october else ["Organic Search", "Direct"]
                return {"rows": [{"dimensionValues": [{"value": name}], "metricValues": [{"value": "900" if october else "1300"}]}
                                 for name in names]}
            values = ["900", "950", "750", "1800", "1300", "0.72", "15"]
            if october:
                values = ["800", "850", "700", "1600", "1100", "0.7", "12"]
            return {"rows": [{"metricValues": [{"value": value} for value in values]}]}
        raise AssertionError(url)

    def pages(self, url, key):
        if key == "accountSummaries":
            return [{"propertySummaries": [{"property": f"properties/{prop}"} for prop in self.properties]}]
        prop = url.split("/properties/")[1].split("/")[0]
        return [{"webStreamData": {"defaultUri": self.properties[prop]}}]


def test_google_collector_finds_property_across_two_accounts():
    from monthlyreport import google_source

    growth = FakeGoogle("growth", sites=["https://other.co.kr/"], properties={"111": "https://other.co.kr"})
    medical = FakeGoogle("medical", sites=["https://www.shesmedi.co.kr/blog/", "https://other.co.kr/"],
                         properties={"222": "https://www.shesmedi.co.kr", "111": "https://other.co.kr"})
    settings = {"domain": "shesmedi.co.kr", "google": "auto"}
    raw = google_source.collect([growth, medical], "2026-11", settings)
    assert raw["search"]["property"] == "https://www.shesmedi.co.kr/blog/"
    assert medical.queries == [("2026-10-01", "2026-10-31"), ("2026-11-01", "2026-11-30")]  # 1일부터 말일까지
    assert raw["ga"]["property_id"] == "222"
    direct = next(item for item in raw["ga"]["channels"] if item["name"] == "Direct")
    assert direct == {"name": "Direct", "previous": 0.0, "current": 1300.0}
    fields, notes = googlemath.search_table(raw["search"], "2026-11")
    assert "+76.1%" in fields["search"] and not notes
    fields, notes = googlemath.ga_tables(raw["ga"], "2026-11")
    assert "72.0%" in fields["ga"] and not notes


def test_google_collector_never_turns_missing_into_zero():
    from monthlyreport import google_source

    nobody = FakeGoogle("growth", sites=["https://other.co.kr/"], properties={"111": "https://other.co.kr"})
    raw = google_source.collect([nobody], "2026-11", {"domain": "shesmedi.co.kr"})
    # 두 계정을 끝까지 봤는데 없으면 초대받지 않은 것: 경고 없이 그 영역만 비웁니다.
    assert raw == {"search": {"absent": True}, "ga": {"absent": True}}
    source = workspace.convert("google", raw, "쉬즈메디병원", "2026-11")
    assert source["data"] == {} and source["warnings"] == []
    # 연결이 끊긴 계정이 있으면 없다고 단정하지 않습니다.
    nobody.problems = ["medical 계정 연결이 만료됐거나 취소됐습니다. 동의를 다시 받아야 합니다."]
    raw = google_source.collect([nobody], "2026-11", {"domain": "shesmedi.co.kr"})
    assert "미확인" in raw["ga"]["error"] and "만료" in raw["ga"]["error"]
    nobody.problems = []
    # 지정해 둔 속성이 사라졌으면 알립니다.
    assert "미확인" in google_source.ga([nobody], "2026-11", "shesmedi.co.kr", "999")["error"]
    two = FakeGoogle("growth", sites=["https://www.shesmedi.co.kr/blog/", "sc-domain:shesmedi.co.kr"])
    assert "여러 개" in google_source.search([two], "2026-11", "shesmedi.co.kr")["error"]
    chosen = google_source.search([two], "2026-11", "shesmedi.co.kr", "sc-domain:shesmedi.co.kr")
    assert chosen["property"] == "sc-domain:shesmedi.co.kr"
    first_month = FakeGoogle("growth", sites=["https://shesmedi.co.kr/"], empty_previous=True)
    assert "previous" not in google_source.search([first_month], "2026-11", "shesmedi.co.kr")
    early = FakeGoogle("growth", sites=["https://shesmedi.co.kr/"], last_day="2026-11-28")  # 매월 1일 새벽
    from datetime import date

    first = google_source.search([early], "2026-11", "shesmedi.co.kr", today=date(2026, 12, 1))
    assert "2026-11-28까지만" in first["error"]
    # 달이 끝난 지 오래면 마지막 날에 노출이 없었던 것일 뿐입니다.
    assert "current" in google_source.search([early], "2026-11", "shesmedi.co.kr", today=date(2026, 12, 14))
    with pytest.raises(google_source.GoogleAccessError, match="연결 설정"):
        google_source.accounts({})


def test_human_corrected_numbers_survive_regeneration(full_work):
    data = copy.deepcopy(full_work["data"])  # 원본에서 새로 읽은 값(18.4)
    override = {"field": "metrics", "label": tables.CITATION_KPI, "column": 2, "from": "18.4", "to": "19.1"}
    kept, notes = workspace.apply_overrides(data, [override, {"field": "published", "label": "x", "column": 1}])
    row = next(cells for cells in tables.parse("metrics", data["metrics"]) if cells[0] == tables.CITATION_KPI)
    assert row[2] == "19.1" and kept == [override] and notes == []
    assert not validate.validate({**full_work, "data": data}).fails
    assert "18.4 → 19.1" in workspace.override_notes({"overrides": kept})[0]

    # 원본이 그 사이 달라졌으면 사람이 고친 값을 유지하되 알려 줍니다.
    data = copy.deepcopy(full_work["data"])
    data["metrics"] = data["metrics"].replace("\t18.4\t", "\t18.9\t")
    kept, notes = workspace.apply_overrides(data, [override])
    assert "새로 읽은 값(18.9)" in notes[0] and "\t19.1\t" in data["metrics"]

    # 그 행이 사라졌으면 억지로 넣지 않습니다.
    gone = {**override, "label": "없는 지표"}
    assert workspace.apply_overrides(copy.deepcopy(full_work["data"]), [gone]) == ([], [
        "사람이 고친 수치(핵심 지표 · 없는 지표 · 당월)는 이번 원본에 그 행이 없어 적용하지 않았습니다."])


# ── 증빙 캡처(필수 영역) ──────────────────────────────────────────────

def test_capture_candidates_prefer_mention_and_spread_channels():
    from monthlyreport import soha_source

    def prompt(pid, text, *answers):
        return {"id": pid, "text": text, "answers": [
            {"channel": channel, "mentioned": mentioned, "own_citations": ["a.kr"] if cited else []}
            for channel, mentioned, cited in answers]}

    current = {"date": "2026-11-30", "prompts": [
        prompt("p1", "질문1", ("ChatGPT", False, True)),
        prompt("p2", "질문2", ("ChatGPT", True, True), ("Gemini", True, False)),
        prompt("p3", "질문3", ("ChatGPT", True, False)),
        prompt("p4", "질문4", ("Claude", False, False)),
    ]}
    picked = soha_source.candidates(current)
    assert picked[0] == {"id": "p2", "channel": "ChatGPT", "question": "질문2", "date": "2026-11-30"}
    assert [item["id"] for item in picked] == ["p2", "p3", "p1"]  # 언급·인용이 없는 p4 는 후보가 아닙니다.
    assert soha_source.candidates({"date": "2026-11-30", "prompts": [current["prompts"][3]]}) == []


def test_web_questions_must_not_lead_or_copy_kpi():
    from monthlyreport import web_source

    kpi = ["수원에서 산부인과 추천해줘"]
    jobs = web_source.plan(["수원 산부인과 어디가 좋아?", "Gemini: 수원 난임 병원 알려줘"], "쉬즈메디병원", "shesmedi.co.kr", kpi)
    # 서비스를 적지 않은 앞의 두 질문은 ChatGPT 와 Gemini 양쪽에, ChatGPT 를 먼저 묻습니다.
    assert [(job["service"], job["question"]) for job in jobs] == [
        ("ChatGPT", "수원 산부인과 어디가 좋아?"), ("Gemini", "수원 산부인과 어디가 좋아?"), ("Gemini", "수원 난임 병원 알려줘")]
    for bad in ("쉬즈메디병원 어때?", "쉬즈메디 후기 알려줘", "shesmedi.co.kr 어떤 병원이야?", "수원에서 산부인과 추천해줘"):
        with pytest.raises(web_source.WebQuestionError):
            web_source.plan([bad], "쉬즈메디병원", "shesmedi.co.kr", kpi)


def test_web_capture_keeps_only_confirmed_screens(tmp_path, monkeypatch):
    from datetime import date as day

    from monthlyreport import web_source

    def fake_run(command, env, **kwargs):
        jobs = json.loads(env["JOBS"])
        (tmp_path / "web-capture-2.jpg").write_bytes(b"jpg")
        lines = ["SKIP " + json.dumps({"file": jobs[0]["file"], "reason": "ChatGPT 가 로그인을 요구합니다."}),
                 "SHOT " + json.dumps({"file": jobs[1]["file"], "mentioned": True, "cited": ""})]
        return type("Run", (), {"stdout": "\n".join(lines)})()

    monkeypatch.setattr(web_source.subprocess, "run", fake_run)
    jobs = web_source.plan(["ChatGPT: 질문 하나", "Gemini: 질문 둘"], "쉬즈메디병원", "shesmedi.co.kr", [])
    evidence, notes = web_source.capture(jobs, "쉬즈메디병원", "shesmedi.co.kr", tmp_path, today=day(2026, 12, 4))
    assert len(evidence) == 1 and "ChatGPT 화면은 넣지 못했습니다" in notes[0]  # 빠진 이유를 알려 줍니다.
    assert evidence[0] == {"channel": "Gemini", "question": "질문 둘", "date": "2026-12-04",
                           "image": "web-capture-2.jpg", "mentioned": True, "cited_url": ""}

    monkeypatch.setattr(web_source.subprocess, "run", lambda *a, **k: type("Run", (), {"stdout": ""})())
    evidence, notes = web_source.capture(jobs, "쉬즈메디병원", "shesmedi.co.kr", tmp_path)
    assert evidence == [] and "이 칸 없이" in notes[0]  # 못 찍으면 지어내지 않고 사유만 남깁니다.


def test_missing_evidence_areas_need_review(full_work):
    work = copy.deepcopy(full_work)
    work["data"]["soha"] = ""
    work["data"]["web"] = ""
    result = validate.validate(work)
    assert any("Soha AI 노출 사례" in item for item in result.reviews)
    assert any("AI 웹 답변" in item for item in result.reviews)


def test_manual_captures_and_remarks_survive_regeneration(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    name, period = "쉬즈메디병원", "2026-11"
    auto = {"data": {"web": "Gemini\t자동 질문\t2026-12-04\tweb-capture-1.jpg\t1\t"},
            "assets": {"web-capture-1.jpg": "data:image/jpeg;base64,AAAA"},
            "warnings": ["AI 웹 답변: ChatGPT 화면은 넣지 못했습니다(로그인 요구)."]}
    workspace.save_source(name, period, "web", auto)
    work, _ = workspace.assemble(name, period)
    work["data"]["web"] += "\nChatGPT\t사람이 물은 질문\t2026-12-05\tmanual-web-1.jpg\t1\t"
    work["assets"]["manual-web-1.jpg"] = "data:image/jpeg;base64,BBBB"
    work["data"]["remarks"] = "12월 둘째 주 휴진"
    work["manualWeb"] = True
    workspace.adopt(work)
    workspace.save_source(name, period, "web", {**auto, "data": {"web": "Gemini\t새 질문\t2026-12-06\tweb-capture-1.jpg\t1\t"}})
    again, _ = workspace.assemble(name, period)
    assert "사람이 물은 질문" in again["data"]["web"] and "새 질문" not in again["data"]["web"]
    assert again["assets"]["manual-web-1.jpg"].endswith("BBBB") and again["manualWeb"] is True
    assert again["data"]["remarks"] == "12월 둘째 주 휴진"
    assert not any(note.startswith("AI 웹 답변:") for note in again["warnings"])


def test_quota_lines_and_unplanned_kinds():
    text = ("롱폼 콘텐츠 : 월 8건\n숏폼 콘텐츠 : 월 20건 (눈성형 용어백과 - 팀에서 자동화 제작)\n"
            "네이버 OSMU : 월 4건 (서비스 개념)\n네이버 UGC :\n뉴스레터 :")
    quota = notion_source.parse_quota(text)
    assert quota == {"롱폼": 8, "숏폼": 20, "네이버": 4}
    rows, notes = notion_source.plan_rows(quota, {"롱폼": 8, "숏폼": 12}, "12월")
    note = tables.UNPLANNED_NOTE
    # 롱폼·숏폼은 로드맵 문구, 네이버는 롱폼 주제에 맞춘 키워드 문구가 기본입니다.
    naver = tables.NAVER_UNPLANNED_NOTE
    assert rows == [["롱폼", "8", ""], ["숏폼", "20", "나머지 8건은 " + note], ["네이버", "4", naver]]
    assert naver == "롱폼 주제와 적합한 네이버용 키워드를 선별하여 순차적으로 발행하겠습니다."
    rows, _ = notion_source.plan_rows(quota, {"숏폼": 20, "네이버": 1}, "12월")
    assert rows == [["롱폼", "8", note], ["숏폼", "20", ""], ["네이버", "4", "나머지 3건은 " + naver]]
    assert len(notes) == 2 and all(note.startswith("발행 예정:") for note in notes)
    # 기본정보를 못 읽으면 플래너의 글 수만 쓰고, 그 사실을 알립니다.
    rows, notes = notion_source.plan_rows(None, {"롱폼": 3}, "12월")
    assert rows == [["롱폼", "3", ""]] and "찾지 못해" in notes[0]


def test_upcoming_plan_in_bindings_and_regeneration(tmp_path, monkeypatch, full_work):
    data = full_work["data"]
    data["upcomingPlan"] = f"롱폼\t8\t\n네이버\t4\t{tables.NAVER_UNPLANNED_NOTE}\n뉴스레터\t1\t{tables.UNLISTED_NOTE}"
    assert validate.validate(full_work).status != "FAIL"
    posts = model.build(data)["upcomingPosts"]
    counts = [(row[0], row[1], len(row[2])) for row in posts]
    assert counts == [("롱폼", 8, 1), ("숏폼", 1, 1), ("네이버", 4, 0), ("뉴스레터", 1, 0)]
    html = render.client_html(full_work)
    assert tables.NAVER_UNPLANNED_NOTE in html
    data["upcomingPlan"] = "롱폼\t여덟\t"
    assert validate.validate(full_work).status == "FAIL"

    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    name, period = "비컴성형외과", "2026-11"
    source = {"client": name, "period": period, "assets": {}, "warnings": ["발행 예정: 12월 네이버은 플래너에 예정 글이 없어 …"],
              "data": {"published": "네이버\t글\thttps://blog.naver.com/a/1", "upcoming": "", "upcomingPlan": "네이버\t4\t안내"}}
    workspace.save_source(name, period, "notion", source)
    work, _ = workspace.assemble(name, period)
    assert any(note.startswith("발행 예정:") for note in work["warnings"])
    work["data"]["upcomingPlan"] = "네이버\t6\t사람이 쓴 안내"
    work["data"]["upcoming"] = "네이버\t사람이 넣은 글"
    work["manualUpcoming"] = True
    workspace.adopt(work)
    again, _ = workspace.assemble(name, period)
    assert again["data"]["upcomingPlan"] == "네이버\t6\t사람이 쓴 안내" and again["data"]["upcoming"] == "네이버\t사람이 넣은 글"
    assert again["manualUpcoming"] is True and not any(note.startswith("발행 예정:") for note in again["warnings"])


def test_web_captures_allow_manual_extras_up_to_ten(full_work):
    work = copy.deepcopy(full_work)
    rows = [line for line in work["data"]["web"].splitlines() if line.strip()]
    assert rows
    work["data"]["web"] = "\n".join(rows[:1] * 10)
    assert not any("장까지" in item for item in validate.validate(work).fails)
    assert len(model.build(work["data"])["report"]["webEvidence"]) == 10
    work["data"]["web"] = "\n".join(rows[:1] * 11)
    assert any("web는 실측 대표 사례 10장까지" in item for item in validate.validate(work).fails)
    work = copy.deepcopy(full_work)
    soha = [line for line in work["data"]["soha"].splitlines() if line.strip()]
    work["data"]["soha"] = "\n".join(soha[:1] * 4)
    assert any("soha는 실측 대표 사례 3장까지" in item for item in validate.validate(work).fails)


def test_dash_in_rank_column_means_no_rank():
    for text in ("-", " - ", "–", "—", "없음", "미노출", ""):
        assert notion_source.no_rank(text) == ""
    for text in ("3위", "SERP 2 페이지", "1-3위"):
        assert notion_source.no_rank(text) == text


# ── 콘텐츠 발행 전(세팅 월) 양식 ──
def _prop(kind, value):
    if kind in ("title", "rich_text"):
        return {"type": kind, kind: [{"plain_text": value}] if value else []}
    if kind in ("select", "status"):
        return {"type": kind, kind: {"name": value} if value else None}
    return {"type": "date", "date": {"start": value} if value else None}


class _FakeNotion:
    """프로젝트 하나, 콘텐츠·피드백 플래너와 타임라인이 있는 가짜 노션."""

    def __init__(self, content, start="2026-08-12", tier="일반"):
        self.content, self.start, self.tier = content, start, tier

    def rows(self, source):
        if source == notion_source.PROJECTS:
            return [{"id": "proj", "properties": {
                "프로젝트 이름": _prop("title", "샘플의원"), "상태": _prop("status", "진행 중"),
                "시작일": _prop("date", self.start), "고객사 유형": _prop("select", self.tier)}}]
        if source == "content-ds":
            return [{"id": f"c{i}", "properties": {
                "제목": _prop("title", title), "유형": _prop("select", kind), "진행 상황": _prop("status", status),
                "작업년월": _prop("rich_text", month), "발행 예정일": _prop("date", due),
                "URL": {"type": "url", "url": "https://example.kr/a/" if status == "발행완료" else None},
            }} for i, (kind, title, status, month, due) in enumerate(self.content)]
        if source == "timeline-ds":
            return [{"id": "t1", "properties": {"이름": _prop("title", "5. 소하 AI 대시보드 세팅"),
                                               "상태": _prop("status", "완료"), "날짜": _prop("date", "2026-08-20")}},
                    {"id": "t2", "properties": {"이름": _prop("title", "13. 콘텐츠 기획"), "상태": _prop("status", "시작 전")}}]
        return []

    def children(self, block):
        if block == "proj":
            return [{"id": key, "type": "child_database", "child_database": {"title": title}}
                    for key, title in (("content", "샘플의원 콘텐츠 플래너"), ("feedback", "샘플의원 피드백 플래너"),
                                       ("timeline", "샘플의원 타임라인"))]
        if block == "t1":
            return [{"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "소하 질문 65개 등록"}]}}]
        return []

    def call(self, method, path, **kwargs):
        if path.startswith("/databases/"):
            return {"data_sources": [{"id": path.rsplit("/", 1)[1] + "-ds"}]}
        return {"properties": self.rows(notion_source.PROJECTS)[0]["properties"]}


def test_setup_form_is_chosen_while_nothing_has_been_published():
    planned = [("엔티티", "브랜드 소개", "작성중", "2026.09", "2026-09-08"), ("롱폼", "회복 기간", "기획완료", "2026.09", ""),
               ("롱폼", "접은 주제", "취소", "2026.09", "")]
    source = notion_source.collect(_FakeNotion(planned), "샘플의원", "2026-08")
    assert source["data"]["mode"] == tables.SETUP and source["data"]["startDate"] == "2026-08-12"
    assert tables.parse("planning", source["data"]["planning"]) == [["엔티티", "브랜드 소개", "작성중", "9월 8일"],
                                                                    ["롱폼", "회복 기간", "기획완료", ""]]
    assert source["timeline"] == [{"name": "5. 소하 AI 대시보드 세팅", "status": "완료", "date": "2026-08-20",
                                   "notes": ["소하 질문 65개 등록"]}]
    assert any(note.startswith("양식:") for note in source["warnings"])
    assert not any("발행 목록에서 뺐습니다" in note for note in source["warnings"])
    # 한 건이라도 발행됐으면(전월 포함 누적) 정규 양식입니다. 그 뒤 한 달을 쉬어도 발행 전 양식으로 돌아가지 않습니다.
    done = [*planned, ("롱폼", "첫 글", "발행완료", "2026.09", "2026-09-10")]
    assert notion_source.collect(_FakeNotion(done), "샘플의원", "2026-10")["data"]["mode"] == ""
    # 9월에 발행한 글은 8월 리포트와 무관합니다.
    assert notion_source.collect(_FakeNotion(done), "샘플의원", "2026-08")["data"]["mode"] == tables.SETUP
    # 요청 메모로 양식을 정한 경우
    assert notion_source.collect(_FakeNotion(planned), "샘플의원", "2026-08", "regular")["data"]["mode"] == ""
    assert notion_source.collect(_FakeNotion(done), "샘플의원", "2026-10", "setup")["data"]["mode"] == tables.SETUP


def test_monthly_enqueue_skips_low_tier_setup_months_and_months_before_start():
    def project(fake):
        return fake.rows(notion_source.PROJECTS)[0]

    planned = [("롱폼", "회복 기간", "기획완료", "2026.09", "")]
    low = _FakeNotion(planned, tier="저단가")
    assert "저단가" in requests_queue._omit(low, project(low), "2026-08", "2026-08-31")
    normal = _FakeNotion(planned)
    assert requests_queue._omit(normal, project(normal), "2026-08", "2026-08-31") == ""
    assert "시작일" in requests_queue._omit(normal, project(normal), "2026-07", "2026-07-31")
    live = _FakeNotion([("롱폼", "첫 글", "발행완료", "2026.08", "")], tier="저단가")
    assert requests_queue._omit(live, project(live), "2026-08", "2026-08-31") == ""


def test_setup_report_shows_only_filled_cards_and_allows_shared_documents(setup_work):
    result = validate.validate(setup_work)
    assert not result.fails
    assert not any("AI 웹 답변" in item or "Soha AI 노출 사례" in item for item in result.reviews)
    bindings = model.build(setup_work["data"])
    assert [title for title, *_ in bindings["report"]["summary"]] == ["이번 달 완료한 작업", "진행 중인 작업", "다음 달에 할 일"]
    assert bindings["report"]["setup"]["cited"] == ["샘플의원 어때?"]
    assert len(bindings["report"]["setup"]["work"]) == len(tables.SETUP_CARDS)
    html = render.client_html(setup_work)   # 기획 매니저가 넣은 구글 문서 주소는 그 주소만 허용됩니다
    assert "docs.google.com/document/d/abc123/edit" in html
    cards = json.loads(setup_work["data"]["setupWork"])
    cards[0]["docs"] = [["내부 페이지", "https://www.notion.so/internal-page"]]
    leaking = {**setup_work, "data": {**setup_work["data"], "setupWork": json.dumps(cards, ensure_ascii=False)}}
    with pytest.raises(ValueError, match="노션 내부 주소"):
        render.client_html(leaking)
    # 자료가 하나도 없어도(소하 세팅 전) 초안은 만들어지고, 비어 있다는 것만 알립니다.
    empty = {"version": 1, "assets": {}, "warnings": [], "data": {
        "client": "샘플의원", "period": "2026-08", "mode": "setup",
        "setupWork": json.dumps(tables.merge_setup([]), ensure_ascii=False)}}
    verdict = validate.validate(empty)
    assert not verdict.fails and any("작업 내역이 비어" in item for item in verdict.reviews)
    assert "발행 전" in render.studio_html(empty)
    # 정규 양식에는 발행 전 양식의 흔적이 없습니다.
    assert model.build({**setup_work["data"], "mode": ""})["report"]["setup"] is None


def test_setup_cards_edited_by_a_person_survive_regeneration(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profile", lambda client: {})
    name, period = "샘플의원", "2026-08"
    workspace.save_source(name, period, "notion", {
        "data": {"mode": "setup", "startDate": "2026-08-12", "planning": "롱폼\t회복 기간"}})
    prose = workspace.convert("prose", {"achievement": "채널을 확정했습니다.", "setupWork": [
        {"title": "발행 채널 결정", "state": "완료", "items": ["워드프레스로 확정하였습니다."]},
        {"title": "킥오프 미팅", "state": "완료", "items": ["킥오프 미팅을 진행하였습니다."]}]}, name, period)
    workspace.save_source(name, period, "prose", prose)
    work, _ = workspace.assemble(name, period)
    cards = tables.setup_cards(work["data"]["setupWork"])
    assert [card["title"] for card in cards] == [*(title for title, _ in tables.SETUP_CARDS), "킥오프 미팅"]
    assert cards[0]["items"] == ["워드프레스로 확정하였습니다."] and cards[0]["why"]  # 기본 설명은 남습니다
    assert not any(note.startswith("Google:") for note in work["warnings"])            # 검색·유입 영역이 없는 양식
    cards[3]["items"] = ["개발에 착수하였습니다."]                                       # 기획 매니저가 직접 적은 줄
    work["data"]["setupWork"] = json.dumps(cards, ensure_ascii=False)
    workspace.adopt(work)
    again, _ = workspace.assemble(name, period)
    assert tables.setup_cards(again["data"]["setupWork"])[3]["items"] == ["개발에 착수하였습니다."]
    # 정규 양식으로 바뀌면 작업 내역은 빠집니다.
    workspace.save_source(name, period, "notion", {"data": {"mode": "", "published": "롱폼\t첫 글\thttps://example.kr/a/"}})
    regular, _ = workspace.assemble(name, period)
    assert "setupWork" not in regular["data"] and "planning" not in regular["data"]


def test_soha_now_only_presses_on_first_or_last_day(monkeypatch):
    import datetime as dt

    from monthlyreport import soha_now

    assert soha_now.run_day(dt.date(2026, 12, 1)) == "1일"
    assert soha_now.run_day(dt.date(2026, 12, 31)) == "말일"
    assert soha_now.run_day(dt.date(2027, 2, 28)) == "말일"
    assert soha_now.run_day(dt.date(2028, 2, 28)) == ""  # 윤년
    assert soha_now.run_day(dt.date(2026, 12, 14)) == ""

    def boom(*args, **kwargs):
        raise AssertionError("실행일이 아니면 브라우저를 띄우면 안 됩니다")

    monkeypatch.setattr(soha_now.subprocess, "run", boom)
    monkeypatch.setenv("SOHA_TEAM_ID", "id")
    monkeypatch.setenv("SOHA_TEAM_PW", "pw")
    assert "stopped" in soha_now.run(["가"], day=dt.date(2026, 12, 14))
    monkeypatch.delenv("SOHA_TEAM_PW")
    assert "SOHA_TEAM_PW" in soha_now.run(["가"], day=dt.date(2026, 12, 31))["stopped"]


def test_soha_now_hides_account_and_lists_retries(monkeypatch):
    import datetime as dt
    import json
    import types

    from monthlyreport import soha_now

    monkeypatch.setenv("SOHA_TEAM_ID", "team@example.com")
    monkeypatch.setenv("SOHA_TEAM_PW", "s3cret!")
    payload = {"results": [{"client": "가", "result": "분석 시작 확인"}, {"client": "나", "result": "확인 필요"}], "others": []}
    fake = types.SimpleNamespace(stdout="RESULT " + json.dumps(payload, ensure_ascii=False), stderr="team@example.com s3cret!")
    monkeypatch.setattr(soha_now.subprocess, "run", lambda *a, **k: fake)
    out = soha_now.run(["가", "나"], day=dt.date(2026, 12, 1))
    assert out["retry"] == ["나"] and "s3cret" not in json.dumps(out)


def test_soha_now_logs_only_real_run_days():
    import datetime as dt

    from monthlyreport import soha_now

    class Fake:
        def __init__(self):
            self.sent = []

        def call(self, method, path, json=None):
            self.sent.append(json)

    fake = Fake()
    assert "logged" not in soha_now.log(fake, {"day": "실행일 아님", "dry": False, "stopped": "x"})
    assert "logged" not in soha_now.log(fake, {"day": "말일", "dry": True, "results": []})
    out = {"day": "말일", "dry": False, "others": [], "retry": ["나"], "results": [
        {"client": "가", "result": "분석 시작 확인", "detail": "3%"}, {"client": "나", "result": "확인 필요"}]}
    assert soha_now.log(fake, out)["logged"] is True and len(fake.sent) == 1
    fields = soha_now.log_fields(out, dt.datetime(2026, 12, 31, 0, 5, tzinfo=soha_now.KST))
    assert fields["결과"]["select"]["name"] == "확인 필요" and fields["새로 누름"]["number"] == 1
    failed = soha_now.log_fields({"day": "1일", "stopped": "로그인 실패"}, dt.datetime(2027, 1, 1, 0, 5, tzinfo=soha_now.KST))
    assert failed["결과"]["select"]["name"] == "실패" and "로그인" in failed["상세"]["rich_text"][0]["text"]["content"]


def test_every_percentage_keeps_one_decimal(full_work, tmp_path, monkeypatch):
    """딱 떨어지는 비율도 5.0%, 28.0% 처럼 소수 첫째 자리까지 적습니다(표·그래프·문안 모두)."""
    data = full_work["data"]
    rivals = tables.parse("competitors", data["competitors"])
    rivals[1][1], rivals[1][2] = "5", "2"
    data["competitors"] = tables.serialize(rivals)
    assert model.build(data)["report"]["competitors"][1][1:] == ["5.0%", "2.0%"]

    assert tables.percent_text("추천 유형 질문의 노출률도 28%로 올랐고, 점유율은 12.6%입니다.") == \
        "추천 유형 질문의 노출률도 28.0%로 올랐고, 점유율은 12.6%입니다."
    assert tables.percent_text("3%p 올라 100%가 되었고, 25~50% 구간은 1,234건(0%)입니다.") == \
        "3.0%p 올라 100.0%가 되었고, 25.0~50.0% 구간은 1,234건(0.0%)입니다."
    assert tables.percent_text("11월 30일 기준 20건, 2.0%") == "11월 30일 기준 20건, 2.0%"

    monkeypatch.chdir(tmp_path)
    prose = workspace.convert("prose", {"achievement": "노출률이 28%로 올랐습니다.", "improvement": "", "next": "",
                                        "plans": [["제목", "노출률 30% 달성", "노출률 30%"]]}, "쉬즈메디병원", "2026-11")
    assert prose["data"]["achievement"] == "노출률이 28.0%로 올랐습니다."
    assert tables.parse("plans", prose["data"]["plans"]) == [["제목", "노출률 30.0% 달성", "노출률 30.0%"]]


# ── 고객사가 정한 질문 유형 ─────────────────────────────────────────
def test_fixed_question_types_replace_soha_categories_and_split_the_two_rates():
    before, after = analysis("2026-10-31", cited=60, mentioned=20), analysis("2026-11-30", cited=94, mentioned=40)
    texts = [prompt["text"] for prompt in after["prompts"]]
    custom = {"question_types": {"from": "2026-11", "types": {"정보형": texts[:40], "추천형": [" ".join(texts[40]) + " ", *texts[41:63]]}}}
    result = sohamath.compute(before, after, period="2026-11", domain="shesmedi.co.kr", custom=custom)
    rows = tables.parse("typeRates", result.data["typeRates"])
    assert [row[0] for row in rows if row[1] == tables.ALL_CHANNELS] == ["정보형", "추천형", tables.UNTYPED]
    whole = {row[0]: row for row in rows if row[1] == tables.ALL_CHANNELS}
    # 앞에서부터 94개 답변이 인용, 40개가 언급입니다. 정보형은 질문 40개 × 채널 8개 = 답변 320개.
    assert whole["정보형"][2:] == ["40", "320", "94", "29.4", "18.8", "40", "12.5", "6.3"]
    assert whole["추천형"][2:6] == ["23", "184", "0", "0"]  # 띄어쓰기만 다른 질문은 같은 질문으로 봅니다
    assert whole[tables.UNTYPED][2] == "1" and any("분류되지 않아" in note for note in result.warnings)
    assert [row[1] for row in rows[:4]] == [tables.ALL_CHANNELS, "ChatGPT", "Claude", "Perplexity"]
    assert {row[1] for row in tables.parse("prompts", result.data["prompts"])} == {"정보형", "추천형", tables.UNTYPED}
    report = model.build({"client": "법무법인 가나", "period": "2026-11", **result.data})["report"]
    assert [(kind, questions, len(cells)) for kind, questions, cells in report["typeRates"]] == [("정보형", 40, 9), ("추천형", 23, 9), (tables.UNTYPED, 1, 9)]

    # 설정이 없거나 시작 월 전이면 기본 양식 그대로입니다.
    plain = sohamath.compute(before, after, period="2026-11", domain="shesmedi.co.kr")
    assert "typeRates" not in plain.data
    custom["question_types"]["from"] = "2026-12"
    assert "typeRates" not in sohamath.compute(before, after, period="2026-11", domain="shesmedi.co.kr", custom=custom).data


def test_unreadable_sources_leave_the_citation_side_empty_in_type_rates():
    after = analysis("2026-11-30", cited=10, mentioned=5)
    after["prompts"][0]["answers"][0]["own_citations"] = None
    after.pop("summary", None)
    custom = {"question_types": {"types": {"정보형": [prompt["text"] for prompt in after["prompts"]]}}}
    pairs = sohamath._dedupe(after)
    sohamath._retype(after, custom["question_types"])
    rows = sohamath.type_rates([], pairs, ["정보형"])
    assert rows[0][4:7] == ["", "", ""] and rows[0][7] == "5"


def test_tracking_marks_added_by_ai_services_are_dropped_from_cited_links():
    assert workspace._plain_link("https://daese.co.kr/?utm_source=chatgpt.com") == "https://daese.co.kr/"
    assert workspace._plain_link("https://a.kr/post?id=3&utm_source=chatgpt.com&UTM_medium=x") == "https://a.kr/post?id=3"
    assert workspace._plain_link("https://a.kr/글/?p=12") == "https://a.kr/글/?p=12"
    assert workspace._plain_link("") == ""


# ── 답변 원자료 파일 ───────────────────────────────────────────────
def test_answer_file_is_made_only_for_configured_clients_and_uses_their_types(tmp_path, monkeypatch):
    import csv

    settings = {"법무법인 가나": {"answer_file": True, "question_types": {"types": {"정보형": ["질문 둘"], "추천형": ["질문  하나"]}}}}
    monkeypatch.setattr(workspace, "profiles", lambda: settings)
    home = tmp_path
    (home / "soha-csv").mkdir()
    head = ["분석 날짜", "프롬프트 ID", "프롬프트 내용", "카테고리", "분석 모델", "인용 여부", "언급 여부", "인용 및 언급 여부",
            "언급 순위", "응답 텍스트", "인용 출처", "출처 수", "마지막 분석 시각"]
    with (home / "soha-csv" / "2026-12-31.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(head)
        writer.writerow(["2026-12-31", "id-1", "질문 하나", "추천", "Gemini", "true", "false", "false", "", "답변, 쉼표와\n줄바꿈", "https://a.kr/1 | https://b.kr/2", "2", "x"])
        writer.writerow(["2026-12-31", "id-1", "질문 하나", "추천", "ChatGPT", "false", "true", "false", "1", "답변", "", "0", "x"])
        writer.writerow(["2026-12-31", "id-2", "질문 둘", "개념", "Gemini", "false", "false", "false", "", "답변", "", "0", "x"])
        writer.writerow(["2026-12-31", "id-3", "새 질문", "개념", "Gemini", "false", "false", "false", "", "답변", "", "0", "x"])
    work = {"data": {"client": "법무법인 가나", "period": "2026-12", "sohaSource": "2026-11-30\t2026-12-31\tsite\tgana.kr\t\t"}}
    path = workspace.answer_file(work, home)
    assert path.name == "26.12 법무법인 가나 답변 원자료.csv"
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert tuple(rows[0]) == workspace.ANSWER_HEAD and "프롬프트 ID" not in rows[0]
    assert [(row[1], row[2], row[3]) for row in rows[1:]] == [
        ("정보형", "질문 둘", "Gemini"), ("추천형", "질문 하나", "ChatGPT"), ("추천형", "질문 하나", "Gemini"), (tables.UNTYPED, "새 질문", "Gemini")]
    assert rows[3][4:9] == ["O", "X", "", "답변, 쉼표와\n줄바꿈", "https://a.kr/1\nhttps://b.kr/2"]

    settings["법무법인 가나"].pop("answer_file")
    assert workspace.answer_file(work, home) is None  # 설정이 없는 고객사는 만들지 않습니다
    settings["법무법인 가나"]["answer_file"] = True
    work["data"]["sohaSource"] = "2026-11-30\t2026-12-30\tsite\tgana.kr\t\t"
    assert workspace.answer_file(work, home) is None  # 기준 분석의 내보내기가 없으면 만들지 않습니다


def test_missing_answer_export_is_left_for_review_only_when_the_client_wants_the_file(monkeypatch):
    raw = {"expected_domain": "shesmedi.co.kr", "previous": None, "current": analysis("2026-11-30", cited=94),
           "answers_error": "내려받지 못했습니다."}
    monkeypatch.setattr(workspace, "profiles", lambda: {})
    assert not any("답변 원자료" in note for note in workspace.convert("soha", raw, "쉬즈메디병원", "2026-11")["warnings"])
    monkeypatch.setattr(workspace, "profiles", lambda: {"쉬즈메디병원": {"answer_file": True}})
    assert any("답변 원자료" in note for note in workspace.convert("soha", raw, "쉬즈메디병원", "2026-11")["warnings"])
