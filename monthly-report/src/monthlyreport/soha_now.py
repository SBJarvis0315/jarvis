"""소하 '지금 분석 실행' — 매월 1일과 말일에 팀 계정으로 고객사마다 누릅니다.

팀 계정 하나에 모든 고객사 사이트가 연결되어 있습니다. 계정 값은 환경변수
SOHA_TEAM_ID / SOHA_TEAM_PW 로만 받고, 어디에도 출력하지 않습니다.
같은 날 여러 번 돌려도 안전합니다(오늘 이미 분석된 사이트는 누르지 않습니다).
"""

from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import subprocess
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "soha_run_now.js"
KST = ZoneInfo("Asia/Seoul")
RETRY = ("확인 필요", "보류", "실패")  # 다음 재시도 때 다시 볼 결과
LOG = "43668fa2-06ff-818b-a8f0-000b60eb322c"  # 자동화 운영센터 > 소하 1일 & 말일 분석 자동 실행 로그


def today() -> dt.date:
    return dt.datetime.now(KST).date()


def run_day(day: dt.date) -> str:
    """'1일' / '말일' / ''(실행일 아님)"""
    if day.day == 1:
        return "1일"
    return "말일" if day.day == calendar.monthrange(day.year, day.month)[1] else ""


def targets(notion: Any) -> list[str]:
    """위키 프로젝트 중 상태가 '진행 중'이고 팀이 Medical 인 고객사. 매번 새로 읽습니다."""
    from . import notion_source

    out = []
    for row in notion.rows(notion_source.PROJECTS):
        props = row["properties"]
        name = notion_source.plain(props.get("프로젝트 이름"))
        teams = [item["name"] for item in props.get("팀", {}).get("multi_select", [])]
        if name and "템플릿" not in name and notion_source.plain(props.get("상태")) == "진행 중" and "Medical" in teams:
            out.append(name)
    return out


def run(names: list[str], dry: bool = False, day: dt.date | None = None) -> dict[str, Any]:
    day = day or today()
    kind = run_day(day)
    out: dict[str, Any] = {"date": day.isoformat(), "day": kind or "실행일 아님", "dry": dry}
    if not kind and not dry:
        return {**out, "stopped": "오늘은 1일도 말일도 아니어서 아무것도 누르지 않았습니다."}
    user, password = os.environ.get("SOHA_TEAM_ID", ""), os.environ.get("SOHA_TEAM_PW", "")
    if not user or not password:
        return {**out, "stopped": "소하 팀 계정 값이 없습니다. 클라우드 환경 설정에 SOHA_TEAM_ID 와 SOHA_TEAM_PW 를 넣어 주세요."}
    if not names:
        return {**out, "stopped": "진행 중인 고객사가 없습니다."}
    env = dict(os.environ, SOHA_ID=user, SOHA_PW=password, TARGETS=json.dumps(names, ensure_ascii=False),
               MONTH=str(day.month), DAY=str(day.day), DRY="1" if dry else "0")
    try:
        done = subprocess.run(["node", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=120 + 150 * len(names))
    except subprocess.TimeoutExpired:
        return {**out, "stopped": "소하 화면이 제시간에 끝나지 않았습니다. 다음 재시도에서 남은 고객사를 다시 확인합니다."}
    text = (done.stdout + "\n" + done.stderr).replace(password, "***").replace(user, "***")
    for line in text.splitlines():
        if line.startswith("RESULT "):
            found = json.loads(line[7:])
            results = found["results"]
            return {**out, "results": results, "others": found.get("others", []),
                    "retry": [item["client"] for item in results if item.get("result") in RETRY]}
        if line.startswith("STOP "):
            return {**out, "stopped": line[5:]}
    tail = text.strip().splitlines()[-1][:160] if text.strip() else "출력 없음"
    return {**out, "stopped": "소하 실행 결과를 읽지 못했습니다: " + tail}


def log_fields(out: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
    """실행 결과 한 건을 로그 표의 한 줄로 바꿉니다. 계정 값은 결과에 애초에 들어 있지 않습니다."""
    results = out.get("results", [])
    started = sum(1 for item in results if item.get("result") == "분석 시작 확인")
    retry = out.get("retry", [])
    if "stopped" in out:
        verdict, detail = "실패", out["stopped"]
    else:
        verdict = "확인 필요" if retry else ("성공" if started else "할 일 없음")
        lines = [f"{item['client']} — {item.get('result', '')}" + (f"({item['detail']})" if item.get("detail") else "")
                 for item in results]
        if out.get("others"):
            lines.append("프로젝트가 없는 사이트(누르지 않음): " + ", ".join(out["others"]))
        detail = "\n".join(lines)

    def text(value: str) -> dict[str, Any]:
        return {"rich_text": [{"type": "text", "text": {"content": value[:1900]}}]} if value else {"rich_text": []}

    return {"실행": {"title": [{"type": "text", "text": {"content": f"{now:%Y-%m-%d %H:%M} {out['day']}"}}]},
            "실행일시": {"date": {"start": now.replace(microsecond=0).isoformat()}},
            "구분": {"select": {"name": out["day"]}}, "결과": {"select": {"name": verdict}},
            "새로 누름": {"number": started}, "확인 필요 고객사": text(", ".join(retry)), "상세": text(detail)}


def log(notion: Any, out: dict[str, Any]) -> dict[str, Any]:
    """1일·말일의 실제 실행만 노션 로그 표에 남깁니다(시험 실행과 실행일이 아닌 날은 남기지 않습니다)."""
    if out.get("dry") or out.get("day") not in ("1일", "말일"):
        return out
    try:
        notion.call("POST", "/pages", json={"parent": {"type": "data_source_id", "data_source_id": LOG},
                                            "properties": log_fields(out, dt.datetime.now(KST))})
        return {**out, "logged": True}
    except Exception as exc:  # 로그를 못 남겨도 실행 결과 보고는 그대로 합니다.
        return {**out, "logged": False, "log_error": str(exc)[:160]}
