"""서버 루틴 결과를 메일로 보냅니다.

서버의 secrets.env 에 아래를 넣으면 켜집니다(MAIL_TO 가 비어 있으면 아무것도 안 함).
  MAIL_TO        받을 주소 (여러 개면 쉼표로)
  SMTP_USER      보내는 Gmail 주소
  SMTP_PASSWORD  그 계정의 '앱 비밀번호' 16자리 (평소 비밀번호가 아님)
  SMTP_HOST / SMTP_PORT  기본 smtp.gmail.com / 587

메일이 안 가도 루틴 결과는 바뀌지 않습니다. 경고만 남깁니다.

시험:  python -m notionwp.mailer --test
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage

log = logging.getLogger(__name__)


def configured(env=None) -> bool:
    env = env if env is not None else os.environ
    return bool(env.get("MAIL_TO", "").strip())


def send(subject: str, body: str, *, env=None, smtp_cls=smtplib.SMTP) -> bool:
    env = env if env is not None else os.environ
    to = [a.strip() for a in env.get("MAIL_TO", "").split(",") if a.strip()]
    if not to:
        return False
    user = env.get("SMTP_USER", "").strip()
    password = env.get("SMTP_PASSWORD", "").replace(" ", "").strip()
    if not (user and password):
        log.warning("메일 설정이 반쪽입니다: SMTP_USER·SMTP_PASSWORD 가 필요합니다")
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"leadgen-automation <{user}>"
    msg["To"] = ", ".join(to)
    msg.set_content(body)
    try:
        with smtp_cls(env.get("SMTP_HOST", "smtp.gmail.com"), int(env.get("SMTP_PORT", "587")), timeout=30) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(user, password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("결과 메일을 보내지 못했습니다: %s", exc)
        return False
    log.info("결과 메일을 보냈습니다")
    return True


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if argv[:1] == ["--test"]:
        if not configured():
            print("MAIL_TO 가 비어 있어 메일을 보내지 않습니다.")
            return 1
        ok = send("[서버 자동화] 메일 시험", "leadgen-automation 서버에서 보낸 시험 메일입니다. 이 메일이 보이면 설정이 끝난 것입니다.")
        print("시험 메일을 보냈습니다. 받은편지함(또는 스팸함)을 확인하세요." if ok else "시험 메일을 보내지 못했습니다. 위 경고를 확인하세요.")
        return 0 if ok else 1
    if argv[:1] == ["--send"] and len(argv) == 2:
        return 0 if send(argv[1], sys.stdin.read()) else 1
    print("사용법: python -m notionwp.mailer --test | --send '제목' < 본문")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
