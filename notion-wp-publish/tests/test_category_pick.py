"""홈페이지 메뉴 이름 ↔ 워드프레스 분류 이름 맞추기."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notionwp.category_pick import guess, names_match, normalize, same_name

TERMS = ["군형사·군징계", "기업회생·파산", "상속·가사", "이혼상간자", "징계소청", "형사·성범죄"]


def test_normalize_drops_spacing_and_dots():
    assert normalize("기업회생 · 파산") == normalize("기업회생파산")


def test_board_names_match_with_a_suffix():
    assert names_match("법률백과", "법률 백과사전")
    assert names_match("용어사전", "glossary") is False
    assert names_match("블로그", "글") is False  # 한 글자는 보지 않습니다


def test_same_name_ignores_spacing_only():
    assert same_name("기업회생 파산", TERMS) == "기업회생·파산"
    assert same_name("법률백과", TERMS) is None


def test_guess_by_topic():
    assert guess(TERMS, "법인회생 관리인 선임 절차 — 기업회생") == "기업회생·파산"
    assert guess(TERMS, "상속포기와 한정승인 차이") == "상속·가사"
    assert guess(TERMS, "변호사 사무실 위치") is None


def test_guess_with_a_single_term_is_that_term():
    assert guess(["블로그"], "아무 내용") == "블로그"


def test_guess_refuses_a_tie():
    assert guess(["피부 관리", "모발 관리"], "관리 방법") is None
