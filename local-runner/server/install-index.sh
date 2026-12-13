#!/bin/bash
# 이미 썸네일 루틴이 설치된 leadgen-automation 서버에 '서치콘솔 색인 요청' 루틴을 더합니다. root 로 실행합니다.
# 여러 번 실행해도 안전합니다.
#
#   sudo -u automation -H git -C /home/automation/leadgen-automation/jarvis pull -q origin main
#   sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/install-index.sh
#
# 하는 일
#   1. 가상 화면(xvfb)·한글 글꼴·화면 로그인 도구 설치
#   2. 구글 계정 비밀번호(growth·medical)를 secrets.env 에 저장 — 화면에 보이지 않게 입력받습니다
#   3. 두 계정 첫 로그인 (휴대폰 승인이 필요하면 안내합니다)
#   4. 매일 09:00 · 20:00 · 22:00 자동 실행 등록 (+ 선택: 매 회차 결과 메일)
main() {
  set -euo pipefail
  RUN_USER="automation"
  LG_HOME="/home/$RUN_USER/leadgen-automation"
  REPO="$LG_HOME/jarvis"
  SECRETS="$LG_HOME/secrets.env"
  UNIT="leadgen-index-request"
  HERE="$REPO/local-runner/server"

  say()  { printf '\n\033[1m▶ %s\033[0m\n' "$*"; }
  fail() { printf '\n\033[31m✖ %s\033[0m\n' "$*"; exit 1; }
  as_user() { sudo -u "$RUN_USER" -H bash -lc "cd ~ && $*"; }

  [ "$(id -u)" -eq 0 ] || fail "root 로 실행해 주세요: sudo bash install-index.sh"
  [ -d "$REPO/.git" ] && [ -x "$LG_HOME/venv/bin/python" ] || fail "먼저 setup.sh 로 기본 설치를 마쳐 주세요."
  [ -f "$SECRETS" ] || fail "비밀값 파일이 없습니다: $SECRETS (setup.sh 를 먼저)"

  say "1/4 가상 화면·한글 글꼴·화면 로그인 도구"
  export DEBIAN_FRONTEND=noninteractive
  apt-get -o DPkg::Lock::Timeout=600 install -y -qq xvfb xauth fonts-noto-cjk x11vnc novnc websockify >/dev/null
  as_user "'$LG_HOME/venv/bin/pip' install -q -r '$REPO/notion-wp-publish/requirements.txt'"
  as_user "'$LG_HOME/venv/bin/python' -m playwright install chromium" >/dev/null
  mkdir -p "$LG_HOME/state" "$LG_HOME/browser" "$LG_HOME/logs/gsc"
  chown -R "$RUN_USER:$RUN_USER" "$LG_HOME/state" "$LG_HOME/browser" "$LG_HOME/logs"
  chmod 700 "$LG_HOME/browser"   # 로그인 쿠키가 들어 있습니다

  say "2/4 구글 계정 비밀번호 (입력해도 화면에 안 보이는 게 정상입니다)"
  # 이름=값 한 줄을 넣거나 바꿉니다. 값은 명령줄에 올리지 않고 환경변수로만 넘깁니다.
  upsert() {
    NAME="$1" VAL="$2" python3 - "$SECRETS" <<'PY'
import os, re, sys
path, name, val = sys.argv[1], os.environ["NAME"], os.environ["VAL"]
quoted = "'" + val.replace("'", "'\\''") + "'"
lines = open(path, encoding="utf-8").read().splitlines()
pat = re.compile(rf"^\s*{re.escape(name)}=")
out, done = [], False
for line in lines:
    if pat.match(line):
        if not done:
            out.append(f"{name}={quoted}")
        done = True
    else:
        out.append(line)
if not done:
    out.append(f"{name}={quoted}")
open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY
  }
  has_key() { grep -qE "^\s*$1=" "$SECRETS"; }
  value_of() { ( set -a; . "$SECRETS"; set +a; printf '%s' "${!1:-}" ); }

  grep -q "서치콘솔 색인 요청" "$SECRETS" || printf '\n# 서치콘솔 색인 요청 — 구글 계정 비밀번호와 (있으면) OTP 비밀키\n' >> "$SECRETS"
  for acct in growth medical; do
    up=$(echo "$acct" | tr a-z A-Z)
    if [ -z "$(value_of "GSC_${up}_PASSWORD")" ]; then
      read -rsp "  $acct@lead-gen.team 비밀번호: " pw; echo
      [ -n "$pw" ] || fail "비밀번호가 비어 있습니다."
      upsert "GSC_${up}_PASSWORD" "$pw"; unset pw
    else
      echo "  $acct@lead-gen.team 비밀번호: 이미 있음"
    fi
    if ! has_key "GSC_${up}_TOTP"; then
      echo "  (선택) $acct 계정에 'OTP 앱' 2단계 인증을 켜 두셨다면 그 비밀키(영문·숫자 32자 안팎)를 넣으세요."
      echo "        넣어 두면 재로그인 때 휴대폰 승인 없이 혼자 로그인합니다. 없으면 그냥 엔터."
      read -rsp "  $acct OTP 비밀키: " otp; echo
      upsert "GSC_${up}_TOTP" "$otp"; unset otp
    fi
  done
  chown "$RUN_USER:$RUN_USER" "$SECRETS"; chmod 600 "$SECRETS"

  say "결과 메일 (매 회차 결과·로그인 문제를 메일로 받기)"
  if ! has_key MAIL_TO; then
    echo "  결과를 받을 메일 주소 (여러 개면 쉼표로, 안 받으려면 그냥 엔터):"
    read -rp "  받을 주소: " mail_to
    upsert MAIL_TO "$mail_to"
    if [ -n "$mail_to" ]; then
      echo "  보내는 데 쓸 Gmail 주소와 그 계정의 '앱 비밀번호'(16자리)가 필요합니다."
      echo "  앱 비밀번호 만들기: 그 Gmail 로 https://myaccount.google.com/apppasswords → 이름 아무거나 → 만들기"
      read -rp "  보내는 Gmail 주소: " smtp_user
      read -rsp "  앱 비밀번호(16자리): " smtp_pw; echo
      upsert SMTP_USER "$smtp_user"; upsert SMTP_PASSWORD "$smtp_pw"; unset smtp_pw
    fi
  else
    echo "  메일 설정: 이미 있음 (바꾸려면 secrets.env 의 MAIL_TO·SMTP_USER·SMTP_PASSWORD)"
  fi
  chown "$RUN_USER:$RUN_USER" "$SECRETS"; chmod 600 "$SECRETS"
  if [ -n "$(value_of MAIL_TO)" ]; then
    as_user "set -a; . '$SECRETS'; set +a; PYTHONPATH='$REPO/notion-wp-publish/src' '$LG_HOME/venv/bin/python' -m notionwp.mailer --test" \
      || echo "  ⚠ 시험 메일 실패 — 앱 비밀번호를 확인하세요 (nano $SECRETS 후 이 스크립트 다시 실행)"
  fi

  say "3/4 첫 로그인"
  for acct in growth medical; do
    echo "— $acct@lead-gen.team"
    if as_user "set -a; . '$SECRETS'; set +a; export LG_HOME='$LG_HOME' PYTHONPATH='$REPO/notion-wp-publish/src'; \
        cd '$REPO/notion-wp-publish' && xvfb-run -a --server-args='-screen 0 1366x900x24' \
        '$LG_HOME/venv/bin/python' -m notionwp.gsc login $acct --wait 600"; then
      :
    else
      cat <<MSG
  ⚠ $acct 자동 로그인이 구글 확인 화면에 막혔습니다. 화면 로그인으로 한 번만 마쳐 주세요:
     내 컴퓨터 새 터미널:  ssh -L 6080:localhost:6080 root@158.247.222.238
     그 창에서:           sudo bash $HERE/gsc-screen-login.sh $acct
     내 컴퓨터 브라우저:   http://localhost:6080/vnc.html → 연결 → 로그인 마치기
MSG
    fi
  done

  say "4/4 매일 09:00 · 20:00 · 22:00 자동 실행 등록"
  cat > /etc/systemd/system/$UNIT.service <<UNITEOF
[Unit]
Description=Leadgen Search Console index request routine
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
Environment=LG_HOME=$LG_HOME
ExecStart=/bin/bash $HERE/run-index.sh
TimeoutStartSec=4h
UNITEOF
  cat > /etc/systemd/system/$UNIT.timer <<UNITEOF
[Unit]
Description=Run Search Console index request routine at 09, 20, 22 KST

[Timer]
OnCalendar=*-*-* 09,20,22:00:00
Persistent=true

[Install]
WantedBy=timers.target
UNITEOF
  systemctl daemon-reload
  systemctl enable --now $UNIT.timer
  systemctl list-timers $UNIT.timer --no-pager | head -3

  say "설치 완료"
  cat <<MSG
- 매일 09:00 · 20:00 · 22:00(한국 시간)에 색인 요청 루틴이 이 서버에서 돕니다.
- 시험 (요청·노션 쓰기 없이 로그인·검사만):
    sudo -u $RUN_USER -H bash $HERE/run-index.sh --check; tail -40 "\$(ls -t $LG_HOME/logs/*색인*.log | head -1)"
- 지금 바로 실제 실행:   systemctl start $UNIT.service
- 자동 실행 끄기:        systemctl disable --now $UNIT.timer
- 서버가 정상인 걸 확인한 뒤 맥북 aside 의 색인 요청 루틴을 꺼 주세요 (둘이 같이 돌면 같은 행을 두 번 처리합니다).
MSG
}

main "$@"
exit $?
