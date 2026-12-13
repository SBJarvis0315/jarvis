"""루틴 결과 알림 — 받을 주소(MAIL_TO)만 있으면 됩니다.

보내는 순서
  1. 서치콘솔 때문에 서버 브라우저에 이미 로그인돼 있는 구글 계정(growth → medical)의 Gmail 로 보냅니다.
     앱 비밀번호·추가 2단계 인증 같은 설정이 필요 없습니다.
  2. 두 계정 모두 로그인이 풀려 메일을 못 보내면(가장 알려야 할 때), 노션 '발행 URL 자동 색인 요청 실행 로그' 에
     받는 사람을 @멘션한 줄을 남깁니다 — 노션 앱 알림과 노션 알림 메일이 갑니다. 받는 주소가 노션 사용자이고,
     노션 연결에 '사용자 정보 읽기(이메일 포함)' 권한이 있을 때만 됩니다.
  (선택) secrets.env 에 SMTP_USER·SMTP_PASSWORD 를 넣어 두면 그걸 가장 먼저 씁니다(mailer.py).

시험:  python -m notionwp.notify --test
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import mailer
from .gsc import ACCOUNTS, Console, LoginError, MailError
from .notion_api import NotionError
from .runlog import KST

log = logging.getLogger(__name__)

ACCOUNT_ORDER = ("growth", "medical")


def recipients(env=None) -> list[str]:
    env = env if env is not None else os.environ
    return [a.strip() for a in env.get("MAIL_TO", "").split(",") if a.strip()]


def via_gmail(to: list[str], subject: str, body: str, *, skip=(), factory: Callable = Console) -> str:
    for key in ACCOUNT_ORDER:
        if key in skip:
            continue
        try:
            with factory(key) as console:
                console.ensure_login(approve_wait=60)
                console.send_mail(", ".join(to), subject, body)
            log.info("결과 메일을 보냈습니다 (%s Gmail)", ACCOUNTS[key])
            return key
        except (LoginError, MailError) as exc:
            log.warning("%s Gmail 로 보내지 못함: %s", ACCOUNTS[key], str(exc).splitlines()[0])
        except Exception as exc:  # noqa: BLE001 - 알림 실패가 루틴을 깨지 않게
            log.warning("%s Gmail 로 보내지 못함: %s", ACCOUNTS[key], exc)
    return ""


def _runlog_db() -> str:
    defaults = Path(__file__).resolve().parents[2] / "config" / "defaults.json"
    return json.loads(defaults.read_text(encoding="utf-8")).get("index_run_log", {}).get("database_id", "")


def via_notion(notion, to: list[str], subject: str, body: str) -> bool:
    """받는 사람을 노션에서 찾아 실행 로그에 @멘션 한 줄을 남깁니다."""
    wanted = {a.lower() for a in to}
    try:
        users, cursor = [], None
        while True:
            params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
            data = notion._request("GET", "/users", params=params)
            users += data.get("results", [])
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
    except NotionError as exc:
        log.warning("노션 사용자 목록을 못 읽어 노션 알림도 못 남깁니다 (연결에 '사용자 정보 읽기' 권한 필요): %s", str(exc)[:150])
        return False
    ids = [u["id"] for u in users if ((u.get("person") or {}).get("email") or "").lower() in wanted]
    if not ids:
        log.warning("받는 주소와 같은 노션 사용자가 없어 노션 알림을 못 남깁니다")
        return False
    now = datetime.now(KST).replace(microsecond=0)
    rich = [{"type": "mention", "mention": {"type": "user", "user": {"id": i}}} for i in ids]
    rich.append({"type": "text", "text": {"content": " " + body[:1800]}})
    try:
        notion._request("POST", "/pages", json={
            "parent": {"database_id": _runlog_db()},
            "properties": {
                "실행": {"title": [{"type": "text", "text": {"content": f"🔔 {subject}"[:200]}}]},
                "실행일시": {"date": {"start": now.isoformat()}},
                "고객사": {"rich_text": [{"type": "text", "text": {"content": "전체"}}]},
                "결과": {"select": {"name": "실패"}},
                "단계": {"select": {"name": "알림"}},
            },
            "children": [{"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich}}],
        })
    except NotionError as exc:
        log.warning("노션 알림을 남기지 못했습니다: %s", str(exc)[:200])
        return False
    log.info("결과 메일 대신 노션 알림을 남겼습니다")
    return True


def send(subject: str, body: str, *, skip=(), notion=None, env=None, factory: Callable = Console) -> str:
    """보낸 경로('smtp' · 'gmail:growth' · 'notion')를 돌려줍니다. 못 보냈으면 ''."""
    env = env if env is not None else os.environ
    to = recipients(env)
    if not to:
        return ""
    if env.get("SMTP_USER") and env.get("SMTP_PASSWORD") and mailer.send(subject, body, env=env):
        return "smtp"
    key = via_gmail(to, subject, body, skip=skip, factory=factory)
    if key:
        return f"gmail:{key}"
    if notion is None and env.get("NOTION_TOKEN"):
        from .index_targets import client

        notion = client(env["NOTION_TOKEN"])
    if notion is not None and via_notion(notion, to, subject, body):
        return "notion"
    log.warning("결과 메일을 보내지 못했습니다 (Gmail·노션 모두 실패)")
    return ""


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if argv[:1] == ["--test"]:
        if not recipients():
            print("MAIL_TO 가 비어 있어 보내지 않습니다.")
            return 1
        how = send("[서버 자동화] 알림 시험", "leadgen-automation 서버에서 보낸 시험 알림입니다. 이게 보이면 설정이 끝난 것입니다.")
        print({"": "시험 알림을 보내지 못했습니다. 위 경고를 확인하세요.", "notion": "메일 대신 노션 알림으로 보냈습니다."}
              .get(how, f"시험 메일을 보냈습니다 ({how}). 받은편지함(또는 스팸함)을 확인하세요."))
        return 0 if how else 1
    if argv[:1] == ["--send"] and len(argv) == 2:
        return 0 if send(argv[1], sys.stdin.read()) else 1
    print("사용법: python -m notionwp.notify --test | --send '제목' < 본문")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
