# 상세페이지 자동 생성 (시범)

블로그 원고를 **섹션 구조 JSON**으로 바꾸고, 고객사 디자인(`notion-wp-publish/designs/<고객사>.json`의 색·로고)을 입혀
상세페이지형 HTML로 렌더링합니다.

```bash
python3 detail-page/render.py detail-page/content/참포도나무병원-다리힘회복.json
# → detail-page/out/<이름>.html           미리보기용 전체 문서
# → detail-page/out/<이름>.fragment.html  워드프레스 '사용자 정의 HTML' 블록에 넣는 조각
```

## 구조

| 단계 | 담당 | 비고 |
|---|---|---|
| 원고 → 섹션 JSON | Claude | `content/*.json`. 섹션 타입: hero, summary, compare, stats, versus, selfcheck, timeline, steps, system, doctor, faq, cta, references |
| 이미지 | `gpt-image` 스킬 (ChatGPT 구독) | 3D·일러스트·배경만. 실제 환자·의료진 사진과 이미지 속 한글은 만들지 않음. `assets/<이름>.webp`, JSON에서는 `asset:<이름>` |
| JSON → HTML | `render.py` + `template.css` + `template.js` | 스타일은 `.dp` 안에 갇혀 있어 사이트 테마와 섞이지 않음. JS 없이도 전부 보이고, JS가 있으면 스크롤 등장, 이미지 마스크 열림, 패럴랙스, 숫자 카운트, 링 차트, 읽기 진행 바 |
| 발행 | 기존 `wp-publish` / `board-publish` | 아직 연결 안 함 |

## 알아 둘 점

- 이미지는 지금 `out/assets/` 상대 경로와 원본 블로그 주소를 씁니다. 발행 단계에서는 미디어 라이브러리로 올린 주소로 바꿔야 합니다.
- 워드프레스 업로드 파일명이 한글이면 NFD로 저장돼 있어, 주소를 NFC로 다시 쓰면 404가 납니다. 원문 HTML의 주소를 그대로 퍼센트 인코딩해서 씁니다.
- 자체 게시판 에디터는 `<style>`·`<script>`를 지울 수 있어, 게시판 발행 전에 `--board-inspect`로 확인이 필요합니다.
