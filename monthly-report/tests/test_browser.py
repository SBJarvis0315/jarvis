"""T09·T11 — 실제 브라우저(네트워크 차단)로 고객용 HTML 과 편집본을 엽니다."""

import copy
import shutil
import subprocess
from pathlib import Path

import pytest

from monthlyreport import render, tables, validate

NODE = shutil.which("node")


def _has_playwright() -> bool:
    if not NODE:
        return False
    return subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _has_playwright(), reason="node 와 playwright 가 필요합니다")
def test_reports_in_a_real_browser(full_work, setup_work, tmp_path):
    # 콘텐츠 발행 전(세팅 월) 양식
    (tmp_path / "setup.html").write_text(render.client_html(setup_work), encoding="utf-8")
    (tmp_path / "setup-studio.html").write_text(render.studio_html(setup_work), encoding="utf-8")
    # 네이버를 발행하는 고객사: 발행 글이 있고, 다음 달 네이버는 기획 전이라 고정 건수와 안내 문구만 있습니다.
    full_work["data"]["published"] += "\n네이버\t네이버 글\thttps://blog.naver.com/example/1\t블로그탭 3위"
    full_work["data"]["upcomingPlan"] = f"롱폼\t8\t나머지 7건은 {tables.UNPLANNED_NOTE}\n네이버\t4\t{tables.NAVER_UNPLANNED_NOTE}"
    # 딱 떨어지는 비율(경쟁 병원 5%)도 화면에는 5.0% 로 나와야 합니다.
    rivals = tables.parse("competitors", full_work["data"]["competitors"])
    rivals[1][1] = "5"
    full_work["data"]["competitors"] = tables.serialize(rivals)
    assert validate.validate(full_work).status != "FAIL"
    (tmp_path / "full.html").write_text(render.client_html(full_work), encoding="utf-8")
    (tmp_path / "studio.html").write_text(render.studio_html(full_work), encoding="utf-8")

    # 인용 캡처가 없는 리포트(언급만) — AI 웹 답변 안내에 출처 칩 설명이 붙지 않습니다.
    nocite = copy.deepcopy(full_work)
    nocite["data"]["web"] = tables.serialize([[*row[:5], ""] for row in tables.parse("web", nocite["data"]["web"])])
    (tmp_path / "nocite.html").write_text(render.client_html(nocite), encoding="utf-8")

    one = copy.deepcopy(full_work)
    one["data"]["soha"] = one["data"]["soha"].split("\n")[0]
    one["data"]["web"] = ""
    (tmp_path / "one.html").write_text(render.client_html(one), encoding="utf-8")

    bare = {"version": 1, "assets": {}, "data": {
        "client": "법무법인 대세", "period": "2026-12",
        "achievement": "12월에 칼럼 2건을 발행했습니다.", "improvement": "검색 유입은 아직 측정하지 않습니다.",
        "next": "1월 발행 일정을 확정하겠습니다.", "plans": "발행 일정 확정\t1월 글의 주제를 정합니다.\t발행 건수",
        "published": tables.serialize([["롱폼", "상속 포기 절차", "https://example.kr/a/"],
                                       ["숏폼", "유류분이란?", "https://example.kr/b/"]]),
    }}
    (tmp_path / "bare.html").write_text(render.client_html(bare), encoding="utf-8")

    # 경쟁 비교를 그룹으로 나눠 보는 고객사(설정이 있는 고객사만): 그룹별 점유율·순위 카드와 그룹별 그래프
    grouped = copy.deepcopy(full_work)
    rows = []
    for row in tables.parse("metrics", grouped["data"]["metrics"]):
        if row[0] in ("브랜드 점유율", "브랜드 순위"):
            rows += [[f"{row[0]} · {name}", *row[1:]] for name in ("모니터링 그룹", "AEO 노출 그룹")]
        else:
            rows.append(row)
    grouped["data"]["metrics"] = tables.serialize(rows)
    names = [row[0] for row in tables.parse("competitors", grouped["data"]["competitors"])]
    grouped["data"]["competitorGroups"] = tables.serialize([["모니터링 그룹", "|".join(names)], ["AEO 노출 그룹", names[0]]])
    grouped["data"]["competitorNote"] = "두 그룹은 분모가 달라 점유율을 서로 비교하지 않습니다."
    assert validate.validate(grouped).status != "FAIL"
    (tmp_path / "grouped.html").write_text(render.client_html(grouped), encoding="utf-8")
    (tmp_path / "grouped-studio.html").write_text(render.studio_html(grouped), encoding="utf-8")

    run = subprocess.run([NODE, str(Path(__file__).with_name("browser_check.js")), str(tmp_path)],
                         capture_output=True, text=True, timeout=180)
    assert run.returncode == 0, run.stdout + run.stderr

    # 발행 전 양식: 기획 매니저가 고친 줄과 새로 넣은 카드가 초안에 남습니다.
    edited = tables.setup_cards(render.load_work(tmp_path / "setup-corrected-studio.html")["data"]["setupWork"])
    assert edited[1]["items"] == ["핵심 페이지 5개를 진단하였습니다.", "가이드를 전달하였습니다."]
    assert edited[1]["state"] == "완료"
    assert edited[-1]["title"] == "킥오프 미팅" and edited[-1]["items"] == ["킥오프 미팅을 진행하였습니다."]

    # 고친 편집본을 다시 올리면 사람이 고친 수치와 기록이 남습니다.
    work = render.load_work(tmp_path / "corrected-studio.html")
    assert work["overrides"] == [{"field": "metrics", "label": tables.CITATION_KPI, "column": 2, "from": "18.4", "to": "19.1"}]
    row = next(cells for cells in tables.parse("metrics", work["data"]["metrics"]) if cells[0] == tables.CITATION_KPI)
    assert row[2] == "19.1"
    # 사람이 넣은 캡처와 특이사항도 편집본에 남고, 검사를 통과하는 형식입니다.
    assert work["manualWeb"] is True and work["data"]["remarks"]
    # 발행 예정에서 고친 건수·글 목록·안내 문구도 남습니다.
    assert work["manualUpcoming"] is True
    plan = {row[0]: row for row in tables.parse("upcomingPlan", work["data"]["upcomingPlan"])}
    assert plan["네이버"][1] == "6" and plan["숏폼"][2] == "주제는 곧 공유드립니다."
    assert ["네이버", "네이버 새 글"] in tables.parse("upcoming", work["data"]["upcoming"])
    manual = [cells for cells in tables.parse("web", work["data"]["web"]) if cells[3].startswith("manual-web-")]
    assert len(manual) == 1 and manual[0][0] == "ChatGPT" and manual[0][3] in work["assets"]
    assert not validate.validate(work).fails


@pytest.mark.skipif(not _has_playwright(), reason="node 와 playwright 가 필요합니다")
def test_web_answer_badges_follow_what_the_capture_shows():
    """출처 칩에만 적힌 병원 이름은 언급이 아니고, 인용은 주소가 자사 도메인으로 확인될 때만입니다."""
    run = subprocess.run([NODE, str(Path(__file__).with_name("web_judge_check.js"))],
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
