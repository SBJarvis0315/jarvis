"""플래너의 '게시판·카테고리' 는 홈페이지 화면에 보이는 메뉴 이름입니다.

팀원은 블로그 홈페이지를 열어 **대분류(게시판)·소분류(카테고리)** 를 보이는 그대로
적습니다. 워드프레스 안쪽의 분류 체계(일반 카테고리, '백과사전 분야' 같은 별도
분류)를 들여다보게 하지 않습니다. 그건 발행기가 할 일입니다.

그래서 이 모듈은 두 가지를 이름만으로 맞춥니다.

  · 게시판 이름 → 글 종류.  '법률백과' 처럼 메뉴 이름과 워드프레스의 글 종류 이름
    ('법률 백과사전')이 띄어쓰기·꼬리말만 다를 때 같은 곳으로 봅니다.
  · 카테고리 이름 → 그 글 종류 안의 분류.  정확히 같은 이름이 있으면 그대로 쓰고,
    띄어쓰기·가운뎃점만 다르면 그것으로 봅니다. 그래도 없으면(메뉴 이름이 '블로그'
    처럼 분류가 아닌 경우) 글의 주제를 보고 있는 분류 중에서 고릅니다.

분류는 **절대 새로 만들지 않습니다.** 고를 수 없으면 비워 두고 경고만 남깁니다.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

#: 비교할 때 지우는 것들: 공백, 가운뎃점, 쉼표, 슬래시, 하이픈 등.
_NOISE = re.compile(r"[\s·•ㆍ・,/\\\-_&()\[\]{}.:;'\"]+")
#: 분류 이름을 단어로 쪼갤 때 쓰는 구분자.
_SPLIT = re.compile(r"[\s·•ㆍ・,/\\\-_&()]+")


def normalize(name: str) -> str:
    """띄어쓰기·가운뎃점·대소문자 차이를 없앤 비교용 이름."""
    return _NOISE.sub("", (name or "").strip()).lower()


def names_match(menu: str, internal: str) -> bool:
    """메뉴 이름과 워드프레스 이름이 같은 곳을 가리키는지.

    정규화 후 같거나, 한쪽이 다른 쪽을 품으면(법률백과 ⊂ 법률백과사전) 같은 곳으로
    봅니다. 짧은 쪽이 한 글자면 우연히 겹치기 쉬우므로 보지 않습니다.
    """
    a, b = normalize(menu), normalize(internal)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 2 and short in long_


def same_name(wanted: str, terms: Iterable[str]) -> str | None:
    """띄어쓰기·가운뎃점만 다른 같은 이름이 딱 하나 있으면 그 이름."""
    key = normalize(wanted)
    if not key:
        return None
    hits = [t for t in terms if normalize(t) == key]
    return hits[0] if len(hits) == 1 else None


def _parts(term: str) -> list[str]:
    return [p for p in _SPLIT.split(term) if len(p) >= 2]


def guess(terms: Mapping[str, int] | Iterable[str], text: str) -> str | None:
    """글 내용(제목·키워드·메타)과 가장 잘 맞는 분류 하나. 애매하면 None.

    루틴에서는 Claude 가 plan.json 의 후보 중에서 직접 고르므로, 이 함수는
    plan.json 없이 돌 때의 안전망이자 그 자리의 첫 제안입니다.
    """
    names = list(terms)
    if len(names) == 1:
        return names[0]

    haystack = normalize(text)
    if not haystack:
        return None

    scored: list[tuple[int, str]] = []
    for term in names:
        score = sum(len(p) for p in _parts(term) if normalize(p) in haystack)
        if not score and normalize(term) in haystack:
            score = len(normalize(term))
        if score:
            scored.append((score, term))

    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]
