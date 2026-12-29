"""성과·운영계획 양식: 사실표 계산, 본문·목표 표, 화면에 나가는 값."""

import copy
import csv
import json

from monthlyreport import brief_math, model, render, tables, validate, workspace

HEAD = ["분석 날짜", "프롬프트 ID", "프롬프트 내용", "카테고리", "분석 모델", "인용 여부", "언급 여부", "인용 및 언급 여부",
        "언급 순위", "응답 텍스트", "인용 출처", "출처 수", "마지막 분석 시각"]


def export(path, day, rows):
    """rows: (질문 ID, 유형, 채널, 인용, 언급, 순위, 출처들)"""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEAD)
        for pid, kind, channel, cited, mentioned, rank, urls in rows:
            writer.writerow([day, pid, f"질문 {pid}", kind, channel, str(cited).lower(), str(mentioned).lower(),
                             str(cited and mentioned).lower(), rank, "답변", " | ".join(urls), len(urls), ""])
    return path


def two_runs(tmp_path):
    own = "https://www.shesmedi.co.kr/blog/a/"
    before = export(tmp_path / "before.csv", "2026-10-31", [
        ("a", "추천", "Perplexity", True, True, "1", [own]), ("a", "추천", "Gemini", False, False, "", []),
        ("b", "개념", "Perplexity", True, False, "", [own]), ("b", "개념", "Gemini", False, False, "", ["https://x.kr/1"]),
        ("c", "개념", "Perplexity", False, False, "", []), ("c", "개념", "Gemini", False, False, "", []),
    ])
    after = export(tmp_path / "after.csv", "2026-11-30", [
        ("a", "추천", "Perplexity", True, False, "", [own]), ("a", "추천", "Gemini", False, False, "", []),
        ("b", "개념", "Perplexity", True, True, "2", [own]), ("b", "개념", "Gemini", True, True, "1", [own, "https://x.kr/1"]),
        ("c", "개념", "Perplexity", False, False, "", []), ("c", "개념", "Gemini", False, False, "", []),
    ])
    return brief_math.load(before), brief_math.load(after)


def test_facts_come_from_single_answers(tmp_path):
    previous, current = two_runs(tmp_path)
    data = {"client": "쉬즈메디병원", "period": "2026-11",
            "published": "롱폼\t글 하나\thttps://shesmedi.co.kr/blog/a\t2위\n숏폼\t글 둘\thttps://www.shesmedi.co.kr/blog/b/",
            "competitors": "쉬즈메디병원\t1.0\t2.5\n가병원\t3.0\t4.0\n나병원\t0.5\t3.0"}
    found = brief_math.facts(previous, current, data)
    assert found["current"]["mentioned"] == 2 and found["current"]["cited"] == 3 and found["current"]["both"] == 2
    assert found["current"]["first"] == 1 and found["previous"]["first"] == 1
    assert found["current"]["covered"] == 2 and found["current"]["single"] == 1
    # 이름이 불린 질문이 추천에서 개념 질문으로 옮겨 갔습니다
    assert found["mention_questions"]["previous"] == {"all": 1, "recommend": 1, "other": 0}
    assert found["mention_questions"]["current"] == {"all": 1, "recommend": 0, "other": 1}
    assert found["mention_other"][0]["new"] and found["mention_other"][0]["cited_before"]
    perplexity = next(move for move in found["mention_moves"] if move["channel"] == "Perplexity")
    assert perplexity["dropped"][0]["still_cited"] and perplexity["dropped"][0]["rank"] == 1
    # 발행 글 주소는 www·끝 빗금이 달라도 같은 글로 셉니다
    assert [(post["title"], post["answers"]) for post in found["posts"]] == [("글 하나", 3), ("글 둘", 0)]
    group = found["groups"][0]["current"]
    assert group["rank"] == 3 and group["above"] == {"name": "나병원", "rate": 3.0, "gap": 0.5} and group["top"]["gap"] == 1.5
    text = brief_math.sheet(found, data)
    assert "자사 인용 답변 중 이름도 함께 불린 답변: 1건(50.0%) → 2건(66.7%, 인용 3건 중)" in text
    assert "출처를 제시한 답변 중 자사 인용" in text


def test_confirmed_mixup_is_not_counted_as_a_mention(tmp_path):
    path = export(tmp_path / "run.csv", "2026-11-01", [("a", "추천", "Gemini", False, True, "1", [])])
    assert brief_math.load(path)[0]["mentioned"]
    skipped = brief_math.load(path, [{"date": "2026-11-01", "channel": "Gemini", "question": "질문 a"}])
    assert not skipped[0]["mentioned"] and skipped[0]["rank"] is None


def test_goal_is_judged_only_when_it_is_one_plain_condition():
    assert brief_math.judge("3.0% 이상", "2.9% (848건 중 25건)") == "근접"
    assert brief_math.judge("40.0% 이상", "32.9%") == "미달"
    assert brief_math.judge("7위 이내", "7위 (출처 도메인 1,520개 중)") == "달성"
    assert brief_math.judge("3위 이내", "4위") == "미달"
    assert brief_math.judge("2위 유지, 1위와 격차 3.0%p 이내", "3위") == ""
    rows = brief_math.goal_rows([["커버리지", "90.0% 이상", "90.6%"], ["순위", "", "4위", "", "3위 이내"], ["직접 적음", "5% 이상", "1%", "보류"]])
    assert [row[3] for row in rows] == ["달성", "", "보류"]


BODY = {
    "summary": "병원명 언급이 늘었습니다.\n다음 달에는 인용을 언급으로 잇습니다.",
    "results": [["클릭이 3,144회로 늘었습니다", "전월 2,169회에서 늘었습니다.\n- 첫째\n- 둘째"]],
    "gaps": [["인용률이 낮습니다", "본문"]], "work": [["롱폼을 발행했습니다", "본문"]], "next": [["첫 문단을 고칩니다", "본문"]],
    "requests": "- 변경 사항을 알려 주세요.",
    "goals": [["우리 사이트 인용률", "20% 이상", "18.4%", "", "19.0% 이상"]],
}


def brief_work(full_work, body=BODY):
    work = copy.deepcopy(full_work)
    source = workspace.convert("brief", copy.deepcopy(body), "쉬즈메디병원", "2026-11")
    work["data"].update(source["data"])
    return work, source


def test_brief_source_switches_the_form_and_keeps_the_numbers_checked(full_work):
    work, source = brief_work(full_work)
    assert work["data"]["mode"] == tables.BRIEF and any("제안값" in note for note in source["warnings"])
    assert tables.parse("goals", work["data"]["goals"])[0][3] == "미달"
    result = validate.validate(work)
    assert not result.fails and not any("확인되지 않는 숫자" in item or "문구가 비어" in item for item in result.reviews)
    report = model.build(work["data"])["report"]
    assert report["summary"] == [] and report["plans"] == []
    assert [key for key, _, _ in report["brief"]["sections"]] == ["results", "gaps", "work", "next"]
    assert report["brief"]["sections"][3][1] == "12월 운영 방향과 제안"

    wrong = copy.deepcopy(BODY)
    wrong["gaps"] = [["인용이 77,777건입니다", "담당자가 확인했습니다."]]
    result = validate.validate(brief_work(full_work, wrong)[0])
    assert any("77,777" in item for item in result.reviews) and any("담당자" in item for item in result.reviews)


def test_brief_client_file_has_the_text_but_not_the_fact_sheet(full_work):
    body = dict(BODY, facts="# 사실표\n- 내부 계산 99,123건")
    work, _ = brief_work(full_work, body)
    html = render.client_html(work)
    assert "클릭이 3,144회로 늘었습니다" in html and "19.0% 이상" in html
    assert "사실표" not in html and "99,123" not in html and "briefFacts" not in html
    # 사실표의 숫자는 본문에 써도 됩니다
    assert 99123.0 in validate.known_numbers(work["data"])
    back = render.extract_work(render.studio_html(work))
    assert back["data"]["brief"] == work["data"]["brief"]


def test_edited_body_survives_regeneration_unless_forced(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "WORK", tmp_path)
    monkeypatch.setattr(workspace, "profiles", lambda: {})
    save = lambda name, source: workspace.save_source("쉬즈메디병원", "2026-11", name, source)  # noqa: E731
    title = lambda work: tables.brief(work["data"]["brief"])["sections"]["gaps"][0][0]  # noqa: E731
    save("notion", {"data": {"published": "롱폼\t글\thttps://www.shesmedi.co.kr/blog/a/"}})
    save("brief", workspace.convert("brief", copy.deepcopy(BODY), "쉬즈메디병원", "2026-11"))
    work, home = workspace.assemble("쉬즈메디병원", "2026-11")
    assert work["data"]["mode"] == tables.BRIEF and work["draft"]["brief"] == work["data"]["brief"]

    edited = json.loads(work["data"]["brief"])
    edited["sections"]["gaps"][0][0] = "사람이 고친 소제목"
    work["data"]["brief"] = json.dumps(edited)  # 편집 화면은 다른 표기(JSON.stringify)로 적습니다
    (home / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    again, _ = workspace.assemble("쉬즈메디병원", "2026-11")
    assert title(again) == "사람이 고친 소제목"

    # 표기만 달라진 것은 고친 것으로 보지 않습니다. 고쳐 달라고 한 칸은 새 문안으로 바뀝니다.
    new = dict(copy.deepcopy(BODY), gaps=[["새 소제목", "본문"]])
    work["data"]["brief"] = json.dumps(json.loads(work["draft"]["brief"]))
    (home / "work.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    save("brief", workspace.convert("brief", new, "쉬즈메디병원", "2026-11"))
    assert title(workspace.assemble("쉬즈메디병원", "2026-11")[0]) == "새 소제목"
    (home / "work.json").write_text(json.dumps(again, ensure_ascii=False), encoding="utf-8")
    save("brief", workspace.convert("brief", dict(new, force=["brief"]), "쉬즈메디병원", "2026-11"))
    assert title(workspace.assemble("쉬즈메디병원", "2026-11")[0]) == "새 소제목"


def test_regular_reports_do_not_carry_brief_fields(full_work):
    report = model.build(full_work["data"])["report"]
    assert report["brief"] is None and report["summary"]


def test_gap_is_the_count_difference_over_all_answers(tmp_path):
    """반올림한 언급률끼리 빼면 3.4%p 가 되는 경우에도, 언급 건수 차이(28건)를 전체 답변(848건)으로 나눈 3.3%p 를 씁니다."""
    data = {"competitors": "참포도\t2.6\t2.9\n우리들\t5.8\t6.3",
            "brandTable": "우리들\t기존\t49\t53\t6.3\t29\t33\t8\t26\t27\t106\n참포도\t자사\t22\t25\t2.9\t231\t236\t7\t95\t93\t106"}
    group = brief_math._groups(data, (848, 848))[0]
    assert group["current"]["top"]["gap"] == 3.3 and group["previous"]["top"]["gap"] == 3.2
    assert [item["name"] for item in group["cited"]] == ["참포도", "우리들"]
    assert brief_math._groups({"competitors": data["competitors"]})[0]["current"]["top"]["gap"] == 3.4  # 건수를 모를 때만


def test_near_is_only_for_ratio_targets_and_new_rows_are_marked():
    assert brief_math.judge("3.0% 이상", "2.9% (25/848)") == "근접"
    assert brief_math.judge("1위와 3.0%p 이내", "1위와 3.3%p · 2위와 1.3%p (보정 후)") == "미달"
    assert brief_math.judge("2위와 1.0%p 이내", "3위 (2위와 0.9%p)") == "달성"
    assert brief_math.judge("7위 이내", "7위 (1,520개 도메인 중)") == "달성"
    assert brief_math.judge("2위 유지", "3위") == "미달"
    rows = brief_math.goal_rows([["브랜드 점유율 · AEO 노출", brief_math.NO_TARGET, "9.6% (25/261)", "", "10.0% 이상"]])
    assert rows[0][3] == "신규"


def test_brand_table_counts_cited_answers_by_registered_domain():
    from monthlyreport import sohamath

    def run(day, said):
        answers = [{"channel": "Gemini", "answered": True, "mentioned": "우리" in said, "own_citations": ["https://own.kr/a"],
                    "brands": said, "domains": ["own.kr", "rival.kr"]},
                   {"channel": "Claude", "answered": True, "mentioned": False, "own_citations": [], "brands": ["경쟁"],
                    "domains": ["rival.kr", "rival.com"]}]
        return {"date": day, "competitors": [{"name": "우리", "visibility": 50.0, "own": True, "count": int("우리" in said)},
                                             {"name": "경쟁", "visibility": 100.0, "count": 2}],
                "prompts": [{"id": "p", "text": "질문", "category": "추천", "answers": answers}]}

    rows = sohamath.brand_table(run("2026-10-31", ["경쟁"]), run("2026-11-30", ["우리", "경쟁"]),
                                {"우리": ["own.kr"], "경쟁": ["rival.kr", "rival.com"]}, [])
    table = {row[0]: row for row in rows}
    assert table["경쟁"][5:8] == ["2", "2", "2"]  # 한 답변에서 두 도메인을 인용해도 답변 수는 1건씩
    assert table["우리"][1] == "자사" and table["우리"][6] == "1"


def test_brief_client_file_drops_hidden_data_and_plans(full_work):
    work = copy.deepcopy(full_work)
    body = {"summary": "요약입니다.", "sections": {"results": [["소제목", "본문"]], "notes": [["보충 제목", "보충 본문"], ["", ""]]},
            "goalsNote": "평가 기준입니다.", "publishedNote": "순위 확인 안내입니다.",
            "goals": [["브랜드 언급률", "목표 없음", "", "신규", ""]]}
    source = workspace.convert("brief", body, work["data"]["client"], work["data"]["period"])
    work["data"].update(source["data"])
    work["data"]["hiddenBoxes"] = "ga\t홈페이지 유입 분석"
    html = render.client_html(work)
    report = json.loads(next(line for line in html.splitlines() if line.startswith("const report = "))[15:-1])
    assert report["analytics"] is None and report["plans"] == [] and report["search"]
    assert report["brief"]["notes"] == [["보충 제목", "보충 본문"]] and report["brief"]["goalsNote"] == "평가 기준입니다."
    assert render.goals_of(html) == [["브랜드 언급률", "목표 없음", "", "신규", ""]]
    assert render.goals_of(render.studio_html(work)) == [["브랜드 언급률", "목표 없음", "", "신규", ""]]


def test_client_defaults_apply_only_from_the_first_brief_month():
    assert workspace.brief_settings("참포도나무병원", "2026-10") is None
    settings = workspace.brief_settings("참포도나무병원", "2026-12")
    assert settings["hidden"] == [["ga", "홈페이지 유입 분석"]] and len(settings["targets"]["2026-12"]) == 10
    assert workspace.brief_settings("쉬즈메디병원", "2026-12") is None
    assert workspace._brand_domains({"가": ["a.kr"]}, {"brand_domains": {"가": ["a.kr", "b.kr/"], "나": ["c.kr"]}}) == \
        {"가": ["a.kr", "b.kr"], "나": ["c.kr"]}
