#!/bin/bash
# Vultr 서버(Ubuntu 24.04)에 롱폼·엔티티 썸네일 루틴을 설치합니다. root 로 실행합니다.
# 여러 번 실행해도 안전합니다. 처음에는 중간에 로그인 세 번(GitHub·ChatGPT·Claude)을 안내합니다.
#
#   curl -fsSL -o setup.sh <이 파일 주소> 또는 저장소를 받은 뒤:
#   sudo bash setup.sh
#
# 이 서버(leadgen-automation)에서만 실행하세요. 같은 Vultr 계정의 다른 서버는 운영 중입니다.
set -euo pipefail

RUN_USER="automation"
LG_HOME="/home/$RUN_USER/leadgen-automation"
REPO="$LG_HOME/jarvis"
REPO_SLUG="SBJarvis0315/jarvis"
ROUTINE="17-40-롱폼-고도화-썸네일"
ONCAL="*-*-* 17:40:00"          # 한국 시간(아래에서 서버 시간대를 Asia/Seoul 로 맞춤)
UNIT="leadgen-longform-thumbnail"

say()  { printf '\n\033[1m▶ %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m✖ %s\033[0m\n' "$*"; exit 1; }
# 작업 사용자로 실행. 위치를 그 사용자 홈으로 옮깁니다 — root 홈(/root)에 선 채로 실행하면
# 그 사용자는 들어갈 권한이 없어 Node 의 프로세스 실행이 EACCES 로 실패합니다.
as_user() { sudo -u "$RUN_USER" -H bash -lc "cd ~ && export PATH=\$HOME/.local/bin:\$PATH && $*"; }

[ "$(id -u)" -eq 0 ] || fail "root 로 실행해 주세요: sudo bash setup.sh"
grep -q "Ubuntu" /etc/os-release || fail "Ubuntu 서버용 스크립트입니다."

say "1/9 시간대·기본 패키지"
timedatectl set-timezone Asia/Seoul
export DEBIAN_FRONTEND=noninteractive
# 새 서버는 처음 몇 분간 자동 보안 업데이트(unattended-upgrades)가 설치 잠금을 잡고 있습니다. 최대 10분 기다립니다.
APT="apt-get -o DPkg::Lock::Timeout=600"
$APT update -qq
$APT install -y -qq git curl ca-certificates xz-utils python3 python3-venv python3-pip gh ufw >/dev/null

say "2/9 방화벽 — SSH 만 열어 둡니다"
ufw allow OpenSSH >/dev/null
ufw --force enable >/dev/null
ufw status | head -5

say "3/9 Node.js 22 (공식 배포본, 체크섬 확인)"
if ! command -v node >/dev/null || [ "$(node -p 'process.versions.node.split(".")[0]')" -lt 22 ]; then
  tmp=$(mktemp -d)
  curl -fsSL -o "$tmp/SHASUMS256.txt" https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt
  file=$(grep -oE 'node-v22\.[0-9.]+-linux-x64\.tar\.xz' "$tmp/SHASUMS256.txt" | head -1)
  curl -fsSL -o "$tmp/$file" "https://nodejs.org/dist/latest-v22.x/$file"
  (cd "$tmp" && grep " $file\$" SHASUMS256.txt | sha256sum -c -) || fail "Node.js 체크섬이 맞지 않습니다."
  rm -rf /opt/node && mkdir -p /opt/node && tar -xJf "$tmp/$file" -C /opt/node --strip-components=1
  ln -sf /opt/node/bin/node /usr/local/bin/node; ln -sf /opt/node/bin/npm /usr/local/bin/npm; ln -sf /opt/node/bin/npx /usr/local/bin/npx
  rm -rf "$tmp"
fi
node --version

say "4/9 작업 전용 사용자($RUN_USER)"
id "$RUN_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$RUN_USER"
# 접속해서 직접 명령을 칠 때도 claude·codex 가 바로 잡히게
grep -q 'local/bin' "/home/$RUN_USER/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "/home/$RUN_USER/.bashrc"
mkdir -p "$LG_HOME/logs" && chown -R "$RUN_USER:$RUN_USER" "$LG_HOME"

say "5/9 GitHub 로그인과 저장소 받기"
if ! as_user "gh auth status" >/dev/null 2>&1; then
  echo "아래에 나오는 8자리 코드를 윈도우 브라우저의 https://github.com/login/device 에 넣어 승인해 주세요."
  as_user "gh auth login --hostname github.com --git-protocol https --web"
fi
as_user "gh auth setup-git"
[ -d "$REPO/.git" ] || as_user "gh repo clone $REPO_SLUG '$REPO'"
as_user "git -C '$REPO' config user.name 'leadgen-automation server'; git -C '$REPO' config user.email 'automation@leadgen-automation.local'"

say "6/9 파이썬 환경과 썸네일용 크롬"
as_user "[ -d '$LG_HOME/venv' ] || python3 -m venv '$LG_HOME/venv'"
as_user "'$LG_HOME/venv/bin/pip' install -q --upgrade pip && '$LG_HOME/venv/bin/pip' install -q -r '$REPO/notion-wp-publish/requirements.txt'"
"$LG_HOME/venv/bin/python" -m playwright install-deps chromium >/dev/null   # 시스템 라이브러리(root)
as_user "'$LG_HOME/venv/bin/python' -m playwright install chromium"

say "7/9 Claude Code · Codex 설치"
as_user "command -v claude >/dev/null || curl -fsSL https://claude.ai/install.sh | bash"
as_user "export PATH=\$HOME/.local/bin:\$PATH; command -v codex >/dev/null || node '$REPO/.claude/skills/gpt-image/scripts/gpt_image.mjs' install-codex --yes"

say "8/9 로그인 — ChatGPT(이미지 생성)와 Claude"
status=$(as_user "export PATH=\$HOME/.local/bin:\$PATH; codex login status 2>&1" || true)
if [[ "$status" != *"Logged in using"* ]]; then
  echo "ChatGPT 로그인: 아래 주소와 코드를 윈도우 브라우저에서 열어 이미지 생성에 쓸 ChatGPT 계정으로 승인하세요."
  as_user "export PATH=\$HOME/.local/bin:\$PATH; codex login --device-auth"
fi
SECRETS="$LG_HOME/secrets.env"
if [ ! -f "$SECRETS" ]; then
  cat > "$SECRETS" <<'TPL'
# 롱폼·엔티티 썸네일 루틴 비밀값. 이 서버에만 둡니다. 채팅·메신저에 붙여넣지 마세요.
# 값은 작은따옴표 안에 넣습니다.
NOTION_TOKEN=''
# `claude setup-token` 이 마지막에 보여 주는 긴 값 (1년 유효)
CLAUDE_CODE_OAUTH_TOKEN=''
TPL
  chown "$RUN_USER:$RUN_USER" "$SECRETS"
fi
chmod 600 "$SECRETS"
set -a; . "$SECRETS"; set +a
if [ -z "${NOTION_TOKEN:-}" ] || [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  cat <<MSG

비밀값 두 개가 필요합니다.
  1) Claude 토큰 만들기:   sudo -u $RUN_USER -H bash -lc 'claude setup-token'
     (나오는 주소를 윈도우 브라우저에서 열어 승인 → 화면에 나온 코드를 붙여넣기 → 마지막에 긴 토큰이 나옵니다)
  2) 비밀값 파일 열기:     nano $SECRETS
     NOTION_TOKEN 과 CLAUDE_CODE_OAUTH_TOKEN 을 작은따옴표 안에 붙여넣고 Ctrl+O, Enter, Ctrl+X
  3) 이 스크립트를 다시 실행: sudo bash $REPO/local-runner/server/setup.sh
MSG
  exit 0
fi

say "9/9 매일 17:40 자동 실행 등록 (systemd 타이머)"
cat > /etc/systemd/system/$UNIT.service <<UNITEOF
[Unit]
Description=Leadgen longform/entity thumbnail routine
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=$RUN_USER
Environment=LG_HOME=$LG_HOME
ExecStart=/bin/bash $REPO/local-runner/server/run-routine.sh $ROUTINE
TimeoutStartSec=3h
UNITEOF
cat > /etc/systemd/system/$UNIT.timer <<UNITEOF
[Unit]
Description=Run longform/entity thumbnail routine daily at 17:40 KST

[Timer]
OnCalendar=$ONCAL
Persistent=true

[Install]
WantedBy=timers.target
UNITEOF
systemctl daemon-reload
systemctl enable --now $UNIT.timer
systemctl list-timers $UNIT.timer --no-pager | head -3

say "설치 완료"
cat <<MSG
- 매일 17:40(한국 시간)에 롱폼·엔티티 썸네일 루틴이 이 서버에서 실행됩니다.
- 지금 바로 시험 실행:   systemctl start $UNIT.service   (끝날 때까지 기다립니다)
- 실행 기록:             ls -t $LG_HOME/logs | head; tail -30 "\$(ls -t $LG_HOME/logs/*.log | head -1)"
- 자동 실행 끄기:        systemctl disable --now $UNIT.timer
- 맥북 쪽 자동 실행은 맥북에서 끄세요: launchctl bootout gui/\$(id -u)/com.leadgenlab.longform-thumbnail
MSG
