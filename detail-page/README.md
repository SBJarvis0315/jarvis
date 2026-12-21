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
| 원고 → 섹션 JSON | Claude | `content/*.json`. 섹션 타입: hero, prologue, answers, who, process, timing, evidence, factors, selfcheck, timeline, ifslow, helps, system, doctor, faq, outro, cta, references. `seo` 블록(작성·감수·게시/수정일)으로 JSON-LD(MedicalWebPage+FAQPage)를 만듦 |
| 이미지 | 병원 실사진 + `gpt-image` 스킬 (ChatGPT 구독) | 실사진(`real-*`)은 병원 홈페이지·블로그에서 받음. 생성 이미지는 아이보리 클레이 톤 일러스트만. 실제 환자·의료진 사진과 이미지 속 한글은 만들지 않음. `assets/<이름>.webp`, JSON에서는 `asset:<이름>` |
| JSON → HTML | `render.py` + `template.css` + `template.js` | 스타일은 `.dp` 안에 갇혀 있어 사이트 테마와 섞이지 않음. JS 없이도 전부 보이고, JS가 있으면 잔잔한 스크롤 등장, 숫자 카운트, 히어로 줌아웃만 (과한 모션 없음). 디자인은 세리프 영문 섹션 제목 + 아이보리 에디토리얼 톤 |
| 발행 | 기존 `wp-publish` / `board-publish` | 아직 연결 안 함 |

## 알아 둘 점

- 이미지는 지금 `out/assets/` 상대 경로와 원본 블로그 주소를 씁니다. 발행 단계에서는 미디어 라이브러리로 올린 주소로 바꿔야 합니다.
- 워드프레스 업로드 파일명이 한글이면 NFD로 저장돼 있어, 주소를 NFC로 다시 쓰면 404가 납니다. 원문 HTML의 주소를 그대로 퍼센트 인코딩해서 씁니다.
- 자체 게시판 에디터는 `<style>`·`<script>`를 지울 수 있어, 게시판 발행 전에 `--board-inspect`로 확인이 필요합니다.
- 병원 실사진은 홈페이지에서 받은 저해상도(가로 600~1024px)입니다. 정식 제작 땐 병원에 원본을 요청하세요.
- 화면 확인은 긴 페이지 전체 캡처 대신 뷰포트를 이어 붙여 만듭니다(크로미움 전체 캡처는 이미지가 빠져 보일 수 있음).
