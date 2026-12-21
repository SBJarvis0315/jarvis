"""썸네일 보임 점검(notionwp.thumb_view) — 브라우저·네트워크 없이 계산과 흐름만 봅니다."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from notionwp import thumb_view as tv


# ── 계산 ─────────────────────────────────────────────────────────────


def test_cover_in_near_square_box_cuts_width():
    # 대세 '새로 올라온 글': 16:9 썸네일이 200x209 칸에 cover 로 들어감
    fw, fh, stretched = tv.visible_fraction(200, 209, 800, 450, "cover", 1200 / 675)
    assert fw == pytest.approx(0.538, abs=0.01)
    assert fh == 1.0 and not stretched


def test_contain_shows_everything():
    assert tv.visible_fraction(200, 209, 800, 450, "contain", 1200 / 675)[:2] == (1.0, 1.0)


def test_hard_crop_file_counts_even_without_css_crop():
    # 4:3 캔버스를 워드프레스가 16:9 파일로 잘라 만든 경우: 세로 75% 만 남음
    fw, fh, _ = tv.visible_fraction(400, 225, 800, 450, "cover", 1200 / 900)
    assert fw == 1.0 and fh == pytest.approx(0.75, abs=0.01)


def test_fill_with_other_ratio_is_stretched():
    assert tv.visible_fraction(400, 100, 800, 450, "fill")[2] is True
    assert tv.visible_fraction(400, 225, 800, 450, "fill")[2] is False


def test_selector_uses_two_nearest_classes():
    assert tv.selector_for(["d-ph", "d-item", "wrap"]) == ".d-item .d-ph img"
    assert tv.selector_for([]) == "img.wp-post-image"


def _view(sel, w, h, fw=1.0, fh=1.0, page="https://x.test/blog/", vp="PC"):
    return tv.View(page=page, viewport=vp, selector=sel, box_w=w, box_h=h,
                   nat_w=800, nat_h=450, fit="cover", fw=fw, fh=fh)


def test_group_marks_cards_and_big_images():
    found = tv.group([
        _view(".d-item .d-ph img", 200, 209, fw=0.54),
        _view(".d-item .d-ph img", 112, 153, fw=0.41, vp="모바일"),
        _view(".post .cover img", 900, 450, fw=0.89),
        _view(".hero img", 900, 300, fh=0.6),
    ])
    card = next(f for f in found if f.selector == ".d-item .d-ph img")
    assert card.bad and card.is_card and card.min_fw == 0.41
    assert card.box_ratios == (0.73, 0.96)
    assert not next(f for f in found if f.selector == ".post .cover img").bad  # 89% 는 통과
    hero = next(f for f in found if f.selector == ".hero img")
    assert hero.bad and not hero.is_card
    assert tv.suggest_view_crops(found) == [3.0, 2.0]


# ── CSS ─────────────────────────────────────────────────────────────


def test_rules_roundtrip_and_legacy_snippet():
    legacy = ('<style id="leadgen-list-thumb">/* 주석 */.d-item .d-ph{background:#F4F1EA}'
              ".d-item .d-ph img{object-fit:contain!important}</style>")
    rules = tv.rules_in(legacy)
    assert rules == {".d-item .d-ph": "background:#F4F1EA",
                     ".d-item .d-ph img": "object-fit:contain!important"}
    html = tv.style_html(dict([tv.rule_for(".a .b img", "#fff")]))
    assert tv.rules_in(html) == {".a .b img": "object-fit:contain!important;background-color:#fff"}
    assert tv.STYLE_ID in html


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, plugins, snippets):
        self.plugins, self.snippets, self.calls = plugins, snippets, []
        self.auth = None

    def request(self, method, url, timeout=None, json=None):
        path = url.split("/wp-json", 1)[1]
        self.calls.append((method, path, json))
        if path == "/wp/v2/plugins" and method == "GET":
            return FakeResp(200, self.plugins)
        if path == "/wp/v2/plugins" and method == "POST":
            self.plugins.append({"plugin": "code-snippets/code-snippets", "status": "active"})
            return FakeResp(201, self.plugins[-1])
        if path == "/code-snippets/v1/snippets" and method == "GET":
            return FakeResp(200, self.snippets)
        if path.startswith("/code-snippets/v1/snippets"):
            return FakeResp(200, {"id": 9, **(json or {})})
        return FakeResp(404, {"code": "rest_no_route"})


def test_apply_merges_into_existing_snippet():
    s = FakeSession(
        [{"plugin": "code-snippets/code-snippets", "status": "active"}],
        [{"id": 5, "name": "리드젠랩 - 목록 썸네일 잘림 방지", "active": True,
          "code": '<style>.d-item .d-ph img{object-fit:contain!important}</style>'}],
    )
    res = tv.SiteCSS("https://x.test/blog", "u", "p", session=s).apply(
        dict([tv.rule_for(".post .img img", "#fff")]))
    assert res.applied
    method, path, body = s.calls[-1]
    assert (method, path) == ("PUT", "/code-snippets/v1/snippets/5")
    kept = tv.rules_in(body["code"])
    assert ".d-item .d-ph img" in kept and ".post .img img" in kept
    assert body["scope"] == "head-content" and body["active"] is True


def test_apply_without_plugin_needs_person_unless_install():
    s = FakeSession([], [])
    with pytest.raises(tv.ViewError, match="설치돼 있지 않습니다"):
        tv.SiteCSS("https://x.test", "u", "p", session=s).apply({".a img": "x"})
    assert not any(c[0] == "POST" for c in s.calls)  # 아무것도 설치하지 않음

    res = tv.SiteCSS("https://x.test", "u", "p", session=s).apply({".a img": "x"}, install=True)
    assert res.applied
    assert ("POST", "/wp/v2/plugins", {"slug": "code-snippets", "status": "active"}) in s.calls
    assert s.calls[-1][:2] == ("POST", "/code-snippets/v1/snippets")


def test_apply_skips_when_nothing_new():
    code = tv.style_html({".a img": "x"})
    s = FakeSession([{"plugin": "code-snippets/code-snippets", "status": "active"}],
                    [{"id": 3, "name": tv.SNIPPET_NAME, "active": True, "code": code}])
    res = tv.SiteCSS("https://x.test", "u", "p", session=s).apply({".a img": "x"})
    assert not res.applied and not any(c[0] in ("PUT", "POST") for c in s.calls)


# ── 흐름 ────────────────────────────────────────────────────────────


class FakeCSS:
    def __init__(self, error=None):
        self.error, self.applied = error, None

    def apply(self, rules, install=False):
        if self.error:
            raise tv.ViewError(self.error)
        self.applied = rules
        return tv.FixResult(True, "CSS 를 넣었습니다", 7, rules)


def _measurer(*rounds):
    it = iter(rounds)
    return lambda base_url, canvas_ratio=None: next(it)


def test_check_site_fixes_cards_and_verifies():
    before = [_view(".d-item .d-ph img", 200, 209, fw=0.54)]
    after = [_view(".d-item .d-ph img", 200, 209)]
    css = FakeCSS()
    rep = tv.check_site("고객", "https://x.test", canvas_ratio=16 / 9, background="#F4F1EA",
                        credentials=None, fix=True, measurer=_measurer(before, after), site_css=css)
    assert css.applied == {".d-item .d-ph img": "object-fit:contain!important;background-color:#F4F1EA"}
    assert not rep.needs_person
    assert any("고친 뒤" in line for line in rep.lines())


def test_check_site_reports_when_plugin_missing():
    before = [_view(".d-item .d-ph img", 200, 209, fw=0.54)]
    rep = tv.check_site("고객", "https://x.test", canvas_ratio=None, background="#fff",
                        credentials=None, fix=True, measurer=_measurer(before),
                        site_css=FakeCSS("Code Snippets 플러그인이 설치돼 있지 않습니다"))
    assert rep.needs_person
    text = "\n".join(rep.lines())
    assert "넣을 CSS: .d-item .d-ph img{object-fit:contain" in text


def test_big_images_are_not_touched():
    before = [_view(".hero img", 900, 300, fh=0.6)]
    css = FakeCSS()
    rep = tv.check_site("고객", "https://x.test", canvas_ratio=None, background="#fff",
                        credentials=None, fix=True, measurer=_measurer(before), site_css=css)
    assert css.applied is None and not rep.needs_person
    assert any("view_crops" in line for line in rep.lines())


def test_empty_site_is_retried_later():
    rep = tv.check_site("고객", "https://x.test", canvas_ratio=None, background="#fff",
                        credentials=None, fix=False, measurer=_measurer([]))
    assert rep.empty and not rep.needs_person


# ── 새 고객사만 ──────────────────────────────────────────────────────


def test_existing_clients_from_defaults(tmp_path):
    p = tmp_path / "d.json"
    p.write_text(json.dumps({"thumb_view": {"existing_clients": ["법무법인 대세", " "]}}), encoding="utf-8")
    assert tv.existing_clients(p) == {"법무법인 대세"}
    assert "법무법인 대세" in tv.existing_clients()  # 저장소 기본값에도 들어 있음


def _cfg(name):
    from notionwp.config import RunLogConfig

    return SimpleNamespace(client=name, run_log=RunLogConfig(database_id="db"), notion=None,
                           wordpress=SimpleNamespace(base_url=f"https://{name}.test"))


def test_done_in_log_queries_success_row():
    seen = {}

    class N:
        def _request(self, method, path, json=None):
            seen.update(path=path, body=json)
            return {"results": [{"id": "row"}]}

    assert tv.done_in_log(_cfg("새고객"), N())
    conds = seen["body"]["filter"]["and"]
    assert {"property": "단계", "select": {"equals": tv.STAGE}} in conds
    assert {"property": "결과", "select": {"equals": "성공"}} in conds
    assert {"property": "고객사", "rich_text": {"equals": "새고객"}} in conds


def test_audit_checks_only_new_clients(monkeypatch, capsys):
    monkeypatch.setenv("NOTION_TOKEN", "x")
    monkeypatch.setattr(tv, "_targets_all", lambda token: [
        ("법무법인 대세", "https://a.test", _cfg("법무법인 대세")),
        ("끝난곳", "https://b.test", _cfg("끝난곳")),
        ("새고객", "https://c.test", _cfg("새고객")),
    ])
    monkeypatch.setattr(tv, "existing_clients", lambda: {"법무법인 대세"})
    monkeypatch.setattr(tv, "done_in_log", lambda cfg, notion: cfg.client == "끝난곳")
    monkeypatch.setattr("notionwp.notion_api.NotionClient", lambda *a, **k: None)
    seen, logged = [], []

    def fake_check(client, base_url, **kw):
        seen.append((client, kw["fix"]))
        rep = tv.Report(client, base_url)
        rep.findings = tv.group([_view(".a img", 300, 169)])
        return rep

    monkeypatch.setattr(tv, "check_site", fake_check)
    monkeypatch.setattr(tv, "_log_row", lambda cfg, rep, token: logged.append((cfg.client, rep.needs_person)))
    assert tv.main(["audit", "--fix"]) == 0
    assert seen == [("새고객", True)]
    assert logged == [("새고객", False)]  # '성공' 줄 → 다음 회차부터 건너뜀
