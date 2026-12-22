"""분기 리뷰 슬라이드(가로형 HTML) — quarter_math 수치 + prose.json 문안 + 소하 답변 캡처로 한 파일을 만듭니다.

모든 슬라이드는 같은 틀입니다: 번호·섹션 라벨 → 그 장의 핵심 결과를 적은 큰 문장 → 근거(차트·표·카드) → 요약 띠 → 출처.
큰 문장과 요약 띠는 prose.json 에서 오고, 수치·차트·표는 원본에서 계산합니다.
슬라이드는 1280x720 고정 크기이고 화면 폭에 맞춰 줄어듭니다. 인쇄하면 한 장에 한 슬라이드(가로)로 나옵니다.
"""

from __future__ import annotations

import base64
import html
import io
import json
import re
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Any

from . import quarter_math, quarter_source

NAVY, BLUE, SKY, PALE, GREY, LINE = "#202125", "#365c8b", "#9fb3cf", "#dedfe2", "#b9bcc3", "#dedfe2"
GOLD, MIST = "#c08a3e", "#c7cdd6"
KIND_COLORS = {"롱폼": BLUE, "숏폼": SKY, "네이버": "#3d8b6e", "엔티티": GOLD}
MENTION_COLORS = {"추천 목록": BLUE, "본문 참고": SKY, "출처 표기": MIST, "확인 필요": "#d3a9aa"}


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def num(value: float | int | None) -> str:
    if value is None:
        return "-"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.1f}"


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}%"


def man(value: float) -> str:
    """노출 수처럼 큰 값을 '112.2만' 으로."""
    return f"{value / 10000:.1f}만"


def md(day: str) -> str:
    parsed = date.fromisoformat(day)
    return f"{parsed.month}/{parsed.day}"


def month_label(month: str, year: bool = False) -> str:
    return f"{month[2:4]}.{month[5:]}" if year else f"{int(month[5:])}월"


def ed(text: str, tag: str = "p", cls: str = "") -> str:
    """편집할 수 있는 문구."""
    klass = f' class="{cls}"' if cls else ""
    return f"<{tag}{klass} data-edit>{esc(text)}</{tag}>"


# ── 차트(SVG) ───────────────────────────────────────────────────────────────


def _svg(width: int, height: int, parts: list[str]) -> str:
    return f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img">{"".join(parts)}</svg>'


def _keep(index: int, count: int, room: int = 24) -> bool:
    """가로축 이름표를 적을 자리인지. 항목이 많으면 건너뛰며 적고, 마지막은 늘 적습니다."""
    step = -(-count // room)
    return step <= 1 or index == count - 1 or (index % step == 0 and count - 1 - index >= step)


def _divider(x: float, floor: float, split: tuple[int, str, str]) -> list[str]:
    return [
        f'<line x1="{x:.1f}" x2="{x:.1f}" y1="8" y2="{floor}" stroke="{GREY}" stroke-dasharray="3 4"/>',
        f'<text x="{x - 8:.1f}" y="17" text-anchor="end" class="t">{esc(split[1])}</text>',
        f'<text x="{x + 8:.1f}" y="17" class="t">{esc(split[2])}</text>',
    ]


def combo(
    labels: list[str],
    bars: list[float],
    line: list[float],
    width: int,
    height: int,
    bar_text: Any = num,
    line_text: Any = num,
    base: set[int] | None = None,
    faded: set[int] | None = None,
    split: tuple[int, str, str] | None = None,
) -> str:
    """막대(아래 62%) + 꺾은선(위쪽 띠). 축 대신 값을 직접 적습니다. split=(index, 앞 이름, 뒤 이름) 은 구간 구분선."""
    base, faded = base or set(), faded or set()
    top, bottom, left, right = 40 if split else 22, 30, 10, 10
    plot_h = height - top - bottom
    slot = (width - left - right) / len(labels)
    bar = min(48, slot * 0.8)
    small = " s" if slot < 56 else ""
    peak = max(bars) or 1
    low, high = min(line), max(line)
    floor = top + plot_h
    parts = [f'<line x1="{left}" x2="{width - right}" y1="{floor}" y2="{floor}" stroke="{LINE}"/>']
    if split:
        parts += _divider(left + slot * split[0], floor, split)
    for index, value in enumerate(bars):
        x = left + slot * index + (slot - bar) / 2
        h = plot_h * 0.6 * value / peak
        opacity = ' opacity=".45"' if index in faded else ""
        color = GREY if index in base else BLUE
        parts.append(f'<rect x="{x:.1f}" y="{floor - h:.1f}" width="{bar:.1f}" height="{h:.1f}" rx="2" fill="{color}"{opacity}/>')
        inside = h > 26
        parts.append(
            f'<text x="{x + bar / 2:.1f}" y="{floor - h + 15 if inside else floor - h - 5:.1f}" text-anchor="middle" '
            f'class="{"v" if index in base or not inside else "vw"}{small}">{bar_text(value)}</text>'
        )
        if _keep(index, len(labels)):
            parts.append(f'<text x="{x + bar / 2:.1f}" y="{height - 9}" text-anchor="middle" class="l">{esc(labels[index])}</text>')
    points = []
    for index, value in enumerate(line):
        share = (value - low) / (high - low) if high > low else 0.5
        points.append((left + slot * index + slot / 2, top + plot_h * (0.05 + 0.27 * (1 - share))))
    parts.append(
        f'<polyline fill="none" stroke="{NAVY}" stroke-width="2.5" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in points)}"/>'
    )
    for index, (x, y) in enumerate(points):
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{NAVY}"/>')
        parts.append(f'<text x="{x:.1f}" y="{y - 8:.1f}" text-anchor="middle" class="vn">{line_text(line[index])}</text>')
    return _svg(width, height, parts)


def stacked(
    labels: list[str],
    series: list[tuple[str, str, list[float]]],
    width: int,
    height: int,
    faded: set[int] | None = None,
    split: tuple[int, str, str] | None = None,
    inner: str | None = None,
) -> str:
    """누적 막대. split=(index, 앞 이름, 뒤 이름) 은 구간 구분선, inner 는 막대 안에 값을 적을 계열 이름."""
    faded = faded or set()
    top, bottom, left, right = 26 if not split else 40, 30, 10, 10
    plot_h = height - top - bottom
    sums = [sum(values[index] for _, _, values in series) for index in range(len(labels))]
    peak = max(sums) or 1
    slot = (width - left - right) / len(labels)
    bar = min(52, slot * 0.66)
    floor = top + plot_h
    parts = [f'<line x1="{left}" x2="{width - right}" y1="{floor}" y2="{floor}" stroke="{LINE}"/>']
    if split:
        parts += _divider(left + slot * split[0], floor, split)
    for index, label in enumerate(labels):
        x = left + slot * index + (slot - bar) / 2
        y = floor
        opacity = ' opacity=".45"' if index in faded else ""
        for name, color, values in series:
            h = plot_h * values[index] / peak
            if h <= 0:
                continue
            y -= h
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{h:.1f}" fill="{color}"{opacity}/>')
            if name == inner and h > 15:
                parts.append(
                    f'<text x="{x + bar / 2:.1f}" y="{y + h / 2 + 4:.1f}" text-anchor="middle" class="vw">{num(values[index])}</text>'
                )
        if sums[index]:
            parts.append(f'<text x="{x + bar / 2:.1f}" y="{y - 5:.1f}" text-anchor="middle" class="v">{num(sums[index])}</text>')
        if _keep(index, len(labels)):
            parts.append(f'<text x="{x + bar / 2:.1f}" y="{height - 9}" text-anchor="middle" class="l">{esc(label)}</text>')
    return _svg(width, height, parts)


def line_chart(
    labels: list[str],
    values: list[float],
    width: int,
    height: int,
    low: float,
    high: float,
    unit: str = "",
    split: tuple[int, str, str] | None = None,
) -> str:
    """꺾은선. split=(index, 앞 이름, 뒤 이름) 이면 그 앞 회차는 회색 점으로 그리고 구분선을 넣습니다."""
    top, bottom, left, right = 40 if split else 24, 30, 34, 22
    plot_w, plot_h = width - left - right, height - top - bottom
    step = plot_w / max(1, len(labels) - 1)
    grey = split[0] if split else 1

    def y_of(value: float) -> float:
        return top + plot_h * (1 - (value - low) / (high - low))

    parts = []
    for tick in (low, (low + high) / 2, high):
        parts.append(
            f'<line x1="{left}" x2="{width - right}" y1="{y_of(tick):.1f}" y2="{y_of(tick):.1f}" stroke="{LINE}" stroke-dasharray="3 4"/>'
        )
        parts.append(f'<text x="{left - 6}" y="{y_of(tick) + 4:.1f}" text-anchor="end" class="t">{num(tick)}</text>')
    if split:
        parts += _divider(left + step * (split[0] - 0.5), top + plot_h, split)
    points = [(left + step * index, y_of(value)) for index, value in enumerate(values)]
    for first, last, color in ((0, grey, GREY), (grey - 1, len(points), BLUE)):
        chosen = " ".join(f"{x:.1f},{y:.1f}" for x, y in points[first:last])
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.5" points="{chosen}"/>')
    for index, (x, y) in enumerate(points):
        edge = index in (0, len(points) - 1)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{4.5 if edge else 3.2}" fill="{GREY if index < grey else BLUE}"/>')
        below = 0 < index < len(points) - 1 and values[index] < values[index - 1] and values[index] <= values[index + 1]
        parts.append(
            f'<text x="{x:.1f}" y="{y + 17 if below else y - 9:.1f}" text-anchor="middle" class="{"vn" if edge else "vs"}">{values[index]:.1f}{unit if edge else ""}</text>'
        )
        if _keep(index, len(labels)):
            parts.append(f'<text x="{x:.1f}" y="{height - 9}" text-anchor="middle" class="l">{esc(labels[index])}</text>')
    return _svg(width, height, parts)


def spark(values: list[float], width: int = 150, height: int = 22) -> str:
    peak, low = max(values) or 1, min(values)
    span = (peak - low) or 1
    step = (width - 8) / max(1, len(values) - 1)
    points = [(4 + step * index, 3 + (height - 6) * (1 - (value - low) / span)) for index, value in enumerate(values)]
    return _svg(
        width,
        height,
        [
            f'<polyline fill="none" stroke="{SKY}" stroke-width="1.8" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in points)}"/>',
            f'<circle cx="{points[-1][0]:.1f}" cy="{points[-1][1]:.1f}" r="2.6" fill="{BLUE}"/>',
        ],
    )


def hbars(items: list[tuple[str, float, str, bool]], name_width: int = 150) -> str:
    """가로 막대(이름 · 막대 · 값). 마지막 값은 강조 여부."""
    peak = max(value for _, value, _, _ in items) or 1
    rows = "".join(
        f'<div class="hrow{" own" if own else ""}"><span style="width:{name_width}px">{esc(name)}</span>'
        f'<div><i style="width:{value / peak * 100:.1f}%"></i></div><b>{esc(text)}</b></div>'
        for name, value, text, own in items
    )
    return f'<div class="hbars">{rows}</div>'


def legend(items: list[tuple[str, str]], note: str = "", dots: set[str] | None = None) -> str:
    dots = dots or set()
    spans = "".join(
        f'<span><i class="{"dot" if name in dots else ""}" style="background:{color}"></i>{esc(name)}</span>'
        for name, color in items
    )
    return f'<div class="legend">{spans}{f"<span>{esc(note)}</span>" if note else ""}</div>'


def table(head: list[Any], rows: list[list[Any]], cls: str = "") -> str:
    """칸은 문자열 또는 (내용 HTML, class). 머리 칸도 같습니다."""

    def cell(tag: str, value: Any) -> str:
        text, klass = value if isinstance(value, tuple) else (esc(value), "")
        return f"<{tag}{f' class={chr(34)}{klass}{chr(34)}' if klass else ''}>{text}</{tag}>"

    body = "".join(
        "<tr{}>{}</tr>".format(
            ' class="hl"' if row and row[0] == "__hl__" else "",
            "".join(cell("td", value) for value in (row[1:] if row and row[0] == "__hl__" else row)),
        )
        for row in rows
    )
    return f'<table class="{cls}"><thead><tr>{"".join(cell("th", value) for value in head)}</tr></thead><tbody>{body}</tbody></table>'


def _number(text: str) -> float | None:
    found = re.search(r"-?\d[\d,]*\.?\d*", text)
    return float(found.group(0).replace(",", "")) if found else None


def change(text: str) -> tuple[str, bool]:
    """'198 → 240건' 을 작은 이전 값 + 큰 이후 값으로. 값이 줄었으면 두 번째가 True."""
    if " → " not in text:
        return f'<span class="now" data-edit>{esc(text)}</span>', False
    was, now = text.split(" → ", 1)
    first, second = _number(was), _number(now)
    fell = first is not None and second is not None and second < first
    return (
        f'<span class="was" data-edit>{esc(was)}</span><span class="to">→</span><span class="now" data-edit>{esc(now)}</span>',
        fell,
    )


def kpi(cap: str, big: str, sub: str = "", dark: bool = False, size: str = "") -> str:
    value, fell = change(big)
    return (
        f'<article class="card{" dark" if dark else ""}"><p class="cap">{esc(cap)}</p>'
        f'<div class="big {size}{" fell" if fell else ""}">{value}</div>{ed(sub, "p", "sub") if sub else ""}</article>'
    )


def numbered(items: list[list[str]]) -> str:
    return (
        f'<div class="numbered n{len(items)}">'
        + "".join(
            f'<article class="card"><div class="no">{index:02d}</div><h3 data-edit>{esc(title)}</h3><p data-edit>{esc(text)}</p></article>'
            for index, (title, text) in enumerate(items, 1)
        )
        + "</div>"
    )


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
        f'alt="{esc(quarter_math.ko(item["channel"]))} 답변 화면"></button>'
        for part in item["shots"]
    )
    points = "".join(f"<li data-edit>{esc(point)}</li>" for point in item.get("points", []))
    return (
        f'<div class="case"><figure class="shot">{images}</figure><div class="case-side">'
        f'<div><span class="tag ours">{esc(quarter_math.ko(item["channel"]))}</span> <span class="tag">{md(item["date"])} 회차</span></div>'
        f'<p class="q">“{esc(item["question"])}”</p><ul>{points}</ul></div></div>'
    )


# ── 슬라이드 ───────────────────────────────────────────────────────────────


class Deck:
    def __init__(self, prose: dict[str, Any]) -> None:
        self.prose = prose
        self.slides: list[str] = []
        self.count = 0

    def add(
        self, key: str, section: str, body: str, foot: str = "", strip: bool = True, text: dict[str, Any] | None = None
    ) -> None:
        text = text or self.prose.get(key) or {}
        self.count += 1
        band = ed(text["strip"], "p", "strip") if strip and text.get("strip") else ""
        self.slides.append(
            f'<section class="slide" data-key="{esc(key)}"><div class="label"><b>{self.count:02d}</b>· {esc(section)}</div>'
            f'<h2 data-edit>{esc(text.get("headline", ""))}</h2><div class="body">{body}{band}</div>'
            f'<div class="base"><p class="foot" data-edit>{esc(text.get("foot", foot))}</p><span class="pg">{self.count:02d}</span></div></section>'
        )


def page_name(item: dict[str, Any]) -> str:
    if item.get("title"):
        return item["title"]
    return urllib.parse.urlsplit(item["url"]).path.strip("/").split("/")[-1].replace("-", " ")


# 분기 리뷰에 넣지 않는 제안. 기존 글을 고치는 일은 고객사가 요청할 때만 하는 일이라, 우리가 먼저 제안하지 않습니다.
OUT_OF_SCOPE = ("갱신", "리라이팅", "재작성", "기존 글 수정", "기존 글 보강", "글을 보강", "글부터 손봅")


def out_of_scope(prose: Any, where: str = "") -> list[str]:
    """문안에 업무 범위 밖 제안이 들어간 자리."""
    if isinstance(prose, str):
        return [f"{where}: {word}" for word in OUT_OF_SCOPE if word in prose]
    items = prose.items() if isinstance(prose, dict) else enumerate(prose) if isinstance(prose, list) else []
    return [found for key, value in items for found in out_of_scope(value, f"{where}.{key}".strip("."))]


def _load(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _shots(folder: Path, item: dict[str, Any]) -> bool:
    return bool(item.get("shots")) and all((folder / "captures" / part["file"]).exists() for part in item["shots"])


# 병원이 아닌 고객사에는 병원이라는 말을 쓰지 않습니다. 화면에 넣는 고정 문구만 바꿉니다.
NEUTRAL = (
    ("병원이나 의료진을 추천해 달라는", "업체를 추천해 달라는"),
    ("병원을 묻는 질문", "업체를 묻는 질문"),
    ("병원이 인용되거나", "브랜드가 인용되거나"),
    ("같은 병원의", "같은 브랜드의"),
    ("병원 홈페이지", "홈페이지"),
    ("비교 병원", "경쟁사"),
    ("다른 병원", "다른 업체"),
    ("병원 도메인", "브랜드 도메인"),
    ("병원 이름", "브랜드 이름"),
    ("병원명", "브랜드명"),
)


def neutral(text: str) -> str:
    for old, new in NEUTRAL:
        text = text.replace(old, new)
    return text


PROSE_KEYS = (
    "summary", "work", "coverage", "citation", "pages", "domains", "mentions", "mention_detail", "recommend", "channels",
    "search", "queries", "decline", "content", "review", "direction", "goals", "plan", "discuss", "appendix",
)  # fmt: skip
STATE_ID = "quarter-state"


def state_of(html: str) -> dict[str, Any]:
    """초안 HTML 에 함께 넣어 둔 문안·판정·캡처 목록. 다시 생성할 때 이어 씁니다."""
    found = re.search(rf'<script type="application/json" id="{STATE_ID}"[^>]*>(.*?)</script>', html, re.S)
    if not found or not found[1].strip():
        return {}
    return json.loads(found[1].replace("<\\/", "</"))


def build(
    folder: Path, quarter: str, client: str, brand: str, mix: dict[str, str] | None = None, config: dict[str, Any] | None = None
) -> Path:
    config = config or {}
    data = quarter_math.compute(folder, quarter, brand, mix)
    soha, google, notion = data["soha"], data["google"], data["notion"]
    more = quarter_math.soha_more(
        folder, quarter, brand, mix or {}, config.get("compare_from") or config.get("mention_logic_from", "")
    )
    pages = quarter_math.google_more(folder, quarter, soha["domain"])
    has_search = not google.get("error") and not pages.get("error")
    partial = None
    prose = _load(folder / "prose.json", {})
    captures = [item for item in _load(folder / "captures.json", []) if item.get("headline") and _shots(folder, item)]
    notes: list[str] = []
    banned = out_of_scope(prose) + out_of_scope(captures, "captures")
    if banned:
        raise ValueError("분기 리뷰에는 기존 글을 고치자는 제안을 넣지 않습니다. 문안을 고쳐 주세요: " + ", ".join(banned))
    start, _ = quarter_source.quarter_range(quarter)
    year, q = quarter[:4], quarter[-1]
    trend = soha["trend"]
    base, last = trend[0], trend[-1]
    inside = trend[1:]
    ko = quarter_math.ko
    before_runs, inside_runs = len(more["runs_before"]), len(more["runs_inside"])
    pq = quarter_source.previous_quarter(quarter)[-1]
    before_months = {day[:7] for day in more["runs_before"]}
    before_name = (f"{int(min(before_months)[5:])}월" if len(before_months) == 1 else f"{pq}분기") + f" {before_runs}회"
    inside_name = f"{q}분기 {inside_runs}회"
    was, now = more["period"]["before"], more["period"]["after"]
    trend_all = more["trend_all"]
    run_split = (before_runs, before_name, inside_name)
    checks = more["collection"]
    shown_days = {item["date"] for item in trend_all}
    gaps = [
        f"{md(item['date'])}({ko(part['channel'])} 응답 {part['answered']}개만 수집)"
        for item in checks["incomplete"]
        for part in item["channels"]
        if item["date"] in shown_days and part["answered"] < part["expected"] * 0.9
    ] + [f"{md(item['date'])}({ko(item['channel'])} 출처 일부만 수집)" for item in checks["source_gaps"] if item["date"] in shown_days]
    gap_note = f" {', '.join(sorted(gaps, key=lambda text: tuple(int(n) for n in text.split('(')[0].split('/'))))} 회차는 수집이 덜 돼 낮게 나왔습니다." if gaps else ""
    soha_source = (
        f"출처: Soha AI 응답 데이터. 회차마다 질문 {last['questions']}개를 AI 8개에 묻습니다(응답 {num(last['answers'])}개)."
    )
    deck = Deck(prose)

    # 표지
    today = date.today()
    cover = (
        f'<section class="slide cover"><div class="tagline">QUARTERLY REVIEW {year} {q}Q</div>'
        f"<h1 data-edit>{esc(client)}\n{year} {q}분기 GEO·SEO 리뷰</h1>"
        f'<div class="base"><span>리드젠랩 (LEADGEN LAB)</span><span>{today.year}. {today.month}.</span></div></section>'
    )

    # 한 장 요약
    recs = lambda days: [more["kinds_by_run"][day].get("추천 목록", 0) for day in days]  # noqa: E731
    rec_before, rec_inside = recs(more["runs_before"]), recs(more["runs_inside"])
    rec_avg = (sum(rec_before) / len(rec_before), sum(rec_inside) / len(rec_inside))
    gm = google["months"] if has_search else []
    full = [item for item in gm if not item["partial"]]
    base_month = next((item for item in gm if item["month"] == f"{base['date'][:7]}"), None)
    last_full = full[-1] if full else None
    own_rank = next((item["rank"] for item in soha.get("domains", []) if item["own"]), None)
    as_of = date.fromisoformat(notion["as_of"]) if notion.get("as_of") else date.today()
    published_sub = f"누적 {notion['to_date']}건" + (f" · 이번 분기 예정 {notion['quarter_planned']}건" if notion["quarter_planned"] else "")
    row1 = (
        kpi(
            "자사 도메인 인용 응답",
            f"{was['cited']:.1f} → {now['cited']:.1f}건",
            f"회차 평균 · {before_name} → {inside_name}",
            dark=True,
        )
        + kpi(
            "인용된 자사 페이지",
            f"{was['own_urls']:.1f} → {now['own_urls']:.1f}개",
            "회차 평균 · 중복 제외",
        )
        + kpi("추천 목록에 오른 응답", f"{rec_avg[0]:.1f} → {rec_avg[1]:.1f}건", f"회차 평균 · {before_name} → {inside_name}")
    )
    if base_month and last_full:
        row1 += kpi(
            "구글 검색 클릭",
            f"{num(base_month['clicks'])} → {num(last_full['clicks'])}회",
            f"{month_label(base_month['month'])} → {month_label(last_full['month'])} · 홈페이지 전체",
            size="mid",
        )
    row2 = (
        kpi(f"{q}분기 콘텐츠 발행", f"{notion['quarter_total']}건", published_sub, size="mid")
        + kpi(
            "질문 커버리지",
            f"{pct(was['coverage'])} → {pct(now['coverage'])}",
            f"회차 평균 · {before_name} → {inside_name}",
            size="mid",
        )
    )
    if own_rank:
        row2 += kpi(
            "병원 도메인 인용 순위",
            f"{len(soha.get('domains', []))}곳 중 {own_rank}위",
            f"{md(soha['domains_date'])} 회차 · 비교 병원 도메인 기준",
            size="mid",
        )
    deck.add(
        "summary",
        "한 장 요약",
        f'<div class="row g{4 if base_month and last_full else 3} hero">{row1}</div><div class="row g{3 if own_rank else 2} hero">{row2}</div>',
        "출처: Soha AI 응답 데이터, Google Search Console, 콘텐츠 발행 기록. 지표 정의는 부록에 있습니다.",
    )

    # 이번 분기 한 일
    months = notion["months"]
    series = [(kind, KIND_COLORS.get(kind, GREY), [item["counts"].get(kind, 0) for item in months]) for kind in notion["kinds"]]
    in_q = {index for index, item in enumerate(months) if item["month"] >= start.isoformat()[:7]}
    chart = stacked([month_label(item["month"]) for item in months], series, 640, 330, faded=set(range(len(months))) - in_q)
    steps = "".join(
        f'<article class="card step"><div class="when">{esc(when)}</div><div><h3 data-edit>{esc(title)}</h3><p data-edit>{esc(text)}</p></div></article>'
        for when, title, text in prose.get("work", {}).get("steps", [])
    )
    deck.add(
        "work",
        "이번 분기 한 일 · 콘텐츠 발행",
        f'<div class="row g21"><div class="card">{legend([(kind, KIND_COLORS.get(kind, GREY)) for kind in notion["kinds"]], "월별 발행 건수 (흐린 막대는 이전 분기)")}{chart}</div>'
        f'<div class="steps">{steps}</div></div>',
        f"출처: 콘텐츠 발행 기록({as_of.month}/{as_of.day} 기준). 발행 완료로 처리된 글만 셉니다."
        + (f" 아직 발행 전인 {notion['quarter_planned']}건은 막대에 넣지 않았습니다." if notion["quarter_planned"] else ""),
    )

    # 질문 커버리지
    run_labels = [md(item["date"]) for item in trend_all]
    cover_chart = line_chart(run_labels, [item["coverage"] for item in trend_all], 760, 320, 70, 100, "%", split=run_split)
    missing = "".join(
        f'<li>{esc(item["question"])} <span class="dim">{esc(item["category"])}</span></li>' for item in more["uncovered"]
    )
    deck.add(
        "coverage",
        "AI 답변 · 질문 커버리지",
        f'<div class="row g31"><div class="card"><p class="cap">회차별 질문 커버리지 (%)</p>{cover_chart}</div>'
        f'<div class="card"><p class="cap blue">{md(last["date"])} 회차에서 노출되지 않은 질문 {len(more["uncovered"])}개</p><ul class="plain">{missing}</ul></div></div>',
        f"질문 커버리지: 질문 {last['questions']}개 중 AI 한 곳 이상에서 병원이 인용되거나 언급된 질문의 비율. {soha_source}{gap_note}",
    )

    # 자사 도메인 인용
    cited_chart = combo(
        run_labels,
        [item["cited"] or 0 for item in trend_all],
        [item["own_urls"] or 0 for item in trend_all],
        800,
        330,
        base=set(range(before_runs)),
        split=run_split,
    )
    cited_inside = [item["cited"] for item in inside]
    peak_run = max(inside, key=lambda item: item["cited"])
    above = sum(1 for value in cited_inside if value > was["cited"])
    peak_day = md(peak_run["date"])
    side = (
        kpi("회차 평균 인용 응답", f"{was['cited']:.1f} → {now['cited']:.1f}건", f"{before_name} → {inside_name}", dark=True, size="mid")
        + kpi("가장 많았던 회차", f"{num(peak_run['cited'])}건", f"{peak_day} 회차", size="mid")
        + kpi(f"{before_name} 평균보다 많았던 회차", f"{inside_runs}회 중 {above}회", "", size="mid")
    )
    deck.add(
        "citation",
        "AI 답변 · 자사 도메인 인용",
        f'<div class="row g31"><div class="card">{legend([("자사 도메인 인용 응답(건)", BLUE), ("인용된 자사 페이지(개)", NAVY)], dots={"인용된 자사 페이지(개)"})}{cited_chart}</div>'
        f'<div class="col">{side}</div></div>',
        f"자사 도메인 인용 응답: 답변 출처에 병원 홈페이지 주소가 들어간 응답 수. 인용된 자사 페이지는 같은 글을 하나로 묶어 셉니다. {soha_source}{gap_note}",
    )

    if more["top_pages"]:
        # 많이 인용된 글
        top_rows = [
            [
                (f"<b>{index}</b>", "c"),
                esc(page_name(item)),
                (f"{esc(item['kind'])} · {month_label(item['month'])}" if item["month"] else '<span class="dim">-</span>', "c"),
                (
                    f'<i class="minibar" style="width:{item["answers"] / more["top_pages"][0]["answers"] * 70:.0f}px"></i>{num(item["answers"])}',
                    "n",
                ),
                (f"{item['channels']}개", "c"),
            ]
            for index, item in enumerate(more["top_pages"], 1)
        ]
        share = more["published_answers"] / more["own_answers"] * 100 if more["own_answers"] else 0
        side = kpi(
            "리드젠랩 발행 글을 인용한 응답",
            f"{share:.1f}%",
            f"자사 도메인 인용 응답 {num(more['own_answers'])}건 중 {num(more['published_answers'])}건",
            dark=True,
        ) + kpi(
            f"{q}분기에 인용된 자사 페이지",
            f"{num(more['cited_pages'])}개",
            f"이 중 리드젠랩 발행 글 {num(more['cited_published_pages'])}개",
            size="mid",
        )
        deck.add(
            "pages",
            "AI 답변 · 많이 인용된 글",
            f'<div class="row g31">{table([("순위", "c"), "글", ("발행", "c"), ("인용 응답", "n"), ("인용한 AI", "c")], top_rows, "tight")}'
            f'<div class="col">{side}</div></div>',
            f"{q}분기 {inside_runs}회 합산. 인용 응답은 그 글이 출처에 들어간 응답 수, 인용한 AI 는 8개 중 그 글을 인용한 AI 수입니다. 리드젠랩 발행 글은 {as_of.month}/{as_of.day}까지 발행한 홈페이지 글 {pages['published_urls']}개 기준입니다."
            + (" 발행 칸이 비어 있는 글은 발행 기록에 주소가 없는 글입니다." if any(not item["month"] for item in more["top_pages"]) else ""),
        )

    # 병원 도메인 비교
    domains = sorted(soha.get("domains", []), key=lambda item: -item["exposures"])[:8]
    bars = hbars([(item["name"], item["exposures"], f"{num(item['exposures'])}건", item["own"]) for item in domains])
    topic_rows = [
        (
            [
                esc(t["name"]),
                (num(t["answers"]), "n"),
                (pct(t["rate"]), "n blue"),
                (f"{esc(t['leader'] or '-')} {pct(t['leader_rate'])}", "n"),
            ]
        )
        for t in sorted(soha.get("topics", []), key=lambda t: -t["answers"])
    ]
    topic_table = table(["질문 유형", ("응답", "n"), (esc(brand), "n"), ("비교 병원 중 1위", "n")], topic_rows)
    side = "".join(
        kpi(item["name"], f"{num(item['exposures'])}건", f"인용 응답 수 {index}위", dark=index == 1, size="mid")
        for index, item in enumerate(domains[:2], 1)
    )
    if len(domains) < 2:
        notes.append("Soha AI 에 등록된 비교 병원이 없어 병원 도메인 비교 장을 뺐습니다.")
    else:
        deck.add(
            "domains",
            "AI 답변 · 병원 도메인 비교",
            f'<div class="row g2"><div class="card"><p class="cap">AI 답변에 인용된 병원 도메인 (인용 응답 수 상위 8곳)</p>{bars}</div>'
            f'<div class="col"><p class="cap" style="margin:0">질문 유형별 인용 비율</p>'
            f'{topic_table}<div class="row g2">{side}</div></div></div>',
            f"{md(soha['domains_date'])} 회차, 비교 병원 {len(soha.get('domains', []))}곳 기준. 한 응답이 같은 병원의 주소를 여러 개 인용해도 한 번으로 셉니다. 질문 유형별 비율은 네이버 AI 2개를 뺀 6개 AI 의 응답 기준입니다. 출처: Soha AI."
            + "".join(
                f" {note['name']}은 등록 주소({note['registered']})와 인용된 주소({note['cited']})가 달라 집계에서 빠졌습니다({note['cited']} 기준 {note['count']}건)."
                for note in soha.get("domain_notes", [])
            ),
        )

    # 병원명 언급
    kinds = quarter_math.KINDS
    days = [*more["runs_before"], *more["runs_inside"]]
    mention_chart = stacked(
        [md(day) for day in days],
        [(kind, MENTION_COLORS[kind], [more["kinds_by_run"][day].get(kind, 0) for day in days]) for kind in kinds],
        800,
        330,
        split=(before_runs, before_name, inside_name),
        inner="추천 목록",
    )
    kind_cards = "".join(
        f'<article class="card kind"><i style="background:{MENTION_COLORS[kind]}"></i><div><h3>{kind}</h3><p>{esc(quarter_math.KIND_NOTE[kind])}</p></div></article>'
        for kind in kinds
    )
    deck.add(
        "mentions",
        "AI 답변 · 병원명 언급",
        f'<div class="row g31"><div class="card">{legend([(kind, MENTION_COLORS[kind]) for kind in kinds], "회차별 병원명 언급 응답 수")}{mention_chart}</div>'
        f'<div class="col">{kind_cards}</div></div>',
        f"병원명 언급: 응답 화면에 병원 이름이 보인 응답. 유형은 응답 원문에서 병원 이름이 나온 자리로 나누고, 추천 질문에서 판단이 필요한 응답은 원문을 읽어 정했습니다. {soha_source}",
    )

    # 언급 분석(마지막 회차)
    by_channel = more["kinds_by_channel"]
    rows = []
    for name in quarter_math.CHANNELS:
        now, was = by_channel[more["last"]].get(name, {}), by_channel[more["prev"]].get(name, {})
        rows.append(
            [
                esc(ko(name)),
                *[((num(now.get(kind)) if now.get(kind) else '<span class="dim">-</span>'), "n") for kind in kinds],
                (num(sum(now.values())), "n b"),
                (num(sum(was.values())), "n dim"),
            ]
        )
    total_now, total_was = more["kinds_by_run"][more["last"]], more["kinds_by_run"][more["prev"]]
    rows.append(
        [
            "__hl__",
            "합계",
            *[(num(total_now.get(kind, 0)), "n") for kind in kinds],
            (num(sum(total_now.values())), "n blue"),
            (num(sum(total_was.values())), "n"),
        ]
    )
    three = [more["base"], more["prev"], more["last"]]
    kind_rows = [[esc(kind), *[(num(more["kinds_by_run"][day].get(kind, 0)), "n") for day in three]] for kind in kinds]
    kind_rows.append(["__hl__", "합계", *[(num(sum(more["kinds_by_run"][day].values())), "n") for day in three]])
    last_day, prev_day = md(more["last"]), md(more["prev"])
    detail = table(["AI", *[(kind, "n") for kind in kinds], (f"{last_day} 합계", "n"), (f"{prev_day} 합계", "n")], rows)
    kind_table = table(["유형", *[(md(day), "n") for day in three]], kind_rows)
    deck.add(
        "mention_detail",
        f"AI 답변 · 언급 분석 ({md(more['last'])} 회차)",
        f'<div class="row g31">{detail}<div class="col"><p class="cap" style="margin:0">유형별 추이</p>{kind_table}</div></div>',
        f"확인 필요: 다른 병원 정보가 함께 나와 성과로 세지 않은 응답. {soha_source}",
    )

    if more["recommend_total"]:
        # 추천 질문
        def places(cells: list[dict[str, Any]]) -> str:
            if not cells:
                return '<span class="dim">-</span>'
            return ", ".join(esc(ko(cell["channel"])) + (f" <b>{cell['rank']}위</b>" if cell["rank"] else "") for cell in cells)

        rec_rows = [
            [
                esc(row["question"]),
                (places(row["base"]), ""),
                (places(row["last"]), ""),
                (f'<i class="minibar" style="width:{row["runs"] / inside_runs * 60:.0f}px"></i>{row["runs"]}회', "n"),
            ]
            for row in sorted(more["recommend_rows"], key=lambda row: -row["runs"])[:8]
        ]
        stats = more["recommend_stats"][more["last"]]
        rec_table = table(
            [("추천 질문", "w46"), f"{md(more['base'])} 회차", f"{last_day} 회차", (f"{q}분기 {inside_runs}회 중", "n")],
            rec_rows,
            "tight",
        )
        side = (
            kpi(
                "한 번 이상 추천 목록에 오른 질문",
                f"{more['recommend_ever']} / {more['recommend_total']}개",
                f"{q}분기 {inside_runs}회 기준",
                dark=True,
            )
            + kpi("회차 평균 추천 응답", f"{rec_avg[0]:.1f} → {rec_avg[1]:.1f}건", f"{before_name} → {inside_name}", size="mid")
            + kpi(
                f"{last_day} 회차",
                f"{stats['answers']}건 중 {stats['top3']}건이 3위 안",
                f"1위 {stats['first']}건 · AI {stats['channels']}개 · 질문 {stats['questions']}개",
                size="mid",
            )
        )
        deck.add(
            "recommend",
            "AI 답변 · 추천 질문",
            f'<div class="row g31">{rec_table}<div class="col">{side}</div></div>',
            f"추천 질문: 병원이나 의료진을 추천해 달라는 질문 {more['recommend_total']}개. 순위는 Soha AI 가 표시한 순위(등록된 비교 병원 사이의 순서)이며, 답변 화면에서 병원이 소개된 순서와 다를 수 있습니다. {soha_source}",
        )

    # 답변 사례
    for item in captures:
        deck.add(
            "case",
            "AI 답변 · 답변 사례",
            case(folder, item),
            f"Soha AI 프롬프트 상세 화면({item['date'].replace('-', '.')} 분석)을 그대로 캡처했습니다. 화면을 누르면 크게 볼 수 있습니다.",
            strip=False,
            text={"headline": item["headline"]},
        )

    # AI 채널별
    def rate(item: dict[str, int] | None, field: str) -> float | None:
        return item[field] / item["answers"] * 100 if item and item.get("answers") else None

    channel_rows = []
    for item in more["channel_quarters"]:
        was, now = rate(item["before"], "exposed"), rate(item["after"], "exposed")
        delta = (now or 0) - (was or 0)
        channel_rows.append(
            [
                esc(ko(item["channel"])),
                (pct(was), "n dim"),
                (f'<i class="minibar" style="width:{(now or 0) * 1.1:.0f}px"></i>{pct(now)}', "n b"),
                (f"{'+' if delta > 0 else ''}{delta:.1f}%p", "n " + ("blue" if delta > 0 else "down")),
                (pct(rate(item["before"], "mentioned")), "n dim"),
                (pct(rate(item["after"], "mentioned")), "n"),
                (spark(more["channel_cited_runs"][item["channel"]]), "c"),
            ]
        )
    totals = more["channel_totals"]
    t_was, t_now = rate(totals["before"], "exposed"), rate(totals["after"], "exposed")
    shown_note = ""
    for item in more["channel_quarters"]:  # 답변이 뜨지 않은 질문이 있는 AI 는 뜬 응답만의 비율도 적습니다
        first, second = item["before"] or {}, item["after"] or {}
        if first.get("shown") and second.get("shown") and second["shown"] < second["answers"]:
            first_rate, second_rate = first["shown_exposed"] / first["shown"] * 100, second["shown_exposed"] / second["shown"] * 100
            shown_note += f" {ko(item['channel'])}는 답변이 뜬 응답만 보면 {first_rate:.1f}% → {second_rate:.1f}%입니다."
    channel_rows.append(
        [
            "__hl__",
            "전체",
            (pct(t_was), "n"),
            (pct(t_now), "n blue"),
            (f"{t_now - t_was:+.1f}%p", "n"),
            (pct(rate(totals["before"], "mentioned")), "n"),
            (pct(rate(totals["after"], "mentioned")), "n"),
            "",
        ]
    )
    deck.add(
        "channels",
        "AI 답변 · AI 채널별",
        table(
            [
                "AI",
                (f"노출률 {before_name}", "n"),
                (inside_name, "n"),
                ("변화", "n"),
                (f"언급률 {before_name}", "n"),
                (inside_name, "n"),
                (f"회차별 자사 인용 응답 ({md(more['run_days'][0])} → {md(more['run_days'][-1])})", "c"),
            ],
            channel_rows,
        ),
        f"노출률: 그 AI 의 응답 중 병원이 인용되거나 언급된 응답의 비율. 언급률: 병원명이 보인 응답의 비율. {before_name}와 {inside_name}는 같은 질문 {last['questions']}개 기준입니다.{shown_note} 출처: Soha AI.",
    )

    if has_search:
        # 구글 검색
        search_chart = combo(
            [month_label(item["month"], True) for item in gm],
            [item["clicks"] for item in gm],
            [item["impressions"] for item in gm],
            800,
            330,
            line_text=man,
            faded={index for index, item in enumerate(gm) if item["partial"]},
        )
        gq, gp = google["quarter"], google["previous"]
        partial = next((item for item in gm if item["partial"]), None)
        year_ago = {item["month"]: item["clicks"] for item in gm}
        full_q = [item for item in gm if item["month"] >= start.isoformat()[:7] and not item["partial"]]
        now_sum = sum(item["clicks"] for item in full_q)
        ago_sum = sum(year_ago.get(f"{int(item['month'][:4]) - 1}{item['month'][4:]}", 0) for item in full_q)
        span = f"{int(full_q[0]['month'][5:])}~{int(full_q[-1]['month'][5:])}월"
        cards = kpi(
            "하루 평균 클릭", f"{num(gp['per_day'])} → {num(gq['per_day'])}회", f"{pq}분기 → {q}분기({md(gq['to'])}까지)", size="mid"
        )
        cards += kpi(
            f"{span} 클릭",
            f"{num(now_sum)}회",
            f"전년 같은 기간 {num(ago_sum)}회의 {now_sum / ago_sum:.1f}배" if ago_sum else "",
            size="mid",
        )
        if partial:
            day_count = date.fromisoformat(google["last_day"]).day
            cards += kpi(
                f"{month_label(partial['month'])} ({md(google['last_day'])}까지)",
                f"{num(partial['clicks'])}회",
                f"하루 평균 {partial['clicks'] / day_count:.0f}회",
                size="mid",
            )
        deck.add(
            "search",
            "구글 검색(SEO) · 클릭과 노출",
            f'<div class="row g31"><div class="card">{legend([("클릭(회)", BLUE), ("노출(회)", NAVY)], "월별 · 흐린 막대는 집계 중인 달", dots={"노출(회)"})}{search_chart}</div><div class="col">{cards}</div></div>',
            f"출처: Google Search Console, 홈페이지 전체({esc(google['property'].replace('sc-domain:', ''))}) 웹 검색 기준. {google['last_day'].replace('-', '.')}까지 집계.",
        )

        # 검색어 구성
        recent = [item for item in gm if item["month"] >= notion["start"][:7]] if notion.get("start") else gm[-7:]
        query_chart = stacked(
            [month_label(item["month"]) for item in recent],
            [
                ("비브랜드 검색어", BLUE, [item["nonbrand"] for item in recent]),
                ("병원명 검색어", GOLD, [item["brand"] for item in recent]),
                ("검색어 비공개", MIST, [max(0, item["clicks"] - item["brand"] - item["nonbrand"]) for item in recent]),
            ],
            560,
            330,
            faded={index for index, item in enumerate(recent) if item["partial"]},
            inner="비브랜드 검색어",
        )
        query_rows = [
            [esc(item["query"]), (num(item["clicks"]), "n b"), (num(item["impressions"]), "n"), (f"{item['position']:.1f}", "n")]
            for item in google["queries"][:9]
        ]
        deck.add(
            "queries",
            "구글 검색(SEO) · 검색어 구성",
            f'<div class="row g2"><div class="card">{legend([("비브랜드 검색어", BLUE), ("병원명 검색어", GOLD), ("검색어 비공개", MIST)], "월별 클릭")}{query_chart}</div>'
            f'<div class="col"><p class="cap" style="margin:0">{q}분기 클릭 상위 비브랜드 검색어</p>{table(["검색어", ("클릭", "n"), ("노출", "n"), ("평균 순위", "n")], query_rows, "tight")}</div></div>',
            "병원명 검색어: 병원 이름이 들어간 검색어. 검색어 비공개: Google 이 검색어를 공개하지 않는 클릭. 출처: Google Search Console.",
        )

        # 클릭이 줄어든 글
        groups = pages["groups"]
        group_chart = stacked(
            [month_label(item["month"]) for item in groups],
            [
                ("그 밖의 기존 페이지", SKY, [item["rest"] for item in groups]),
                ("리드젠랩 발행 글", BLUE, [item["ours"] for item in groups]),
            ],
            480,
            330,
            faded={index for index, item in enumerate(groups) if partial and item["month"] == partial["month"]},
            inner="리드젠랩 발행 글",
        )
        first_m, second_m = pages["compare"]["from"], pages["compare"]["to"]
        month_clicks = {item["month"]: item["clicks"] for item in gm}
        extra = sorted(round((item["total"] / month_clicks[item["month"]] - 1) * 100, 1) for item in groups if month_clicks.get(item["month"]))
        over = f"{extra[0]:.1f}" if extra[0] == extra[-1] else f"{extra[0]:.1f}~{extra[-1]:.1f}"
        decline_rows = [
            [
                (esc(item["name"]) + (' <span class="tag ours">발행 글</span>' if item["ours"] else ""), ""),
                (num(item["before"]), "n dim"),
                (num(item["after"]), "n b"),
                (f"{item['after'] - item['before']:+,}", "n down"),
                (
                    f'<span class="was">{item["before_position"]:.1f} →</span> {item["after_position"]:.1f}'
                    if item["after_position"]
                    else "-",
                    "n",
                ),
            ]
            for item in pages["decliners"]
        ]
        deck.add(
            "decline",
            "구글 검색(SEO) · 클릭이 줄어든 글",
            f'<div class="row g12"><div class="card">{legend([("리드젠랩 발행 글", BLUE), ("그 밖의 기존 페이지", SKY)], "월별 클릭")}{group_chart}</div>'
            f'<div class="col"><p class="cap" style="margin:0">{month_label(first_m)} 대비 {month_label(second_m)} 클릭이 많이 줄어든 글</p>'
            f"{table(['글', (month_label(first_m), 'n'), (month_label(second_m), 'n'), ('증감', 'n'), ('평균 순위', 'n')], decline_rows, 'tight')}</div></div>",
            f"리드젠랩 발행 글: 발행 기록에 주소가 있는 홈페이지 글 {pages['published_urls']}개. 막대 위 전체 클릭은 글 단위 합계라 앞 장의 월 클릭보다 {over}% 많습니다. 출처: Google Search Console.",
        )

        # 콘텐츠 검색 성과
        ours_rows = [
            [
                esc(item["title"]),
                (f"{esc(item['kind'])} · {month_label(item['month'])}", "c"),
                (num(item["clicks"]), "n b"),
                (num(item["impressions"]), "n"),
                (f"{item['clicks'] / item['impressions'] * 100:.1f}%", "n"),
                (f"{item['position']:.1f}", "n"),
            ]
            for item in pages["ours_top"]
        ]
        q_groups = [item for item in groups if item["month"] >= start.isoformat()[:7]]
        before_group = next(item for item in groups if item["month"] == first_m)
        after_group = next(item for item in groups if item["month"] == second_m)
        ours_table = table(
            ["글", ("발행", "c"), ("클릭", "n"), ("노출", "n"), ("클릭률", "n"), ("평균 순위", "n")], ours_rows, "tight"
        )
        ours_clicks, ours_shown = sum(item["ours"] for item in q_groups), sum(item["ours_impressions"] for item in q_groups)
        span_months = f"{month_label(first_m)} → {month_label(second_m)}"
        side = (
            kpi(
                f"{q}분기 발행 글 클릭",
                f"{num(ours_clicks)}회",
                f"노출 {man(ours_shown)} 회 · {md(google['last_day'])}까지",
                dark=True,
            )
            + kpi(
                "발행 글 월 노출",
                f"{man(before_group['ours_impressions'])} → {man(after_group['ours_impressions'])}",
                span_months,
                size="mid",
            )
            + kpi("발행 글 월 클릭", f"{num(before_group['ours'])} → {num(after_group['ours'])}회", span_months, size="mid")
        )
        deck.add(
            "content",
            "콘텐츠 · 발행 글 검색 성과",
            f'<div class="row g31">{ours_table}<div class="col">{side}</div></div>',
            f"{q}분기({start.month}/1~{md(google['last_day'])}) 클릭 상위 발행 글. 네이버 발행분은 Google 검색 집계에 들어가지 않습니다. 출처: Google Search Console.",
        )

    # 돌아보기
    review = {"good_title": "", "good": [], "gap_title": "", "gap": [], **prose.get("review", {})}

    def column(title: str, items: list[str]) -> str:
        return f"<h3 data-edit>{esc(title)}</h3><ul>" + "".join(f"<li data-edit>{esc(item)}</li>" for item in items) + "</ul>"

    deck.add(
        "review",
        f"{q}분기 돌아보기",
        f'<div class="versus"><article class="card">{column(review["good_title"], review["good"])}</article><div class="arrow">→</div>'
        f'<article class="card dark">{column(review["gap_title"], review["gap"])}</article></div>',
    )

    ny, nq = (int(year) + 1, 1) if q == "4" else (int(year), int(q) + 1)
    deck.add("direction", f"{nq}분기 운영 방향", numbered(prose.get("direction", {}).get("items", [])))
    deck.add(
        "goals",
        f"{nq}분기 목표 (제안)",
        table(
            ["지표", f"{q}분기 기준", f"{nq}분기 목표", "확인 방법"],
            [
                [
                    (f"<b data-edit>{esc(a)}</b>", ""),
                    (f"<span data-edit>{esc(b)}</span>", ""),
                    (f"<span data-edit>{esc(c)}</span>", "blue"),
                    (f"<span data-edit>{esc(d)}</span>", "dim"),
                ]
                for a, b, c, d in prose.get("goals", {}).get("rows", [])
            ],
            "roomy",
        ),
    )

    # 실행 계획
    plan_months = [f"{ny}년 {(nq - 1) * 3 + offset}월" for offset in (1, 2, 3)]
    lanes = "".join(
        f'<div class="what"><b>{index:02d}</b><span data-edit>{esc(name)}</span></div><div class="lane"><i style="left:{first / 3 * 100:.1f}%;width:{(second - first) / 3 * 100:.1f}%;background:{BLUE if index % 2 else SKY}"></i></div>'
        for index, (name, first, second) in enumerate(prose.get("plan", {}).get("rows", []), 1)
    )
    deck.add(
        "plan",
        f"{nq}분기 실행 계획",
        f'<div class="gantt"><div></div>{"".join(f"<div class=mh>{esc(name)}</div>" for name in plan_months)}{lanes}</div>',
    )
    deck.add("discuss", "오늘 논의할 것", numbered(prose.get("discuss", {}).get("items", [])))

    # 부록
    prev_first = quarter_source.quarter_range(quarter_source.previous_quarter(quarter))[0].isoformat()
    known = config.get("history") or [
        *[row for row in quarter_math.SOHA_CHANGES if row[0] >= prev_first],
        *[
            [item["date"], f"추적 질문 {item['before']}개 → {item['after']}개", f"질문 수가 같은 {md(item['date'])} 회차 이후끼리 비교"]
            for item in more["question_changes"]
        ],
    ]
    changes = [tuple(row) for row in known] + [
        (
            item["date"],
            f"{ko(item['channel'])} 응답당 수집 출처 {item['before']:.1f}개 → {item['after']:.1f}개",
            f"{ko(item['channel'])} 인용은 {md(item['date'])} 회차 전후를 나눠서 봄",
        )
        for item in checks["shifts"]
    ]
    history = table(
        ["시점", "바뀐 내용", "비교할 때"],
        [[esc(when.replace("-", ".")), esc(what), esc(how)] for when, what, how in sorted(changes)]
        or [[("이번 비교 구간에는 측정 조건이 바뀐 기록이 없습니다.", "dim"), "", ""]],
        "tight",
    )
    short_runs = [f"{md(item['date'])}({num(item['answers'])}개)" for item in checks["incomplete"]]
    run_note = ""
    if more["duplicates"]:
        run_note += f" {', '.join(md(day) for day in more['duplicates'])}은 분석이 두 번 실행돼 나중 회차를 썼습니다."
    if short_runs:
        run_note += f" {', '.join(short_runs)} 회차는 응답이 {num(last['answers'])}개보다 적습니다."
    definitions = [
        ("질문 커버리지", f"추적 질문 {last['questions']}개 중 AI 한 곳 이상에서 병원이 인용되거나 언급된 질문의 비율"),
        ("자사 도메인 인용 응답", "답변 출처에 병원 홈페이지 주소가 들어간 응답 수"),
        ("인용된 자사 페이지", "출처에 나온 홈페이지 주소를 같은 글끼리 묶어 센 수. Soha AI 화면의 주소 수와 다를 수 있음"),
        ("병원명 언급", "응답 화면에 병원 이름이 보인 응답. 추천 목록, 본문 참고, 출처 표기로 나눠 봄"),
        ("노출률 · 언급률", "그 AI 의 응답 중 병원이 인용되거나 언급된 응답의 비율 · 병원명이 보인 응답의 비율"),
        ("회차", f"질문 {last['questions']}개를 AI 8개에 한 번씩 묻는 Soha AI 정기 분석 1회"),
        ("비브랜드 검색어", "병원 이름이 들어가지 않은 검색어"),
    ]
    rows = "".join(f"<tr><td class=b>{esc(name)}</td><td>{esc(text)}</td></tr>" for name, text in definitions)
    deck.add(
        "appendix",
        "부록 · 측정 기준",
        f'<div class="row g12"><div class="col"><p class="cap" style="margin:0">측정 조건 변경 이력</p>{history}</div>'
        f'<div class="col"><p class="cap" style="margin:0">지표 정의</p><table class="tight"><tbody>{rows}</tbody></table></div></div>',
        f"비교 기준: Soha AI 는 {before_name}와 {inside_name}의 회차 평균과 합산. 회차 하나를 볼 때는 {pq}분기 말({md(base['date'])})과 마지막 회차({md(last['date'])}).{run_note}" + (f" 검색은 {google['last_day'].replace('-', '.')}까지." if has_search else ""),
    )

    # 담당자가 초안을 볼 때 먼저 확인할 것. 고객용 화면에는 들어가지 않습니다.
    if more["unread"]:
        notes.append(f"추천 질문 응답 {more['unread']}건은 원문을 읽지 않고 규칙으로만 유형을 정했습니다.")
    if checks["incomplete"]:
        notes.append("응답이 덜 수집된 회차: " + ", ".join(f"{md(item['date'])}({num(item['answers'])}개)" for item in checks["incomplete"]))
    if more["duplicates"]:
        notes.append("분석이 두 번 실행돼 나중 회차를 쓴 날: " + ", ".join(md(day) for day in more["duplicates"]))
    notes += [f"{note['name']}: Soha AI 등록 주소({note['registered']})와 인용된 주소({note['cited']})가 다릅니다." for note in soha.get("domain_notes", [])]
    if not captures:
        notes.append("답변 사례 캡처가 없어 사례 장을 뺐습니다.")
    if not has_search:
        notes.append(f"구글 검색 자료를 읽지 못해 검색 장을 뺐습니다({google.get('error') or pages.get('error')}).")
    elif partial:
        notes.append(f"검색 수치는 {md(google['last_day'])}까지입니다. 달이 끝난 뒤 다시 생성하면 확정됩니다.")
    if notion["quarter_planned"]:
        notes.append(f"이번 분기 글 {notion['quarter_planned']}건이 아직 발행 전입니다({as_of.month}/{as_of.day} 기준).")
    others = (quarter_math._read_json(folder, "notion.json") or {}).get("other_planners") or []
    if others:
        notes.append("발행 건수는 기본 플래너만 셌습니다. 이 플래너의 글은 들어 있지 않습니다: " + ", ".join(others))
    if not more["top_pages"]:
        notes.append("이번 분기에 인용된 자사 페이지가 없어 많이 인용된 글 장을 뺐습니다.")
    if not more["recommend_total"]:
        notes.append("추천 유형 질문이 없어 추천 질문 장을 뺐습니다.")
    shown = {found for found in re.findall(r'data-key="([^"]+)"', "".join(deck.slides))}
    empty = [key for key in PROSE_KEYS if key in shown and not (prose.get(key) or {}).get("headline")]
    if empty:
        notes.append("결과 문장이 비어 있는 장: " + ", ".join(empty))
    (folder / "notes.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")

    template = (Path(__file__).resolve().parents[2] / "web" / "quarter.html").read_text(encoding="utf-8")
    title = f"{client} {year}년 {q}분기 GEO·SEO 리뷰"
    state = {
        "client": client,
        "quarter": quarter,
        "prose": prose,
        "judgments": quarter_math.judgments(folder),
        "captures": _load(folder / "captures.json", []),
    }
    slides = "\n".join([cover, *deck.slides])
    out = (
        template.replace("{{TITLE}}", esc(title))
        .replace("{{SLIDES}}", slides if config.get("hospital", True) else neutral(slides))
        .replace("{{FILENAME}}", json.dumps(title, ensure_ascii=False))
        .replace("{{STATE}}", json.dumps(state, ensure_ascii=False).replace("</", "<\\/"))
    )
    path = folder / f"{title} (초안).html"
    path.write_text(out, encoding="utf-8")
    return path


if __name__ == "__main__":  # pragma: no cover - 수동 실행용
    import sys

    name, period, brand_name = sys.argv[1], sys.argv[2], sys.argv[3]
    settings = json.loads((Path(__file__).resolve().parents[2] / "clients.json").read_text(encoding="utf-8")).get(name, {})
    mixups = settings.get("mixups") or {}
    print(
        build(
            quarter_source.folder(name, period),
            period,
            name,
            brand_name,
            {"text": mixups.get("text", ""), "sources": mixups.get("sources", "")},
            settings.get("quarter") or {},
        )
    )
