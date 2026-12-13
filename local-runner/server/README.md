# Vultr 서버에서 롱폼·엔티티 썸네일 루틴 돌리기

맥북 대신 회사 Vultr 서버(**leadgen-automation**, 서울)가 매일 17:40 에 롱폼·엔티티 고도화 썸네일 루틴을
돌립니다. 서버는 늘 켜져 있어 맥북을 켜 둘 필요가 없고, ChatGPT 로그인도 한 번 해 두면 유지됩니다.

- 루틴 내용은 맥북·클라우드와 같습니다: `routines/17-40-롱폼-고도화-썸네일.txt` → `longform-thumbnail` 스킬.
- 실행할 때마다 GitHub 최신 main 을 받아서 돌기 때문에, 저장소가 바뀌어도 서버에서 따로 할 일이 없습니다.
- 같은 Vultr 계정의 다른 서버(clients · samsunglife · leadgenlab)는 운영 중입니다. **leadgen-automation 에서만** 작업합니다.

| 경로(서버) | 내용 |
|---|---|
| `/home/automation/leadgen-automation/jarvis` | 자동화 전용 저장소. 여기서 직접 고치지 않습니다(매 회차 최신으로 덮어씀) |
| `/home/automation/leadgen-automation/secrets.env` | 비밀값(NOTION_TOKEN, CLAUDE_CODE_OAUTH_TOKEN). 권한 600 |
| `/home/automation/leadgen-automation/logs` | 회차별 실행 기록(30일 보관) |

루틴은 root 가 아니라 작업 전용 사용자 `automation` 으로 돕니다.

## 처음 한 번만 하는 설치 (윈도우에서, 약 20분)

**1. 서버 비밀번호 확인** — Vultr 초대 메일을 수락하고 Vultr 콘솔 → Products → **leadgen-automation** →
Overview 의 Password 옆 눈 아이콘(또는 복사 버튼). 이 비밀번호는 어디에도 붙여넣지 말고 아래 접속에만 씁니다.

**2. 서버 접속** — 윈도우 시작 메뉴에서 **PowerShell** 을 열고:

```powershell
ssh root@158.247.222.238
```

처음 접속이면 `yes` 를 입력하고, 비밀번호는 **마우스 오른쪽 클릭으로 붙여넣기** 후 엔터
(화면에 아무것도 안 보이는 게 정상). 프롬프트가 `root@leadgen-automation:~#` 으로 바뀌면 서버 안입니다.

**3. 저장소 받기** — 서버 안에서 아래를 붙여넣습니다.

```bash
apt-get update -qq && apt-get install -y -qq gh git
id automation >/dev/null 2>&1 || useradd -m -s /bin/bash automation
sudo -u automation -H gh auth login --hostname github.com --git-protocol https --web
```

8자리 코드가 나오면 윈도우 브라우저에서 https://github.com/login/device 를 열어 코드를 넣고 승인합니다.
(브라우저를 열겠냐는 질문에는 엔터만 누르면 됩니다.) 그다음:

```bash
sudo -u automation -H gh repo clone SBJarvis0315/jarvis /home/automation/leadgen-automation/jarvis
sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/setup.sh
```

**4. 설치 스크립트가 시키는 대로** — 프로그램 설치는 자동이고, 중간에 두 번 멈춥니다.

- **ChatGPT 로그인**: 주소와 코드가 나오면 윈도우 브라우저에서 열어, 이미지 생성에 쓸 ChatGPT 계정으로 승인합니다.
- **비밀값 두 개**: 스크립트가 안내하는 대로
  1. `sudo -u automation -H bash -lc 'claude setup-token'` → 나온 주소를 브라우저에서 열어 승인 →
     화면의 코드를 붙여넣기 → 마지막에 나오는 긴 토큰을 복사
  2. `nano /home/automation/leadgen-automation/secrets.env` → `NOTION_TOKEN` 과 `CLAUDE_CODE_OAUTH_TOKEN` 을
     작은따옴표 안에 붙여넣고 `Ctrl+O` → 엔터 → `Ctrl+X`
     (`NOTION_TOKEN` 은 맥북 `~/leadgen-automation/secrets.env` 나 클라우드 루틴 환경변수에 넣은 것과 같은 값)
  3. 3번의 마지막 줄(`sudo bash …/setup.sh`)을 **다시 실행** → "설치 완료"

**이 값들은 채팅이나 메신저에 붙여넣지 마세요.**

**5. 시험 실행**

```bash
systemctl start leadgen-longform-thumbnail.service
tail -30 "$(ls -t /home/automation/leadgen-automation/logs/*.log | head -1)"
```

끝날 때까지 기다린 뒤 기록 마지막이 "롱폼 썸네일 대상 없음"이나 만든 목록, `종료코드 0` 이면 정상입니다.
노션 실행 로그 DB 에도 고객사마다 '롱폼 썸네일 생성' 줄이 남습니다.

**6. 맥북 자동 실행 끄기** — 서버가 정상인 걸 확인한 뒤, 다음에 맥북을 켰을 때 터미널에서:

```bash
launchctl bootout gui/$(id -u)/com.leadgenlab.longform-thumbnail
```

끄기 전까지는 맥북과 서버가 둘 다 돌 수 있습니다. 이미 붙은 썸네일은 덮어쓰지 않으므로 사고는 나지
않지만, 같은 시각에 둘 다 깨어 있으면 같은 행을 두 번 만드느라 ChatGPT 사용량을 낭비합니다.

## 알아 둘 것

- 서버 시간대는 한국 시간(Asia/Seoul)으로 맞춰 두었습니다. 재부팅·정지로 17:40 을 놓치면 켜질 때 한 번 실행합니다.
- 기록에 ChatGPT 로그인 문제가 보이면: `sudo -u automation -H bash -lc 'codex login --device-auth'`
- **1년마다** `claude setup-token` 으로 새 토큰을 받아 `secrets.env` 를 바꿉니다.
- 자동 실행 끄기: `systemctl disable --now leadgen-longform-thumbnail.timer` (다시 켜려면 `setup.sh` 재실행)
- 방화벽은 SSH(22)만 열어 두었습니다. 나중에 비밀번호 대신 SSH 키로만 접속하게 바꾸면 더 안전합니다.

---

# 서치콘솔 색인 요청 루틴 (aside → 서버)

맥북 aside 가 하던 '색인 요청' 을 이 서버가 매일 **09:00 · 20:00 · 22:00** 에 합니다.
aside 와 같은 규칙(회차당 20행, 요청 간 120초, 이미 등록된 URL 은 재요청 안 함, 할당량 초과 시 3분·5분 뒤
재시도 → '개수 제한', 속성 없음 → '오류' 등)을 파이썬으로 옮겼습니다: `notion-wp-publish/src/notionwp/index_run.py`.

**바뀐 점: 고객사를 사람이 추가하지 않습니다.** 매 회차 위키의 프로젝트 표에서 팀=Medical · 상태=진행 중인
프로젝트를 읽고, 그 프로젝트 페이지 안의 '피드백 플래너' 표를 찾아 색인 요청=대기 행을 처리합니다.
프로젝트를 '완료' 로 바꾸면 저절로 빠집니다. 새 도메인은 두 계정의 서치콘솔 속성을 직접 두드려 찾고 기억합니다.

**로그인이 풀려도 혼자 다시 로그인합니다.** 계정마다 브라우저 프로필을 따로 두고(`browser/growth`,
`browser/medical`), 풀리면 secrets.env 의 비밀번호로 다시 들어갑니다. OTP 비밀키까지 넣어 두면 휴대폰 승인도
필요 없습니다. 그래도 구글이 막으면 그 회차 행은 건드리지 않고(다음 회차 재시도) 노션 실행 로그에
'🔑 … 로그인 실패' 를 남깁니다(자동화 운영센터 › 발행 URL 자동 색인 요청 실행 로그) — 그때만 아래 '화면 로그인' 을 한 번 하면 됩니다.

| 경로(서버) | 내용 |
|---|---|
| `secrets.env` | `GSC_GROWTH_PASSWORD` · `GSC_MEDICAL_PASSWORD` (+ 선택 `GSC_GROWTH_TOTP` · `GSC_MEDICAL_TOTP`) |
| `browser/` | 두 계정의 로그인 상태(쿠키). 권한 700 |
| `state/index-request.json` | 찾은 속성, 요청 기록(같은 URL 두 번 요청 방지), 마지막 요청 시각 |
| `logs/*색인-요청.log`, `logs/gsc/*.png` | 회차 기록과 스크린샷(14일) |
| `secrets.env` 의 `MAIL_TO` | 매 회차 결과 메일을 받을 주소. 로그인이 풀리면 제목이 `🔑 로그인 필요` 로 시작하고 본문에 다시 로그인하는 법이 들어 있습니다 |

## 설치 (썸네일 루틴이 이미 깔린 서버에서, 약 10분)

```bash
sudo -u automation -H git -C /home/automation/leadgen-automation/jarvis pull -q origin main
sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/install-index.sh
```

중간에 두 계정 비밀번호를 묻습니다(입력이 안 보이는 게 정상). 첫 로그인 때 휴대폰에 '로그인하시겠습니까?' 가
뜨면 **예** 를 누릅니다. 그다음 시험:

```bash
sudo -u automation -H bash /home/automation/leadgen-automation/jarvis/local-runner/server/run-index.sh --check
tail -40 "$(ls -t /home/automation/leadgen-automation/logs/*색인*.log | head -1)"
```

`--check` 는 로그인과 URL 검사까지만 하고 요청·노션 쓰기는 하지 않습니다. 이상 없으면 맥북 aside 의 색인 요청
루틴을 끕니다(둘이 같이 돌면 같은 행을 두 번 처리합니다).

### 휴대폰 승인 없이 완전히 혼자 돌게 하려면 (권장)

각 계정 Google 계정 → 보안 → 2단계 인증 → **OTP 앱(Authenticator)** 추가 → 'QR 코드를 스캔할 수 없나요?' 에서
나오는 비밀키를 휴대폰 OTP 앱과 서버 두 곳에 넣습니다. 서버에는 `install-index.sh` 를 다시 실행하면 묻는데,
이미 한 번 물었으면 `nano /home/automation/leadgen-automation/secrets.env` 에서 `GSC_GROWTH_TOTP=''` 따옴표 안에 넣습니다.

### 화면 로그인 (자동 로그인이 막혔을 때만)

```bash
# 내 컴퓨터 터미널 (이 창은 열어 둡니다)
ssh -L 6080:localhost:6080 root@158.247.222.238
# 그 창에서
sudo bash /home/automation/leadgen-automation/jarvis/local-runner/server/gsc-screen-login.sh growth
```

내 컴퓨터 브라우저에서 `http://localhost:6080/vnc.html` → 연결 → 서버 크롬 화면에서 구글이 묻는 확인만 마칩니다.
화면은 SSH 터널로만 보이고, 끝나면 닫힙니다.

### 결과 메일

받을 주소(`MAIL_TO`)만 있으면 됩니다. `install-index.sh` 가 묻고 시험 메일을 보냅니다.

- 서버 브라우저에 이미 로그인돼 있는 growth(안 되면 medical) 계정의 **Gmail 로** 보냅니다. 앱 비밀번호·추가 인증이 필요 없습니다.
- 두 계정 모두 로그인이 풀려 Gmail 로 못 보내면, 노션 자동화 운영센터의 **'발행 URL 자동 색인 요청 실행 로그'** 에 받는 사람을 **@멘션** 한 줄(🔔)을 남깁니다 →
  노션 앱 알림과 노션 알림 메일이 갑니다(받는 주소가 노션 사용자일 때).
- 받는 주소를 바꾸려면 `secrets.env` 의 `MAIL_TO` 를 고칩니다. 시험:

```bash
sudo -u automation -H bash -lc "set -a; . ~/leadgen-automation/secrets.env; set +a; export LG_HOME=~/leadgen-automation \
  PYTHONPATH=~/leadgen-automation/jarvis/notion-wp-publish/src; xvfb-run -a ~/leadgen-automation/venv/bin/python -m notionwp.notify --test"
```

(선택) 별도 Gmail 앱 비밀번호를 쓰고 싶으면 `SMTP_USER` · `SMTP_PASSWORD` 를 넣으면 그걸 먼저 씁니다.
