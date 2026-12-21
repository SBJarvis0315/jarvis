"""분기 리뷰 슬라이드(가로형 HTML) — quarter_math 수치 + prose.json 문안 + 소하 답변 캡처로 한 파일을 만듭니다.

슬라이드는 1280x720 고정 크기이고 화면 폭에 맞춰 줄어듭니다. 인쇄하면 한 장에 한 슬라이드(가로)로 나옵니다.
'편집' 을 켜면 문구를 바로 고칠 수 있고, '고객용 HTML 저장' 은 편집 도구를 뺀 파일을 내려받습니다.
"""

from __future__ import annotations

import base64
import html
import io
import json
from datetime import date
from pathlib import Path
from typing import Any

from . import quarter_math, quarter_source

INK, MUTED, LINE, TEAL, PAPER = "#202125", "#565860", "#dedfe2", "#365c8b", "#f5f5f5"
GREY = "#b9bcc3"
KIND_COLORS = {"롱폼": "#365c8b", "숏폼": "#7f9cc2", "네이버": "#3d8b6e", "엔티티": "#c08a3e"}
MENTION_COLORS = {"추천 목록": "#365c8b", "본문 참고": "#7f9cc2", "출처 표기": "#c7cdd6"}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def num(value: float | int | None) -> str:
    if value is None:
        return "–"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def pct(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f}%"


def md(day: str) -> str:
    parsed = date.fromisoformat(day)
    return f"{parsed.month}/{parsed.day}"


def ed(text: str, tag: str = "p", cls: str = "") -> str:
    """편집할 수 있는 문구."""
    klass = f' class="{cls}"' if cls else ""
    return f"<{tag}{klass} data-edit>{esc(text)}</{tag}>"


# ── 차트(SVG) ───────────────────────────────────────────────────────────────


def stacked_bars(
    labels: list[str],
    series: list[tuple[str, str, list[float]]],
    width: int,
    height: int,
    faded: set[int] | None = None,
    totals: bool = True,
    unit: str = "",
) -> str:
    faded = faded or set()
    top, bottom, left, right = 26, 34, 8, 8
    plot_h = height - top - bottom
    sums = [sum(values[index] for _, _, values in series) for index in range(len(labels))]
    peak = max(sums) or 1
    slot = (width - left - right) / len(labels)
    bar = min(54, slot * 0.62)
    parts = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{top + plot_h}" y2="{top + plot_h}" stroke="{LINE}"/>')
    for index, label in enumerate(labels):
        x = left + slot * index + (slot - bar) / 2
        y = top + plot_h
        opacity = ' opacity=".45"' if index in faded else ""
        for _, color, values in series:
            h = plot_h * values[index] / peak
            if h > 0:
                y -= h
                parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{h:.1f}" fill="{color}"{opacity}/>')
        if totals and sums[index]:
            parts.append(
                f'<text x="{x + bar / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" class="v">{num(sums[index])}{unit}</text>'
            )
        parts.append(f'<text x="{x + bar / 2:.1f}" y="{height - 12}" text-anchor="middle" class="l">{esc(label)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def line_chart(
    labels: list[str],
    values: list[float | None],
    width: int,
    height: int,
    low: float,
    high: float,
    unit: str = "",
    color: str = TEAL,
    mark_last: bool = True,
) -> str:
    top, bottom, left, right = 24, 34, 30, 16
    plot_w, plot_h = width - left - right, height - top - bottom
    step = plot_w / max(1, len(labels) - 1)

    def y_of(value: float) -> float:
        return top + plot_h * (1 - (value - low) / (high - low))

    parts = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    for tick in (low, (low + high) / 2, high):
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y_of(tick):.1f}" y2="{y_of(tick):.1f}" stroke="{LINE}" stroke-dasharray="3 4"/>'
        )
        parts.append(f'<text x="{left - 6}" y="{y_of(tick) + 4:.1f}" text-anchor="end" class="l">{num(tick)}</text>')
    points = [(left + step * index, y_of(value)) for index, value in enumerate(values) if value is not None]
    parts.append(
        '<polyline fill="none" stroke="{}" stroke-width="2.5" points="{}"/>'.format(
            color, " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        )
    )
    for index, (x, y) in enumerate(points):
        first_or_last = index in (0, len(points) - 1)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{4.5 if first_or_last else 3}" fill="{color if index else GREY}"/>')
        if first_or_last or values[index] == max(v for v in values if v is not None):
            parts.append(f'<text x="{x:.1f}" y="{y - 10:.1f}" text-anchor="middle" class="v">{num(values[index])}{unit}</text>')
    for index, label in enumerate(labels):
        if index % 2 == 0 or index == len(labels) - 1:
            parts.append(
                f'<text x="{left + step * index:.1f}" y="{height - 12}" text-anchor="middle" class="l">{esc(label)}</text>'
            )
    parts.append("</svg>")
    return "".join(parts)


def bar_chart(
    labels: list[str], values: list[float], width: int, height: int, highlight: set[int], base_index: int | None = 0
) -> str:
    top, bottom, left, right = 24, 34, 8, 8
    plot_h = height - top - bottom
    peak = max(values) or 1
    slot = (width - left - right) / len(labels)
    bar = slot * 0.6
    parts = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">']
    for index, (label, value) in enumerate(zip(labels, values, strict=True)):
        x = left + slot * index + (slot - bar) / 2
        h = plot_h * value / peak
        color = GREY if index == base_index else (TEAL if index in highlight else "#9fb3cf")
        parts.append(f'<rect x="{x:.1f}" y="{top + plot_h - h:.1f}" width="{bar:.1f}" height="{h:.1f}" rx="2" fill="{color}"/>')
        if index in highlight or index == base_index:
            parts.append(
                f'<text x="{x + bar / 2:.1f}" y="{top + plot_h - h - 6:.1f}" text-anchor="middle" class="v">{num(value)}</text>'
            )
        if index % 2 == 0 or index == len(labels) - 1:
            parts.append(f'<text x="{x + bar / 2:.1f}" y="{height - 12}" text-anchor="middle" class="l">{esc(label)}</text>')
    parts.append(f'<line x1="{left}" x2="{width - right}" y1="{top + plot_h}" y2="{top + plot_h}" stroke="{LINE}"/></svg>')
    return "".join(parts)


# ── 캡처 ────────────────────────────────────────────────────────────────────


def image_data(path: Path, crop: list[int] | None, width: int = 1100) -> str:
    from PIL import Image

    with Image.open(path) as source:
        image = source.convert("RGB")
        if crop:
            image = image.crop((0, crop[0], image.width, min(crop[1], image.height)))
        if image.width > width:
            image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=82, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def case(folder: Path, item: dict[str, Any]) -> str:
    """소하 '프롬프트 상세' 실제 화면(잘라 낸 부분)과 확인 포인트."""
    images = "".join(
        f'<button type="button" class="zoom" aria-label="크게 보기"><img src="{image_data(folder / "captures" / part["file"], part.get("crop"))}" '
        f'alt="{esc(item["channel"])} 답변 화면"></button>'
        for part in item["shots"]
    )
    points = "".join(f"<li data-edit>{esc(point)}</li>" for point in item.get("points", []))
    return (
        f'<div class="case"><figure class="shot">{images}</figure><div class="case-side">'
        f'<span class="chip">{esc(item["channel"])}</span><p class="q">“{esc(item["question"])}”</p>'
        f'<p class="muted">Soha AI {esc(item["date"].replace("-", "."))} 분석 답변 화면</p><ul>{points}</ul>'
        f'<p class="note">빨간 테두리는 병원 이름·홈페이지 링크가 나온 자리입니다. 답변 글은 바꾸지 않았습니다.</p></div></div>'
    )


# ── 슬라이드 ───────────────────────────────────────────────────────────────


def slide(number: int, title: str, body: str, kicker: str = "", cls: str = "") -> str:
    head = f'<div class="kicker">{esc(kicker)}</div>' if kicker else ""
    return (
        f'<section class="slide {cls}"><header>{head}<h2 data-edit>{esc(title)}</h2></header>'
        f'<div class="content">{body}</div><footer><span>참포도나무병원 · 2026년 4분기 GEO 리뷰</span>'
        f"<span>{number:02d}</span></footer></section>"
    )


def build(folder: Path, quarter: str, client: str, brand: str, mix: dict[str, str] | None = None) -> Path:
    data = quarter_math.compute(folder, quarter, brand, mix)
    prose = json.loads((folder / "prose.json").read_text(encoding="utf-8"))
    captures = json.loads((folder / "captures.json").read_text(encoding="utf-8"))
    soha, google, notion = data["soha"], data["google"], data["notion"]
    start, _ = quarter_source.quarter_range(quarter)
    year, q = quarter[:4], quarter[-1]
    base, last = soha["trend"][0], soha["trend"][-1]
    slides: list[str] = []

    # 1 표지
    slides.append(
        '<section class="slide cover"><div class="cover-in">'
        f'<div class="kicker light">GEO QUARTERLY REVIEW</div><h1 data-edit>{esc(client)}<br>{year}년 {q}분기 리뷰</h1>'
        f"{ed(prose['cover'], 'p', 'lead')}"
        f"<dl><div><dt>집계 기간</dt><dd>{start:%Y.%m.%d} – {date.fromisoformat(last['date']):%Y.%m.%d}</dd></div>"
        f"<div><dt>비교 기준</dt><dd>3분기 말({base['date'].replace('-', '.')}) 분석</dd></div>"
        f"<div><dt>자료</dt><dd>Soha AI · Google Search Console · 콘텐츠 발행 기록</dd></div></dl>"
        '</div><div class="cover-foot">LEADGEN LAB</div></section>'
    )

    # 2 한 장 요약
    kpis = [
        (
            "질문 커버리지",
            pct(base["coverage"]),
            pct(last["coverage"]),
            f"추적 질문 {last['questions']}개 중 {last['covered']}개에서 노출",
        ),
        (
            "자사 인용 답변",
            num(base["cited"]),
            num(last["cited"]),
            f"답변 {num(last['answers'])}건 중 홈페이지가 출처로 인용된 답변",
        ),
        ("인용된 자사 페이지", num(base["own_urls"]), num(last["own_urls"]), "AI 답변이 출처로 쓴 홈페이지 주소(중복 제외)"),
        ("병원 이름이 나온 답변", num(base["mentions"]), num(last["mentions"]), "추천 후보·본문·출처 표시를 모두 포함"),
    ]
    cards = "".join(
        f'<article class="kpi"><h3>{esc(name)}</h3><div class="pair"><span class="was">{esc(was)}</span>'
        f'<span class="arrow">→</span><strong>{esc(now)}</strong></div><p>{esc(note)}</p></article>'
        for name, was, now, note in kpis
    )
    gq, gp = google.get("quarter", {}), google.get("previous", {})
    extra = (
        f'<article class="kpi"><h3>4분기 발행 콘텐츠</h3><div class="pair"><strong>{notion["quarter_total"]}건</strong></div>'
        f"<p>10–11월 발행분 · 6월 이후 누적 {notion['to_date']}건</p></article>"
        f'<article class="kpi"><h3>검색 클릭(하루 평균)</h3><div class="pair"><span class="was">{num(gp.get("per_day"))}</span>'
        f'<span class="arrow">→</span><strong class="down">{num(gq.get("per_day"))}</strong></div>'
        f"<p>3분기 → 4분기({md(gq['to'])}까지) · 홈페이지 전체</p></article>"
    )
    bullets = "".join(f"<li data-edit>{esc(line)}</li>" for line in prose["summary"])
    slides.append(
        slide(
            2,
            "이번 분기 한눈에 보기",
            f'<div class="kpis">{cards}{extra}</div><ul class="summary">{bullets}</ul>'
            f'<p class="note">Soha AI 수치는 3분기 말({md(base["date"])})과 4분기 마지막 분석({md(last["date"])})을 비교했습니다.</p>',
            "SUMMARY",
        )
    )

    # 3 이번 분기 한 일
    months = notion["months"]
    labels = [f"{int(item['month'][5:])}월" for item in months]
    series = [(kind, KIND_COLORS.get(kind, GREY), [item["counts"].get(kind, 0) for item in months]) for kind in notion["kinds"]]
    legend = "".join(
        f'<span><i style="background:{KIND_COLORS.get(kind, GREY)}"></i>{esc(kind)}</span>' for kind in notion["kinds"]
    )
    in_q = {index for index, item in enumerate(months) if item["month"] >= start.isoformat()[:7]}
    chart = stacked_bars(labels, series, 760, 400, faded=set(range(len(months))) - in_q)
    table = "".join(
        f"<tr><th>{esc(kind)}</th><td>{notion['quarter'].get(kind, 0)}건</td></tr>"
        for kind in notion["kinds"]
        if notion["quarter"].get(kind)
    )
    slides.append(
        slide(
            3,
            "이번 분기에 한 일 — 콘텐츠 발행",
            f'<div class="split"><div class="chart"><div class="legend">{legend}</div>{chart}'
            f'<p class="note">12월 발행분은 발행 완료 처리 전이라 아직 집계되지 않았습니다.</p></div>'
            f'<div class="side"><h3>4분기 발행(10–11월)</h3><table class="mini">{table}'
            f'<tr class="sum"><th>합계</th><td>{notion["quarter_total"]}건</td></tr></table>'
            f"{ed(prose['work'])}</div></div>",
            "WHAT WE DID",
        )
    )

    # 4 회차별 추이
    trend = soha["trend"]
    run_labels = [md(item["date"]) for item in trend]
    cited_chart = bar_chart(
        run_labels,
        [item["cited"] or 0 for item in trend],
        560,
        330,
        {len(trend) - 1, max(range(len(trend)), key=lambda i: trend[i]["cited"] or 0)},
    )
    cover_chart = line_chart(run_labels, [item["coverage"] for item in trend], 560, 330, 70, 100, "%")
    slides.append(
        slide(
            4,
            "AI 답변 노출 추이 — 분석 회차별",
            f'<div class="two"><div class="panel"><h3>자사 인용 답변 수</h3><p class="sub">회차마다 답변 {num(last["answers"])}건 중 홈페이지가 인용된 답변</p>{cited_chart}</div>'
            f'<div class="panel"><h3>질문 커버리지</h3><p class="sub">추적 질문 {last["questions"]}개 중 한 채널 이상에서 노출된 비율</p>{cover_chart}</div></div>'
            f"{ed(prose['trend'], 'p', 'takeaway')}",
            "TREND",
        )
    )

    # 5 도메인 순위·질문 유형
    rows = "".join(
        f'<tr class="{"own" if item["own"] else ""}"><td>{item["rank"]}</td><td>{esc(item["name"])}</td>'
        f"<td>{num(item['urls'])}</td><td>{num(item['exposures'])}</td></tr>"
        for item in soha.get("domains", [])[:8]
    )
    standing = {"ahead": "앞섬", "even": "비슷", "behind": "뒤처짐"}
    topic_rows = "".join(
        f"<tr><td>{esc(t['name'])}</td><td>{t['answers']}</td><td><b>{pct(t['rate'])}</b></td>"
        f"<td>{esc(t['leader'] or '–')} {pct(t['leader_rate'])}</td><td>{standing.get(t['standing'], '–')}</td></tr>"
        for t in sorted(soha.get("topics", []), key=lambda t: -t["answers"])
    )
    slides.append(
        slide(
            5,
            "병원 도메인 인용 — 비교 병원 중 1위",
            f'<div class="two"><div class="panel"><h3>AI 답변에 인용된 병원 도메인</h3><p class="sub">{md(soha["domains_date"])} 분석 · 비교 병원 17곳</p>'
            f'<table class="data"><thead><tr><th>순위</th><th>병원</th><th>인용 주소</th><th>인용 횟수</th></tr></thead><tbody>{rows}</tbody></table></div>'
            f'<div class="panel"><h3>질문 유형별 자사 인용 비율</h3><p class="sub">네이버 AI 를 뺀 6개 채널 · 비교 병원 중 1위와 비교</p>'
            f'<table class="data"><thead><tr><th>유형</th><th>답변</th><th>참포도</th><th>비교 1위</th><th></th></tr></thead><tbody>{topic_rows}</tbody></table></div></div>'
            f"{ed(prose['domains'], 'p', 'takeaway')}",
            "CITATION",
        )
    )

    # 6 채널별 비교
    peak = max(max(item["before"]["cited"], item["after"]["cited"]) for item in soha["channels"]) or 1
    channel_rows = []
    for item in soha["channels"]:
        was, now = item["before"]["cited"], item["after"]["cited"]
        delta = now - was
        sign = "up" if delta > 0 else "down" if delta < 0 else ""
        channel_rows.append(
            f'<div class="crow"><span class="cname">{esc(item["channel"])}</span><div class="cbars">'
            f'<i class="was" style="width:{was / peak * 100:.1f}%"></i><i class="now" style="width:{now / peak * 100:.1f}%"></i></div>'
            f'<span class="cval">{was} → <b>{now}</b></span><span class="delta {sign}">{"+" if delta > 0 else ""}{delta}</span></div>'
        )
    slides.append(
        slide(
            6,
            "AI 채널별 자사 인용 답변",
            f'<div class="legend"><span><i style="background:{GREY}"></i>3분기 말 {md(base["date"])}</span>'
            f'<span><i style="background:{TEAL}"></i>4분기 {md(last["date"])}</span><span class="muted">채널마다 질문 {last["questions"]}개 기준</span></div>'
            f'<div class="channels">{"".join(channel_rows)}</div>{ed(prose["channels"], "p", "takeaway")}',
            "CHANNELS",
        )
    )

    # 7 언급 유형
    mentions = soha["mentions"]
    kind_cards = "".join(
        f'<article class="kind"><i style="background:{MENTION_COLORS[k]}"></i><h3>{k}</h3>'
        f"<strong>{mentions['by_kind'].get(k, 0)}건</strong><p>{quarter_math.KIND_NOTE[k]}</p>"
        f'<span class="muted">3분기 말 {mentions["base_by_kind"].get(k, 0)}건</span></article>'
        for k in quarter_math.KINDS
    )
    matrix_rows = []
    total_peak = max(sum(v.values()) for v in mentions["matrix"].values())
    for channel in quarter_math.CHANNELS:
        counts = mentions["matrix"].get(channel, {})
        total = sum(counts.values())
        segs = "".join(
            f'<i style="width:{counts.get(k, 0) / total_peak * 100:.1f}%;background:{MENTION_COLORS[k]}"></i>'
            for k in quarter_math.KINDS
            if counts.get(k)
        )
        matrix_rows.append(
            f'<div class="crow"><span class="cname">{esc(channel)}</span><div class="stack">{segs}</div>'
            f'<span class="cval"><b>{total}</b>건</span></div>'
        )
    slides.append(
        slide(
            7,
            f"병원 이름이 나온 답변 {mentions['total']}건, 어떻게 나왔나",
            f'<div class="two wide-left"><div class="panel"><h3>채널별 언급 유형</h3><p class="sub">{md(last["date"])} 분석 · 답변 원문을 하나씩 확인해 분류</p>'
            f'<div class="channels compact">{"".join(matrix_rows)}</div></div><div class="kinds">{kind_cards}</div></div>'
            f"{ed(prose['mentions'], 'p', 'takeaway')}",
            "MENTIONS",
        )
    )

    # 8 추천 질문
    rec = soha["recommend"]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in rec["items"]:
        if not item["mix"]:
            grouped.setdefault(item["question"], []).append(item)
    rec_rows = "".join(
        f"<tr><td>{esc(question)}</td><td>{', '.join(esc(i['channel']) + (f' <b>{i["rank"]}위</b>' if i['rank'] else '') for i in items)}</td></tr>"
        for question, items in grouped.items()
    )
    slides.append(
        slide(
            8,
            "추천 질문에서 후보로 제시된 참포도나무병원",
            f'<div class="split"><div class="panel"><h3>병원 이름이 추천 후보로 나온 질문</h3><p class="sub">{md(last["date"])} 분석 · 채널과 답변 속 등장 순서</p>'
            f'<table class="data rec"><thead><tr><th>질문</th><th>채널 · 순서</th></tr></thead><tbody>{rec_rows}</tbody></table></div>'
            f'<div class="side"><div class="big"><strong>{rec["named_questions"]}</strong><span>/ {rec["questions"]}개</span></div>'
            f'<p class="muted">추천 질문 중 후보로 제시된 질문 수 · 3분기 말 {rec["base_named_questions"]}개</p>{ed(prose["recommend"])}</div></div>',
            "RECOMMENDATIONS",
        )
    )

    # 답변 사례(소하 화면 캡처)
    number = 9
    for item in captures:
        slides.append(slide(number, item["title"], case(folder, item), "ANSWER CASES"))
        number += 1

    # 검색 추이
    gm = google["months"]
    labels = [f"{item['month'][2:4]}.{item['month'][5:]}" for item in gm]
    other = [max(0, item["clicks"] - item["brand"] - item["nonbrand"]) for item in gm]
    series = [
        ("일반 검색어", TEAL, [item["nonbrand"] for item in gm]),
        ("병원 이름 검색어", "#c08a3e", [item["brand"] for item in gm]),
        ("검색어 비공개", "#c7cdd6", other),
    ]
    partial = {index for index, item in enumerate(gm) if item["partial"]}
    chart = stacked_bars(labels, series, 1160, 380, faded=partial)
    legend = "".join(f'<span><i style="background:{color}"></i>{name}</span>' for name, color, _ in series)
    slides.append(
        slide(
            number,
            "구글 검색 클릭 추이 — 홈페이지 전체",
            f'<div class="legend">{legend}<span class="muted">월별 클릭 · 12월은 {md(google["last_day"])}까지(흐리게 표시)</span></div>'
            f'<div class="chart">{chart}</div>{ed(prose["search"], "p", "takeaway")}',
            "SEARCH",
        )
    )
    number += 1

    page_rows = "".join(
        f"<tr><td>{esc(item['name'])}</td><td>{num(item['clicks'])}</td><td>{item['position']:.1f}</td></tr>"
        for item in google["pages"][:8]
    )
    query_rows = "".join(
        f"<tr><td>{esc(item['query'])}</td><td>{num(item['clicks'])}</td><td>{item['position']:.1f}</td></tr>"
        for item in google["queries"][:8]
    )
    slides.append(
        slide(
            number,
            "4분기 검색 유입이 많은 글과 검색어",
            f'<div class="two"><div class="panel"><h3>클릭이 많은 글</h3><p class="sub">{start:%m.%d} – {md(google["last_day"])}</p>'
            f'<table class="data"><thead><tr><th>글</th><th>클릭</th><th>평균 순위</th></tr></thead><tbody>{page_rows}</tbody></table></div>'
            f'<div class="panel"><h3>클릭이 많은 일반 검색어</h3><p class="sub">병원 이름이 들어간 검색어 제외</p>'
            f'<table class="data"><thead><tr><th>검색어</th><th>클릭</th><th>평균 순위</th></tr></thead><tbody>{query_rows}</tbody></table></div></div>'
            f"{ed(prose['queries'], 'p', 'takeaway')}",
            "SEARCH",
        )
    )
    number += 1

    # 돌아보기 + 다음 분기
    ny, nq = (int(year) + 1, 1) if q == "4" else (int(year), int(q) + 1)
    plans = "".join(
        f"<article><h3 data-edit>{esc(title)}</h3><p data-edit>{esc(body)}</p>"
        f'<p class="metric"><span>확인할 지표</span><b data-edit>{esc(metric)}</b></p></article>'
        for title, body, metric in prose["plans"]
    )
    slides.append(
        slide(
            number,
            f"분기 돌아보기와 {ny}년 {nq}분기 계획",
            f'<div class="review"><article class="good"><h3>잘된 점</h3>{ed(prose["good"])}</article>'
            f'<article class="gap"><h3>보완할 점</h3>{ed(prose["gap"])}</article></div>'
            f'<div class="plans">{plans}</div>',
            "NEXT QUARTER",
        )
    )
    number += 1

    notes = [
        f"Soha AI: 추적 질문 {last['questions']}개를 8개 AI 채널에 묻는 정기 분석입니다. 3분기 말({base['date']})과 4분기 마지막 분석({last['date']})을 비교했고, 회차별 추이는 4분기 모든 분석 회차입니다.",
        "인용된 자사 페이지는 답변 출처에 나온 홈페이지 주소를 같은 페이지끼리 묶어 센 값이라, Soha AI 화면의 주소 수와 다를 수 있습니다.",
        "언급 유형은 병원 이름이 나온 답변의 원문을 확인해 나눴습니다. 추천 목록은 추천 질문, 본문 참고는 그 밖의 질문에서 본문에 이름이 나온 경우입니다.",
        f"질문 유형별 비교는 Soha AI 경쟁사 비교 기준(네이버 AI 제외)입니다. 도메인 순위는 {soha['domains_date']} 분석 기준입니다.",
        f"검색 수치는 Google Search Console 홈페이지 전체 속성 기준이며 {google['last_day']}까지 집계했습니다. 검색어가 공개되지 않는 클릭은 일반·병원 이름 검색어에 포함되지 않습니다.",
        "콘텐츠 발행 수는 발행 완료로 처리된 글만 셉니다.",
    ]
    slides.append(
        slide(number, "집계 기준", '<ul class="notes">' + "".join(f"<li>{esc(n)}</li>" for n in notes) + "</ul>", "APPENDIX")
    )

    template = (Path(__file__).resolve().parents[2] / "web" / "quarter.html").read_text(encoding="utf-8")
    title = f"{client} {year}년 {q}분기 GEO 리뷰"
    out = (
        template.replace("{{TITLE}}", esc(title))
        .replace("{{SLIDES}}", "\n".join(slides))
        .replace("{{FILENAME}}", json.dumps(title, ensure_ascii=False))
    )
    path = folder / f"{title} (초안).html"
    path.write_text(out, encoding="utf-8")
    return path


if __name__ == "__main__":  # pragma: no cover - 수동 실행용
    import sys

    from . import workspace  # noqa: F401

    name, period, brand_name = sys.argv[1], sys.argv[2], sys.argv[3]
    config = json.loads((Path(__file__).resolve().parents[2] / "clients.json").read_text(encoding="utf-8")).get(name, {})
    mixups = config.get("mixups") or {}
    print(
        build(
            quarter_source.folder(name, period),
            period,
            name,
            brand_name,
            {"text": mixups.get("text", ""), "sources": mixups.get("sources", "")},
        )
    )
