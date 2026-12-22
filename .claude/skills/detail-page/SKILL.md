---
name: detail-page
description: 노션 기획안 한 장과 참고 페이지만으로 고객사 상세페이지형 콘텐츠(레퍼런스급 디자인, 실사진, AEO/GEO 구조)를 만들고 워드프레스에 발행합니다. "상세페이지 만들어줘", "이 기획안으로 상세페이지", "상세페이지 발행" 요청에 사용하세요. /detail-page <노션 기획안 링크> 로 직접 실행할 수도 있습니다.
---

# 상세페이지 자동 제작·발행

입력: **노션 기획안 링크** (+ 선택: 참고할 페이지 주소, 고객사 이름).
출력: `detail-page/content/<고객사>-<주제>.json` → 렌더된 HTML → 워드프레스 초안(승인 후 공개).

작업 폴더는 저장소 루트입니다. 코드: `detail-page/` (render.py · publish_wp.py · upscale.py · template.css/js).

## 0. 고객사 준비 확인 (고객사당 한 번)

`notion-wp-publish/designs/<고객사>.json` 에 다음이 있어야 합니다. 없으면 만들고 사용자에게 알리세요.

- `palette`, `logo` — 색·로고 (썸네일 스킬과 같은 파일)
- `detail_page.wp_base_url` — 워드프레스 주소 (예: `https://www.champodonamu.com/blog`)
- `detail_page.hide` — 상세페이지 글에서 숨길 테마 요소 (예: 테마가 찍는 글 제목 `.single-post-header`)

자격증명은 wp-publish 와 같은 `WP_USER_<키>` / `WP_APP_PASSWORD_<키>` 환경변수를 씁니다.

## 1. 기획안과 참고 페이지 읽기

1. 노션 기획안을 `notion-fetch` 로 읽습니다. 쓸 것: 제목·메타타이틀·메타디스크립션·슬러그·키워드,
   서론 즉답, H2별 즉답, 표, EEAT 논문 표(수치·링크), FAQ, CTA·내부링크, 의학적 검토자, 작성 원칙.
2. 사용자가 지정한 참고 페이지(고객사 정보 페이지·기존 블로그 글)를 읽어 의료진 약력, 장비·검사,
   진료시간·주소·전화, 실사진 후보를 모읍니다. 지정이 없으면 기획안의 `URL` 속성(기발행 글)과
   고객사 홈페이지의 소개·의료진·시설·특화센터 페이지를 봅니다.
3. **기획안에 없는 사실·수치를 지어내지 마세요.** 수치는 기획안 EEAT 표나 원문에 있는 것만 씁니다.

## 2. 섹션 JSON 쓰기

`detail-page/content/참포도나무병원-디스크흡수.json` 을 본보기로 같은 구조를 씁니다. 섹션 타입:
hero · prologue(요약 답변+핵심 수치 6칸) · answers(Q&A 4) · who · process(4단계 그림+표, 여러 번 사용 가능) ·
evidence(수치 3+연구표) · factors(어두운 강조 섹션+표) · timing · timeline · selfcheck · helps · ifslow(경고 박스) ·
system(병원 시스템 실사진 카드 4) · doctor · faq(8개 권장) · outro · cta · references(+related 내부링크).

- 기획안 H2 하나가 섹션 하나가 되도록 배치하고, 각 섹션의 첫 문장은 기획안의 "즉답"을 그대로 살립니다.
- `seo`: title=메타타이틀, description=메타디스크립션, slug, keywords, published=발행 예정일,
  reviewed=최종 검토일, reviewer=의학적 검토자. 이 값으로 MedicalWebPage·FAQPage 스키마가 만들어집니다.
- 의료광고: 치료 전후·효과 단정 금지, 비용 금액 금지, 경쟁 병원 비교 금지, 기획안의 작성 원칙을 따릅니다.
  의사의 말을 직접 인용처럼 지어내지 말고 '진료 원칙'으로 씁니다.

## 3. 이미지

- **실사진 우선.** 히어로·Who·Timing·System·Outro 는 고객사 실사진을 씁니다(블로그 업로드 원본은
  파일명의 `-1024x683` 같은 크기 접미사를 뺀 주소가 원본입니다). `assets/real-<이름>.webp` 로 저장.
- **저화질 실사진은 AI 업스케일이 기본값입니다**: `python3 detail-page/upscale.py` (긴 변 1600px 미만
  real-* 자동 처리, 원본은 assets/_orig). 실사진을 GPT 로 다시 그리지 마세요.
- 설명 그림(구조·과정·등급)만 `gpt-image` 스킬로 만듭니다. 기존 그림(`generated-images/dp3/nerve-1.png`)을
  reference 로 넣어 아이보리 클레이 톤을 맞추고, 같은 시리즈는 한 장을 reference 로 시점을 통일합니다.
  사람(환자·의사) 실사풍, 이미지 속 글자는 만들지 않습니다. 만든 뒤 **직접 열어 보고** 해부학적으로
  틀리거나 시리즈와 어긋나면 다시 만듭니다.

## 4. 렌더·점검

```bash
python3 detail-page/render.py detail-page/content/<원고>.json
```

데스크톱 1440·모바일 390 으로 화면을 이어 붙여 캡처해 보고(전체 페이지 캡처는 이미지가 빠져 보일 수 있음)
겹침·넘침·빈 이미지를 고칩니다. 실제 테마 안에서의 모습은 기존 글 HTML 을 받아 본문 자리에 조각을
넣어 보는 방식으로 확인합니다(테마 CSS 와의 충돌 점검).

## 5. 워드프레스 발행

```bash
python3 detail-page/publish_wp.py detail-page/content/<원고>.json --category <카테고리>          # 점검만
python3 detail-page/publish_wp.py detail-page/content/<원고>.json --category <카테고리> --draft  # 초안
python3 detail-page/publish_wp.py detail-page/content/<원고>.json --category <카테고리> --publish
```

- 항상 **점검 → 초안 → (사용자 승인) → 공개** 순서입니다. 사용자가 공개를 승인하기 전에는 `--publish` 를 쓰지 마세요.
- 점검은 계정 권한(unfiltered_html 이 없으면 디자인이 깨짐), 브리지·Rank Math, 같은 주소의 기존 글,
  카테고리, 업로드할 이미지를 봅니다. 같은 주소에 기발행 블로그 글이 있으면 멈추고,
  기존 글을 바꿀지(`--into-post <ID>`) 새 주소로 낼지 사용자에게 묻습니다.
- 스타일은 `#dp` 범위에 갇히고 테마 규칙보다 우선하며, 본문 칸을 벗어나 화면 전체 폭으로 펼쳐집니다.

## 6. 보고

사용자에게: 미리보기(데스크톱·모바일), 초안 링크, 텍스트 분량, 쓴 실사진과 업스케일 여부,
**의료진 확인이 필요한 문장**(응급 신호, 수치 해석, 일러스트 해부학)을 짧게 알립니다.
