"""홈페이지에서 썸네일이 잘려 보이는지 실제 화면으로 재고, 잘리면 사이트 CSS 로 고칩니다.

법무법인 대세에서 생긴 일: 롱폼 썸네일은 16:9 인데 블로그 '새로 올라온 글' 칸이
정사각형에 가까워(제목 길이에 따라 세로로 늘기도 함) 가로가 절반 가까이 잘려 보였습니다.
썸네일 쪽에서 글자를 가운데로 모아도 배경은 계속 잘리고, 칸 모양이 글마다 달라
근본 해결이 안 됩니다. 사이트에 CSS 한 줄(object-fit: contain)을 넣어 해결했습니다.

이 모듈은 그 과정을 루틴으로 만든 것입니다.

1. **재기** — 고객사 블로그 첫 화면·글 하나·분류 목록을 PC·모바일 크기로 열어,
   대표 이미지(썸네일)가 칸 안에서 가로·세로 몇 %씩 보이는지 계산합니다.
2. **고치기** — 목록·카드처럼 작은 칸에서 많이 잘리면, 그 칸에만 '잘라내지 말고
   전체를 넣기'를 거는 CSS 를 만들어 Code Snippets 플러그인의 `<head>` HTML
   스니펫으로 넣습니다. 큰 이미지(글 상단 커버 등)는 바꾸지 않고 디자인 파일
   `view_crops` 로 맞추라고 알려 줍니다.
3. **확인** — 캐시를 피해 다시 열어 잘림이 없어졌는지 봅니다.

플러그인이 없는 사이트에 설치까지 하는 것은 `--install-plugin` 을 붙였을 때만입니다.
고객사 사이트에 플러그인을 들이는 일이라 사람이 한 번 승인하고 하도록 나눴습니다.

    python -m notionwp.thumb_view check 법무법인 대세         # 재기만
    python -m notionwp.thumb_view fix 법무법인 대세           # 잘리면 고치기(플러그인이 있을 때)
    python -m notionwp.thumb_view fix 법무법인 대세 --install-plugin
    python -m notionwp.thumb_view audit --fix                 # 활성 워드프레스 고객사 전부
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import urlencode, urlparse, urlsplit, urlunsplit, parse_qsl

import requests

log = logging.getLogger(__name__)

#: 이보다 적게 보이면(가로·세로 중 하나라도) 잘렸다고 봅니다. 16:9 → 16:10 커버(90%)는 통과.
THRESHOLD = 0.88
#: 이 너비 이하의 칸은 목록·카드로 보고 CSS 로 고칩니다. 더 크면 커버·본문 상단 이미지입니다.
CARD_MAX_WIDTH = 480
#: 비율 차이가 이보다 크면 object-fit: fill 일 때 찌그러져 보입니다.
STRETCH_TOLERANCE = 0.03

SNIPPET_NAME = "리드젠랩 - 썸네일 잘림 방지"
SNIPPET_PLUGIN = "code-snippets"
STYLE_ID = "leadgen-thumb-fit"
DEFAULT_BG = "#F4F4F4"
STAGE = "썸네일 보임 점검"

VIEWPORTS: dict[str, dict[str, Any]] = {
    "PC": {"viewport": {"width": 1366, "height": 900}},
    "모바일": {
        "viewport": {"width": 390, "height": 844},
        "is_mobile": True,
        "has_touch": True,
        "user_agent": (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
            "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
        ),
    },
}


class ViewError(RuntimeError):
    pass


# ── 계산 ─────────────────────────────────────────────────────────────


def visible_fraction(
    box_w: float,
    box_h: float,
    nat_w: float,
    nat_h: float,
    fit: str,
    canvas_ratio: float | None = None,
) -> tuple[float, float, bool]:
    """(원본 캔버스 대비 보이는 가로 비율, 세로 비율, 찌그러짐 여부).

    두 번 잘릴 수 있습니다. 워드프레스가 만든 크기 파일이 캔버스와 비율이 다르면
    파일에서 한 번(하드 크롭), 칸이 `object-fit: cover` 면 화면에서 또 한 번.
    """
    if min(box_w, box_h, nat_w, nat_h) <= 0:
        return 1.0, 1.0, False
    file_r = nat_w / nat_h
    fw = fh = 1.0
    if canvas_ratio:
        fw = min(1.0, file_r / canvas_ratio)
        fh = min(1.0, canvas_ratio / file_r)

    box_r = box_w / box_h
    fit = (fit or "fill").lower()
    stretched = False
    if fit == "cover":
        if file_r > box_r:
            fw *= box_r / file_r
        else:
            fh *= file_r / box_r
    elif fit == "fill":
        stretched = abs(file_r - box_r) / file_r > STRETCH_TOLERANCE
    # contain · scale-down 은 전체가 들어갑니다. none 은 드물어 따지지 않습니다.
    return round(fw, 3), round(fh, 3), stretched


def selector_for(chain: list[str]) -> str:
    """가까운 조상부터 담긴 class 이름 목록 → 'img' 를 가리키는 CSS 선택자."""
    parts = [f".{_css_ident(c)}" for c in reversed(chain[:2]) if c]
    return " ".join(parts + ["img"]) if parts else "img.wp-post-image"


def _css_ident(name: str) -> str:
    return re.sub(r"([^A-Za-z0-9_-])", r"\\\1", name)


@dataclass
class View:
    """한 화면에서 잰 이미지 하나."""

    page: str
    viewport: str
    selector: str
    box_w: float
    box_h: float
    nat_w: float
    nat_h: float
    fit: str
    src: str = ""
    fw: float = 1.0
    fh: float = 1.0
    stretched: bool = False


@dataclass
class Finding:
    """같은 선택자(같은 종류의 칸)끼리 묶은 결과."""

    selector: str
    views: list[View] = field(default_factory=list)

    @property
    def min_fw(self) -> float:
        return min(v.fw for v in self.views)

    @property
    def min_fh(self) -> float:
        return min(v.fh for v in self.views)

    @property
    def stretched(self) -> bool:
        return any(v.stretched for v in self.views)

    @property
    def cropped(self) -> bool:
        return self.min_fw < THRESHOLD or self.min_fh < THRESHOLD

    @property
    def bad(self) -> bool:
        """고칠 대상인가. 찌그러짐은 테마가 일부러 늘인 장식 블록일 때가 많아 알리기만 합니다."""
        return self.cropped

    @property
    def is_card(self) -> bool:
        """목록·카드 칸인가. 하나라도 큰 화면이면 커버로 봅니다."""
        return max(v.box_w for v in self.views) <= CARD_MAX_WIDTH

    @property
    def box_ratios(self) -> tuple[float, float]:
        rs = [v.box_w / v.box_h for v in self.views if v.box_h]
        return (round(min(rs), 2), round(max(rs), 2)) if rs else (0.0, 0.0)

    def describe(self) -> str:
        lo, hi = self.box_ratios
        where = sorted({f"{v.viewport}·{_short(v.page)}" for v in self.views})
        ratio = f"{lo}" if lo == hi else f"{lo}~{hi}"
        state = "찌그러짐" if self.stretched and not self.cropped else (
            f"가로 {self.min_fw:.0%} · 세로 {self.min_fh:.0%} 보임"
        )
        kind = "목록·카드" if self.is_card else "큰 이미지"
        return f"{self.selector} [{kind}, 칸 비율 {ratio}] {state} — {', '.join(where[:4])}"


def _short(url: str) -> str:
    p = urlparse(url)
    parts = [x for x in p.path.split("/") if x]
    if len(parts) <= 1 and not p.query:
        return "첫 화면"
    return parts[-1][:30]


def group(views: Iterable[View]) -> list[Finding]:
    found: dict[str, Finding] = {}
    for v in views:
        found.setdefault(v.selector, Finding(v.selector)).views.append(v)
    return sorted(found.values(), key=lambda f: (not f.bad, min(f.min_fw, f.min_fh)))


def suggest_view_crops(findings: Iterable[Finding]) -> list[float]:
    """CSS 로 안 고치는 큰 이미지들의 칸 비율 → 디자인 파일 `view_crops` 후보."""
    out: list[float] = []
    for f in findings:
        if f.is_card:
            continue
        for r in f.box_ratios:
            if r and all(abs(r - x) > 0.02 for x in out):
                out.append(r)
    return sorted(out, reverse=True)


# ── CSS ─────────────────────────────────────────────────────────────

_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def rules_in(code: str) -> dict[str, str]:
    """스니펫 HTML 안 <style> 의 규칙들 {선택자: 선언}. 주석은 버립니다."""
    body = " ".join(re.findall(r"<style[^>]*>(.*?)</style>", code or "", re.S))
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return {m.group(1).strip(): m.group(2).strip() for m in _RULE.finditer(body) if m.group(1).strip()}


def rule_for(selector: str, background: str) -> tuple[str, str]:
    return selector, f"object-fit:contain!important;background-color:{background}"


def style_html(rules: dict[str, str]) -> str:
    lines = "".join(f"{sel}{{{decl}}}" for sel, decl in rules.items())
    return (
        f'<style id="{STYLE_ID}">/* 리드젠랩: 목록·카드에서 썸네일이 잘리지 않고 전체 보이게 '
        f"(notionwp.thumb_view) */{lines}</style>"
    )


# ── 화면 재기 ───────────────────────────────────────────────────────

_MEASURE_JS = r"""
(stems) => {
  const stem = s => {
    try {
      let f = decodeURIComponent(new URL(s, location.href).pathname.split('/').pop() || '');
      f = f.replace(/\.(png|jpe?g|webp|avif|gif)$/i, '');
      return f.replace(/-\d+x\d+$/, '').replace(/-scaled$/, '');
    } catch (e) { return ''; }
  };
  const imgs = Array.from(document.images);
  // 우리가 올린 글의 대표 이미지 파일 이름. 없으면(REST 가 막힌 사이트) wp-post-image 로 짐작합니다.
  const known = new Set(stems || []);
  const featured = known.size ? known : new Set(imgs.filter(i => i.classList.contains('wp-post-image'))
                               .map(i => stem(i.currentSrc || i.src)));
  // 블록 편집기가 붙이는 일회용 이름(kb-image266_a6446b-a9 류)은 선택자로 못 씁니다.
  const skip = /^(wp-|post-\d|has-|is-|attachment|size-|lazy|loaded)|_[0-9a-f]{4,}|\d{3,}/;
  const out = [];
  for (const img of imgs) {
    const src = img.currentSrc || img.src || '';
    if (!/\/wp-content\/uploads\//.test(src)) continue;
    if (known.size ? !known.has(stem(src))
        : !(img.classList.contains('wp-post-image') || featured.has(stem(src)))) continue;
    const r = img.getBoundingClientRect();
    if (r.width < 60 || r.height < 40) continue;
    const cs = getComputedStyle(img);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const nw = img.naturalWidth || +img.getAttribute('width') || 0;
    const nh = img.naturalHeight || +img.getAttribute('height') || 0;
    const chain = [];
    let el = img.parentElement;
    while (el && el !== document.body && chain.length < 2) {
      const cls = Array.from(el.classList).filter(c => !skip.test(c));
      if (cls.length) chain.push(cls[0]);
      el = el.parentElement;
    }
    let link = '';
    const a = img.closest('a');
    if (a) link = a.href;
    out.push({src, nw, nh, w: r.width, h: r.height, fit: cs.objectFit, chain, link});
  }
  const links = Array.from(document.querySelectorAll('a[href]')).map(a => a.href);
  return {images: out, links};
}
"""


def _bust(url: str) -> str:
    """페이지 캐시(Varnish 등)를 피해 지금 상태를 봅니다."""
    parts = urlsplit(url)
    q = parse_qsl(parts.query) + [("lg_view_check", str(int(time.time())))]
    return urlunsplit(parts._replace(query=urlencode(q)))


def file_stem(url: str) -> str:
    """업로드 파일 이름에서 크기 꼬리(-800x450, -scaled)와 확장자를 뗀 것."""
    from urllib.parse import unquote

    name = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    name = re.sub(r"\.(png|jpe?g|webp|avif|gif)$", "", name, flags=re.I)
    name = re.sub(r"-\d+x\d+$", "", name)
    return re.sub(r"-scaled$", "", name)


def site_posts(base_url: str, session: requests.Session | None = None, limit: int = 30) -> tuple[list[str], list[str]]:
    """(최근 글 대표 이미지 파일 이름들, 더 열어 볼 주소들[글 하나, 분류 목록 하나]).

    공개 REST 만 씁니다. 고객사가 직접 만든 수업·상품 카드 같은 이미지를 글 썸네일로
    착각하지 않으려고, 실제 '글'의 대표 이미지만 잽니다(필라테스 수업 카드에서 확인).
    """
    s = session or requests.Session()
    api = base_url.rstrip("/") + "/wp-json/wp/v2"
    try:
        posts = s.get(f"{api}/posts", params={"per_page": limit, "_fields": "link,featured_media"},
                      timeout=30).json()
        ids = [str(p["featured_media"]) for p in posts if p.get("featured_media")]
        media = s.get(f"{api}/media", params={"include": ",".join(ids), "per_page": limit,
                                              "_fields": "source_url"}, timeout=30).json() if ids else []
        stems = sorted({file_stem(m["source_url"]) for m in media if m.get("source_url")})
        pages = [p["link"] for p in posts[:1] if p.get("link")]
        cats = s.get(f"{api}/categories", params={"per_page": 1, "orderby": "count", "order": "desc",
                                                   "_fields": "link,count"}, timeout=30).json()
        pages += [c["link"] for c in cats if c.get("count") and c.get("link")]
        return stems, pages
    except Exception as exc:  # REST 를 막은 사이트도 있습니다. 그때는 화면에서 짐작합니다.
        log.info("글 목록을 REST 로 읽지 못했습니다(%s) — 화면에서 짐작합니다", exc)
        return [], []


def measure(
    base_url: str,
    *,
    canvas_ratio: float | None = None,
    extra_pages: Iterable[str] = (),
    browser: Any = None,
) -> list[View]:
    """첫 화면 → (거기서 찾은) 글 하나·분류 목록 하나를 PC·모바일로 엽니다."""
    from playwright.sync_api import sync_playwright

    from .board import chromium_args
    from .thumbnail import find_chromium

    home = base_url.rstrip("/") + "/"
    owned = browser is None
    pw = sync_playwright().start() if owned else None
    try:
        if owned:
            browser = pw.chromium.launch(executable_path=find_chromium(), args=chromium_args())
        views: list[View] = []
        stems, more = site_posts(base_url)
        pages = [home, *more, *extra_pages]
        discovered = bool(more)
        for name, opts in VIEWPORTS.items():
            ctx = browser.new_context(device_scale_factor=1, **opts)
            try:
                page = ctx.new_page()
                i = 0
                while i < len(pages):  # 첫 화면에서 찾은 글·분류 주소가 뒤에 붙습니다.
                    url = pages[i]
                    i += 1
                    data = _open(page, url, stems)
                    if data is None:
                        continue
                    for item in data["images"]:
                        fw, fh, stretched = visible_fraction(
                            item["w"], item["h"], item["nw"], item["nh"], item["fit"], canvas_ratio
                        )
                        views.append(View(
                            page=url, viewport=name, selector=selector_for(item["chain"]),
                            box_w=item["w"], box_h=item["h"], nat_w=item["nw"], nat_h=item["nh"],
                            fit=item["fit"], src=item["src"], fw=fw, fh=fh, stretched=stretched,
                        ))
                    if url == home and not discovered:
                        discovered = True
                        pages.extend(_more_pages(home, data))
            finally:
                ctx.close()
        return views
    finally:
        if owned:
            try:
                if browser is not None:
                    browser.close()
            finally:
                pw.stop()


def _open(page: Any, url: str, stems: list[str] | None = None) -> dict | None:
    try:
        page.goto(_bust(url), wait_until="load", timeout=45_000)
        # 지연 로딩 이미지를 깨우려고 끝까지 내렸다가 올립니다.
        page.evaluate(
            "async () => { for (let y = 0; y < document.body.scrollHeight; y += 600) "
            "{ window.scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); } window.scrollTo(0, 0); }"
        )
        page.wait_for_timeout(800)
        return page.evaluate(_MEASURE_JS, list(stems or []))
    except Exception as exc:  # 한 페이지가 안 열려도 나머지는 봅니다.
        log.warning("페이지를 열지 못했습니다 (%s): %s", url, exc)
        return None


def _more_pages(home: str, data: dict) -> list[str]:
    """첫 화면에서 글 하나와 분류 목록 하나를 고릅니다."""
    host = urlparse(home).netloc
    base_path = urlparse(home).path
    post = next((i["link"] for i in data["images"] if i.get("link")
                 and urlparse(i["link"]).netloc == host and i["link"].rstrip("/") + "/" != home), "")
    cat = next((u for u in data["links"] if urlparse(u).netloc == host
                and urlparse(u).path.startswith(base_path) and "/category/" in u), "")
    return [u for u in (post, cat) if u]


# ── 고치기 (Code Snippets) ──────────────────────────────────────────


@dataclass
class FixResult:
    applied: bool
    message: str
    snippet_id: int | None = None
    rules: dict[str, str] = field(default_factory=dict)


class SiteCSS:
    """Code Snippets 플러그인의 `<head>` HTML 스니펫 하나로 CSS 를 관리합니다.

    워드프레스 기본 '추가 CSS'(사용자 정의하기)는 REST 로 쓸 수 없고, 전역 스타일의
    CSS 는 클래식 테마에서 화면에 나오지 않습니다(대세에서 확인). 그래서 이 길을 씁니다.
    """

    def __init__(self, base_url: str, user: str, password: str, session: requests.Session | None = None):
        self.api = base_url.rstrip("/") + "/wp-json"
        self.s = session or requests.Session()
        self.s.auth = (user, password)

    def _call(self, method: str, path: str, **kw) -> Any:
        r = self.s.request(method, self.api + path, timeout=120, **kw)
        if r.status_code >= 400:
            raise ViewError(f"{method} {path} → {r.status_code}: {r.text[:300]}")
        return r.json()

    def plugin_status(self) -> str:
        """'active' · 'inactive' · '' (없음)."""
        for p in self._call("GET", "/wp/v2/plugins"):
            if str(p.get("plugin", "")).startswith(SNIPPET_PLUGIN + "/"):
                return str(p.get("status", ""))
        return ""

    def ensure_plugin(self, install: bool) -> None:
        status = self.plugin_status()
        if status == "active":
            return
        if not install:
            what = "꺼져 있습니다" if status else "설치돼 있지 않습니다"
            raise ViewError(
                f"Code Snippets 플러그인이 {what}. 사람이 승인한 뒤 `fix … --install-plugin` 으로 "
                "설치·활성화하거나, 워드프레스 관리자 → 외모 → 사용자 정의하기 → 추가 CSS 에 아래 CSS 를 넣으세요."
            )
        if status:
            self._call("POST", f"/wp/v2/plugins/{SNIPPET_PLUGIN}/{SNIPPET_PLUGIN}", json={"status": "active"})
        else:
            self._call("POST", "/wp/v2/plugins", json={"slug": SNIPPET_PLUGIN, "status": "active"})

    def find_snippet(self) -> dict | None:
        for sn in self._call("GET", "/code-snippets/v1/snippets"):
            name = str(sn.get("name", ""))
            if sn.get("trashed"):
                continue
            if name == SNIPPET_NAME or (name.startswith("리드젠랩") and "썸네일" in name) \
                    or STYLE_ID in str(sn.get("code", "")):
                return sn
        return None

    def apply(self, new_rules: dict[str, str], install: bool = False) -> FixResult:
        self.ensure_plugin(install)
        current = self.find_snippet()
        rules = rules_in(current.get("code", "")) if current else {}
        merged = {**rules, **new_rules}
        if current and merged == rules and current.get("active"):
            return FixResult(False, "이미 같은 CSS 가 들어 있습니다", current.get("id"), merged)
        body = {
            "name": SNIPPET_NAME,
            "desc": "목록·카드 칸에서 썸네일이 잘리지 않고 전체 보이게 합니다. "
                    "리드젠랩 자동화(notionwp.thumb_view)가 관리합니다.",
            "code": style_html(merged),
            "scope": "head-content",
            "active": True,
        }
        if current:
            sn = self._call("PUT", f"/code-snippets/v1/snippets/{current['id']}", json=body)
        else:
            sn = self._call("POST", "/code-snippets/v1/snippets", json=body)
        return FixResult(True, "CSS 를 넣었습니다", sn.get("id"), merged)


# ── 한 고객사 처리 ──────────────────────────────────────────────────


@dataclass
class Report:
    client: str
    base_url: str
    findings: list[Finding] = field(default_factory=list)
    after: list[Finding] = field(default_factory=list)
    fix: FixResult | None = None
    error: str = ""
    css: dict[str, str] = field(default_factory=dict)

    @property
    def bad(self) -> list[Finding]:
        return [f for f in self.findings if f.bad]

    @property
    def still_bad(self) -> list[Finding]:
        src = self.after if self.after else self.findings
        return [f for f in src if f.bad and f.is_card]

    @property
    def needs_person(self) -> bool:
        return bool(self.error) or bool(self.still_bad)

    @property
    def empty(self) -> bool:
        """잴 썸네일이 없었다(글이 아직 없음 등). 다음 회차에 다시 봅니다."""
        return not self.findings and not self.error

    def lines(self) -> list[str]:
        out: list[str] = []
        if not self.findings and not self.error:
            out.append("썸네일(대표 이미지)을 찾지 못했습니다 — 글이 아직 없거나 테마가 배경 이미지로 그립니다")
        for f in self.findings:
            mark = "✂️" if f.bad else ("ℹ️" if f.stretched else "✅")
            out.append(f"{mark} {f.describe()}")
        if self.fix:
            out.append(("🛠 " if self.fix.applied else "· ") + f"{self.fix.message} (스니펫 #{self.fix.snippet_id})")
        if self.after:
            for f in self.after:
                if any(f.selector == b.selector for b in self.bad):
                    out.append(f"{'✅' if not f.bad else '❌'} 고친 뒤: {f.describe()}")
        if self.error:
            out.append(f"❌ {self.error}")
        if self.css and self.needs_person:
            out.append("넣을 CSS: " + "".join(f"{s}{{{d}}}" for s, d in self.css.items()))
        big = [f for f in self.bad if not f.is_card]
        if big:
            crops = suggest_view_crops(self.findings)
            out.append(
                "ℹ️ 큰 이미지(글 상단 커버 등)는 CSS 로 바꾸지 않습니다. 디자인 파일 view_crops 에 "
                f"{crops} 를 넣어 글자가 잘리지 않게 맞추세요"
            )
        return out


def check_site(
    client: str,
    base_url: str,
    *,
    canvas_ratio: float | None,
    background: str,
    credentials: tuple[str, str] | None,
    fix: bool,
    install_plugin: bool = False,
    measurer=measure,
    site_css: SiteCSS | None = None,
) -> Report:
    rep = Report(client, base_url)
    try:
        rep.findings = group(measurer(base_url, canvas_ratio=canvas_ratio))
    except Exception as exc:
        rep.error = f"사이트를 재지 못했습니다: {exc}"
        return rep

    targets = [f for f in rep.findings if f.bad and f.is_card]
    rep.css = dict(rule_for(f.selector, background) for f in targets)
    if not targets or not fix:
        return rep
    if credentials is None and site_css is None:
        rep.error = "워드프레스 계정이 없어 CSS 를 넣지 못했습니다"
        return rep
    try:
        css = site_css or SiteCSS(base_url, *credentials)
        rep.fix = css.apply(rep.css, install=install_plugin)
    except ViewError as exc:
        rep.error = str(exc)
        return rep
    try:
        rep.after = group(measurer(base_url, canvas_ratio=canvas_ratio))
    except Exception as exc:
        rep.error = f"고친 뒤 다시 재지 못했습니다: {exc}"
    return rep


# ── 실행 ────────────────────────────────────────────────────────────


def _design_bits(client: str) -> tuple[float | None, str]:
    from . import designs

    try:
        d = designs.load(client)
    except Exception:
        d = None
    if d is None:
        return None, DEFAULT_BG
    ratio = d.width / d.height if d.width and d.height else None
    bg = getattr(d.palette, "background", "") or DEFAULT_BG
    return ratio, bg


def _targets(name_or_url: str, token: str | None) -> list[tuple[str, str, Any]]:
    """[(고객사, 워드프레스 주소, cfg|None)]."""
    if name_or_url.startswith("http"):
        return [(urlparse(name_or_url).netloc, name_or_url.rstrip("/"), None)]
    from .registry import load_clients

    if not token:
        raise ViewError("NOTION_TOKEN 이 없어 고객사 설정표를 읽지 못합니다. 주소(https://…)로 넘겨 주세요.")
    cfgs = load_clients(token, only=name_or_url, platform="wordpress")
    return [(c.client, c.wordpress.base_url, c) for c in cfgs]


def _log_row(cfg: Any, rep: Report, token: str) -> None:
    from dataclasses import replace

    from .notion_api import NotionClient
    from .runlog import RunLogger, Summary

    result = "실패" if rep.needs_person else "성공"
    count = len(rep.fix.rules) if rep.fix and rep.fix.applied else 0
    detail = "\n".join(rep.lines())
    RunLogger(replace(cfg.run_log, stage=STAGE), cfg.client, NotionClient(token, cfg.notion)).write(
        [], summary=Summary(result=result, count=count, detail=detail)
    )


def existing_clients(path: Any = None) -> set[str]:
    """점검하지 않는 기존 고객사(defaults.json `thumb_view.existing_clients`)."""
    import json
    from pathlib import Path

    from .registry import DEFAULTS_PATH

    try:
        raw = json.loads(Path(path or DEFAULTS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(x).strip() for x in (raw.get("thumb_view") or {}).get("existing_clients", []) if str(x).strip()}


def done_in_log(cfg: Any, notion: Any) -> bool:
    """이 고객사가 이미 점검을 통과했는가 — 실행 로그에 이 단계의 '성공' 줄이 있으면 끝난 것.

    상태를 저장소에 두면 루틴이 커밋해야 해서, 이미 남기고 있는 실행 로그를 기록으로 씁니다.
    다시 재고 싶으면 그 줄을 지우거나 `check`/`fix` 로 직접 돌리면 됩니다.
    """
    rl = cfg.run_log
    if not rl.database_id:
        return False
    flt = {"and": [
        {"property": rl.prop("stage"), "select": {"equals": STAGE}},
        {"property": rl.prop("result"), "select": {"equals": "성공"}},
        {"property": rl.prop("client"), "rich_text": {"equals": cfg.client}},
    ]}
    try:
        data = notion._request("POST", f"/databases/{rl.database_id}/query",
                               json={"filter": flt, "page_size": 1})
    except Exception as exc:  # 기록을 못 읽으면 한 번 더 재는 편이 낫습니다.
        log.warning("실행 로그를 읽지 못했습니다(%s) — 다시 잽니다", exc)
        return False
    return bool(data.get("results"))


def main(argv: list[str] | None = None) -> int:
    import os

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser(prog="python -m notionwp.thumb_view", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "fix"):
        p = sub.add_parser(name)
        p.add_argument("target", help="고객사 이름(설정표) 또는 블로그 주소 https://…")
        p.add_argument("--install-plugin", action="store_true",
                       help="Code Snippets 가 없으면 설치·활성화까지 합니다(사람 승인 후)")
        p.add_argument("--log", action="store_true", help="노션 실행 로그에도 남깁니다")
    p = sub.add_parser("audit", help="새 워드프레스 고객사(기존 고객사·점검 끝난 곳 제외)")
    p.add_argument("--client", default="", help="이름 일부로 한 곳만")
    p.add_argument("--fix", action="store_true", help="Code Snippets 가 켜져 있으면 바로 고칩니다")
    p.add_argument("--no-log", action="store_true", help="노션 실행 로그를 남기지 않습니다")
    args = ap.parse_args(argv)

    from .config import ConfigError, wp_credentials, load_secrets
    from .notion_api import NotionClient

    token = os.environ.get("NOTION_TOKEN", "")
    audit = args.cmd == "audit"
    if audit:
        targets = _targets(args.client, token) if args.client else _targets_all(token)
        do_fix, install, write_log = args.fix, False, not args.no_log
    else:
        targets = _targets(args.target, token)
        do_fix, install, write_log = args.cmd == "fix", args.install_plugin, args.log
    if not targets:
        print("대상 고객사가 없습니다")
        return 0

    skip = existing_clients() if audit else set()
    bad = False
    checked = 0
    for client, base_url, cfg in targets:
        if audit:
            if client in skip:
                log.debug("기존 고객사라 점검하지 않습니다: %s", client)
                continue
            if cfg is not None and token and done_in_log(cfg, NotionClient(token, cfg.notion)):
                log.debug("이미 점검을 마친 고객사: %s", client)
                continue
        checked += 1
        print(f"━━━ {client} ({base_url}) ━━━")
        ratio, bg = _design_bits(client)
        creds = None
        if do_fix:
            try:
                creds = wp_credentials(base_url, load_secrets() if token else _no_secrets())
            except ConfigError as exc:
                print(f"  (계정 없음: {exc})")
        rep = check_site(client, base_url, canvas_ratio=ratio, background=bg,
                         credentials=creds, fix=do_fix, install_plugin=install)
        for line in rep.lines():
            print("  " + line)
        if rep.empty:
            print("  → 아직 잴 글이 없어 다음 회차에 다시 봅니다")
            continue
        if rep.needs_person:
            bad = True
        # '성공' 줄이 남으면 그 고객사는 다음부터 점검하지 않습니다. '실패' 는 고칠 때까지 매 회차 남습니다.
        if write_log and cfg is not None and token:
            _log_row(cfg, rep, token)
    if audit and not checked:
        print("점검할 새 고객사가 없습니다")
    return 1 if bad else 0


def _targets_all(token: str) -> list[tuple[str, str, Any]]:
    from .registry import load_clients

    if not token:
        raise ViewError("NOTION_TOKEN 이 없어 고객사 설정표를 읽지 못합니다.")
    return [(c.client, c.wordpress.base_url, c) for c in load_clients(token, platform="wordpress")]


def _no_secrets():
    from .config import Secrets

    return Secrets(notion_token="")


if __name__ == "__main__":
    sys.exit(main())
