// 고객용 HTML 을 네트워크를 끈 브라우저로 열어 확인합니다. 인자: 폴더(full.html, one.html, bare.html, studio.html)
const { chromium } = require('playwright');
const path = require('path');
const assert = require('assert');

(async () => {
  const dir = process.argv[2];
  const browser = await chromium.launch();
  const context = await browser.newContext({ offline: true, viewport: { width: 1280, height: 900 } });
  const problems = [];
  const open = async name => {
    const page = await context.newPage();
    page.on('pageerror', error => problems.push(`${name}: ${error.message}`));
    page.on('request', request => { if (!request.url().startsWith('file:') && !request.url().startsWith('data:') && !request.url().startsWith('blob:') && !request.url().startsWith('about:')) problems.push(`${name}: 외부 요청 ${request.url()}`); });
    await page.goto('file://' + path.join(dir, name));
    await page.waitForTimeout(400);
    return page;
  };

  // T09 — 3장씩: 버튼으로 넘기고, 인쇄에서는 여섯 장이 모두 나온다
  const full = await open('full.html');
  assert.deepStrictEqual(await full.locator('header nav a').allTextContents(), ['요약', 'AEO/GEO', 'GOOGLE', '익월 계획']);
  assert.strictEqual(await full.locator('.evidence-panel').count(), 2);
  assert.strictEqual(await full.locator('.evidence-track figure:visible').count(), 2);
  const first = full.locator('.evidence-panel').first();
  await first.locator('[data-slide="1"]').click();
  assert.strictEqual(await first.locator('.evidence-navigation span').textContent(), '2 / 3');
  await full.emulateMedia({ media: 'print' });
  assert.strictEqual(await full.locator('.evidence-track figure:visible').count(), 6);
  assert.strictEqual(await full.locator('.evidence-navigation:visible, header:visible').count(), 0);
  await full.emulateMedia({ media: 'screen' });
  assert.ok(await full.evaluate(() => [...document.querySelectorAll('main img')].every(image => image.naturalWidth > 0)));
  assert.strictEqual(await full.locator('.metrics .card').count(), 5);
  assert.match(await full.locator('.coverage-card').textContent(), /질문 커버리지율/);
  assert.strictEqual(await full.locator('#definitions dt').count(), 5);
  assert.strictEqual(await full.locator('.ga-chart').count(), 2);
  assert.strictEqual(await full.locator('details, [title]').count(), 0);   // 접기·마우스 올리기 없음
  assert.strictEqual(await full.locator('text=캡처 영역').count(), 0);

  // T09 — 1장: 넘기기 버튼 없음, 한쪽만 있으면 폭을 채운다
  const one = await open('one.html');
  assert.strictEqual(await one.locator('.evidence-panel').count(), 1);
  assert.strictEqual(await one.locator('.evidence-navigation').count(), 0);

  // T08·T09 — 0장, Google·Soha 미측정: 제목·메뉴까지 사라진다
  const bare = await open('bare.html');
  assert.deepStrictEqual(await bare.locator('header nav a').allTextContents(), ['요약', '익월 계획']);
  assert.strictEqual(await bare.locator('#ai, #traffic, .evidence-panel').count(), 0);
  assert.match(await bare.locator('#upcoming-lists').textContent(), /추후 공유 예정/);
  assert.match(await bare.locator('#plan-title').textContent(), /^1월 개선 계획$/);          // T12
  assert.doesNotMatch(await bare.locator('body').innerText(), /병원|환자|내원/);

  // T10 — 편집본: 고친 문구만 바뀌고 실행 취소로 돌아온다
  const studio = await open('studio.html');
  const frame = studio.frames().find(item => item !== studio.mainFrame());
  const prose = frame.locator('[data-prose="improvement"]');
  const before = await prose.innerText();
  const numbers = await frame.locator('#gsc').innerText();
  await prose.click();
  await studio.keyboard.type('고친 문장. ');
  await frame.locator('#report-title').click();
  assert.notStrictEqual(await prose.innerText(), before);
  assert.strictEqual(await studio.locator('aside li b').textContent(), '개선할 부분');
  assert.strictEqual(await frame.locator('#gsc [contenteditable]').count(), 0);            // 수치는 보호
  await studio.locator('button', { hasText: '실행 취소' }).click();
  await studio.waitForTimeout(200);
  assert.strictEqual(await prose.innerText(), before);
  assert.strictEqual(await frame.locator('#gsc').innerText(), numbers);

  assert.deepStrictEqual(problems, []);
  await browser.close();
  console.log('OK');
})().catch(error => { console.error(error); process.exit(1); });
