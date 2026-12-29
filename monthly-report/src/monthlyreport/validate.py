"""작업 파일 검사. v8 검사기(report_v8_writer)의 규칙을 그대로 포함하고 더 엄격합니다.

    FAIL    구조 오류·증빙 불일치·사유 없는 인용률 누락·자료 없음 — 내보내지 않습니다.
    REVIEW  부분 초안 — 저장하고 사람이 확인합니다(누락 사유, 내부 문구, 근거 없는 숫자 등).
    PASS    형식 검사 통과. 실측값이 맞는지까지 확인한 결과는 아닙니다.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from . import tables

IMAGE_PREFIXES = {
    "data:image/png;base64": lambda raw: raw.startswith(b"\x89PNG\r\n\x1a\n"),
    "data:image/jpeg;base64": lambda raw: raw.startswith(b"\xff\xd8\xff"),
    "data:image/webp;base64": lambda raw: raw[:4] == b"RIFF" and raw[8:12] == b"WEBP",
}

#: 고객이 볼 문구(요약·계획·집계 메모)에 남으면 안 되는 내부 표현 → REVIEW
INTERNAL_WORDS = (
    "플래너", "컨펌", "미기입", "미확인", "테스트", "배치 예시", "담당자", "조회 오류", "권한", "인증",
    "토큰", "에이전트", "MCP", "원본 SEO 도구", "연결된", "작성완료", "재확인", "작업 파일", "수집",
)
#: 고객용 HTML 어디에도 있으면 안 되는 것 → FAIL
LEAK_PATTERNS = (
    ("이메일 주소", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
    ("노션 내부 주소", r"notion\.(?:so|com|site)"),
    ("ChatGPT 주소", r"chatgpt\.com|chatgpt\.site"),
    ("구글 문서 주소", r"docs\.google\.com"),
    ("인증값", r"secret_[A-Za-z0-9]{8,}|ntn_[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9._-]{12,}|ya29\.[A-Za-z0-9_-]{8,}"),
    ("로컬 경로", r"file://|[A-Za-z]:\\\\?(?:Users|Documents)|(?<![\w.-])/(?:Users|home|tmp)/"),
    ("만료 링크", r"X-Amz-Signature|prod-files-secure"),
    ("내부 필드", r"\bwarnings\b|searchSource|gaSource|sohaSource"),
)


@dataclass
class Result:
    fails: list[str] = field(default_factory=list)
    reviews: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "FAIL" if self.fails else "REVIEW" if self.reviews else "PASS"

    @property
    def exit_code(self) -> int:
        return {"PASS": 0, "FAIL": 1, "REVIEW": 2}[self.status]


def public_url(value: str) -> bool:
    parts = urlsplit(value)
    return parts.scheme in ("http", "https") and bool(parts.hostname) and not re.search(r"\s", value)


def valid_image(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    prefix, separator, encoded = value.partition(",")
    if not separator or prefix not in IMAGE_PREFIXES:
        return False
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        return False
    return IMAGE_PREFIXES[prefix](raw)


def _row_error(field_name: str, cells: list[str], assets: dict[str, str], seen: set[str]) -> str | None:
    first = cells[0]
    if field_name in ("published", "upcoming"):
        if first not in tables.CONTENT_TYPES or not cells[1]:
            return "첫 열은 롱폼·숏폼·네이버 중 하나, 둘째 열은 전체 제목이어야 합니다."
        if field_name == "published":
            if not public_url(cells[2]):
                return "셋째 열에 공개 게시물 URL이 필요합니다."
            if len(cells) == 5 and cells[4] and cells[4] not in assets:
                return "순위 캡처 파일이 assets에 없습니다."
    elif field_name == "upcomingPlan":
        if first not in tables.PLAN_KINDS or first in seen:
            return "첫 열은 발행 유형(한 번씩만), 둘째 열은 건수여야 합니다."
        seen.add(first)
        if cells[1] and not cells[1].isdigit():
            return "발행 예정 건수는 0 이상의 정수여야 합니다."
    elif field_name == "metrics":
        if first in seen:
            return f"‘{first}’ 행이 두 번 들어갔습니다. 지표마다 정확히 한 행만 넣습니다."
        seen.add(first)
        rank = first.split(tables.GROUP_MARK)[0] == "브랜드 순위"
        for position, text in enumerate(cells[1:3]):
            if position == 0 and text in tables.EMPTY:
                continue  # 전월만 미측정
            try:
                value = tables.number(text)
            except ValueError:
                return f"숫자 형식을 확인하세요: {text!r}"
            if value is None:
                return "당월 값이 비어 있습니다. 미측정 지표는 행을 빼고 사유를 warnings에 적습니다."
            if rank and not (value.is_integer() and value >= 1):
                return "브랜드 순위는 1 이상의 정수여야 합니다."
            if not rank and not 0 <= value <= 100:
                return "비율은 0~100이어야 합니다."
    elif field_name in ("channels", "categories", "competitors"):
        try:
            values = [tables.number(text) for text in cells[1:3]]
        except ValueError:
            return "전월과 당월의 비율은 숫자여야 합니다."
        if any(value is None or not 0 <= value <= 100 for value in values):
            return "전월과 당월의 비율은 0~100이어야 합니다(두 시점이 모두 있어야 합니다)."
    elif field_name == "prompts":
        if first in seen:
            return "같은 질문이 두 번 들어갔습니다."
        seen.add(first)
        if cells[2] not in ("", "—", "0", "1") or cells[3] not in ("0", "1"):
            return "당월 노출은 0/1, 전월은 0/1 또는 미측정 빈칸이어야 합니다."
    elif field_name in ("soha", "web"):
        if not cells[1] or cells[3] not in assets:
            return "질문 원문과 assets에 들어 있는 캡처 파일명이 필요합니다."
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[2]):
                raise ValueError
            date.fromisoformat(cells[2])
        except ValueError:
            return "관찰일은 YYYY-MM-DD 형식이어야 합니다."
        citation = cells[5] if len(cells) == 6 else ""
        if cells[4] not in ("0", "1") or (citation and not public_url(citation)):
            return "언급 여부(0/1)와 인용 URL을 확인하세요."
        if cells[4] == "0" and not citation:
            return "언급 또는 자사 인용이 확인된 증빙만 넣습니다."
    return None


def has_soha(data: dict[str, str]) -> bool:
    return any(data.get(name, "").strip() for name in tables.SOHA_FIELDS)


def citation_missing(data: dict[str, str]) -> bool:
    names = [row[0] for row in tables.parse("metrics", data.get("metrics", ""))]
    return has_soha(data) and tables.CITATION_KPI not in names


def known_numbers(data: dict[str, str]) -> list[float]:
    """문구에 써도 되는 숫자: 자료에 있는 값, 건수, 그 차이와 증감률."""
    known: set[float] = set()
    token = re.compile(r"\d[\d,]*(?:\.\d+)?")

    def add(text: str) -> list[float]:
        found = [float(match.replace(",", "")) for match in token.findall(text)]
        known.update(found)
        return found

    for name in ("metrics", "channels", "categories", "competitors", "search", "ga", "gaChannels", "typeRates"):
        for row in tables.parse(name, data.get(name, "")):
            for cell in row[1:]:
                add(cell)
            try:
                before, after = tables.number(row[1]), tables.number(row[2])
            except (ValueError, IndexError):
                continue
            if before is not None and after is not None:
                known.add(abs(after - before))
                if before:
                    known.add(abs((after - before) / before * 100))
    for name in tables.NOTE_FIELDS:
        add(data.get(name, ""))
    prompts = tables.parse("prompts", data.get("prompts", ""))
    if prompts:
        known.update({len(prompts), sum(row[3] == "1" for row in prompts if len(row) > 3),
                      sum(row[2] == "0" and row[3] == "1" for row in prompts if len(row) > 3)})
    for name in ("published", "upcoming"):
        rows = tables.parse(name, data.get(name, ""))
        known.add(len(rows))
        for kind in tables.CONTENT_TYPES:
            known.add(sum(row[0] == kind for row in rows))
    for row in tables.parse("upcomingPlan", data.get("upcomingPlan", "")):
        for cell in row[1:]:
            add(cell)
    try:
        year, month = tables.split_period(data.get("period", ""))
        known.update({year, month, 12 if month == 1 else month - 1, 1 if month == 12 else month + 1})
    except ValueError:
        pass
    # 성과·운영계획 양식: 사실표와 목표 표의 숫자, 분석 기준일, 글 제목 속 숫자
    add(data.get("briefFacts", ""))
    add(data.get("goals", ""))
    for cells in tables.parse("sohaSource", data.get("sohaSource", ""))[:1]:
        for day in cells[:2]:
            add(day.replace("-", " "))
    if data.get("mode") == tables.BRIEF:
        for name in ("published", "upcoming"):
            for row in tables.parse(name, data.get(name, "")):
                add(row[1] if len(row) > 1 else "")
    return sorted(known)


def unknown_numbers(text: str, known: list[float]) -> list[str]:
    """문구 속 숫자 중 자료에서 확인되지 않는 것. 한 자리 정수는 보지 않습니다."""
    out = []
    for match in re.findall(r"\d[\d,]*(?:\.\d+)?", text):
        plain = match.replace(",", "")
        digits = len(plain.split(".")[1]) if "." in plain else 0
        value = float(plain)
        if digits == 0 and value < 10:
            continue
        if not any(abs(round(item, digits) - value) < 1e-9 for item in known):
            out.append(match)
    return out


def internal_words(text: str) -> list[str]:
    return [word for word in INTERNAL_WORDS if word in text]


#: 작업 내역(발행 전 양식)에서는 정상적으로 쓰는 말이라 내부 표현으로 보지 않습니다.
SETUP_ALLOWED = ("권한", "테스트", "인증", "연결된", "수집")


def leaks(html: str, allowed: list[str] | tuple[str, ...] = ()) -> list[str]:
    """고객용 HTML 소스에 남은 내부 정보. 이미지 데이터는 빼고 봅니다.

    allowed: 기획 매니저가 참고 자료로 직접 넣은 문서 주소. 그 주소 자체만 검사에서 뺍니다.
    """
    text = re.sub(r"data:image/[a-z]+;base64,[A-Za-z0-9+/=]+", "", html)
    for url in sorted(allowed, key=len, reverse=True):
        text = text.replace(url, "")
    found = []
    for label, pattern in LEAK_PATTERNS:
        match = re.search(pattern, text)
        if match:
            found.append(f"{label}: {match.group(0)[:60]}")
    return found


def validate(work: Any) -> Result:
    result = Result()
    if not isinstance(work, dict) or type(work.get("version")) is not int or work["version"] != 1:
        result.fails.append("작업 파일의 version은 숫자 1이어야 합니다.")
        return result
    data, assets = work.get("data"), work.get("assets")
    if not isinstance(data, dict) or not isinstance(assets, dict):
        result.fails.append("data와 assets가 객체여야 합니다.")
        return result
    if any(not isinstance(value, str) for value in data.values()):
        result.fails.append("data 안의 필드는 모두 문자열이어야 합니다.")
        return result
    try:
        tables.split_period(data.get("period", ""))
        if not data.get("client", "").strip():
            raise ValueError
    except ValueError:
        result.fails.append("고객사명과 집계 월 YYYY-MM이 필요합니다.")
        return result
    for filename, image in assets.items():
        if not filename or not valid_image(image):
            result.fails.append(f"assets의 {filename!r} 이미지 데이터를 확인하세요(PNG·JPEG·WebP 실제 이미지).")
    warnings = work.get("warnings", [])
    if not isinstance(warnings, list) or any(not isinstance(item, str) for item in warnings):
        result.fails.append("warnings는 내부 검수용 문자열 목록이어야 합니다.")
        warnings = []

    for field_name, (minimum, maximum) in tables.COLUMNS.items():
        seen: set[str] = set()
        rows = tables.parse(field_name, data.get(field_name, ""))
        limit = tables.EVIDENCE_LIMIT.get(field_name)
        if limit and len(rows) > limit:
            result.fails.append(f"{field_name}는 실측 대표 사례 {limit}장까지 담습니다.")
        for index, cells in enumerate(rows, 1):
            if not minimum <= len(cells) <= maximum or not cells[0]:
                result.fails.append(
                    f"{field_name} {index}행: 열 수 {len(cells)}개, 필요한 열 수 {minimum}~{maximum}개. 첫 열은 필수입니다."
                )
                continue
            error = _row_error(field_name, cells, assets, seen)
            if error:
                result.fails.append(f"{field_name} {index}행: {error}")

    competitors = tables.parse("competitors", data.get("competitors", ""))
    if competitors and _squash(competitors[0][0]) != _squash(data["client"]):
        result.reviews.append(f"경쟁사 표의 첫 행({competitors[0][0]})이 고객사명과 다릅니다. 첫 행은 고객사여야 합니다.")

    # ── 인용률: 정확히 한 행, 없으면 지정 형식의 사유 ──
    if citation_missing(data):
        prefix = tables.CITATION_KPI + ":"
        reasons = [item for item in warnings if item.startswith(prefix) and item[len(prefix):].strip()]
        if reasons:
            result.reviews.append("부분 초안: " + reasons[0])
        else:
            result.fails.append(
                "metrics에 ‘우리 사이트 인용률’이 빠졌습니다. Soha의 AI 답변 분석 > 프롬프트 > 전체 프롬프트에서 "
                "집계 월을 조회하세요. 실제로 조회할 수 없다면 warnings에 ‘우리 사이트 인용률: 조회 범위와 사유’를 기록하세요."
            )

    # ── Soha 분석일: 전월·당월 달 안의 분석인지 ──
    if has_soha(data):
        source = tables.parse("sohaSource", data.get("sohaSource", ""))
        if not source:
            result.reviews.append("Soha 수치의 분석일 근거(sohaSource)가 없습니다. 어느 분석일 기준인지 확인하세요.")
        else:
            cells = source[0] + [""] * 6
            manual = {"전월": cells[4] == "manual", "당월": cells[5] == "manual"}
            for label, text, period in (("전월", cells[0], tables.shift(data["period"], -1)),
                                         ("당월", cells[1], data["period"])):
                if not text and label == "전월":
                    continue
                start, end = tables.month_range(period)
                try:
                    observed = date.fromisoformat(text)
                except ValueError:
                    result.fails.append(f"Soha {label} 분석일을 읽을 수 없습니다: {text!r}")
                    continue
                # 말일 분석이 없을 때의 익월 1일 분석, 요청 메모가 정한 기준일은 받습니다.
                if not start <= observed <= end + timedelta(days=1) and not manual[label]:
                    result.fails.append(
                        f"Soha {label} 분석일 {text}이 {period} 밖입니다. 다른 달이나 최신 분석의 수치를 섞지 않습니다."
                    )

    # ── 보고 월 이후의 웹 질의를 과거 실적으로 소급하지 않습니다 ──
    _, month_end = tables.month_range(data["period"])
    for cells in tables.parse("web", data.get("web", "")):
        # 리포트를 만드는 익월 초(10일까지)에 직접 확인한 화면은 확인일을 그대로 표시해 씁니다. 그보다 늦으면 사람이 봅니다.
        if (len(cells) > 2 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", cells[2])
                and cells[2] > (month_end + timedelta(days=10)).isoformat()):
            result.reviews.append(
                f"AI 웹 답변 캡처({cells[0]}, {cells[2]})의 확인일이 집계 월보다 많이 늦습니다. 써도 되는지 확인하세요."
            )

    setup = data.get("mode", "") == tables.SETUP
    brief = data.get("mode", "") == tables.BRIEF
    if data.get("mode", "") not in ("", tables.SETUP, tables.BRIEF):
        result.fails.append(f"양식(mode) 값을 알 수 없습니다: {data.get('mode')!r}")
    if setup:
        _check_setup(data, result)

    # ── 소하 수치가 있으면 두 증빙 영역은 필수입니다(발행 전 양식은 출발선 수치만 싣습니다) ──
    if data.get("metrics", "").strip() and not setup:
        for field_name, label in (("soha", "Soha AI 노출 사례"), ("web", "AI 웹 답변")):
            if tables.parse(field_name, data.get(field_name, "")):
                continue
            if any(str(item).startswith(label + ":") for item in warnings):
                continue  # 수집할 때 남긴 사유가 이미 있습니다.
            result.reviews.append(f"‘{label}’에 실제 답변 캡처가 없어 그 칸 없이 만들었습니다. 필요하면 캡처를 넣어 주세요.")

    # ── 자료가 전혀 없으면 완료가 아닙니다 ──
    measured = ("metrics", "prompts", "search", "ga", "gaChannels", "published")
    if not setup and not any(data.get(name, "").strip() for name in measured):
        result.fails.append("실측 자료가 하나도 없습니다. 빈 리포트는 완료로 처리하지 않습니다.")

    for item in warnings:
        if not item.startswith(tables.CITATION_KPI + ":"):
            result.reviews.append("확인 필요: " + item)

    # ── 고객이 볼 문구 ──
    known = known_numbers(data)
    labels = {"achievement": "이번 달 완료한 작업" if setup else "이번 달 성과",
              "improvement": "진행 중인 작업" if setup else "개선할 부분", "next": "다음 달에 할 일",
              "plans": "다음 달 계획" if setup else "개선 계획", "searchNote": "구글 검색 집계 메모", "gaNote": "GA4 집계 메모"}
    if brief:
        _check_brief(data, result, known)
        labels = {name: label for name, label in labels.items() if name in tables.NOTE_FIELDS}
    for name, label in labels.items():
        text = data.get(name, "")
        if name in tables.PROSE_FIELDS and not text.strip():
            result.reviews.append(f"‘{label}’ 문구가 비어 있습니다.")
        words = internal_words(text)
        if words:
            result.reviews.append(f"‘{label}’에 내부용 표현이 있습니다: {', '.join(words)}")
        if name not in tables.NOTE_FIELDS:
            strange = unknown_numbers(text, known)
            if strange:
                result.reviews.append(f"‘{label}’에 자료에서 확인되지 않는 숫자가 있습니다: {', '.join(strange)}")
    words = internal_words(str(data.get("remarks", "")))
    if words:
        result.reviews.append(f"‘특이사항’에 내부용 표현이 있습니다: {', '.join(words)}")
    words = internal_words(data.get("upcomingPlan", "") + "\n" + data.get("upcoming", ""))
    if words:
        result.reviews.append(f"‘발행 예정 콘텐츠’에 내부용 표현이 있습니다: {', '.join(words)}")
    if not brief and not tables.parse("plans", data.get("plans", "")):
        result.reviews.append("다음 달 계획이 비어 있습니다." if setup else "개선 계획이 비어 있습니다.")
    if not data.get("search", "").strip() and data.get("searchNote", "").strip():
        result.reviews.append("구글 검색 수치가 없는데 집계 메모만 있습니다. 화면에는 표시되지 않습니다.")
    if not (data.get("ga", "").strip() or data.get("gaChannels", "").strip()) and data.get("gaNote", "").strip():
        result.reviews.append("GA4 수치가 없는데 집계 메모만 있습니다. 화면에는 표시되지 않습니다.")
    return result


def _check_brief(data: dict[str, str], result: Result, known: list[float]) -> None:
    """성과·운영계획 양식: 본문과 목표 표."""
    import json

    text = data.get("brief", "")
    try:
        if not isinstance(json.loads(text) if text.strip() else {}, dict):
            raise ValueError
    except ValueError:
        result.fails.append("본문(brief)의 형식이 깨졌습니다. 다시 생성해 주세요.")
        return
    body = tables.brief(text)
    titles = dict(tables.BRIEF_SECTIONS)
    parts = [("요약", str(body["summary"])), ("확인·요청사항", str(body["requests"])),
             ("목표 표의 평가 기준", str(body["goalsNote"])), ("발행 목록 안내", str(body["publishedNote"]))]
    for key, items in body["sections"].items():  # type: ignore[union-attr]
        label = "보충 자료" if key == tables.BRIEF_NOTES else titles[key].replace("{next}월 ", "다음 달 ")
        if not items and key != tables.BRIEF_NOTES:
            result.reviews.append(f"‘{label}’ 장이 비어 있어 고객용에는 나오지 않습니다.")
        for index, (head, content) in enumerate(items, 1):
            if not head or not content:
                result.reviews.append(f"‘{label}’ {index}번째 항목에 {'소제목' if not head else '본문'}이 없습니다.")
            parts.append((f"{label} {index}번째 항목", f"{head}\n{content}"))
    if not str(body["summary"]).strip():
        result.reviews.append("‘요약’이 비어 있습니다.")
    goals = tables.parse("goals", data.get("goals", ""))
    if not goals:
        result.reviews.append("목표 표가 비어 있습니다.")
    elif not any(len(row) > 4 and row[4] for row in goals):
        result.reviews.append("다음 달 목표가 한 줄도 없습니다.")
    for row in goals:
        if len(row) > 3 and row[3] and row[3] not in tables.GOAL_STATES:
            result.reviews.append(f"목표 표 ‘{row[0]}’의 결과 칸은 {'·'.join(tables.GOAL_STATES)} 중 하나로 적습니다: {row[3]}")
        elif len(row) > 3 and row[3] == "근접" and ("%p" in row[1] or "위" in row[1]):
            result.reviews.append(f"목표 표 ‘{row[0]}’: 순위와 격차에는 ‘근접’을 쓰지 않습니다(달성 또는 미달).")
    parts.append(("목표 표", "\n".join(" ".join(row) for row in goals)))
    for label, content in parts:
        words = internal_words(content)
        if words:
            result.reviews.append(f"‘{label}’에 내부용 표현이 있습니다: {', '.join(words)}")
        strange = unknown_numbers(content, known) if label != "목표 표" else []
        if strange:
            result.reviews.append(f"‘{label}’에 자료에서 확인되지 않는 숫자가 있습니다: {', '.join(strange)}")


def _check_setup(data: dict[str, str], result: Result) -> None:
    """콘텐츠 발행 전 양식: 작업 내역 카드."""
    import json

    text = data.get("setupWork", "")
    try:
        raw = json.loads(text) if text.strip() else []
        if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
            raise ValueError
    except ValueError:
        result.fails.append("작업 내역(setupWork)의 형식이 깨졌습니다. 다시 생성해 주세요.")
        return
    cards = tables.setup_cards(text)
    if not any(card["title"] and card["items"] for card in cards):
        result.reviews.append("작업 내역이 비어 있습니다. 초안에서 이번 달에 진행한 작업을 카드마다 적어 주세요.")
    for card in cards:
        if not card["items"]:
            continue
        body = " ".join([str(card["title"]), str(card["why"]), *map(str, card["items"]), *(str(d[0]) for d in card["docs"])])
        words = [word for word in internal_words(body) if word not in SETUP_ALLOWED]
        if words:
            result.reviews.append(f"작업 내역 ‘{card['title']}’에 내부용 표현이 있습니다: {', '.join(words)}")
        for label, url in card["docs"]:
            if not public_url(str(url)):
                result.reviews.append(
                    f"작업 내역 ‘{card['title']}’의 참고 자료 ‘{label}’에 주소가 없어 고객용에는 나오지 않습니다.")


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()
