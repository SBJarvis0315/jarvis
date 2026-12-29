"""작업 파일 → 고객용 HTML / 편집본 HTML.

고객용 HTML: 허용한 값과 실제 쓰는 이미지만 골라 새로 만든 단일 파일.
편집본 HTML: 담당자가 브라우저에서 문구를 고치고 고객용 HTML 을 저장하는 내부용 단일 파일.
            작업 파일 전체(경고 포함)가 들어 있어 다시 열거나 Claude 에게 돌려줄 수 있습니다.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import model, tables, validate

WEB = Path(__file__).resolve().parents[2] / "web"
MARKER = "<!-- REPORT_SCRIPT -->"
ORDER = ("report", "publishedPosts", "upcomingPosts", "embeddedImages", "outputTitle")


def safe_json(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _read(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def client_html(work: dict[str, Any]) -> str:
    """검사를 통과(PASS·REVIEW)한 작업 파일만 받습니다."""
    result = validate.validate(work)
    if result.fails:
        raise ValueError("FAIL 상태의 작업 파일은 고객용으로 내보내지 않습니다:\n" + "\n".join(result.fails))
    bindings = model.build(work["data"])
    report = bindings["report"]
    # 고객용에는 뺀 칸의 자료와, 성과·운영계획 양식에서 쓰지 않는 개선 계획을 아예 싣지 않습니다.
    for key, field in (("ga", "analytics"), ("gsc", "search")):
        if key in report["hidden"]:
            report[field] = None
    if report["brief"]:
        report["plans"] = []
        report["brief"]["notes"] = [item for item in report["brief"]["notes"] if all(item)]
    bindings["embeddedImages"] = {name: work["assets"][name] for name in model.used_images(bindings) if name in work["assets"]}
    script = "\n".join(f"const {key} = {safe_json(bindings[key])};" for key in ORDER)
    html = _read("template.html").replace(
        MARKER, f'<script type="module">\n{script}\n{_read("renderer.js")}\n</script>'
    )
    found = validate.leaks(html, tables.doc_urls(work["data"].get("setupWork", "")))
    if found:
        raise ValueError("고객용 HTML에 내부 정보가 남아 있습니다: " + " / ".join(found))
    return html


def studio_html(work: dict[str, Any]) -> str:
    """FAIL 이어도 만들 수 있습니다(무엇이 빠졌는지 보여주고, 내보내기 버튼만 막습니다)."""
    result = validate.validate(work)
    data = work["data"]
    try:
        bindings = model.build(data)
    except Exception as exc:  # 구조가 깨진 표가 있으면 화면을 그릴 수 없습니다.
        raise ValueError("표 형식 오류로 편집본을 만들 수 없습니다:\n" + "\n".join(result.fails)) from exc
    payload = {
        "work": work,
        "bindings": bindings,
        "images": [name for name in model.used_images(bindings) if name in work["assets"]],
        "template": _read("template.html"),
        "renderer": _read("renderer.js"),
        "review": {"status": result.status, "fails": result.fails, "reviews": result.reviews},
        "known": validate.known_numbers(data),
        "internalWords": list(validate.INTERNAL_WORDS),
        "planKinds": list(tables.PLAN_KINDS),
        "contentTypes": list(tables.CONTENT_TYPES),
        "leakPatterns": [list(item) for item in validate.LEAK_PATTERNS],
        "docHosts": list(tables.DOC_HOSTS),
        "setupAllowed": list(validate.SETUP_ALLOWED),
        "editable": {"fields": workspace_fields(), "columns": {"1": "전월", "2": "당월", "3": "설명"}},
    }
    return _read("studio.html").replace("/*PAYLOAD*/", safe_json(payload))


def workspace_fields() -> dict[str, str]:
    from .workspace import OVERRIDE_FIELDS

    return dict(OVERRIDE_FIELDS)


def extract_work(html: str) -> dict[str, Any]:
    """편집본 HTML 에서 (사람이 고친) 작업 파일을 꺼냅니다."""
    match = re.search(r'<script type="application/json" id="payload">(.*?)</script>', html, re.S)
    if not match:
        raise ValueError("편집본 HTML 이 아닙니다(작업 데이터가 없습니다).")
    return json.loads(match.group(1))["work"]


def goals_of(html: str) -> list[list[str]]:
    """리포트 HTML(초안 또는 고객용)에 실린 목표 표. 성과·운영계획 양식이 아니면 빈 목록입니다."""
    if 'id="payload"' in html:
        return tables.parse("goals", extract_work(html)["data"].get("goals", ""))
    match = re.search(r"^const report = (\{.*\});\s*$", html, re.M)
    if not match:
        return []
    try:
        brief = json.loads(match.group(1)).get("brief") or {}
    except json.JSONDecodeError:
        return []
    return [[str(cell) for cell in row] for row in brief.get("goals", []) if isinstance(row, list)]


def load_work(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    return extract_work(text) if path.suffix.lower() in (".html", ".htm") else json.loads(text)
