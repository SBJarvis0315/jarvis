"""법무법인 대세 숏폼 골격(termcard): 키워드 하나를 가운데 카드에 크게, 글자는 가운데 정사각형 안."""

from notionwp.designs import load
from notionwp.thumbnail import build_html, split_title


def test_daese_uses_termcard_with_label():
    d = load("법무법인 대세")
    assert d.skeleton == "termcard" and d.label == "기업회생·파산 용어"
    assert d.brand().label == "기업회생·파산 용어"


def test_termcard_puts_keyword_in_card_and_keeps_safe_width():
    d = load("법무법인 대세")
    main, sub = split_title("가지급금이란? 도산 절차에서 문제가 되는 이유", d.client)
    html = build_html(main, sub, d.brand(), d.fonts(), badge="가지급금", width=d.width,
                      height=d.height, palette=d.palette, skeleton=d.skeleton, layout=d.layout)
    assert '<div class="word" id="w">가지급금</div>' in html
    assert "도산 절차에서 문제가 되는 이유" in html and "기업회생·파산 용어" in html
    assert "max-width:600.00px" in html  # 가운데 정사각형 안


def test_termcard_falls_back_to_title_when_no_keyword():
    d = load("법무법인 대세")
    html = build_html("워크아웃이란?", "", d.brand(), d.fonts(), badge="", width=d.width,
                      height=d.height, palette=d.palette, skeleton=d.skeleton, layout=d.layout)
    assert '<div class="word" id="w">워크아웃이란?</div>' in html
