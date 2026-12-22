# 외부 라이브러리 (모션 시범판)

`content` JSON 에 `"motion": true` 가 있을 때만 페이지에 들어갑니다.
페이지 전역(`window`)을 건드리지 않도록 render.py 가 함수 안에 감싸 넣습니다.
워드프레스 테마가 같은 라이브러리(GSAP 3.12, Lenis 1.0, Swiper)를 이미 쓰고 있어서입니다.

| 파일 | 패키지 | 라이선스 | 받은 날 |
|---|---|---|---|
| gsap.min.js, ScrollTrigger.min.js | gsap 3.15.1 (2026-11-04 배포) | GSAP Standard 'no charge' license (상업 사이트 무료, 머리말 주석 유지) | 2026-12-22 |
| lenis.min.js | lenis 1.3.29 (2026-11-26 배포) | MIT | 2026-12-22 |
| swiper-bundle.min.js | swiper 14.5.0 (2026-11-27 배포) | MIT | 2026-12-22 |

## 받기 전에 확인한 것

- npm 공식 저장소의 패키지이고, 저장소 주소가 각 프로젝트의 공식 GitHub 와 같음
  (greensock/GSAP, darkroomengineering/lenis, nolimits4web/Swiper). 주간 다운로드 300만~900만.
- 갓 나온 판은 피하고 배포 3주 이상 지난 판으로 고정(공급망 공격은 대개 새 판에서 일어남).
- `npm pack --ignore-scripts` 로 받아 설치 스크립트를 실행하지 않음. 세 패키지 모두 설치 스크립트·의존성 없음.
- 받은 tarball 의 sha512 가 npm 저장소 기록과 일치.
- 쓰는 파일만 골라 검사: 외부 주소 호출, eval, new Function, 쿠키·localStorage 접근 없음.
- 소스맵 주석 줄만 지움(내용 변경 없음).

sha256 (vendor 파일):

```
3d1bea374ab1b703cc5c4105358eec63c4465efdc573931dc116e34a0a190c1b  gsap.min.js
b5bb360661f478f0ff6ffa11500d8ce5e2b6aaf6f7288237cdca3aac9548035a  ScrollTrigger.min.js
3aa717e19360600ca38bcf0b76794ab7902bf872c163926be6e3aa77633bf8ac  lenis.min.js
a65dd1888fe28297926bc593ab665fe8ead51a1b0602c96493bcb606bd38a0a1  swiper-bundle.min.js
```

## 쓰지 않은 것 (같은 목록에서)

Barba.js(여러 페이지 전환용), Theatre.js(편집기), Paper.js·p5.js·Matter.js·PixiJS·Anime.js(생성 그래픽·물리 효과는
의료 콘텐츠 톤에 맞지 않음), Typed.js(GPL-3.0 라이선스), AOS(2018년 이후 갱신 없음, GSAP 와 기능 중복),
Lottie(애프터이펙트 원본 필요), Motion(GSAP 와 기능 중복), Three.js(3D 해부 모형은 의학 검수 부담이 큼).
