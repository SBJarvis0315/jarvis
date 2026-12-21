"""상세페이지 렌더러 — 섹션 구조 JSON + 고객사 디자인 → 붙여넣기용 HTML.

    python3 detail-page/render.py detail-page/content/<원고>.json [-o out.html]

고객사 색·로고는 notion-wp-publish/designs/<고객사>.json 을 그대로 씁니다.
이미지 값이 "asset:<이름>" 이면 detail-page/assets/<이름>.webp 를 출력 폴더의 assets/ 로
복사해 상대 경로로 겁니다(발행 단계에서 미디어 라이브러리 주소로 바뀔 자리).

출력: <이름>.html (미리보기 문서) · <이름>.fragment.html (워드프레스 '사용자 정의 HTML' 블록용).
스타일은 .dp 안에만 걸리고, JS 가 없어도 모든 내용이 보입니다.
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
_used_assets: set[str] = set()


def esc(s: str) -> str:
    return html.escape(s or "").replace("\n", "<br>")


def src(v: str) -> str:
    if v.startswith("asset:"):
        name = v[6:]
        _used_assets.add(name)
        return f"assets/{name}.webp"
    return v


def img(s: str, alt: str, cls: str = "", eager: bool = False) -> str:
    return (f'<img class="{cls}" src="{html.escape(src(s))}" alt="{html.escape(alt)}"'
            f'{"" if eager else " loading=\"lazy\""} decoding="async">')


def head(sec: dict, cls: str = "") -> str:
    num = f'<span class="dp-num">{esc(sec["num"])}</span>' if sec.get("num") else ""
    lead = f'<p class="dp-lead">{esc(sec["lead"])}</p>' if sec.get("lead") else ""
    return (f'<header class="dp-head {cls}" data-r><p class="dp-label">{num}<em>{esc(sec.get("label", ""))}</em></p>'
            f'<h2 class="dp-h2">{esc(sec["title"])}</h2>{lead}</header>')


def source(sec: dict) -> str:
    return f'<p class="dp-source">Source — {esc(sec["source"])}</p>' if sec.get("source") else ""


def bg(sec: dict, cls: str = "") -> str:
    return (f'<div class="dp-bg {cls}" aria-hidden="true"><img src="{html.escape(src(sec["bg"]))}" alt="" '
            f'loading="lazy" data-px="0.12"></div>') if sec.get("bg") else ""


ICON = {
    "mri": '<path d="M4 12a8 8 0 1 0 16 0 8 8 0 0 0-16 0Zm4 0a4 4 0 1 0 8 0 4 4 0 0 0-8 0Z"/>',
    "wave": '<path d="M2 12h4l2-6 4 12 3-9 2 3h5"/>',
    "walk": '<path d="M13 4a1.5 1.5 0 1 0 0 .01M10 21l2-6 3 3v3M8 12l3-4 3 2 3 1M11 8l-1 5"/>',
    "team": '<path d="M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm8 0a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM2 20c0-3 3-5 6-5s6 2 6 5M14 15c3 0 8 1 8 5"/>',
    "scope": '<path d="M4 20 14 10M14 10l3-6 3 3-6 3M6 14l4 4"/>',
    "leaf": '<path d="M5 19C5 10 11 5 20 4c-1 9-6 15-15 15ZM5 19l7-7"/>',
}
SYS_ICONS = ["mri", "wave", "walk", "team", "scope", "leaf"]


def icon(name: str) -> str:
    return (f'<svg class="dp-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON[name]}</svg>')


# ── 섹션별 렌더 ──────────────────────────────────────────────

def r_hero(s, d, logo):
    tags = "".join(f"<li>#{esc(t)}</li>" for t in s.get("tags", []))
    words = "".join(f"<span>{esc(w)}</span><i>✦</i>" for w in s.get("marquee", [])) * 3
    return f"""
<section class="dp-hero">
  <div class="dp-hero-bg" aria-hidden="true"><img src="{html.escape(src(s['bg']))}" alt="" data-px="0.18" fetchpriority="high"></div>
  <div class="dp-hero-in">
    {logo}
    <p class="dp-hero-en" data-r>{esc(s['eyebrow'])}</p>
    <h1 class="dp-h1" data-r style="--d:1">{esc(s['title'])}</h1>
    <p class="dp-hero-sub" data-r style="--d:2">{esc(s['subtitle'])}</p>
    <ul class="dp-tags" data-r style="--d:3">{tags}</ul>
    <p class="dp-reviewer" data-r style="--d:4"><span></span>{esc(s.get('reviewer', ''))}</p>
  </div>
  <div class="dp-scroll" aria-hidden="true"><span></span>Scroll</div>
</section>
<div class="dp-marquee" aria-hidden="true"><div>{words}</div></div>"""


def r_summary(s, d, _):
    items = "".join(
        f'<li data-r style="--d:{i}"><span class="dp-sum-i">{i:02d}</span><div><strong>{esc(x["k"])}</strong><p>{esc(x["v"])}</p></div></li>'
        for i, x in enumerate(s["items"], 1))
    return f"""
<section class="dp-sec dp-summary">
  <div class="dp-wrap dp-sum-grid">
    <div class="dp-sum-title" data-r>
      <p class="dp-label"><em>{esc(s['label'])}</em></p>
      <h2 class="dp-h2">{esc(s['title'])}</h2>
      <p class="dp-sum-note">바쁘신 분은 이 네 줄만 기억하세요.</p>
    </div>
    <ol class="dp-sum-list">{items}</ol>
  </div>
</section>"""


def r_compare(s, d, _):
    cards = "".join(f"""
      <div class="dp-race-row" data-r style="--d:{i}">
        <div class="dp-race-top"><span class="dp-pill">{esc(c['tag'])}</span><strong>{esc(c['speed'])} 회복</strong></div>
        <div class="dp-race"><span style="--w:{c['bar']}%"></span></div>
        <p>{esc(c['body'])}</p>
      </div>""" for i, c in enumerate(s["cards"]))
    dp = s["depth"]
    scale = ["수 주", "수개월"]
    rows = "".join(f"""
      <div class="dp-depth-card" data-r style="--d:{i}">
        <span class="dp-depth-k">{esc(r['k'])}</span>
        <b class="dp-depth-t">{scale[i] if i < 2 else ''}</b>
        <p>{esc(r['v'])}</p>
      </div>""" for i, r in enumerate(dp["rows"]))
    return f"""
<section class="dp-sec">
  <div class="dp-wrap">
    {head(s, 'dp-left')}
    <div class="dp-split dp-split-media">
      <div class="dp-races">
        <div class="dp-race-legend"><span>수술 직후</span><span>시간 →</span></div>
        {cards}
      </div>
      <figure class="dp-media dp-media-round" data-r style="--d:1">{img(s['image'], s['image_alt'])}</figure>
    </div>
    <div class="dp-depth">
      <h3 class="dp-h4" data-r>{esc(dp['title'])}</h3>
      <div class="dp-depth-grid">{rows}</div>
      <p class="dp-note" data-r>{esc(dp['note'])}</p>
    </div>
  </div>
</section>"""


def r_feature(s, d, _):
    body = "".join(f"<p>{esc(p)}</p>" for p in s["body"])
    return f"""
<section class="dp-sec dp-feature">
  <div class="dp-wrap dp-split dp-split-rev">
    <figure class="dp-media dp-media-arch" data-r>{img(s['image'], s['image_alt'])}</figure>
    <div>
      {head(s, 'dp-left')}
      <div class="dp-big" data-r style="--d:1"><span class="dp-count" data-to="{esc(s['big'])}">{esc(s['big'])}</span><small>{esc(s['big_unit'])}</small></div>
      <p class="dp-big-label" data-r style="--d:2">{esc(s['big_label'])}</p>
      <div class="dp-body" data-r style="--d:3">{body}</div>
      {source(s)}
    </div>
  </div>
</section>"""


def ring(v: int, cls: str = "") -> str:
    c = 2 * 3.14159 * 52
    return (f'<svg class="dp-ring {cls}" viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="52" class="dp-ring-bg"/>'
            f'<circle cx="60" cy="60" r="52" class="dp-ring-fg" style="--c:{c:.1f};--o:{c * (1 - v / 100):.1f}"/></svg>')


def r_stats(s, d, _):
    tiles = "".join(f"""
    <div class="dp-stat" data-r style="--d:{i}">
      <div class="dp-ring-wrap">{ring(x['value'])}
        <p class="dp-stat-v"><span class="dp-count" data-to="{x['value']}">{x['value']}</span><small>{esc(x['unit'])}</small></p>
      </div>
      <p class="dp-stat-l">{esc(x['label'])}</p>
    </div>""" for i, x in enumerate(s["stats"]))
    return f"""
<section class="dp-sec dp-tint dp-has-bg">
  {bg(s, 'dp-bg-soft')}
  <div class="dp-wrap">
    {head(s)}
    <div class="dp-stats">{tiles}</div>
    {source(s)}
    <p class="dp-note dp-center" data-r>{esc(s['note'])}</p>
  </div>
</section>"""


def r_versus(s, d, _):
    factors = "".join(f'<li><span>{i}</span>{esc(f)}</li>' for i, f in enumerate(s["factors"], 1))
    cases = "".join(f"""
      <div class="dp-vs-card dp-vs-{c['tone']}" data-r style="--d:{i}">
        <h3>{esc(c['title'])}</h3>
        <p class="dp-vs-v"><span class="dp-count" data-to="{c['value']}">{c['value']}</span><small>%</small></p>
        <div class="dp-bar"><span style="--w:{c['value']}%"></span></div>
        <p class="dp-vs-sub">{esc(c['sub'])}</p>
      </div>""" for i, c in enumerate(s["cases"]))
    return f"""
<section class="dp-sec dp-ink">
  <div class="dp-wrap">
    {head(s)}
    <ol class="dp-factors" data-r>{factors}</ol>
    <div class="dp-vs">{cases}<span class="dp-vs-mid">vs</span></div>
    {source(s)}
    <div class="dp-callout" data-r><em>Point</em><p>{esc(s['callout'])}</p></div>
  </div>
</section>"""


def r_selfcheck(s, d, _):
    n = len(s["grades"])
    grades = "".join(f"""
      <li data-r style="--d:{i}">
        <span class="dp-grade">{esc(g['g'])}</span>
        <span class="dp-dots">{''.join('<i class="on"></i>' if k < n - i else '<i></i>' for k in range(n))}</span>
        <p>{esc(g['v'])}</p>
      </li>""" for i, g in enumerate(s["grades"]))
    return f"""
<section class="dp-sec dp-tint">
  <div class="dp-wrap dp-split dp-sticky-split">
    <figure class="dp-media dp-media-tall dp-sticky" data-r>{img(s['image'], s['image_alt'])}</figure>
    <div>
      {head(s, 'dp-left')}
      <ol class="dp-grades">{grades}</ol>
      <p class="dp-note" data-r>{esc(s['note'])}</p>
    </div>
  </div>
</section>"""


def r_timeline(s, d, _):
    steps = "".join(f"""
      <li data-r style="--d:{i}">
        <span class="dp-tl-dot"></span>
        <p class="dp-tl-when">{esc(x['when'])}</p>
        <p class="dp-tl-what">{esc(x['what'])}</p>
        <p class="dp-tl-check"><b>Check</b>{esc(x['check'])}</p>
      </li>""" for i, x in enumerate(s["steps"]))
    return f"""
<section class="dp-sec dp-timeline">
  <div class="dp-tl-banner" aria-hidden="true">{bg(s)}</div>
  <div class="dp-wrap">
    {head(s)}
    <div class="dp-tl-track"><span class="dp-tl-fill"></span></div>
    <ol class="dp-tl">{steps}</ol>
    {source(s)}
  </div>
</section>"""


def r_steps(s, d, _):
    steps = "".join(f'<li data-r style="--d:{i}"><span class="dp-step-n">{i + 1:02d}</span><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></li>'
                    for i, x in enumerate(s["steps"]))
    helps = "".join(f'<li data-r style="--d:{i}"><span>{i + 1:02d}</span><div><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></div></li>'
                    for i, x in enumerate(s["helps"]))
    return f"""
<section class="dp-sec">
  <div class="dp-wrap">
    {head(s)}
    {f'<figure class="dp-media dp-media-wide" data-r>{img(s["image"], s["image_alt"])}</figure>' if s.get('image') else ''}
    <ol class="dp-steps">{steps}</ol>
    <div class="dp-warn" data-r><strong>!</strong><p>{esc(s['warning'])}</p></div>
    <div class="dp-helps-box">
      <figure class="dp-helps-img" data-r>{img(s['helps_image'], s['helps_image_alt'])}</figure>
      <div>
        <p class="dp-label" data-r><em>While Recovering</em></p>
        <h3 class="dp-h3" data-r>{esc(s['helps_title'])}</h3>
        <ul class="dp-helps">{helps}</ul>
      </div>
    </div>
  </div>
</section>"""


def r_system(s, d, _):
    items = "".join(f'<li data-r style="--d:{i % 3}">{icon(SYS_ICONS[i % 6])}<span>{i + 1:02d}</span><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></li>'
                    for i, x in enumerate(s["items"]))
    return f"""
<section class="dp-sec dp-dark">
  <div class="dp-wrap">
    {head(s)}
    <p class="dp-badge" data-r>{esc(s['badge'])}</p>
    <div class="dp-sys-media">
      <figure class="dp-media" data-r>{img(s['image'], s['image_alt'])}<figcaption>AI Gait Analysis</figcaption></figure>
      <figure class="dp-media" data-r style="--d:1">{img(s['image2'], s['image2_alt'])}<figcaption>Same-day MRI</figcaption></figure>
    </div>
    <ul class="dp-sys">{items}</ul>
  </div>
</section>"""


def r_doctor(s, d, _):
    career = "".join(f"<li>{esc(c)}</li>" for c in s["career"])
    return f"""
<section class="dp-sec dp-doctor">
  <div class="dp-wrap dp-doc-grid">
    <figure class="dp-doc-photo" data-r>{img(s['image'], s['image_alt'])}<span class="dp-doc-en">Spine<br>Neurosurgeon</span></figure>
    <div>
      <p class="dp-label" data-r><em>{esc(s['label'])}</em></p>
      <h2 class="dp-doc-name" data-r style="--d:1">{esc(s['name'])}<small>{esc(s['role'])}</small></h2>
      <p class="dp-principle" data-r style="--d:2"><b>진료 원칙</b>{esc(s['quote'])}</p>
      <ul class="dp-career" data-r style="--d:3">{career}</ul>
    </div>
  </div>
</section>"""


def r_faq(s, d, _):
    items = "".join(f'<details data-r style="--d:{min(i, 3)}"><summary><b>Q{i + 1:02d}</b><span>{esc(x["q"])}</span><i></i></summary><div class="dp-faq-a"><p>{esc(x["a"])}</p></div></details>'
                    for i, x in enumerate(s["items"]))
    return f"""
<section class="dp-sec dp-tint">
  <div class="dp-wrap dp-faq-grid">
    {head(s, 'dp-left dp-sticky')}
    <div class="dp-faq">{items}</div>
  </div>
</section>"""


def r_cta(s, d, _):
    btns = "".join(f'<a class="dp-btn{" dp-btn-p" if b.get("primary") else ""}" href="{html.escape(b["href"])}" target="_blank" rel="noopener">{esc(b["label"])}<span>→</span></a>'
                   for b in s["buttons"])
    hours = "".join(f'<li><span>{esc(h["k"])}</span><b>{esc(h["v"])}</b></li>' for h in s["hours"])
    return f"""
<section class="dp-cta dp-has-bg">
  {bg(s)}
  <div class="dp-wrap dp-cta-in">
    <p class="dp-label" data-r><em>Reservation</em></p>
    <h2 class="dp-h2" data-r style="--d:1">{esc(s['title'])}</h2>
    <p class="dp-cta-sub" data-r style="--d:2">{esc(s['sub'])}</p>
    <a class="dp-phone" data-r style="--d:3" href="tel:{s['phone']}"><small>대표전화</small>{esc(s['phone'])}</a>
    <div class="dp-btns" data-r style="--d:4">{btns}</div>
    <ul class="dp-hours" data-r style="--d:5">{hours}</ul>
    <p class="dp-addr">{esc(s['address'])}</p>
  </div>
</section>"""


def r_references(s, d, _):
    refs = "".join(f"<li>{esc(r)}</li>" for r in s["items"])
    return f"""
<section class="dp-refs"><div class="dp-wrap">
  <h3>References</h3><ol>{refs}</ol>
  <p>{esc(s['disclaimer'])}</p>
</div></section>"""


RENDER = {k[2:]: v for k, v in globals().items() if k.startswith("r_")}

CSS = (ROOT / "template.css").read_text() if (ROOT / "template.css").exists() else ""
JS = (ROOT / "template.js").read_text() if (ROOT / "template.js").exists() else ""

FONTS = ('<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/wanteddev/wanted-sans@v1.0.3/packages/wanted-sans/fonts/webfonts/variable/split/WantedSansVariable.min.css">'
         '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&display=swap">')


def render(content: dict) -> tuple[str, str]:
    design = json.loads((DESIGNS / f"{content['client']}.json").read_text())
    p = design["palette"]
    tokens = (f".dp{{--accent:{p['accent']};--title:{p['title']};--tint:{p['background']};"
              f"--pill-bg:{p['pill_bg']};--pill-fg:{p['pill_fg']};--muted:{p['muted']};--ornament:{p['ornament']};--rule:{p['rule']}}}")
    logo_b64 = base64.b64encode((DESIGNS / "logos" / design["logo"]).read_bytes()).decode()
    logo = f'<img class="dp-logo" src="data:{design["logo_mime"]};base64,{logo_b64}" alt="{html.escape(content["client"])}">'
    body = "".join(RENDER[s["type"]](s, design, logo) for s in content["sections"])
    fragment = (f'{FONTS}<style>{tokens}{CSS}</style>\n<div class="dp"><div class="dp-progress"></div>{body}\n'
                f'<script>{JS}</script></div>')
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
    a = ap.parse_args()
    srcf = Path(a.content)
    fragment, doc = render(json.loads(srcf.read_text()))
    out = Path(a.out) if a.out else ROOT / "out" / f"{srcf.stem}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    out.with_suffix(".fragment.html").write_text(fragment)
    (out.parent / "assets").mkdir(exist_ok=True)
    for name in sorted(_used_assets):
        f = ASSETS / f"{name}.webp"
        if f.exists():
            shutil.copy2(f, out.parent / "assets" / f.name)
        else:
            print(f"경고: 이미지 없음 {f}")
    print(out)


if __name__ == "__main__":
    main()
