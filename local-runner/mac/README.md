# 맥북에서 롱폼·엔티티 썸네일 루틴 돌리기

클라우드 루틴은 매번 새 컴퓨터라 ChatGPT 로그인이 남지 않습니다. 그래서 롱폼·엔티티 고도화
썸네일 루틴(롱폼과 브랜드·제품 엔티티의 실사 배경 썸네일)은 **맥북이 매일 17:40 에 직접** 돌립니다. 나중에 Vultr 서버가 생기면 그쪽으로 옮깁니다.

- 루틴 내용은 클라우드와 같습니다: `routines/17-40-롱폼-고도화-썸네일.txt` → `longform-thumbnail` 스킬.
- 실행할 때마다 GitHub 의 최신 main 을 받아서 돌기 때문에, 저장소가 바뀌어도 맥북에서 따로 할 일이 없습니다.
- 모든 파일은 `~/leadgen-automation/` 한 폴더에 있습니다.

| 경로 | 내용 |
|---|---|
| `~/leadgen-automation/jarvis` | 자동화 전용 저장소. **여기서 직접 고치지 마세요**(매 회차 최신으로 덮어씁니다) |
| `~/leadgen-automation/secrets.env` | 비밀값 (NOTION_TOKEN, CLAUDE_CODE_OAUTH_TOKEN). 이 맥북에만 둡니다 |
| `~/leadgen-automation/logs` | 회차별 실행 기록 (30일 보관) |

## 가장 쉬운 방법: 맥북의 Claude 앱에 맡기기

맥북 Claude 앱의 **Code** 탭에서 새 세션을 열고(폴더는 홈 폴더면 됨) 아래 메시지를 그대로 붙여넣습니다.
설치는 Claude 가 하고, 사람은 승인 버튼과 로그인, 비밀값 두 개 붙여넣기만 합니다.

```text
리드젠랩 롱폼 썸네일 루틴을 이 맥북에 설치해줘.
GitHub 저장소 SBJarvis0315/jarvis 를 ~/leadgen-automation/jarvis 에 받고
(GitHub 로그인이 필요하면 브라우저 승인 방식으로), 그 안의 local-runner/mac/README.md
「처음 한 번만 하는 설치」대로 setup.sh 까지 진행해줘.
맥 비밀번호 입력이나 로그인처럼 내가 직접 해야 하는 일만 하나씩 시키고 나머지는 네가 해.
비밀값(NOTION_TOKEN, CLAUDE_CODE_OAUTH_TOKEN)은 내가 secrets.env 에 직접 넣을 테니
채팅으로 달라고 하지 말고, 화면에 출력하지도 마.
끝나면 시험 실행을 하고 logs 기록을 확인해서 결과를 알려줘.
```

아래는 직접 할 때의 순서입니다(Claude 가 따르는 순서도 이것).

## 처음 한 번만 하는 설치 (약 20분)

'터미널' 앱을 열고 아래를 순서대로 붙여넣습니다.

**1. Homebrew (맥용 프로그램 설치 도구)**
이미 있으면 건너뜁니다(`brew -v` 가 버전을 보여 주면 있는 것).

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

맥 로그인 비밀번호를 물으면 입력합니다(화면에 안 보이는 게 정상). 끝에 **Next steps** 로
나오는 명령 두 줄(`echo ... >> ~/.zprofile`, `eval ...`)을 그대로 붙여넣습니다.

**2. GitHub 로그인과 저장소 받기**

```bash
brew install gh
gh auth login
```

질문에는 GitHub.com → HTTPS → Yes(Git 인증) → Login with a web browser 를 고르고,
화면의 코드를 브라우저에 넣어 승인합니다. 그다음:

```bash
gh auth setup-git
gh repo clone SBJarvis0315/jarvis ~/leadgen-automation/jarvis
```

**3. 설치 스크립트 실행**

```bash
bash ~/leadgen-automation/jarvis/local-runner/mac/setup.sh
```

처음에는 프로그램을 설치한 뒤 **비밀값 파일이 텍스트 편집기로 열리고 멈춥니다.** 두 값을 채웁니다.

- `NOTION_TOKEN`: 클라우드 루틴 환경변수에 넣어 둔 것과 같은 노션 통합 시크릿.
  안 보이면 노션 → 설정 → 연결(통합) 관리에서 그 통합의 시크릿을 복사합니다.
- `CLAUDE_CODE_OAUTH_TOKEN`: 터미널 창을 **하나 더** 열어 `claude setup-token` 을 실행하고,
  브라우저에서 Claude 계정으로 승인하면 나오는 긴 값을 복사합니다(1년 유효).

값은 작은따옴표 안에 넣고 저장합니다. 예) `NOTION_TOKEN='ntn_...'`
**이 값들은 채팅이나 메신저에 붙여넣지 마세요.**

저장했으면 3번 명령을 **다시 실행**합니다. 이번에는 ChatGPT 로그인 화면이 브라우저에 뜨니
이미지 생성에 쓸 ChatGPT 계정으로 로그인합니다. "설치 완료" 가 나오면 끝입니다.

**4. 시험 실행**

```bash
launchctl kickstart gui/$(id -u)/com.leadgenlab.longform-thumbnail
open ~/leadgen-automation/logs
```

몇 분 뒤 logs 폴더에 생긴 기록 파일을 열어 결과를 봅니다. 대상이 없으면
"롱폼 썸네일 대상 없음" 으로 끝나는 게 정상입니다.

## 알아 둘 것

- **맥이 잠들어 있으면 그 시각에는 못 돕니다.** 뚜껑을 닫으면 잠듭니다. 대신 깨어나면
  놓친 회차를 **한 번** 실행합니다. 전원에 꽂아 두고 쓴다면 시스템 설정 → 배터리(또는 에너지)
  → "전원 어댑터 연결 시 디스플레이가 꺼져 있을 때 자동으로 잠자기 방지" 를 켜 두면 좋습니다.
- 실행 중에는 맥이 스스로 잠들지 않게 막아 둡니다.
- 기록에 **"ChatGPT 로그인"** 문제가 보이면 터미널에서 `codex login` 으로 다시 로그인합니다.
- **1년마다** `claude setup-token` 으로 새 값을 받아 `secrets.env` 를 바꿉니다.
- 자동 실행 끄기: `launchctl bootout gui/$(id -u)/com.leadgenlab.longform-thumbnail`
  (다시 켜려면 3번 명령을 다시 실행)
- 윈도우에서는 이 스크립트가 돌지 않습니다. 이 루틴은 맥북에서만 돌립니다.
