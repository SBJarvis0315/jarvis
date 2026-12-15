"""Search Console·GA4 실측값 → 리포트 표.

수집은 이 모듈 밖에서 하고, 여기에는 기간과 함께 읽은 값만 들어옵니다.

    search = {"property": "https://www.example.com/blog/",
              "previous": {"start": "2026-10-01", "end": "2026-10-31",
                           "clicks": 2169, "impressions": 97162, "ctr": 0.0223, "position": 4.8},
              "current":  {…}}
    ga = {"property_id": "123456789",
          "previous": {"start": …, "end": …, "metrics": {"세션": 1637, "참여율": 0.7276, …}},
          "current": {…},
          "channels": [{"name": "Organic Search", "previous": 939, "current": 1306}, …],
          "channel_dimension": "sessionDefaultChannelGroup"}

비율 변화는 %p, 건수의 상대 변화는 % 로 씁니다. 전월이 0이면 상대 증감률을 생략하고,
어느 한쪽이 그 달 전체가 아니면(부분 기간) 범위를 적고 증감을 생략합니다.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from . import tables

DASH = "—"
GA_ORDER = ("활성 사용자", "총 사용자", "신규 사용자", "세션", "참여 세션", "참여율", "주요 이벤트")
GA_RATIOS = ("참여율",)


def _full_month(span: dict[str, Any], period: str) -> bool:
    start, end = tables.month_range(period)
    return date.fromisoformat(span["start"]) == start and date.fromisoformat(span["end"]) == end


def _span_text(span: dict[str, Any]) -> str:
    start, end = date.fromisoformat(span["start"]), date.fromisoformat(span["end"])
    return f"{start.month}/{start.day}–{end.month}/{end.day}"


def _count(value: float) -> str:
    return f"{round(value):,}"


def _relative(previous: float, current: float, digits: int = 1) -> str:
    if not previous:
        return DASH
    change = (current - previous) / previous * 100
    return f"{'+' if change >= 0 else '−'}{abs(change):.{digits}f}%"


def _points(previous: float, current: float, digits: int = 1) -> str:
    # 표에 보이는 값(소수 첫째 자리)끼리 뺍니다. 보이는 두 값과 증감이 어긋나지 않게 합니다.
    change = round(round(current * 100, digits) - round(previous * 100, digits), digits)
    if not change:
        return "변동 없음"
    return f"{'+' if change > 0 else '−'}{abs(change):.{digits}f}%p"


def scope_text(prop: str) -> str:
    """`sc-domain:example.com` 과 URL 접두어는 범위가 다릅니다."""
    if prop.startswith("sc-domain:"):
        return prop.split(":", 1)[1] + " 도메인 전체"
    return re.sub(r"^https?://(www\.)?", "", prop)


def search_table(search: dict[str, Any], period: str) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    cur, prev = search["current"], search.get("previous")
    if not _full_month(cur, period):
        raise ValueError(f"Search Console 당월 조회 기간({_span_text(cur)})이 {period} 전체가 아닙니다.")
    note = [f"검색 범위는 {scope_text(search['property'])}입니다."]
    comparable = bool(prev)
    if prev and not _full_month(prev, tables.shift(period, -1)):
        comparable = False
        note.insert(0, f"전월은 {_span_text(prev)}만 집계되어 전월 대비 증감은 생략했습니다.")
        warnings.append(f"Search Console 전월 조회 기간이 부분 기간({_span_text(prev)})입니다.")

    def row(label: str, key: str, fmt: Any, change: Any) -> list[str]:
        before = fmt(prev[key]) if prev else ""
        return [label, before, fmt(cur[key]), change(prev[key], cur[key]) if comparable else DASH]

    def position_change(before: float, after: float) -> str:
        # 순위는 숫자가 작아질수록 좋아진 것이라 부호 대신 말로 적습니다.
        diff = round(round(after, 1) - round(before, 1), 1)
        return "변동 없음" if not diff else f"{abs(diff):.1f} {'하락' if diff > 0 else '개선'}"

    rows = [
        row("검색 노출", "impressions", _count, _relative),
        row("검색 클릭", "clicks", _count, _relative),
        row("클릭률", "ctr", lambda v: f"{v * 100:.1f}%", _points),
        row("평균 게재 순위", "position", lambda v: f"{v:.1f}위", position_change),
    ]
    return {
        "search": tables.serialize(rows),
        "searchNote": " ".join(note),
        "searchSource": search["property"],
    }, warnings


def ga_tables(ga: dict[str, Any], period: str) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    prop = str(ga.get("property_id", ""))
    if not prop.isdigit():
        raise ValueError("GA4 속성 ID는 숫자여야 합니다. G-로 시작하는 측정 ID나 계정 이메일은 속성 ID가 아닙니다.")
    cur, prev = ga["current"], ga.get("previous")
    if not _full_month(cur, period):
        raise ValueError(f"GA4 당월 조회 기간({_span_text(cur)})이 {period} 전체가 아닙니다.")
    comparable = bool(prev) and _full_month(prev, tables.shift(period, -1))
    note = []
    if prev and not comparable:
        note.append(f"전월은 {_span_text(prev)}만 집계되어 전월 대비 증감은 생략했습니다.")
        warnings.append(f"GA4 전월 조회 기간이 부분 기간({_span_text(prev)})입니다.")

    rows = []
    for name in GA_ORDER:
        if name not in cur["metrics"]:
            continue  # 실측한 값만 넣습니다.
        after = cur["metrics"][name]
        before = prev["metrics"].get(name) if prev else None
        ratio = name in GA_RATIOS
        show = (lambda v: f"{v * 100:.1f}%") if ratio else _count
        if before is None or not comparable:
            change = DASH
        elif ratio:
            change = _points(before, after)
        elif not before:
            change = DASH
        else:
            diff = after - before
            change = f"{'+' if diff >= 0 else '−'}{abs(round(diff)):,} ({_relative(before, after)})"
        rows.append([name, "" if before is None else show(before), show(after), change])

    total = sum(channel["current"] for channel in ga.get("channels", []))
    channels = []
    for channel in sorted(ga.get("channels", []), key=lambda c: -c["current"]):
        before = channel.get("previous")
        share = f"{channel['current'] / total * 100:.1f}%" if total else DASH
        change = _relative(before, channel["current"]) if comparable and before else DASH
        channels.append([
            channel["name"], "" if before is None else _count(before), _count(channel["current"]), share, change,
        ])
    return {
        "ga": tables.serialize(rows),
        "gaChannels": tables.serialize(channels),
        "gaNote": " ".join(note),
        "gaSource": prop,
    }, warnings
