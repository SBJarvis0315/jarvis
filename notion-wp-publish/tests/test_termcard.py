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


# ── 신규 고객사용 고정 템플릿 A·B·C ───────────────────────────────────────


def test_three_fixed_templates_are_registered():
    from notionwp.thumbnail import SKELETONS, TERM_TEMPLATES

    assert TERM_TEMPLATES == {"A": "termnavy", "B": "termframe", "C": "termcard"}
    assert all(v in SKELETONS for v in TERM_TEMPLATES.values())


def test_templates_only_change_colors_logo_label():
    from dataclasses import replace

    d = load("법무법인 대세")
    for sk in ("termnavy", "termframe", "termcard"):
        dd = replace(d, skeleton=sk, label="척추 질환 용어")
        html = build_html("척추관협착증이란?", "걸을 때 다리가 저린 이유", dd.brand(), dd.fonts(),
                          badge="척추관협착증", width=1200, height=675, palette=dd.palette, skeleton=sk)
        assert "척추관협착증</div>" in html and "척추 질환 용어" in html
        assert "max-width:600.00px" in html


def test_templates_stay_centered_on_other_canvases():
    """4:3 캔버스에서도 크기는 그대로(u=1), 세로 중앙(450px) 기준으로 놓임."""
    d = load("법무법인 대세")
    html = build_html("코어 근육이란?", "", d.brand(), d.fonts(), badge="코어 근육",
                      width=1200, height=900, palette=d.palette, skeleton="termframe")
    assert "max-width:600.00px" in html
    assert "top:362.50px" in html  # 키워드 중심 = 450 - 87.5
