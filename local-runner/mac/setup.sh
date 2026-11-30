#!/bin/bash
# 맥북에 롱폼 썸네일 루틴을 설치합니다. 여러 번 실행해도 안전합니다.
#   bash ~/leadgen-automation/jarvis/local-runner/mac/setup.sh
set -euo pipefail

LG_HOME="${LG_HOME:-$HOME/leadgen-automation}"
REPO="$LG_HOME/jarvis"
LABEL="com.leadgenlab.longform-thumbnail"
ROUTINE="17-40-롱폼-고도화-썸네일"
HOUR=17
MINUTE=40
export PATH="$LG_HOME/venv/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

say()  { printf '\n\033[1m▶ %s\033[0m\n' "$*"; }
fail() { printf '\n\033[31m✖ %s\033[0m\n' "$*"; exit 1; }

[ "$(uname)" = "Darwin" ] || fail "맥에서만 실행하는 스크립트입니다."
[ -d "$REPO/.git" ] || fail "저장소가 $REPO 에 없습니다. 안내서 2단계(저장소 받기)를 먼저 해 주세요."

say "1/7 필요한 프로그램 확인"
command -v brew >/dev/null || fail "Homebrew 가 없습니다. 안내서 1단계를 먼저 해 주세요."
for pkg in git node python@3.12; do
  brew list --versions "$pkg" >/dev/null 2>&1 || brew install "$pkg"
done
PY="$(brew --prefix python@3.12)/bin/python3.12"
[ -x "$PY" ] || fail "python3.12 를 찾지 못했습니다."

say "2/7 파이썬 환경과 썸네일용 크롬 설치"
[ -d "$LG_HOME/venv" ] || "$PY" -m venv "$LG_HOME/venv"
"$LG_HOME/venv/bin/pip" install -q --upgrade pip
"$LG_HOME/venv/bin/pip" install -q -r "$REPO/notion-wp-publish/requirements.txt"
"$LG_HOME/venv/bin/python" -m playwright install chromium

say "3/7 Claude Code 설치"
command -v claude >/dev/null || curl -fsSL https://claude.ai/install.sh | bash
command -v claude >/dev/null || fail "Claude Code 설치 후에도 찾지 못했습니다. 터미널을 새로 열고 다시 실행해 주세요."

say "4/7 Codex(ChatGPT 이미지 생성) 설치"
command -v codex >/dev/null || node "$REPO/.claude/skills/gpt-image/scripts/gpt_image.mjs" install-codex --yes
command -v codex >/dev/null || fail "Codex 설치 후에도 찾지 못했습니다. 터미널을 새로 열고 다시 실행해 주세요."

say "5/7 비밀값 파일"
SECRETS="$LG_HOME/secrets.env"
if [ ! -f "$SECRETS" ]; then
  cat > "$SECRETS" <<'TPL'
# 롱폼 썸네일 루틴 비밀값. 이 파일은 이 맥북에만 둡니다. 채팅·메신저에 붙여넣지 마세요.
# 값은 작은따옴표 안에 넣습니다.

# 노션 통합 시크릿 (클라우드 루틴 환경변수의 NOTION_TOKEN 과 같은 값)
NOTION_TOKEN=''

# 터미널에서 `claude setup-token` 을 실행하면 나오는 값 (1년 유효)
CLAUDE_CODE_OAUTH_TOKEN=''
TPL
fi
chmod 600 "$SECRETS"
set -a; . "$SECRETS"; set +a
if [ -z "${NOTION_TOKEN:-}" ] || [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  open -e "$SECRETS"
  fail "텍스트 편집기로 열린 비밀값 파일에 두 값을 채우고 저장한 뒤, 이 스크립트를 다시 실행해 주세요. (CLAUDE_CODE_OAUTH_TOKEN 은 새 터미널 창에서 claude setup-token 실행)"
fi

say "6/7 ChatGPT 로그인 확인"
logged_in() { case "$(codex login status 2>&1 || true)" in *"Logged in using"*) return 0;; *) return 1;; esac; }
if logged_in; then
  echo "이미 로그인되어 있습니다."
else
  echo "브라우저가 열리면 ChatGPT 계정으로 로그인해 주세요."
  codex login
  logged_in || fail "ChatGPT 로그인이 확인되지 않습니다."
fi

say "7/7 매일 ${HOUR}:${MINUTE} 자동 실행 등록"
mkdir -p "$LG_HOME/logs" "$HOME/Library/LaunchAgents"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>$REPO/local-runner/mac/run-routine.sh</string>
    <string>$ROUTINE</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>LG_HOME</key><string>$LG_HOME</string></dict>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MINUTE</integer></dict>
  <key>StandardOutPath</key><string>$LG_HOME/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$LG_HOME/logs/launchd.log</string>
</dict>
</plist>
PL
plutil -lint "$PLIST" >/dev/null || fail "자동 실행 설정 파일이 올바르지 않습니다."
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

say "설치 완료"
cat <<MSG
- 매일 ${HOUR}:${MINUTE} 에 롱폼 썸네일 루틴이 실행됩니다. 그 시각에 맥이 잠들어 있었으면 깨어날 때 한 번 실행됩니다.
- 지금 바로 시험 실행:  launchctl kickstart gui/$(id -u)/$LABEL
- 실행 기록 폴더:       open "$LG_HOME/logs"
- 자동 실행 끄기:       launchctl bootout gui/$(id -u)/$LABEL
MSG
