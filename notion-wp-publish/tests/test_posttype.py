# -*- coding: utf-8 -*-
"""플래너 '게시판' → 워드프레스 글 종류.

개발사가 '용어사전' 같은 별도 글 종류를 만들어 둔 사이트가 있습니다
(비컴성형외과 glossary). 메뉴는 일반 카테고리와 똑같이 생겼지만 속이 달라,
일반 글로 올리면 그 섹션에 들어가지 않습니다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notionwp.posttype import DEFAULT, PostTypeError, Target, load, path_for, target_for
from notionwp.publish import Publisher
from notionwp.wordpress import WordPressError


def write(tmp_path, boards) -> None:
    path_for("어떤의원", tmp_path).write_text(
        json.dumps({"client": "어떤의원", "boards": boards}, ensure_ascii=False),
        encoding="utf-8",
    )


def test_no_file_means_ordinary_posts(tmp_path):
    assert load("어떤의원", tmp_path) is None
    assert target_for(None, "무엇이든").posts_path == "/wp/v2/posts"


def test_a_mapped_board_goes_to_its_own_post_type(tmp_path):
    write(tmp_path, {"용어사전": {"rest_base": "glossary",
                                  "taxonomy_rest_base": "glossary_cat"}})
    target = target_for(load("어떤의원", tmp_path), "용어사전")

    assert target.posts_path == "/wp/v2/glossary"
    assert target.taxonomy_path == "/wp/v2/glossary_cat"
    # 분류를 담는 필드 이름도 달라집니다. categories 로 보내면 조용히 무시됩니다.
    assert target.taxonomy_field == "glossary_cat"


def test_an_unmapped_board_still_goes_to_ordinary_posts(tmp_path):
    write(tmp_path, {"용어사전": {"rest_base": "glossary"}})
    routing = load("어떤의원", tmp_path)

    for board in ("블로그", "", "없는 게시판"):
        assert target_for(routing, board) == DEFAULT, board


def test_a_mapping_without_rest_base_is_reported(tmp_path):
    write(tmp_path, {"용어사전": {"taxonomy_rest_base": "glossary_cat"}})
    with pytest.raises(PostTypeError, match="rest_base"):
        load("어떤의원", tmp_path)


def test_the_real_becomeps_file_routes_the_glossary():
    """저장소에 확정해 둔 대응표가 의도대로인지 함께 지킵니다."""
    routing = load("비컴성형외과")
    assert routing is not None

    glossary = target_for(routing, "용어사전")
    assert (glossary.rest_base, glossary.taxonomy_rest_base) == ("glossary", "glossary_cat")
    # 용어사전 외의 게시판은 건드리지 않습니다.
    assert target_for(routing, "블로그") == DEFAULT


def test_the_real_shesmedi_file_routes_the_encyclopedia():
    """쉬즈메디도 같은 구조입니다 — '백과사전'(encyclopedia)이 따로 있습니다.

    분류 이름('검사·수치 용어' 등)이 일반 카테고리 목록에 없어, 대응표가
    없으면 발행이 분류 단계에서 막힙니다. 실제로 5건이 그렇게 막혔습니다.
    """
    routing = load("쉬즈메디병원")
    assert routing is not None

    encyclopedia = target_for(routing, "백과사전")
    assert (encyclopedia.rest_base, encyclopedia.taxonomy_rest_base) == (
        "encyclopedia",
        "encyclopedia_cat",
    )
    assert encyclopedia.taxonomy_field == "encyclopedia_cat"

    # 백과사전이 아닌 게시판은 지금까지처럼 일반 글로 갑니다.
    for board in ("임신·출산", "난임·시험관", "여성질환", "줄기세포"):
        assert target_for(routing, board) == DEFAULT, board


# --------------------------------------- 대응표가 없을 때 스스로 찾아가는 경로 (_route)


class _FakeWP:
    """resolve_category 는 그 글 종류의 분류만 알고, 나머지는 탐색으로 찾습니다."""

    def __init__(self, known: dict[str, int], elsewhere=None, terms=None, boards=None):
        self.known = known
        self.elsewhere = elsewhere
        self.terms = terms if terms is not None else dict(known)
        self.boards = boards or {}
        self.asked = 0

    def resolve_category(self, name, *, target):
        found = self.known.get(name)
        if found is None:
            raise WordPressError(f"'{name}' 분류가 없습니다")
        return found

    def find_target_for_category(self, name):
        self.asked += 1
        return self.elsewhere

    def list_categories(self, *, target):
        return dict(self.terms)

    def find_target_for_board(self, board):
        return self.boards.get(board)


def _publisher(wp, routing=None):
    pub = Publisher.__new__(Publisher)
    pub.wp = wp
    pub.routing = routing
    return pub


def _route(wp, target, name, **kw):
    return _publisher(wp)._route(target, name, **kw)


ENCYCLOPEDIA = Target(
    rest_base="encyclopedia",
    taxonomy_rest_base="encyclopedia_cat",
    taxonomy_field="encyclopedia_cat",
    label="법률 백과사전",
)

DAESE_TERMS = {
    "군형사·군징계": 5, "기업회생·파산": 3, "상속·가사": 6,
    "이혼상간자": 7, "징계소청": 8, "형사·성범죄": 9,
}


def test_an_ordinary_category_never_triggers_a_search():
    wp = _FakeWP({"여성질환": 11})
    route = _route(wp, DEFAULT, "여성질환")

    assert (route.target, route.category_ids, route.warning) == (DEFAULT, [11], "")
    assert wp.asked == 0


def test_a_category_only_in_a_custom_post_type_reroutes_the_article():
    """비컴·쉬즈메디에서 발행을 막았던 바로 그 경우입니다."""
    encyclopedia = Target(
        rest_base="encyclopedia",
        taxonomy_rest_base="encyclopedia_cat",
        taxonomy_field="encyclopedia_cat",
        label="산부인과 백과사전",
    )
    wp = _FakeWP({}, elsewhere=(encyclopedia, 17))

    route = _route(wp, DEFAULT, "검사·수치 용어")

    assert route.target is encyclopedia
    assert route.category_ids == [17]
    # 조용히 다른 데로 보내면 안 됩니다. 로그에 남을 문구가 함께 나와야 합니다.
    assert "백과사전" in route.warning


# ------------------------- 게시판·카테고리 = 홈페이지에 보이는 메뉴 이름


def test_a_menu_name_category_is_resolved_by_topic_inside_the_board():
    """대세: 게시판 '법률백과', 카테고리 '법률백과'(메뉴 이름). 분류는 주제로 고릅니다."""
    wp = _FakeWP({}, terms=DAESE_TERMS)

    route = _route(wp, ENCYCLOPEDIA, "법률백과", context="기업회생 관리인이란 무엇인가 법인회생")

    assert route.target is ENCYCLOPEDIA
    assert route.category_ids == [3]
    assert route.picked == "기업회생·파산"
    assert "기업회생·파산" in route.choices
    assert wp.asked == 0  # 게시판이 정해졌으면 다른 글 종류를 뒤지지 않습니다


def test_the_choice_written_in_plan_json_wins():
    wp = _FakeWP({}, terms=DAESE_TERMS)
    route = _route(wp, ENCYCLOPEDIA, "법률백과", chosen="상속·가사", context="기업회생")
    assert route.category_ids == [6]
    assert route.warning == ""


def test_a_choice_that_does_not_exist_is_not_trusted():
    wp = _FakeWP({}, terms=DAESE_TERMS)
    route = _route(wp, ENCYCLOPEDIA, "법률백과", chosen="없는 분류", context="개인파산 기업회생")
    assert route.category_ids == [3]
    assert "없는 분류" in route.warning


def test_spacing_or_middle_dot_differences_still_match():
    wp = _FakeWP({}, terms=DAESE_TERMS)
    route = _route(wp, ENCYCLOPEDIA, "기업회생 파산")
    assert route.category_ids == [3]
    assert route.choices == []  # 같은 이름이므로 고를 일이 아닙니다


def test_when_the_topic_is_unclear_it_publishes_without_a_category_and_warns():
    wp = _FakeWP({}, terms=DAESE_TERMS)
    route = _route(wp, ENCYCLOPEDIA, "법률백과", context="변호사 선임 비용 안내")
    assert route.category_ids == []
    assert "고르지 못해" in route.warning
    assert route.choices  # 후보는 남겨 둡니다


def test_a_category_nobody_has_no_longer_blocks_publishing():
    """예전에는 멈췄습니다. 이제는 그 글 종류의 분류 중에서 고르고, 만들지는 않습니다."""
    wp = _FakeWP({}, elsewhere=None, terms={"블로그": 1})
    route = _route(wp, DEFAULT, "아무도 안 쓰는 분류")
    assert route.target == DEFAULT
    assert route.category_ids == [1]


def test_a_board_name_finds_the_matching_post_type():
    wp = _FakeWP({}, boards={"법률백과": ENCYCLOPEDIA})
    assert _publisher(wp)._target_for_board("법률백과") is ENCYCLOPEDIA
    assert _publisher(wp)._target_for_board("블로그") == DEFAULT


def test_an_explicit_mapping_beats_name_matching(tmp_path):
    write(tmp_path, {"법률백과": {"rest_base": "glossary", "taxonomy_rest_base": "glossary_cat"}})
    routing = load("어떤의원", tmp_path)
    wp = _FakeWP({}, boards={"법률백과": ENCYCLOPEDIA})
    assert _publisher(wp, routing)._target_for_board("법률백과").rest_base == "glossary"


def test_the_real_daese_file_routes_the_law_encyclopedia():
    routing = load("법무법인 대세")
    target = target_for(routing, "법률백과")
    assert (target.rest_base, target.taxonomy_rest_base) == ("encyclopedia", "encyclopedia_cat")
