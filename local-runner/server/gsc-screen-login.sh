#!/bin/bash
# 자동 로그인이 구글 확인 화면에 막혔을 때만 씁니다. 서버 브라우저 화면을 내 컴퓨터 브라우저로 봅니다.
#
# 1) 내 컴퓨터 터미널에서 서버에 '터널' 을 걸어 접속합니다 (이 창은 열어 둡니다):
#      ssh -L 6080:localhost:6080 root@158.247.222.238
# 2) 그 접속 창에서:
#      sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/gsc-screen-login.sh growth
#    (medical 계정이면 growth 대신 medical)
# 3) 내 컴퓨터 브라우저에서 http://localhost:6080/vnc.html → '연결' → 서버의 크롬 화면에서 로그인을 마칩니다.
#    비밀번호는 서버가 먼저 넣어 줍니다. 구글이 묻는 확인(휴대폰 승인·코드 등)만 하면 됩니다.
#
# 화면은 서버 안(localhost)에만 열리고 SSH 터널로만 보입니다. 끝나면 저절로 닫힙니다.
set -uo pipefail
ACCOUNT="${1:?growth 또는 medical}"
RUN_USER="automation"
LG_HOME="/home/$RUN_USER/leadgen-automation"
REPO="$LG_HOME/jarvis"
DISP=":77"

[ "$(id -u)" -eq 0 ] || { echo "sudo 로 실행해 주세요"; exit 1; }
for bin in Xvfb x11vnc websockify; do
  command -v "$bin" >/dev/null || { echo "$bin 이 없습니다 — install-index.sh 를 먼저 실행하세요"; exit 1; }
done
NOVNC=/usr/share/novnc
[ -d "$NOVNC" ] || { echo "noVNC 가 없습니다 — install-index.sh 를 먼저 실행하세요"; exit 1; }

pids=()
cleanup() { kill "${pids[@]}" 2>/dev/null; wait 2>/dev/null; }
trap cleanup EXIT

sudo -u "$RUN_USER" Xvfb "$DISP" -screen 0 1366x900x24 -nolisten tcp >/dev/null 2>&1 & pids+=($!)
sleep 1
sudo -u "$RUN_USER" x11vnc -display "$DISP" -localhost -rfbport 5977 -nopw -forever -shared -quiet >/dev/null 2>&1 & pids+=($!)
websockify --web "$NOVNC" 127.0.0.1:6080 127.0.0.1:5977 >/dev/null 2>&1 & pids+=($!)
sleep 1

echo "내 컴퓨터 브라우저에서 http://localhost:6080/vnc.html 을 열고 '연결' 을 누르세요. (최대 20분 기다립니다)"
sudo -u "$RUN_USER" -H bash -c "set -a; . '$LG_HOME/secrets.env'; set +a
  export LG_HOME='$LG_HOME' DISPLAY='$DISP' PYTHONPATH='$REPO/notion-wp-publish/src'
  cd '$REPO/notion-wp-publish' && '$LG_HOME/venv/bin/python' -m notionwp.gsc screen '$ACCOUNT'"
