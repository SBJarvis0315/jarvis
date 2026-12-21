"""상세페이지 렌더러 — 섹션 구조 JSON + 고객사 디자인 → 붙여넣기용 HTML.

    python3 detail-page/render.py detail-page/content/<원고>.json [-o out.html]

고객사 색·서체·로고는 notion-wp-publish/designs/<고객사>.json 을 그대로 씁니다.
출력은 한 개의 <div class="dp"> 안에 스타일이 갇힌 조각(fragment)과, 미리보기용
전체 문서 두 가지입니다. 워드프레스 '사용자 정의 HTML' 블록에는 fragment 를 넣습니다.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DESIGNS = ROOT.parent / "notion-wp-publish" / "designs"


def esc(s: str) -> str:
    return html.escape(s or "").replace("\n", "<br>")


def head(sec: dict, dark: bool = False) -> str:
    num = f'<span class="dp-num">{esc(sec["num"])}</span>' if sec.get("num") else ""
    label = f'<p class="dp-label">{num}{esc(sec.get("label", ""))}</p>' if sec.get("label") else ""
    lead = f'<p class="dp-lead">{esc(sec["lead"])}</p>' if sec.get("lead") else ""
    return f'<header class="dp-head">{label}<h2 class="dp-h2">{esc(sec["title"])}</h2>{lead}</header>'


def img(src: str, alt: str, cls: str = "") -> str:
    return f'<img class="{cls}" src="{html.escape(src)}" alt="{html.escape(alt)}" loading="lazy">'


def source(sec: dict) -> str:
    return f'<p class="dp-source">출처 · {esc(sec["source"])}</p>' if sec.get("source") else ""


# ── 섹션별 렌더 ──────────────────────────────────────────────

def r_hero(s, d):
    tags = "".join(f"<li>#{esc(t)}</li>" for t in s.get("tags", []))
    return f"""
<section class="dp-hero">
  <div class="dp-hero-text dp-reveal">
    <p class="dp-eyebrow">{esc(s['eyebrow'])}</p>
    <h1 class="dp-h1">{esc(s['title'])}</h1>
    <p class="dp-hero-sub">{esc(s['subtitle'])}</p>
    <ul class="dp-tags">{tags}</ul>
    <p class="dp-reviewer">{esc(s.get('reviewer', ''))}</p>
  </div>
  <figure class="dp-hero-img dp-reveal">{img(s['image'], s['image_alt'])}</figure>
</section>"""


def r_summary(s, d):
    items = "".join(
        f'<li class="dp-reveal"><span class="dp-sum-i">{i:02d}</span><strong>{esc(x["k"])}</strong><p>{esc(x["v"])}</p></li>'
        for i, x in enumerate(s["items"], 1))
    return f"""
<section class="dp-sec dp-summary">
  <div class="dp-summary-box">
    <p class="dp-label">{esc(s['label'])}</p>
    <h2 class="dp-h3">{esc(s['title'])}</h2>
    <ol class="dp-sum-list">{items}</ol>
  </div>
</section>"""


def r_compare(s, d):
    cards = "".join(f"""
    <div class="dp-cmp-card dp-reveal">
      <div class="dp-cmp-top"><span class="dp-pill">{esc(c['tag'])}</span><strong>{esc(c['speed'])} 회복</strong></div>
      <div class="dp-track"><span style="--w:{c['bar']}%"></span></div>
      <p>{esc(c['body'])}</p>
    </div>""" for c in s["cards"])
    dp = s["depth"]
    rows = "".join(f'<tr><th scope="row">{esc(r["k"])}</th><td>{esc(r["v"])}</td></tr>' for r in dp["rows"])
    return f"""
<section class="dp-sec">
  {head(s)}
  <div class="dp-track-legend"><span>수술 직후</span><span>회복까지 걸리는 시간 →</span></div>
  <div class="dp-cmp">{cards}</div>
  <div class="dp-depth dp-reveal">
    <h3 class="dp-h4">{esc(dp['title'])}</h3>
    <table class="dp-table">{rows}</table>
    <p class="dp-note">{esc(dp['note'])}</p>
  </div>
</section>"""


def r_stats(s, d):
    tiles = "".join(f"""
    <div class="dp-stat dp-reveal">
      <p class="dp-stat-v"><span class="dp-count" data-to="{x['value']}">{x['value']}</span><small>{esc(x['unit'])}</small></p>
      <div class="dp-meter" role="img" aria-label="{x['value']}%"><span style="--w:{x['value']}%"></span></div>
      <p class="dp-stat-l">{esc(x['label'])}</p>
    </div>""" for x in s["stats"])
    return f"""
<section class="dp-sec dp-tint">
  {head(s)}
  <div class="dp-stats">{tiles}</div>
  {source(s)}
  <p class="dp-note dp-center">{esc(s['note'])}</p>
</section>"""


def r_versus(s, d):
    factors = "".join(f'<li><span>{i}</span>{esc(f)}</li>' for i, f in enumerate(s["factors"], 1))
    cases = "".join(f"""
    <div class="dp-vs-card dp-vs-{c['tone']} dp-reveal">
      <h3>{esc(c['title'])}</h3>
      <p class="dp-vs-v"><span class="dp-count" data-to="{c['value']}">{c['value']}</span><small>%</small></p>
      <div class="dp-meter"><span style="--w:{c['value']}%"></span></div>
      <p class="dp-vs-sub">{esc(c['sub'])}</p>
    </div>""" for c in s["cases"])
    return f"""
<section class="dp-sec">
  {head(s)}
  <ol class="dp-factors dp-reveal">{factors}</ol>
  <div class="dp-vs">{cases}<span class="dp-vs-mid">VS</span></div>
  {source(s)}
  <div class="dp-callout dp-reveal"><strong>Point</strong><p>{esc(s['callout'])}</p></div>
</section>"""


def r_selfcheck(s, d):
    grades = "".join(f'<li><span class="dp-grade">{esc(g["g"])}<small>등급</small></span><p>{esc(g["v"])}</p></li>' for g in s["grades"])
    return f"""
<section class="dp-sec dp-tint">
  {head(s)}
  <div class="dp-split">
    <figure class="dp-reveal">{img(s['image'], s['image_alt'], 'dp-photo')}</figure>
    <div class="dp-reveal">
      <ol class="dp-grades">{grades}</ol>
      <p class="dp-note">{esc(s['note'])}</p>
    </div>
  </div>
</section>"""


def r_timeline(s, d):
    steps = "".join(f"""
    <li class="dp-reveal">
      <span class="dp-tl-when">{esc(x['when'])}</span>
      <div><p>{esc(x['what'])}</p><p class="dp-tl-check"><b>확인</b>{esc(x['check'])}</p></div>
    </li>""" for x in s["steps"])
    return f"""
<section class="dp-sec">
  {head(s)}
  <ol class="dp-tl">{steps}</ol>
  {source(s)}
</section>"""


def r_steps(s, d):
    steps = "".join(f'<li class="dp-reveal"><span>STEP {i:02d}</span><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></li>'
                    for i, x in enumerate(s["steps"], 1))
    helps = "".join(f'<li class="dp-reveal"><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></li>' for x in s["helps"])
    return f"""
<section class="dp-sec dp-tint">
  {head(s)}
  <figure class="dp-wide dp-reveal">{img(s['image'], s['image_alt'], 'dp-photo')}</figure>
  <ol class="dp-steps">{steps}</ol>
  <div class="dp-warn dp-reveal"><strong>!</strong><p>{esc(s['warning'])}</p></div>
  <h3 class="dp-h4 dp-center">{esc(s['helps_title'])}</h3>
  <ul class="dp-helps">{helps}</ul>
</section>"""


def r_system(s, d):
    items = "".join(f'<li class="dp-reveal"><span>{i:02d}</span><strong>{esc(x["t"])}</strong><p>{esc(x["d"])}</p></li>'
                    for i, x in enumerate(s["items"], 1))
    return f"""
<section class="dp-sec dp-dark">
  {head(s)}
  <p class="dp-badge">{esc(s['badge'])}</p>
  <ul class="dp-sys">{items}</ul>
</section>"""


def r_doctor(s, d):
    career = "".join(f"<li>{esc(c)}</li>" for c in s["career"])
    return f"""
<section class="dp-sec dp-doctor">
  <figure class="dp-reveal">{img(s['image'], s['image_alt'])}</figure>
  <div class="dp-reveal">
    <p class="dp-label">{esc(s['label'])}</p>
    <h2 class="dp-h3">{esc(s['name'])} <small>{esc(s['role'])}</small></h2>
    <p class="dp-principle"><b>진료 원칙</b>{esc(s['quote'])}</p>
    <ul class="dp-career">{career}</ul>
  </div>
</section>"""


def r_faq(s, d):
    items = "".join(f'<details class="dp-reveal"><summary><b>Q</b>{esc(x["q"])}</summary><p><b>A</b>{esc(x["a"])}</p></details>'
                    for x in s["items"])
    return f"""
<section class="dp-sec dp-tint">
  {head(s)}
  <div class="dp-faq">{items}</div>
</section>"""


def r_cta(s, d):
    btns = "".join(f'<a class="dp-btn{" dp-btn-p" if b.get("primary") else ""}" href="{html.escape(b["href"])}" target="_blank" rel="noopener">{esc(b["label"])}</a>'
                   for b in s["buttons"])
    hours = "".join(f'<li><span>{esc(h["k"])}</span><b>{esc(h["v"])}</b></li>' for h in s["hours"])
    return f"""
<section class="dp-cta">
  <div class="dp-cta-in dp-reveal">
    <h2 class="dp-h2">{esc(s['title'])}</h2>
    <p class="dp-cta-sub">{esc(s['sub'])}</p>
    <a class="dp-phone" href="tel:{s['phone']}">☎ {esc(s['phone'])}</a>
    <div class="dp-btns">{btns}</div>
    <ul class="dp-hours">{hours}</ul>
    <p class="dp-addr">{esc(s['address'])}</p>
  </div>
</section>"""


def r_references(s, d):
    refs = "".join(f"<li>{esc(r)}</li>" for r in s["items"])
    return f"""
<section class="dp-refs">
  <h3>참고 문헌</h3><ol>{refs}</ol>
  <p>{esc(s['disclaimer'])}</p>
</section>"""


RENDER = {k[2:]: v for k, v in globals().items() if k.startswith("r_")}


# ── 스타일 ──────────────────────────────────────────────────

CSS = """
.dp{--bg:#fff;--ink:#1d2622;--sub:#56655e;--line:#dde8e3;font-family:'Wanted Sans Variable','Wanted Sans','Pretendard',-apple-system,sans-serif;color:var(--ink);background:var(--bg);line-height:1.7;word-break:keep-all;-webkit-font-smoothing:antialiased;max-width:1080px;margin:0 auto;overflow:hidden}
.dp *{box-sizing:border-box;margin:0;padding:0}
.dp ol,.dp ul{list-style:none}
.dp img{display:block;max-width:100%;height:auto}
.dp br.m{display:none}
.dp .dp-logo{display:block;height:30px;width:auto;margin:32px auto 0}
.dp-sec{padding:120px 64px}
.dp-tint{background:var(--tint)}
.dp-head{text-align:center;margin-bottom:56px}
.dp-label{font-size:15px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--accent);margin-bottom:16px}
.dp-num{display:inline-block;margin-right:10px;padding-right:10px;border-right:1px solid currentColor;opacity:.8}
.dp-h1{font-size:52px;line-height:1.3;font-weight:800;letter-spacing:-.03em}
.dp-h2{font-size:40px;line-height:1.35;font-weight:800;letter-spacing:-.03em}
.dp-h3{font-size:30px;font-weight:800;letter-spacing:-.02em;line-height:1.4}
.dp-h4{font-size:21px;font-weight:700;margin-bottom:18px}
.dp-lead{max-width:680px;margin:22px auto 0;font-size:18px;color:var(--sub)}
.dp-note{font-size:15px;color:var(--sub);margin-top:20px}
.dp-center{text-align:center;max-width:720px;margin-left:auto;margin-right:auto}
.dp-source{text-align:center;font-size:13px;color:var(--muted);margin-top:28px}
.dp-pill{display:inline-block;padding:4px 14px;border-radius:99px;background:var(--pill-bg);color:var(--pill-fg);font-size:14px;font-weight:700}
/* hero */
.dp-hero{display:grid;grid-template-columns:1.05fr 1fr;gap:56px;align-items:center;padding:72px 64px 96px;background:linear-gradient(180deg,var(--tint) 0%,#fff 100%)}
.dp-eyebrow{font-size:16px;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--accent);margin-bottom:20px}
.dp-hero-sub{font-size:19px;color:var(--sub);margin-top:24px}
.dp-tags{display:flex;flex-wrap:wrap;gap:8px;margin-top:28px}
.dp-tags li{font-size:14px;font-weight:600;color:var(--pill-fg);background:var(--pill-bg);padding:6px 14px;border-radius:99px}
.dp-reviewer{margin-top:28px;font-size:14px;color:var(--muted)}
.dp-hero-img img{border-radius:28px 28px 28px 120px;aspect-ratio:4/5;object-fit:cover;width:100%;box-shadow:0 30px 60px -30px rgba(0,60,50,.35)}
/* summary */
.dp-summary{padding-top:24px}
.dp-summary-box{border:1px solid var(--line);border-radius:28px;padding:48px 56px;background:#fff;box-shadow:0 20px 50px -30px rgba(0,60,50,.25)}
.dp-sum-list{display:grid;grid-template-columns:1fr 1fr;gap:28px 48px;margin-top:32px}
.dp-sum-list li{position:relative;padding-left:52px}
.dp-sum-i{position:absolute;left:0;top:0;font-size:22px;font-weight:800;color:var(--accent)}
.dp-sum-list strong{font-size:18px;display:block;margin-bottom:4px}
.dp-sum-list p{font-size:16px;color:var(--sub)}
/* compare */
.dp-track-legend{display:flex;justify-content:space-between;font-size:13px;color:var(--muted);margin-bottom:12px}
.dp-cmp{display:grid;gap:20px}
.dp-cmp-card{border:1px solid var(--line);border-radius:20px;padding:28px 32px}
.dp-cmp-top{display:flex;align-items:center;gap:14px;margin-bottom:18px;font-size:19px}
.dp-cmp-card p{font-size:16px;color:var(--sub);margin-top:16px}
.dp-track,.dp-meter{height:10px;border-radius:99px;background:var(--ornament);overflow:hidden}
.dp-track span,.dp-meter span{display:block;height:100%;width:var(--w);border-radius:99px;background:var(--accent);transform-origin:left;transition:transform 1.2s cubic-bezier(.2,.8,.2,1)}
.dp-depth{margin-top:48px;background:var(--tint);border-radius:20px;padding:36px 40px}
.dp-table{width:100%;border-collapse:collapse;font-size:16px}
.dp-table th,.dp-table td{text-align:left;padding:14px 0;border-top:1px solid var(--line);vertical-align:top}
.dp-table th{width:38%;font-weight:700;color:var(--title)}
/* stats */
.dp-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}
.dp-stat{background:#fff;border-radius:24px;padding:40px 32px;text-align:center}
.dp-stat-v{font-size:72px;font-weight:800;line-height:1;color:var(--title);letter-spacing:-.04em;margin-bottom:24px}
.dp-stat-v small,.dp-vs-v small{font-size:.42em;margin-left:4px;font-weight:700}
.dp-stat-l{font-size:16px;color:var(--sub);margin-top:18px}
/* versus */
.dp-factors{display:flex;justify-content:center;gap:16px;flex-wrap:wrap;margin-bottom:40px}
.dp-factors li{display:flex;align-items:center;gap:10px;font-weight:700;font-size:17px;border:1px solid var(--line);border-radius:99px;padding:10px 22px 10px 10px}
.dp-factors span{display:grid;place-items:center;width:30px;height:30px;border-radius:50%;background:var(--accent);color:#fff;font-size:14px}
.dp-vs{position:relative;display:grid;grid-template-columns:1fr 1fr;gap:28px}
.dp-vs-card{border-radius:24px;padding:40px 36px;text-align:center}
.dp-vs-card h3{font-size:19px;line-height:1.5;margin-bottom:20px}
.dp-vs-good{background:var(--accent);color:#fff}
.dp-vs-good .dp-meter{background:rgba(255,255,255,.25)}.dp-vs-good .dp-meter span{background:#fff}
.dp-vs-low{background:var(--tint);color:var(--ink)}
.dp-vs-low .dp-meter span{background:var(--muted)}
.dp-vs-v{font-size:88px;font-weight:800;line-height:1;letter-spacing:-.04em;margin-bottom:24px}
.dp-vs-sub{font-size:15px;margin-top:16px;opacity:.85}
.dp-vs-mid{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:56px;height:56px;border-radius:50%;background:#fff;color:var(--accent);display:grid;place-items:center;font-weight:800;box-shadow:0 8px 20px rgba(0,0,0,.12)}
.dp-callout{display:flex;gap:20px;margin-top:40px;padding:28px 32px;border-left:4px solid var(--accent);background:var(--tint);border-radius:0 16px 16px 0}
.dp-callout strong{color:var(--accent);font-size:15px;letter-spacing:.08em;text-transform:uppercase;flex:none;padding-top:2px}
.dp-callout p{font-size:16px}
/* selfcheck */
.dp-split{display:grid;grid-template-columns:1fr 1fr;gap:48px;align-items:center}
.dp-photo{border-radius:24px;width:100%;object-fit:cover}
.dp-grades li{display:flex;align-items:center;gap:20px;background:#fff;border-radius:16px;padding:18px 22px;margin-bottom:12px}
.dp-grade{flex:none;width:76px;text-align:center;font-size:26px;font-weight:800;color:var(--title);line-height:1.1}
.dp-grade small{display:block;font-size:12px;font-weight:600;color:var(--muted)}
.dp-grades p{font-size:16px}
/* timeline */
.dp-tl{position:relative;max-width:820px;margin:0 auto}
.dp-tl:before{content:'';position:absolute;left:59px;top:12px;bottom:12px;width:2px;background:var(--line)}
.dp-tl li{position:relative;display:grid;grid-template-columns:120px 1fr;gap:28px;padding:22px 0}
.dp-tl-when{position:relative;z-index:1;justify-self:center;align-self:start;background:var(--accent);color:#fff;font-weight:700;font-size:16px;padding:8px 0;width:104px;text-align:center;border-radius:99px}
.dp-tl p{font-size:17px}
.dp-tl-check{margin-top:8px;font-size:15px!important;color:var(--sub)}
.dp-tl-check b{color:var(--accent);margin-right:10px}
/* steps */
.dp-wide{margin-bottom:48px}.dp-wide img{aspect-ratio:21/9}
.dp-steps{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}
.dp-steps li{background:#fff;border-radius:20px;padding:32px 28px}
.dp-steps span{font-size:13px;font-weight:800;letter-spacing:.1em;color:var(--accent)}
.dp-steps strong{display:block;font-size:20px;margin:10px 0}
.dp-steps p,.dp-helps p{font-size:15px;color:var(--sub)}
.dp-warn{display:flex;align-items:center;gap:18px;margin:28px 0 80px;padding:22px 28px;border-radius:16px;background:#fff4ee;color:#8a3b12}
.dp-warn strong{flex:none;display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:#c4541a;color:#fff}
.dp-warn p{font-size:16px;font-weight:600}
.dp-helps{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}
.dp-helps li{border-top:3px solid var(--accent);padding-top:20px}
.dp-helps strong{display:block;font-size:19px;margin-bottom:8px}
/* system */
.dp-dark{background:#14352c;color:#fff}
.dp-dark .dp-label{color:#8fd3c0}.dp-dark .dp-lead{color:#b9cdc6}
.dp-badge{display:table;margin:-24px auto 48px;padding:8px 20px;border:1px solid #8fd3c0;border-radius:99px;color:#8fd3c0;font-weight:700;font-size:15px}
.dp-sys{display:grid;grid-template-columns:repeat(3,1fr);gap:1px;background:rgba(255,255,255,.12);border-radius:20px;overflow:hidden}
.dp-sys li{background:#14352c;padding:36px 30px}
.dp-sys span{font-size:14px;font-weight:700;color:#8fd3c0}
.dp-sys strong{display:block;font-size:20px;margin:12px 0 10px}
.dp-sys p{font-size:15px;color:#b9cdc6}
/* doctor */
.dp-doctor{display:grid;grid-template-columns:360px 1fr;gap:56px;align-items:center}
.dp-doctor figure img{border-radius:24px;background:var(--tint);aspect-ratio:3/4;object-fit:cover;object-position:top;width:100%}
.dp-doctor small{font-size:17px;font-weight:600;color:var(--sub);margin-left:8px}
.dp-principle{font-size:19px;font-weight:600;color:var(--title);margin:24px 0;line-height:1.6;padding:20px 24px;background:var(--tint);border-radius:14px}.dp-principle b{display:block;font-size:13px;letter-spacing:.08em;color:var(--muted);margin-bottom:4px}
.dp-career li{position:relative;padding-left:16px;font-size:15px;color:var(--sub);margin-bottom:6px}
.dp-career li:before{content:'';position:absolute;left:0;top:11px;width:5px;height:5px;border-radius:50%;background:var(--accent)}
/* faq */
.dp-faq{max-width:820px;margin:0 auto}
.dp-faq details{background:#fff;border-radius:16px;margin-bottom:12px}
.dp-faq summary{list-style:none;cursor:pointer;display:flex;gap:16px;align-items:center;padding:24px 28px;font-size:17px;font-weight:700}
.dp-faq summary::-webkit-details-marker{display:none}
.dp-faq summary:after{content:'+';margin-left:auto;font-size:24px;font-weight:400;color:var(--accent);transition:transform .2s}
.dp-faq details[open] summary:after{transform:rotate(45deg)}
.dp-faq b{color:var(--accent);flex:none}
.dp-faq details p{display:flex;gap:16px;padding:0 28px 26px;font-size:16px;color:var(--sub)}
/* cta */
.dp-cta{padding:110px 40px;background:var(--accent);color:#fff;text-align:center}
.dp-cta-sub{margin-top:16px;font-size:17px;opacity:.85}
.dp-phone{display:inline-block;margin-top:36px;font-size:44px;font-weight:800;color:#fff;text-decoration:none;letter-spacing:-.02em}
.dp-btns{display:flex;justify-content:center;gap:12px;margin-top:28px;flex-wrap:wrap}
.dp-btn{display:inline-block;padding:16px 32px;border-radius:99px;border:1px solid rgba(255,255,255,.6);color:#fff;text-decoration:none;font-weight:700;font-size:16px}
.dp-btn-p{background:#fff;color:var(--accent);border-color:#fff}
.dp-hours{display:inline-grid;grid-template-columns:repeat(4,auto);gap:0 32px;margin-top:48px;padding-top:28px;border-top:1px solid rgba(255,255,255,.3);font-size:15px}
.dp-hours span{display:block;opacity:.75;font-size:13px}
.dp-addr{margin-top:20px;font-size:14px;opacity:.75}
/* refs */
.dp-refs{padding:48px 64px 64px;font-size:13px;color:var(--muted)}
.dp-refs h3{font-size:14px;margin-bottom:10px;color:var(--sub)}
.dp-refs ol{list-style:decimal;padding-left:18px;margin-bottom:20px}
/* reveal (JS 가 있을 때만) */
.dp.js .dp-reveal{opacity:0;transform:translateY(28px);transition:opacity .8s ease,transform .8s cubic-bezier(.2,.8,.2,1)}
.dp.js .dp-reveal.in{opacity:1;transform:none}
.dp.js .dp-reveal .dp-meter span,.dp.js .dp-reveal .dp-track span{transform:scaleX(0)}
.dp.js .dp-reveal.in .dp-meter span,.dp.js .dp-reveal.in .dp-track span{transform:scaleX(1)}
@media (prefers-reduced-motion:reduce){.dp.js .dp-reveal{opacity:1;transform:none;transition:none}.dp.js .dp-reveal .dp-meter span,.dp.js .dp-reveal .dp-track span{transform:none}}
/* mobile */
@media (max-width:760px){
.dp-sec{padding:80px 22px}
.dp-hero{grid-template-columns:1fr;padding:40px 22px 64px;gap:36px}
.dp-h1{font-size:34px}.dp-h2{font-size:28px}.dp-h3{font-size:24px}
.dp-lead,.dp-hero-sub{font-size:16px}
.dp-hero-img{order:-1}.dp-hero-img img{aspect-ratio:4/3;border-radius:20px 20px 20px 72px}
.dp-summary{padding-top:8px}.dp-summary-box{padding:32px 24px}
.dp-sum-list,.dp-stats,.dp-vs,.dp-split,.dp-steps,.dp-helps,.dp-sys,.dp-doctor{grid-template-columns:1fr}
.dp-vs-mid{display:none}
.dp-stat-v{font-size:60px}.dp-vs-v{font-size:68px}
.dp-depth{padding:26px 22px}.dp-table th{width:44%}
.dp-tl:before{left:39px}.dp-tl li{grid-template-columns:80px 1fr;gap:16px}.dp-tl-when{width:78px;font-size:14px}
.dp-wide img{aspect-ratio:4/3}
.dp-doctor figure{max-width:280px}
.dp-callout{flex-direction:column;gap:8px}
.dp-phone{font-size:34px}
.dp-hours{grid-template-columns:repeat(2,auto);gap:14px 28px}
.dp-refs{padding:40px 22px}
}
"""

JS = """
(function(){var r=document.currentScript&&document.currentScript.parentNode;if(!r||!('IntersectionObserver' in window))return;
r.classList.add('js');var io=new IntersectionObserver(function(es){es.forEach(function(e){if(!e.isIntersecting)return;var el=e.target;el.classList.add('in');io.unobserve(el);
el.querySelectorAll('.dp-count').forEach(function(c){var to=+c.dataset.to,t0=null;function f(t){t0=t0||t;var p=Math.min((t-t0)/1100,1);c.textContent=Math.round(to*(1-Math.pow(1-p,3)));if(p<1)requestAnimationFrame(f)}requestAnimationFrame(f)})})},{threshold:.18});
r.querySelectorAll('.dp-reveal').forEach(function(el){io.observe(el)})})();
"""

FONT = '<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/wanteddev/wanted-sans@v1.0.3/packages/wanted-sans/fonts/webfonts/variable/split/WantedSansVariable.min.css">'


def render(content: dict) -> tuple[str, str]:
    design = json.loads((DESIGNS / f"{content['client']}.json").read_text())
    p = design["palette"]
    tokens = (f".dp{{--accent:{p['accent']};--title:{p['title']};--tint:{p['background']};"
              f"--pill-bg:{p['pill_bg']};--pill-fg:{p['pill_fg']};--muted:{p['muted']};--ornament:{p['ornament']}}}")
    logo_b64 = base64.b64encode((DESIGNS / "logos" / design["logo"]).read_bytes()).decode()
    logo = f'<img class="dp-logo" src="data:{design["logo_mime"]};base64,{logo_b64}" alt="{html.escape(content["client"])}">'
    body = "".join(RENDER[s["type"]](s, design) for s in content["sections"])
    fragment = (f'{FONT}<style>{tokens}{CSS}</style>\n<div class="dp">{logo}{body}\n'
                f'<script>{JS}</script></div>')
    doc = (f'<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{html.escape(content["seo"]["title"])}</title>'
           f'<meta name="description" content="{html.escape(content["seo"]["description"])}">'
           f'<style>body{{margin:0;background:#f3f5f4}}</style></head><body>{fragment}</body></html>')
    return fragment, doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("content")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    src = Path(a.content)
    fragment, doc = render(json.loads(src.read_text()))
    out = Path(a.out) if a.out else ROOT / "out" / f"{src.stem}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc)
    out.with_suffix(".fragment.html").write_text(fragment)
    print(out)


if __name__ == "__main__":
    main()
