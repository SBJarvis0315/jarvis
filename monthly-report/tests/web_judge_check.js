// AI 웹 답변 캡처의 배지 판정(tools/web_capture.js)을 실제 브라우저에서 확인합니다.
// 출처 표시에만 적힌 이름은 ‘언급’이 아니고, 배지는 화면에 보이는 것만 붙습니다.
const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { mark, seen, ownCard, brandSource, NOT_ANSWER, BOX } = require('../tools/web_capture.js');

const BRAND = brandSource('참포도나무병원');
const DOMAIN = 'champodonamu.com';
const page_ = body => `<!doctype html><meta charset="utf-8"><body style="margin:0;font:16px sans-serif">${body}</body>`;
// Gemini 의 출처 칩: 링크가 아니라 버튼이고, 글자는 출처 사이트 이름입니다.
const chip = name => `<sources-carousel-inline><source-inline-chip><div class="source-inline-chip-container"><button aria-haspopup="dialog"><div class="source-label-container"><span class="source-title" style="display:block;overflow:hidden;max-width:20ch">${name}</span></div></button></div></source-inline-chip></sources-carousel-inline>`;

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 900, height: 700 } });
  const judge = async html => {
    await page.setContent(page_(html));
    const found = await page.locator('#answer').evaluate(mark, [BRAND, DOMAIN, BOX, NOT_ANSWER]);
    return { found, shown: await page.evaluate(seen) };
  };

  // 1) 병원 이름이 출처 칩에만 있는 답변(2026-11 참포도나무병원 Gemini 캡처와 같은 모양) → 언급이 아닙니다.
  let { found, shown } = await judge(`<div id="answer"><p>척추전방전위증의 수술 여부는 여러 기준을 종합하여 판단합니다. ${chip('참포도나무병원')}</p>
    <div class="caption">전위 단계 구분. <span>출처: 참포도나무병원</span></div><p>1. 뼈가 밀린 정도 <sup>참포도나무병원</sup></p></div>`);
  assert.deepEqual(found, { brand: 0, link: '' });
  assert.deepEqual(shown, { brand: false, link: false, card: false });

  // 2) 답변 문장에 병원 이름이 있으면 언급입니다(띄어 쓴 이름 포함). 칩의 이름에는 테두리를 두르지 않습니다.
  ({ found, shown } = await judge(`<div id="answer"><p>서울에서는 <b>참포도나무 병원</b>이 내시경 수술로 알려져 있습니다. ${chip('참포도나무병원')}</p></div>`));
  assert.equal(found.brand, 1);
  assert.equal(shown.brand, true);
  assert.equal(await page.locator('source-inline-chip [data-own-mark]').count(), 0);
  assert.equal((await page.locator('[data-own-mark="brand"]').innerText()).trim(), '참포도나무 병원');

  // 3) 링크 글자로만 나온 이름은 언급이 아니고, 주소가 자사 도메인이면 인용입니다(ChatGPT 의 출처 표시).
  ({ found, shown } = await judge(`<div id="answer"><p>수술은 증상을 종합해 정합니다. <a href="https://www.champodonamu.com/blog/1?utm_source=chatgpt.com">참포도나무병원</a>
    <a href="https://example.org/a">다른 병원</a></p></div>`));
  assert.equal(found.brand, 0);
  assert.equal(found.link, 'https://www.champodonamu.com/blog/1?utm_source=chatgpt.com');
  assert.deepEqual([shown.brand, shown.link], [false, true]);

  // 4) 이름만 같고 주소가 다른 곳이면 인용이 아닙니다.
  ({ found } = await judge(`<div id="answer"><p>정리하면 이렇습니다. <a href="https://blog.naver.com/champodonamu">참포도나무병원</a></p></div>`));
  assert.deepEqual(found, { brand: 0, link: '' });

  // 5) 브랜드가 문장에 있어도 화면 밖이거나 다른 창에 가려져 있으면 배지를 붙이지 않습니다.
  ({ found, shown } = await judge(`<div id="answer"><p>참포도나무병원이 알려져 있습니다.</p></div>
    <div style="position:fixed;inset:0;background:#fff">로그인 안내</div>`));
  assert.equal(found.brand, 1);
  assert.equal(shown.brand, false);

  // 6) Gemini 출처 카드: 열린 카드의 주소가 자사 도메인일 때만 인용으로 보고 그 카드에 테두리를 두릅니다.
  const cards = `<div class="cdk-overlay-pane"><inline-source-card><a href="https://other.example/x">다른 곳</a></inline-source-card>
    <inline-source-card><a href="https://champodonamu.com/spine#:~:text=abc">참포도나무병원<br>전방전위증 수술 기준</a></inline-source-card></div>`;
  await page.setContent(page_(`<div id="answer"><p>본문 ${chip('참포도나무병원')}</p></div>${cards}`));
  const selector = '.cdk-overlay-pane inline-source-card a[href]';
  assert.equal(await page.evaluate(ownCard, ['other-site.kr', selector, '']), '');
  assert.equal(await page.evaluate(ownCard, [DOMAIN, selector, BOX]), 'https://champodonamu.com/spine#:~:text=abc');
  assert.equal((await page.evaluate(seen)).card, true);

  await browser.close();
  console.log('web judge ok');
})().catch(error => { console.error(error); process.exit(1); });
