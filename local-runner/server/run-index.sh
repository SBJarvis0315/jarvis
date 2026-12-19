#!/bin/bash
# Vultr 서버에서 서치콘솔 색인 요청 루틴을 실행합니다. systemd 타이머가 09·20·22시에 부릅니다.
#   bash run-index.sh            # 실제 실행
#   bash run-index.sh --check    # 로그인·URL 검사까지만 (요청·노션 쓰기 없음)
#
# 썸네일 루틴과 달리 claude 를 쓰지 않습니다. 정해진 규칙대로 파이썬이 브라우저를 움직입니다.
# 실행 도중 git reset 이 이 파일을 바꿀 수 있어 전체를 함수로 감쌉니다.

main() {
  set -uo pipefail
  local lg_home="${LG_HOME:-$HOME/leadgen-automation}"
  local repo="$lg_home/jarvis"
  local log_dir="$lg_home/logs"
  mkdir -p "$log_dir"
  local log="$log_dir/$(date +%Y-%m-%d_%H%M)-색인-요청.log"
  exec >>"$log" 2>&1

  export PATH="$lg_home/venv/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  echo "== $(date '+%F %T') 시작: 색인 요청 $*"

  local secrets="$lg_home/secrets.env"
  if [ ! -f "$secrets" ]; then echo "비밀값 파일이 없습니다: $secrets"; return 1; fi
  set -a; . "$secrets"; set +a
  if [ -z "${NOTION_TOKEN:-}" ]; then echo "비밀값이 비어 있습니다: NOTION_TOKEN"; return 1; fi

  # 색인 요청끼리만 겹치지 않게 잠급니다(썸네일 루틴과는 따로). 4시간 넘은 잠금은 비정상 종료로 봅니다.
  # 건너뛴 회차도 노션에 한 줄 남겨, 조용히 멈춘 것처럼 보이지 않게 합니다.
  # 잠근 실행이 접속 끊김 등으로 죽어 잠금만 남았으면(잠금 안의 번호로 확인) 바로 풉니다.
  local lock="$lg_home/.index.lock"
  if ! mkdir "$lock" 2>/dev/null; then
    local owner
    owner="$(cat "$lock/pid" 2>/dev/null || true)"
    if [ -n "$owner" ] && ! kill -0 "$owner" 2>/dev/null; then
      echo "이전 회차(번호 $owner)가 끝나지 못하고 잠금만 남아 있어 풀고 진행합니다."
      rm -rf "$lock" && mkdir "$lock"
    elif [ -n "$(find "$lock" -maxdepth 0 -mmin +240 2>/dev/null)" ]; then
      rm -rf "$lock" && mkdir "$lock"
    else
      local since
      since="$(date -r "$lock" '+%F %T' 2>/dev/null || echo '알 수 없음')"
      echo "이전 색인 요청 회차가 아직 실행 중이라 이번 회차는 건너뜁니다 (잠금 시각 $since)."
      ( cd "$repo/notion-wp-publish" && PYTHONPATH="$repo/notion-wp-publish/src" \
          python -m notionwp.index_run --log-skip <<<"이전 색인 요청 회차가 아직 실행 중이라 이번 회차는 건너뛰었습니다. 잠금 시각 $since (4시간이 지나면 자동으로 풀립니다)." ) || true
      return 0
    fi
  fi
  echo $$ >"$lock/pid"
  trap 'rm -rf "'"$lock"'"' EXIT

  local i
  for i in $(seq 1 24); do
    curl -s -o /dev/null --max-time 5 https://api.notion.com && break
    sleep 5
  done

  # 다른 루틴이 돌고 있으면 그 루틴의 파일을 바꾸지 않도록 저장소는 그대로 씁니다.
  if [ -d "$lg_home/.lock" ]; then
    echo "(다른 루틴 실행 중 — 저장소 갱신은 건너뜀)"
  elif ! { git -C "$repo" fetch -q origin main && git -C "$repo" checkout -q -f main \
        && git -C "$repo" reset -q --hard origin/main; }; then
    echo "저장소를 최신으로 맞추지 못했습니다(인터넷 또는 GitHub 로그인 확인) — 지금 있는 판으로 진행합니다."
  fi
  pip install -q -r "$repo/notion-wp-publish/requirements.txt" || echo "(파이썬 패키지 확인 실패 — 계속 진행)"

  export LG_HOME="$lg_home" LG_RUN_LOG="$log"
  export PYTHONPATH="$repo/notion-wp-publish/src"
  cd "$repo/notion-wp-publish" || return 1
  # 구글은 화면 없는 브라우저의 로그인을 자주 막아, 가상 화면(xvfb) 위에서 띄웁니다.
  xvfb-run -a --server-args="-screen 0 1366x900x24" python -m notionwp.index_run "$@"
  local status=$?

  # 파이썬이 실행 로그를 못 남긴 채 끝났으면(시작 전 오류 등) 기록 끝부분이라도 노션에 남깁니다.
  if [ "$status" -ne 0 ] && ! grep -q "실행 로그를 남겼습니다" "$log"; then
    tail -40 "$log" | python -m notionwp.index_run --log-failure || true
  fi

  find "$log_dir" -name '*.log' -mtime +30 -delete 2>/dev/null
  find "$log_dir/gsc" -name '*.png' -mtime +14 -delete 2>/dev/null
  echo "== $(date '+%F %T') 끝: 종료코드 $status"
  return $status
}

main "$@"
exit $?
