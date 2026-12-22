"""상세페이지 렌더러 — 섹션 구조 JSON + 고객사 디자인 → 붙여넣기용 HTML.

    python3 detail-page/render.py detail-page/content/<원고>.json [-o out.html]

고객사 색·로고는 notion-wp-publish/designs/<고객사>.json 을 씁니다.
이미지 값이 "asset:<이름>" 이면 detail-page/assets/<이름>.webp 를 출력 폴더 assets/ 로 복사해
상대 경로로 겁니다(발행 단계에서 미디어 라이브러리 주소로 바뀔 자리).

출력: <이름>.html (미리보기) · <이름>.fragment.html (워드프레스 '사용자 정의 HTML' 블록용).
스타일은 .dp 안에만 걸리고, JS 가 없어도 모든 내용이 보입니다.
AEO/GEO 를 위해 MedicalWebPage·FAQPage 구조화 데이터(JSON-LD)를 함께 넣습니다.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESIGNS = ROOT.parent / "notion-wp-publish" / "designs"
ASSETS = ROOT / "assets"
_used: set[str] = set()


def esc(s: str) -> str:
    return html.escape(s or "").replace("\n", "<br>")


def src(v: str) -> str:
    if v.startswith("asset:"):
        _used.add(v[6:])
        return f"assets/{v[6:]}.webp"
    return v


def img(s: str, alt: str, cls: str = "", lazy: bool = True) -> str:
    return (f'<img class="{cls}" src="{html.escape(src(s))}" alt="{html.escape(alt)}"'
            f'{" loading=\"lazy\"" if lazy else ""} decoding="async">')


def head(s: dict, cls: str = "", h: str = "h2") -> str:
    lead = f'<p class="dp-lead">{esc(s["lead"])}</p>' if s.get("lead") else ""
    return (f'<header class="dp-head {cls}" data-r><p class="dp-en">{esc(s["en"])}<i></i></p>'
            f'<{h} class="dp-title">{esc(s["title"])}</{h}>{lead}</header>')


def src_line(text: str | None) -> str:
    return f'<p class="dp-src">{esc(text)}</p>' if text else ""


def table(t: dict, cls: str = "") -> str:
    th = "".join(f'<th scope="col">{esc(c)}</th>' for c in t["cols"])
    rows = "".join("<tr>" + "".join(
        (f'<th scope="row">{esc(c)}</th>' if i == 0 else f"<td>{esc(c)}</td>") for i, c in enumerate(r)) + "</tr>"
        for r in t["rows"])
    return f'<div class="dp-table-wrap {cls}" data-r><table class="dp-table"><thead><tr>{th}</tr></thead><tbody>{rows}</tbody></table></div>'


# ── 섹션 ────────────────────────────────────────────────────

def r_hero(s, ctx):
    tags = "".join(f"<li>#{esc(t)}</li>" for t in s["tags"])
    meta = "".join(f'<li><span>{esc(m["k"])}</span>{esc(m["v"])}</li>' for m in s["meta"])
    return f"""
<section class="dp-hero">
  <div class="dp-hero-bg" aria-hidden="true">{img(s['bg'], '', lazy=False)}</div>
  <div class="dp-hero-in">
    {ctx['logo_white']}
    <p class="dp-hero-en" data-r>{esc(s['en'])}</p>
    <p class="dp-hero-kicker" data-r style="--d:1">{esc(s['kicker'])}</p>
    <h1 class="dp-hero-title" data-r style="--d:2">{esc(s['title'])}</h1>
    <p class="dp-hero-sub" data-r style="--d:3">{esc(s['subtitle'])}</p>
    <ul class="dp-hero-tags" data-r style="--d:4">{tags}</ul>
  </div>
  <ul class="dp-hero-meta" data-r style="--d:5">{meta}</ul>
</section>"""


def seal(text: str) -> str:
    t = html.escape(text * 2)
    return f"""<div class="dp-seal" aria-hidden="true"><svg viewBox="0 0 200 200"><defs><path id="dpc" d="M100,100 m-78,0 a78,78 0 1,1 156,0 a78,78 0 1,1 -156,0"/></defs>
<text><textPath href="#dpc" textLength="485">{t}</textPath></text></svg><span>{ctx_logo_mark}</span></div>"""


ctx_logo_mark = ""


def r_prologue(s, ctx):
    info = "".join(f'<li><span>{esc(x["k"])}</span><b>{esc(x["v"])}</b></li>' for x in s["info"])
    return f"""
<section class="dp-sec dp-ivory dp-prologue">
  <div class="dp-wrap">
    <header class="dp-head" data-r><p class="dp-en dp-en-xl">{esc(s['en'])}<i></i></p><h2 class="dp-title">{esc(s['title'])}</h2></header>
    <div class="dp-answer" data-r><span class="dp-answer-k">요약 답변</span><p>{esc(s['answer'])}</p></div>
    <p class="dp-body" data-r>{esc(s['body'])}</p>
    <ul class="dp-info" data-r>{info}</ul>
    <p class="dp-info-note">{esc(s['note'])}</p>
  </div>
  {seal(s['seal'])}
</section>"""


def r_answers(s, ctx):
    items = "".join(f'<div class="dp-qa" data-r style="--d:{i % 2}"><p class="dp-qa-n">{i + 1:02d}</p><h3>{esc(x["q"])}</h3><p>{esc(x["a"])}</p></div>'
                    for i, x in enumerate(s["items"]))
    return f"""
<section class="dp-sec dp-answers">
  <div class="dp-wrap">
    {head(s)}
    <div class="dp-qa-grid">{items}</div>
  </div>
</section>"""


def r_who(s, ctx):
    items = "".join(f'<li><b>{i + 1:02d}</b>{esc(x)}</li>' for i, x in enumerate(s["items"]))
    return f"""
<section class="dp-sec dp-who">
  <div class="dp-who-grid">
    <div class="dp-who-text">
      {head(s)}
      <ol class="dp-list" data-r>{items}</ol>
    </div>
    <figure class="dp-who-img" data-r>{img(s['image'], s['image_alt'])}</figure>
  </div>
</section>"""


def r_process(s, ctx):
    steps = "".join(f"""
      <li data-r style="--d:{i}">
        <figure>{img(x['img'], x['alt'])}</figure>
        <p class="dp-step-n">{esc(s.get('step_label', 'Step'))} {i + 1:02d}</p>
        <h3>{esc(x['t'])}</h3>
        <p>{esc(x['d'])}</p>
      </li>""" for i, x in enumerate(s["steps"]))
    return f"""
<section class="dp-sec dp-process">
  <p class="dp-watermark" aria-hidden="true">{esc(s.get("watermark", ""))}</p>
  <div class="dp-wrap">
    {head(s)}
    <ol class="dp-steps4">{steps}</ol>
    {f'<h3 class="dp-sub-title" data-r>{esc(s["table_title"])}</h3>' if s.get('table') else ''}
    {table(s['table'], 'dp-table-cmp') if s.get('table') else ''}
    {f'<p class="dp-note" data-r>{esc(s["note"])}</p>' if s.get('note') else ''}
  </div>
</section>"""


def r_timing(s, ctx):
    body = "".join(f"<p>{esc(p)}</p>" for p in s["body"])
    return f"""
<section class="dp-sec dp-timing">
  <div class="dp-timing-grid">
    <figure class="dp-timing-img" data-r>{img(s['image'], s['image_alt'])}</figure>
    <div class="dp-timing-text">
      {head(s)}
      <div class="dp-big" data-r><span class="dp-count" data-to="{esc(s['big'])}">{esc(s['big'])}</span><small>{esc(s['unit'])}</small></div>
      <p class="dp-big-label" data-r>{esc(s['big_label'])}</p>
      <div class="dp-body-stack" data-r>{body}</div>
      <p class="dp-point" data-r>{esc(s['point'])}</p>
      {src_line(s.get('source'))}
    </div>
  </div>
</section>"""


def r_evidence(s, ctx):
    stats = "".join(f"""
      <div class="dp-stat" data-r style="--d:{i}">
        <p class="dp-stat-v"><span class="dp-count" data-to="{x['value']}">{x['value']}</span><small>{esc(x['unit'])}</small></p>
        <div class="dp-hair"><span style="--w:{x['value']}%"></span></div>
        <p class="dp-stat-l">{esc(x['label'])}</p>
      </div>""" for i, x in enumerate(s["stats"]))
    return f"""
<section class="dp-sec dp-ivory dp-evidence">
  <div class="dp-wrap">
    {head(s)}
    <div class="dp-stats">{stats}</div>
    {src_line(s['stats_source'])}
    <p class="dp-note dp-center" data-r>{esc(s['stats_note'])}</p>
    <h3 class="dp-sub-title" data-r>{esc(s['table_title'])}</h3>
    {table(s['table'], 'dp-table-study')}
  </div>
</section>"""


def r_factors(s, ctx):
    factors = "".join(f'<li><span>{i + 1}</span>{esc(f)}</li>' for i, f in enumerate(s["factors"]))
    cases = "".join(f"""
      <div class="dp-case dp-case-{c['tone']}" data-r style="--d:{i}">
        <p class="dp-case-t">{esc(c['title'])}</p>
        <p class="dp-case-v"><span class="dp-count" data-to="{c['value']}">{c['value']}</span><small>%</small></p>
        <p class="dp-case-s">{esc(c['sub'])}</p>
      </div>""" for i, c in enumerate(s["cases"]))
    return f"""
<section class="dp-sec dp-forest">
  <div class="dp-wrap">
    {head(s)}
    <ol class="dp-factors" data-r>{factors}</ol>
    <div class="dp-cases">{cases}</div>
    {src_line(s['source'])}
    {(f'<h3 class="dp-sub-title" data-r>{esc(s["table_title"])}</h3>' + table(s['table'], 'dp-table-dark')) if s.get('table') else ''}
    <p class="dp-point dp-point-dark" data-r>{esc(s['point'])}</p>
  </div>
</section>"""


def r_selfcheck(s, ctx):
    cards = "".join(f"""
      <li data-r style="--d:{i}">
        <p class="dp-card-n">{i + 1:02d}</p>
        <figure>{img(g['img'], g['alt'])}</figure>
        <h3>{esc(g['g'])}</h3>
        <p>{esc(g['v'])}</p>
      </li>""" for i, g in enumerate(s["grades"]))
    tips = "".join(f"<li>{esc(t)}</li>" for t in s["tips"])
    return f"""
<section class="dp-sec dp-ivory dp-selfcheck">
  <div class="dp-wrap">
    {head(s)}
    <ol class="dp-cards4">{cards}</ol>
    <div class="dp-tips" data-r><h3>{esc(s['tips_title'])}</h3><ul>{tips}</ul></div>
    <p class="dp-note dp-center" data-r>{esc(s['note'])}</p>
  </div>
</section>"""


def r_timeline(s, ctx):
    steps = "".join(f"""
      <li data-r style="--d:{i}">
        <p class="dp-tl-when">{esc(x['when'])}</p>
        <p class="dp-tl-what">{esc(x['what'])}</p>
        <p class="dp-tl-check"><span>Check</span>{esc(x['check'])}</p>
      </li>""" for i, x in enumerate(s["steps"]))
    return f"""
<section class="dp-sec dp-timeline">
  <div class="dp-wrap">
    {head(s)}
    <ol class="dp-tl">{steps}</ol>
    <p class="dp-note" data-r>{esc(s['note'])}</p>
  </div>
</section>"""


def r_ifslow(s, ctx):
    steps = "".join(f'<li data-r style="--d:{i}"><span class="dp-num">{i + 1:02d}</span><div><h3>{esc(x["t"])}</h3><p>{esc(x["d"])}</p></div></li>'
                    for i, x in enumerate(s["steps"]))
    alerts = "".join(f"<li>{esc(a)}</li>" for a in s["alerts"])
    return f"""
<section class="dp-sec dp-ifslow">
  <div class="dp-wrap dp-split">
    <div>{head(s)}</div>
    <div>
      <ol class="dp-numlist">{steps}</ol>
      <div class="dp-alert" data-r><h3>{esc(s['alert_title'])}</h3><ul>{alerts}</ul></div>
    </div>
  </div>
</section>"""


def r_helps(s, ctx):
    items = "".join(f"""
      <li data-r style="--d:{i}">
        {f'<figure>{img(x["img"], x["alt"])}</figure>' if x.get('img') else f'<figure class="dp-fig-empty"><span>{esc(x.get("label", "Daily Care")).replace(" ", "<br>", 1)}</span></figure>'}
        <h3>{esc(x['t'])}</h3><p>{esc(x['d'])}</p>
      </li>""" for i, x in enumerate(s["items"]))
    return f"""
<section class="dp-sec dp-ivory dp-helps">
  <div class="dp-wrap">
    {head(s)}
    <ul class="dp-cards3">{items}</ul>
  </div>
</section>"""


def r_system(s, ctx):
    cards = "".join(f"""
      <li data-r style="--d:{i % 4}">
        <div class="dp-sys-t"><p class="dp-sys-en">{esc(x['en'])}</p><h3>{esc(x['t'])}</h3><p>{esc(x['d'])}</p></div>
        <figure>{img(x['img'], x['alt'])}</figure>
      </li>""" for i, x in enumerate(s["items"]))
    extra = "".join(f'<li><h3>{esc(x["t"])}</h3><p>{esc(x["d"])}</p></li>' for x in s["extra"])
    return f"""
<section class="dp-sec dp-system">
  <div class="dp-wrap">
    <header class="dp-head dp-head-motto" data-r>
      <p class="dp-motto-k">{esc(s.get("motto_k", ""))}</p>
      <p class="dp-motto">{esc(s['en'])} <em>System</em></p>
      <h2 class="dp-title">{esc(s['title'])}</h2>
      <p class="dp-lead">{esc(s['lead'])}</p>
    </header>
    <ul class="dp-sys">{cards}</ul>
    <ul class="dp-sys-extra" data-r><li class="dp-badge">{esc(s['badge'])}</li>{extra}</ul>
  </div>
</section>"""


def r_doctor(s, ctx):
    career = "".join(f"<li>{esc(c)}</li>" for c in s["career"])
    return f"""
<section class="dp-sec dp-ivory dp-doctor">
  <div class="dp-wrap dp-doc-grid">
    <figure class="dp-doc-photo" data-r>{img(s['image'], s['image_alt'])}</figure>
    <div>
      <p class="dp-en" data-r>{esc(s['en'])}<i></i></p>
      <h2 class="dp-doc-name" data-r>{esc(s['name'])} <small>{esc(s['role'])}</small></h2>
      <blockquote class="dp-principle" data-r><span>진료 원칙</span>{esc(s['quote'])}</blockquote>
      <ul class="dp-career" data-r>{career}</ul>
    </div>
  </div>
</section>"""


def r_faq(s, ctx):
    items = "".join(f'<details data-r><summary><b>Q.</b><span>{esc(x["q"])}</span><i></i></summary><div class="dp-faq-a"><b>A.</b><p>{esc(x["a"])}</p></div></details>'
                    for x in s["items"])
    return f"""
<section class="dp-sec dp-faq-sec">
  <div class="dp-wrap dp-split">
    <div>{head(s)}</div>
    <div class="dp-faq">{items}</div>
  </div>
</section>"""


def r_outro(s, ctx):
    cards = "".join(f"""
      <a class="dp-outro-card" href="{html.escape(c['href'])}" target="_blank" rel="noopener" data-r style="--d:{i}">
        {img(c['img'], c['alt'])}<span class="dp-outro-en">{esc(c['en'])}</span><strong>{esc(c['t'])}</strong>
      </a>""" for i, c in enumerate(s["cards"]))
    return f"""
<section class="dp-outro">
  <div class="dp-outro-hero">
    <div class="dp-outro-bg" aria-hidden="true">{img(s['bg'], '')}</div>
    <div class="dp-outro-in" data-r>
      {ctx['logo_white']}
      <h2 class="dp-outro-title">{esc(s['title'])}</h2>
      <p>{esc(s['sub'])}</p>
    </div>
  </div>
  <div class="dp-outro-cards">{cards}</div>
</section>"""


def r_cta(s, ctx):
    btns = "".join(f'<a class="dp-btn{" dp-btn-p" if b.get("primary") else ""}" href="{html.escape(b["href"])}" target="_blank" rel="noopener">{esc(b["label"])}</a>'
                   for b in s["buttons"])
    hours = "".join(f'<li><span>{esc(h["k"])}</span><b>{esc(h["v"])}</b></li>' for h in s["hours"])
    return f"""
<section class="dp-cta">
  <div class="dp-wrap dp-cta-grid">
    <div data-r>
      <p class="dp-en">Reservation<i></i></p>
      <h2 class="dp-title">{esc(s['title'])}</h2>
      <p class="dp-cta-sub">{esc(s['sub'])}</p>
      <div class="dp-btns">{btns}</div>
    </div>
    <div class="dp-cta-info" data-r style="--d:1">
      <p class="dp-cta-k">대표전화</p>
      <a class="dp-phone" href="tel:{s['phone']}">{esc(s['phone'])}</a>
      <ul class="dp-hours">{hours}</ul>
      <p class="dp-addr">{esc(s['address'])}</p>
    </div>
  </div>
</section>"""


def r_references(s, ctx):
    refs = "".join(f'<li><a href="{html.escape(r["href"])}" target="_blank" rel="noopener">{esc(r["t"])}</a></li>' for r in s["items"])
    seo = ctx["seo"]
    related = "".join(f'<li><a href="{html.escape(r["href"])}" target="_blank" rel="noopener">{esc(r["t"])}</a></li>' for r in s.get("related", []))
    related = f'<h3>함께 읽으면 좋은 글</h3><ul class="dp-related">{related}</ul>' if related else ""
    return f"""
<section class="dp-refs"><div class="dp-wrap">
  <p class="dp-byline">작성 {esc(seo['author'])} · 의학 감수 {esc(seo['reviewer'])} {esc(seo['reviewer_title'].split(',')[0].replace('참포도나무병원 ', ''))} · 최초 게시 {seo['published']} · 최종 업데이트 {seo['updated']}</p>
  {related}
  <h3>References</h3><ol>{refs}</ol>
  <p>{esc(s['disclaimer'])}</p>
</div></section>"""


RENDER = {k[2:]: v for k, v in globals().items() if k.startswith("r_")}


def jsonld_graph(content: dict) -> list:
    seo = content["seo"]
    faq = next((s for s in content["sections"] if s["type"] == "faq"), None)
    graph = [{
        "@type": "MedicalWebPage",
        "name": seo["title"], "description": seo["description"], "inLanguage": "ko-KR",
        "datePublished": seo["published"], "dateModified": seo["updated"], "lastReviewed": seo.get("reviewed", seo["updated"]),
        "about": {"@type": "MedicalCondition", "name": seo["condition"]},
        "author": {"@type": "Organization", "name": seo["author"]},
        "reviewedBy": {"@type": "Physician", "name": seo["reviewer"], "jobTitle": seo["reviewer_title"]},
        "publisher": {"@type": "Hospital", "name": content["client"], **content.get("publisher", {})},
        "citation": [r["href"] for s in content["sections"] if s["type"] == "references" for r in s["items"]],
    }]
    if faq:
        graph.append({"@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": x["q"], "acceptedAnswer": {"@type": "Answer", "text": x["a"]}} for x in faq["items"]]})
    return [dict({"@context": "https://schema.org"}, **g) for g in graph]


def jsonld(content: dict) -> str:
    graph = [{k: v for k, v in g.items() if k != "@context"} for g in jsonld_graph(content)]
    return '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False) + "</script>"




def scope_css(css: str, root: str = "#dp") -> str:
    """Prefix every selector with an id and mark declarations !important so theme rules
    (e.g. `.entry-content h2`, or the theme's own `!important` margins) can't win.

    `.dp…` selectors become `#dp…`; other selectors get `#dp ` in front. Keyframes and
    selectors that already mention `body` are left alone."""
    import re
    out, i, depth_kf = [], 0, 0
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    tokens = re.split(r"([{}])", css)
    stack = []
    buf = ""
    for t in tokens:
        if t == "{":
            sel = buf.strip()
            if sel.startswith("@"):
                stack.append("kf" if "keyframes" in sel else "at")
                out.append(sel + "{")
            elif "kf" in stack:
                stack.append("rule"); out.append(sel + "{")
            else:
                stack.append("rule")
                parts = []
                for one in re.split(r",(?![^()]*\))", sel):
                    one = one.strip()
                    if not one or one.startswith("body") or one.startswith("html"):
                        parts.append(one)
                    elif re.match(r"\.dp(?![-\w])", one):
                        parts.append(root + one[3:])
                    else:
                        parts.append(f"{root} {one}")
                out.append(",".join(parts) + "{")
            buf = ""
        elif t == "}":
            if stack and stack[-1] == "rule" and "kf" not in stack:
                buf = ";".join(d if (not d.strip() or "!important" in d) else d.rstrip() + "!important"
                               for d in buf.split(";"))
            out.append(buf + "}"); buf = ""
            if stack: stack.pop()
        else:
            buf += t
    out.append(buf)
    return "".join(out)


RESET = (".dp :is(h1,h2,h3,h4,h5,h6,p,ul,ol,li,blockquote,figure,table,thead,tbody,tr,th,td,a,span,b,small,em,strong,details,summary)"
         "{color:inherit;font-family:inherit;letter-spacing:inherit;text-transform:none;text-decoration:none;"
         "background:none;border:0;box-shadow:none;list-style:none;text-indent:0}"
         ".dp :is(h1,h2,h3,h4,h5,h6,p,li,blockquote,summary,figure)::before,"
         ".dp :is(h1,h2,h3,h4,h5,h6,p,li,blockquote,summary,figure)::after{content:none}"
         ".dp li::marker{content:none}")

CSS = (ROOT / "template.css").read_text()
JS = (ROOT / "template.js").read_text()


def motion_assets() -> tuple[str, str]:
    """모션 시범판: 검증해 둔 vendor 라이브러리를 전역을 건드리지 않게 감싸 넣는다 (vendor/VENDOR.md)."""
    v = ROOT / "vendor"
    rd = lambda n: (v / n).read_text()
    libs = ("window.__dpMotion=(function(){var M={},w=window,had='GreenSockGlobals' in w,g=w.GreenSockGlobals;w.GreenSockGlobals={};"
            "(function(){var module={exports:{}},exports=module.exports,define;" + rd("gsap.min.js") + "\n;M.gsap=exports.gsap||exports.default})();"
            "var hg='gsap' in w,tg=w.gsap;w.gsap=undefined;"
            "(function(){var module={exports:{}},exports=module.exports,define;" + rd("ScrollTrigger.min.js") + "\n;M.ScrollTrigger=exports.ScrollTrigger||exports.default})();"
            "if(hg)w.gsap=tg;else delete w.gsap;"
            "if(had)w.GreenSockGlobals=g;else delete w.GreenSockGlobals;"
            "(function(){var globalThis={};" + rd("lenis.min.js") + "\n;M.Lenis=globalThis.Lenis})();"
            "(function(){" + rd("swiper-bundle.min.js") + "\n;M.Swiper=Swiper})();"
            "return M})();")
    return (ROOT / "motion.css").read_text(), libs + "\n" + (ROOT / "motion.js").read_text()
FONTS = ('<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/wanteddev/wanted-sans@v1.0.3/packages/wanted-sans/fonts/webfonts/variable/split/WantedSansVariable.min.css">'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;0,500;1,300;1,400&display=swap">')


def render(content: dict, embed_jsonld: bool = True) -> tuple[str, str]:
    global ctx_logo_mark
    design = json.loads((DESIGNS / f"{content['client']}.json").read_text())
    p = design["palette"]
    tokens = f".dp{{--accent:{p['accent']};--brand:{p['brand']}}}"
    b64 = base64.b64encode((DESIGNS / "logos" / design["logo"]).read_bytes()).decode()
    uri = f"data:{design['logo_mime']};base64,{b64}"
    alt = html.escape(content["client"])
    ctx = {"seo": content["seo"],
           "logo": f'<img class="dp-logo" src="{uri}" alt="{alt}">',
           "logo_white": f'<img class="dp-logo dp-logo-w" src="{uri}" alt="{alt}">'}
    ctx_logo_mark = f'<img src="{uri}" alt="">'
    body = "".join(RENDER[s["type"]](s, ctx) for s in content["sections"])
    motion_css, motion_js = ("", "")
    if content.get("motion"):
        mc, mj = motion_assets()
        motion_css, motion_js = mc, f"<script>{mj}</script>"
    hide = "".join(f"body:has(#dp) {sel}{{display:none!important}}" for sel in design.get("detail_page", {}).get("hide", []))
    fragment = (f'{FONTS}<style>{scope_css(tokens + RESET + CSS)}{hide}{motion_css}</style>{jsonld(content) if embed_jsonld else ''}\n<article class="dp" id="dp">{body}\n'
                f'<script>{JS}</script>{motion_js}</article>')
    doc = (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{html.escape(content["seo"]["title"])}</title>'
           f'<meta name="description" content="{html.escape(content["seo"]["description"])}">'
           f'<style>body{{margin:0;background:#fff}}</style></head><body>{fragment}</body></html>')
    return fragment, doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    ap.add_argument("-o", "--out")
    ap.add_argument("--motion", action="store_true", help="모션 시범판(GSAP·Lenis·Swiper)으로 렌더")
    a = ap.parse_args()
    srcf = Path(a.content)
    content = json.loads(srcf.read_text())
    if a.motion:
        content["motion"] = True
    fragment, doc = render(content)
    out = Path(a.out) if a.out else ROOT / "out" / f"{srcf.stem}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    out.with_suffix(".fragment.html").write_text(fragment)
    (out.parent / "assets").mkdir(exist_ok=True)
    for name in sorted(_used):
        f = ASSETS / f"{name}.webp"
        if f.exists():
            shutil.copy2(f, out.parent / "assets" / f.name)
        else:
            print(f"경고: 이미지 없음 {f}")
    print(out)


if __name__ == "__main__":
    main()
