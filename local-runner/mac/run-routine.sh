#!/bin/bash
# 맥북에서 루틴 하나를 실행합니다. launchd 가 정해진 시간에 부릅니다.
#   bash run-routine.sh 17-40-롱폼-고도화-썸네일
# 루틴 프롬프트는 저장소 routines/<이름>.txt 를 그대로 씁니다(클라우드 루틴과 같은 글).
#
# 실행 도중 아래 git reset 이 이 파일을 바꿀 수 있어, 전체를 함수로 감싸
# bash 가 끝까지 읽은 뒤에 실행하게 합니다.

main() {
  set -uo pipefail
  local routine="${1:?루틴 이름을 주세요 (routines/ 폴더의 .txt 이름)}"
  local lg_home="${LG_HOME:-$HOME/leadgen-automation}"
  local repo="$lg_home/jarvis"
  local log_dir="$lg_home/logs"
  mkdir -p "$log_dir"
  local log="$log_dir/$(date +%Y-%m-%d_%H%M)-$routine.log"
  exec >>"$log" 2>&1

  export PATH="$lg_home/venv/bin:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  echo "== $(date '+%F %T') 시작: $routine"

  # 루틴끼리 겹치지 않게 잠급니다. 3시간 넘은 잠금은 비정상 종료로 보고 풉니다.
  local lock="$lg_home/.lock"
  if ! mkdir "$lock" 2>/dev/null; then
    if [ -n "$(find "$lock" -maxdepth 0 -mmin +180 2>/dev/null)" ]; then
      rm -rf "$lock" && mkdir "$lock"
    else
      echo "다른 루틴이 실행 중이라 이번 회차는 건너뜁니다."; return 0
    fi
  fi
  trap 'rm -rf "'"$lock"'"' EXIT

  # 비밀값: 이 파일에만 둡니다(권한 600). 값은 기록에 남기지 않습니다.
  local secrets="$lg_home/secrets.env"
  if [ ! -f "$secrets" ]; then echo "비밀값 파일이 없습니다: $secrets"; return 1; fi
  set -a; . "$secrets"; set +a
  local missing=""
  for name in NOTION_TOKEN CLAUDE_CODE_OAUTH_TOKEN; do
    [ -n "${!name:-}" ] || missing="$missing $name"
  done
  if [ -n "$missing" ]; then echo "비밀값이 비어 있습니다:$missing"; return 1; fi

  # 잠자기에서 막 깨어난 직후면 인터넷이 늦게 붙습니다. 최대 2분 기다립니다.
  local i
  for i in $(seq 1 24); do
    curl -s -o /dev/null --max-time 5 https://api.notion.com && break
    sleep 5
  done

  # 클라우드 루틴처럼 항상 최신 main 으로 돕니다. 이 폴더는 자동화 전용입니다.
  if ! { git -C "$repo" fetch -q origin main && git -C "$repo" checkout -q -f main \
        && git -C "$repo" reset -q --hard origin/main; }; then
    echo "저장소를 최신으로 맞추지 못했습니다(인터넷 또는 GitHub 로그인 확인)."; return 1
  fi
  pip install -q -r "$repo/notion-wp-publish/requirements.txt" || echo "(파이썬 패키지 확인 실패 — 계속 진행)"

  local prompt_file="$repo/routines/$routine.txt"
  if [ ! -f "$prompt_file" ]; then echo "루틴 프롬프트가 없습니다: $prompt_file"; return 1; fi

  cd "$repo" || return 1
  # caffeinate: 실행 중에는 맥이 잠들지 않게 합니다.
  caffeinate -i claude -p "$(cat "$prompt_file")" \
    --permission-mode acceptEdits \
    --allowedTools "Bash,Read,Write,Edit,Glob,Grep,WebFetch"
  local status=$?

  # 기록은 30일, 생성 이미지는 14일만 보관합니다.
  find "$log_dir" -name '*.log' -mtime +30 -delete 2>/dev/null
  find "$repo/generated-images" -type f -mtime +14 -delete 2>/dev/null
  echo "== $(date '+%F %T') 끝: 종료코드 $status"
  return $status
}

main "$@"
exit $?
