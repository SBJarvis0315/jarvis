# -*- coding: utf-8 -*-
"""롱폼 고도화 썸네일 — 대상 고르기와 틀 HTML."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from notionwp.longform_thumb import STYLES, _inline, build_html, eligible, safe_box, types_for, wants_longform
from notionwp.registry import build_config, load_defaults

DEFAULTS = load_defaults()


def _registry(thumbs):
    props = {
        "고객사": {"type": "title", "title": [{"plain_text": "제로클리닉"}]},
        "상태": {"type": "select", "select": {"name": "활성"}},
        "플래너 DB ID": {"type": "rich_text", "rich_text": [{"plain_text": "5ec68fa206ff8312ad80878accfa81b4"}]},
        "썸네일": {"type": "multi_select", "multi_select": [{"name": n} for n in thumbs]},
    }
    return {"properties": props}


def _row(kind="롱폼", title="리투오 부작용｜정상 범위", thumb=False):
    return {
        "유형": {"type": "select", "select": {"name": kind}},
        "제목": {"type": "title", "title": [{"plain_text": title}]},
        "썸네일": {"type": "files", "files": [{"name": "t.png"}] if thumb else []},
    }


def cfg_with(*thumbs):
    cfg, reason = build_config(DEFAULTS, _registry(list(thumbs)), platform=None)
    assert cfg, reason
    return cfg


def test_only_clients_with_longform_or_entity_in_thumbnail_column():
    assert wants_longform(cfg_with("롱폼", "숏폼"))
    assert wants_longform(cfg_with("브랜드 엔티티"))
    assert not wants_longform(cfg_with("숏폼"))
    assert not wants_longform(cfg_with())
    assert not wants_longform(replace(cfg_with("롱폼"), thumbnail_types=None))


def test_types_follow_the_thumbnail_column_but_never_shortform():
    assert types_for(cfg_with("숏폼", "롱폼")) == ("롱폼",)
    assert types_for(cfg_with("롱폼", "숏폼", "브랜드 엔티티", "제품 엔티티")) == ("롱폼", "브랜드 엔티티", "제품 엔티티")
    assert types_for(cfg_with("제품 엔티티")) == ("제품 엔티티",)
    assert types_for(cfg_with("숏폼")) == ()


def test_only_empty_longform_rows_with_real_titles():
    cfg = cfg_with("롱폼")
    assert eligible(_row(), cfg)[0]
    assert not eligible(_row(kind="숏폼"), cfg)[0]
    # 설정표에 엔티티를 고르지 않은 고객사의 엔티티 행은 대상이 아닙니다.
    assert not eligible(_row(kind="브랜드 엔티티"), cfg)[0]
    assert not eligible(_row(thumb=True), cfg)[0]
    assert not eligible(_row(title="롱폼 템플릿"), cfg)[0]
    assert not eligible(_row(title=""), cfg)[0]


def test_entity_rows_are_eligible_when_the_column_says_so():
    cfg = cfg_with("롱폼", "브랜드 엔티티")
    assert eligible(_row(kind="브랜드 엔티티", title="OO의원이란? 진료 철학과 주요 시술"), cfg)[0]
    assert not eligible(_row(kind="제품 엔티티"), cfg)[0]
    assert not eligible(_row(kind="브랜드 엔티티", thumb=True), cfg)[0]


def test_title_is_split_like_shortform_thumbnails():
    from notionwp.longform_thumb import lines_from_title, wrap_main

    # 물음표 뒤에서 가르고, 긴 큰 제목은 가운데 공백에서 두 줄로
    assert lines_from_title("법무법인 대세 기업회생파산센터란? 주요 업무와 회생·파산 판단 기준", "ivory") == (
        "주요 업무와 회생·파산 판단 기준", "법무법인 대세\n기업회생파산센터란?")
    # 세로줄에서 가름. 짧은 큰 제목은 한 줄 그대로
    assert lines_from_title("기미 레이저 가격 | 강남 기준 비용 정리", "card") == ("강남 기준 비용 정리", "기미 레이저 가격")
    # 구분 기호가 없으면 제목 전체가 큰 제목, 윗줄은 고객사명
    assert lines_from_title("리포머 필라테스란", "ivory", "지혜로운 필라테스") == ("지혜로운 필라테스", "리포머 필라테스란")
    # 공백이 없으면 나누지 않고, 이미 줄바꿈이 있으면 그대로
    assert wrap_main("기업회생파산센터소개합니다", 12) == "기업회생파산센터소개합니다"
    assert wrap_main("앞줄\n뒷줄 아주 긴 제목입니다 정말로", 5) == "앞줄\n뒷줄 아주 긴 제목입니다 정말로"


def test_inline_escapes_html_and_bolds_marked_words():
    assert _inline("<b>x</b> **리투오**") == "&lt;b&gt;x&lt;/b&gt; <b>리투오</b>"
    assert _inline("두 줄\\n제목") == "두 줄<br>제목"


@pytest.mark.parametrize("style", STYLES)
def test_every_style_builds_with_both_lines(style, tmp_path):
    bg = tmp_path / "bg.png"
    bg.write_bytes(b"")  # 색 샘플링은 실패해도 기본색으로 넘어가야 합니다
    doc, w, h, scale = build_html(style, bg, "윗줄 문구", "큰 제목", pill="분류", brand="OO 법률사무소")
    assert "윗줄 문구" in doc and "큰 제목" in doc
    assert round(w * scale) == 1920


def test_unknown_style_is_refused(tmp_path):
    with pytest.raises(ValueError):
        build_html("fancy", Path(tmp_path / "x.png"), "a", "b")


def test_safe_box_survives_every_site_crop():
    # 지혜로운 필라테스: 1200x900 캔버스를 목록 4:3, 커버 2:1 로 자름 → 세로 가운데 600px 띠
    assert safe_box(1200, 900, (4 / 3, 2.0)) == (0.0, 150.0, 1200.0, 600.0)
    # 잘림이 없으면 캔버스 전체
    assert safe_box(1920, 1080, ()) == (0.0, 0.0, 1920.0, 1080.0)
    # 넓은 캔버스를 4:3 으로 자르면 좌우가 잘림
    x, y, w, h = safe_box(1920, 1080, (4 / 3,))
    assert (round(w), h) == (1440, 1080.0) and round(x) == 240


@pytest.mark.parametrize("style", STYLES)
def test_text_layer_is_placed_inside_the_safe_band(style, tmp_path):
    import re as _re

    bg = tmp_path / "bg.png"
    bg.write_bytes(b"")
    doc, w, h, scale = build_html(style, bg, "윗줄", "제목", canvas=(1200, 900, (4 / 3, 2.0)))
    m = _re.search(r"\.stage\{position:absolute;left:([\d.]+)px;top:([\d.]+)px;width:(\d+)px;height:(\d+)px;"
                   r"transform-origin:0 0;transform:scale\(([\d.]+)\)", doc)
    left, top, w0, h0, s = (float(v) for v in m.groups())
    assert (w, h) == (1200, 900) and scale == 1.0  # 숏폼과 같은 저장 크기
    assert top >= 150 - 0.01 and top + h0 * s <= 750 + 0.01
    assert left >= -0.01 and left + w0 * s <= 1200 + 0.01


def test_pilates_longform_style_is_fixed_to_ivory():
    from notionwp.longform_thumb import fixed_style

    assert fixed_style("지혜로운 필라테스") == "ivory"
    assert fixed_style("") == ""


# ── 숏폼 썸네일 루틴과 같은 규칙 ─────────────────────────────────────────────


def test_upload_name_matches_shortform_slug_rule():
    from notionwp.longform_thumb import upload_name

    cfg = cfg_with("롱폼")
    slug_prop = cfg.notion.prop("slug")
    props = _row()
    props[slug_prop] = {"type": "rich_text", "rich_text": [{"plain_text": "rituo-side-effects"}]}
    assert upload_name(props, cfg) == "rituo-side-effects.png"
    assert upload_name(_row(), cfg) == "thumbnail.png"


def test_render_refuses_client_without_design(tmp_path):
    from notionwp.config import ConfigError
    from notionwp.longform_thumb import render

    with pytest.raises(ConfigError, match="디자인"):
        render("card", tmp_path / "bg.png", "a", "b", tmp_path / "o.png", client="없는고객사-테스트")


def test_log_writes_one_row_with_longform_stage(monkeypatch):
    import notionwp.longform_thumb as lt

    written = {}

    class FakeLogger:
        def __init__(self, cfg, client, notion):
            written["stage"], written["client"] = cfg.stage, client

        def write(self, outcomes, *, summary=None, duration_min=None):
            written["summary"] = summary

    cfg = cfg_with("롱폼")
    monkeypatch.setattr(lt, "_find_cfg", lambda client: (type("S", (), {"notion_token": "x"})(), cfg))
    monkeypatch.setattr(lt, "NotionClient", lambda *a, **k: None)
    monkeypatch.setattr("notionwp.runlog.RunLogger", FakeLogger)
    lt.write_log("제로클리닉", ["리투오 부작용"], ["티타늄::배경 3번 실패"], [])
    assert written["stage"] == "롱폼 썸네일 생성"
    assert written["summary"].result == "성공" and written["summary"].count == 1


def test_published_rows_are_skipped_in_both_routines():
    from notionwp.thumbnails import eligible as short_eligible

    cfg = cfg_with("숏폼", "롱폼")
    status = cfg.notion.prop("status")
    done = _row()
    done[status] = {"type": "status", "status": {"name": "게재완료"}}
    ok, reason = eligible(done, cfg)
    assert not ok and "게재완료" in reason

    short = _row(kind="숏폼")
    short[status] = {"type": "status", "status": {"name": "게재완료"}}
    ok, reason = short_eligible(short, cfg, ("숏폼",))
    assert not ok and "게재완료" in reason

    waiting = _row()
    waiting[status] = {"type": "status", "status": {"name": "컨펌 진행 중"}}
    assert eligible(waiting, cfg) == (True, "")


def test_fix_style_only_adds_key_and_never_overrides(tmp_path, monkeypatch):
    import json

    import notionwp.longform_thumb as lt

    f = tmp_path / "고객.json"
    f.write_text(json.dumps({"client": "고객", "width": 1920, "height": 1080}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(lt, "path_for", lambda client: f)
    assert "card" in lt.fix_style("고객", "card")
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data == {"client": "고객", "width": 1920, "height": 1080, "longform_style": "card"}
    assert lt.fix_style("고객", "card")  # 같은 값은 그대로
    with pytest.raises(ValueError, match="이미"):
        lt.fix_style("고객", "ivory")


def test_render_cli_refuses_unfixed_client(tmp_path, monkeypatch, capsys):
    import notionwp.longform_thumb as lt

    monkeypatch.setattr(lt, "fixed_style", lambda client: "")
    code = lt.main(["render", "--style", "card", "--bg", "x.png", "--line1", "a", "--line2", "b",
                    "--client", "고객", "--out", str(tmp_path / "o.png")])
    assert code == 2 and "고정" in capsys.readouterr().err


def test_shesmedi_longform_fixed_and_logo_present():
    from notionwp.longform_thumb import _logo_uri, fixed_style

    assert fixed_style("쉬즈메디병원") == "ivory"
    assert _logo_uri("쉬즈메디병원").endswith(".png")
    assert _logo_uri("클리어서울안과").endswith(".png")  # 숏폼은 글자 로고, 롱폼은 이미지 로고


def test_list_logs_empty_clients_only_when_asked(monkeypatch):
    import notionwp.longform_thumb as lt

    cfg = cfg_with("롱폼")
    logged = []

    class FakeNotion:
        def __init__(self, *a, **k):
            pass

        def query_database(self, _id):
            return [{"id": "p1", "properties": _row(thumb=True)}]  # 썸네일 있음 → 대상 아님

    monkeypatch.setattr(lt, "load_secrets", lambda: type("S", (), {"notion_token": "x"})())
    monkeypatch.setattr(lt, "load_clients", lambda *a, **k: [cfg])
    monkeypatch.setattr(lt, "NotionClient", FakeNotion)
    monkeypatch.setattr(lt, "path_for", lambda c: Path(__file__))  # 디자인 파일이 있는 것처럼
    monkeypatch.setattr(lt, "_log_empty", lambda c, n: logged.append(c.client))

    assert lt.list_targets() == [] and logged == []
    assert lt.list_targets(log_empty=True) == [] and logged == [cfg.client]
