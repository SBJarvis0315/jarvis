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

  // 캡처 크게 보기: 닫기 버튼과 바깥(어두운 곳)을 눌러 닫힌다
  const zoom = async (page, root) => {
    const open_ = () => root().locator('#answer-dialog').evaluate(node => node.open);
    await root().locator('.evidence-image:visible').first().click();
    assert.strictEqual(await open_(), true);
    await root().locator('#answer-close').click();
    assert.strictEqual(await open_(), false);
    await root().locator('.evidence-image:visible').first().click();
    assert.strictEqual(await open_(), true);
    await root().locator('#answer-dialog').evaluate(node => node.dispatchEvent(new MouseEvent('click', { bubbles: true })));
    assert.strictEqual(await open_(), false);
  };
  await zoom(full, () => full);
  // AI 웹 답변 안내 문구는 늘 같습니다(인용된 자리는 캡처에 빨간 테두리로 보이므로 따로 설명을 붙이지 않습니다).
  assert.strictEqual((await full.locator('.evidence-panel[aria-label="AI 웹 답변"] .note').innerText()).trim(), 'AI 서비스에서 직접 확인한 답변 중 일부를 캡처했습니다.');

  // 네이버 발행 글과 익월 발행 예정(고정 건수·안내 문구)
  assert.match(await full.locator('#content-lists').innerText(), /네이버 1건[\s\S]*통합검색 1페이지/);
  // 순위 표시는 어떤 폭에서도 줄이 바뀌지 않는다(‘통합검색 1페이지’처럼 긴 것도 한 줄)
  for (const width of [1280, 1000, 760, 620, 380]) {
    await full.setViewportSize({ width, height: 900 });
    const badges = await full.locator('.rank-badge').evaluateAll(nodes => nodes.filter(node => node.textContent).map(node => {
      const range = document.createRange(); range.selectNodeContents(node);
      return [node.textContent, range.getClientRects().length, node.scrollWidth <= node.clientWidth + 1];
    }));
    assert.ok(badges.length >= 2);
    for (const [text, lines, fits] of badges) assert.ok(lines === 1 && fits, `${width}px: ${text} ${lines}줄`);
    assert.ok(await full.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${width}px 가로 넘침`);
  }
  await full.setViewportSize({ width: 1280, height: 900 });
  const upcomingText = await full.locator('#upcoming-lists').innerText();
  assert.match(upcomingText, /롱폼 8건[\s\S]*다음 달 긴 글[\s\S]*나머지 7건은/);
  assert.match(upcomingText, /숏폼 1건/);
  assert.match(upcomingText, /네이버 4건\s*롱폼 주제와 적합한 네이버용 키워드/);
  assert.doesNotMatch(upcomingText, /UGC|뉴스레터/);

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
  assert.strictEqual(await studio.locator('aside li b').first().textContent(), '개선할 부분');
  assert.strictEqual(await frame.locator('#gsc [contenteditable]').count(), 0);            // 수치는 보호
  await studio.locator('button', { hasText: '실행 취소' }).click();
  await studio.waitForTimeout(200);
  assert.strictEqual(await prose.innerText(), before);
  assert.strictEqual(await frame.locator('#gsc').innerText(), numbers);

  // 수치 고치기 — 잠금 없이 본문의 수치를 눌러 바로 고치면 화면·기록·고객용 HTML 에 반영된다
  const fs = require('fs');
  const live = () => studio.frames().find(item => item !== studio.mainFrame());
  await zoom(studio, live);   // 초안 화면(미리보기 틀 안)에서도 캡처 닫기가 된다
  const cited = () => live().locator('#metrics [data-num][data-label="우리 사이트 인용률"][data-column="2"]');
  assert.strictEqual(await studio.locator('aside input:not(.capture input)').count(), 0);  // 수치용 왼쪽 입력칸은 없다(캡처 넣기 칸만 있다)
  assert.strictEqual(await cited().innerText(), '18.4%');
  await cited().click();
  assert.strictEqual(await cited().innerText(), '18.4');                                   // 누르면 반올림 전 값
  await studio.keyboard.press('Control+A');
  await studio.keyboard.type('abc');
  await studio.keyboard.press('Enter');
  await studio.waitForTimeout(300);
  assert.strictEqual(await cited().innerText(), '18.4%');                                   // 숫자가 아니면 받지 않는다
  assert.doesNotMatch(await studio.locator('aside').innerText(), /사람이 수정/);
  await cited().click();
  await studio.keyboard.press('Control+A');
  await studio.keyboard.type('19.1');
  await studio.keyboard.press('Enter');
  await studio.waitForTimeout(600);
  assert.match(await live().locator('#metrics').innerText(), /19\.1/);
  assert.doesNotMatch(await live().locator('#metrics').innerText(), /18\.4%/);            // 화면은 소수 첫째 자리까지
  assert.match(await studio.locator('aside').innerText(), /18\.4 → 19\.1 \(사람이 수정\)/);
  assert.match(await live().locator('[data-prose="improvement"]').innerText(), /./);          // 문구 편집은 그대로
  // 그래프의 채널 수치도 본문에서 고친다
  assert.ok(await live().locator('#comparison [data-num]').count() > 0);
  assert.ok(await live().locator('#competitors [data-num]').count() > 0);
  // 비율은 딱 떨어지는 값도 소수 첫째 자리까지(5 → 5.0%). 초안에서 정수로 고쳐도 같습니다.
  const rival = column => live().locator(`#competitors [data-num][data-label="다른여성병원"][data-column="${column}"]`);
  assert.strictEqual(await rival(1).innerText(), '5.0%');
  await rival(2).click();
  await studio.keyboard.press('Control+A');
  await studio.keyboard.type('6');
  await studio.keyboard.press('Enter');
  await studio.waitForTimeout(600);
  assert.strictEqual(await rival(2).innerText(), '6.0%');
  await studio.locator('aside li').filter({ hasText: '다른여성병원' }).locator('button').click();   // 원래 값으로
  await studio.waitForTimeout(600);
  assert.strictEqual(await rival(2).innerText(), '5.9%');
  for (const text of await live().locator('#metrics strong, #comparison [data-num], #competitors [data-num]').allInnerTexts()) {
    if (text.includes('%')) assert.match(text.trim(), /^\d+\.\d%$/, text);
  }

  // 특이사항 — 편집본에는 늘 빈칸으로 나오고, 적었을 때만 고객용에 나온다
  const remarks = () => live().locator('#remarks');
  assert.strictEqual(await remarks().innerText(), '');
  await remarks().click();
  await studio.keyboard.type('12월 둘째 주 휴진 일정이 있습니다.');
  await live().locator('#report-title').click();
  // 발행 예정 — 건수·글 목록·안내 문구를 본문에서 고친다
  const up = name => live().locator(`[data-prose="${name}"]`);
  assert.strictEqual(await up('up-count-네이버').innerText(), '4');
  assert.strictEqual(await live().locator('[data-prose*="뉴스레터"], [data-prose*="UGC"]').count(), 0);   // 고객사가 하지 않는 유형은 편집본에도 없다
  await up('up-count-네이버').click();
  await studio.keyboard.press('Control+A');
  await studio.keyboard.type('6');
  await up('up-titles-네이버').click();
  await studio.keyboard.type('네이버 새 글');
  await up('up-note-숏폼').click();
  await studio.keyboard.type('주제는 곧 공유드립니다.');
  await live().locator('#report-title').click();
  // 캡처 넣기 — 기획 매니저가 직접 찍은 AI 답변 화면을 넣고 뺀다
  const webCount = async () => live().locator('.evidence-panel[aria-label="AI 웹 답변"] figure').count();
  const startCount = await webCount();
  const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
  await studio.locator('.capture button', { hasText: '캡처 넣기' }).click();
  await studio.waitForTimeout(200);
  assert.match(await studio.locator('#toast').innerText(), /질문을 적어/);                   // 질문 없이는 받지 않는다
  await studio.locator('.capture input[placeholder^="AI에"]').fill('근처에서 진료 잘 보는 곳 알려줘');
  await studio.locator('.capture input[type="file"]').setInputFiles({ name: 'gpt.png', mimeType: 'image/png', buffer: png });
  await studio.locator('.capture button', { hasText: '캡처 넣기' }).click();
  await studio.waitForTimeout(900);
  const panel = live().locator('.evidence-panel[aria-label="AI 웹 답변"]');
  assert.match(await panel.innerHTML(), /근처에서 진료 잘 보는 곳 알려줘/);
  assert.match(await panel.innerHTML(), /ChatGPT/);
  assert.match(await studio.locator('aside').innerText(), /ChatGPT · \d{4}-\d{2}-\d{2}/);
  assert.strictEqual(startCount, 3);
  assert.strictEqual(await webCount(), 4);                                                   // 자동 3장에 더해 직접 넣을 수 있다
  assert.match(await studio.locator('aside').innerText(), /지금 4장 · 최대 10장/);
  const [exported] = await Promise.all([studio.waitForEvent('download'), studio.locator('button', { hasText: '고객용 HTML 저장' }).click()]);
  const clientFile = path.join(dir, 'corrected-client.html');
  await exported.saveAs(clientFile);
  const clientHtml = fs.readFileSync(clientFile, 'utf8');
  assert.match(clientHtml, /19\.1/);
  assert.doesNotMatch(clientHtml, /사람이 수정|overrides|고친 수치|contenteditable/);
  const corrected = await open('corrected-client.html');
  assert.strictEqual(await corrected.locator('#remarks').innerText(), '12월 둘째 주 휴진 일정이 있습니다.');
  assert.strictEqual(await corrected.locator('[data-num], .edit-only').count(), 0);
  const fixedUpcoming = await corrected.locator('#upcoming-lists').innerText();
  assert.match(fixedUpcoming, /네이버 6건[\s\S]*네이버 새 글/);
  assert.match(fixedUpcoming, /숏폼 1건[\s\S]*주제는 곧 공유드립니다\./);
  assert.doesNotMatch(fixedUpcoming, /뉴스레터|UGC/);
  assert.strictEqual(await corrected.locator('#upcoming-lists [data-prose]').count(), 0);
  assert.match(await corrected.locator('.evidence-panel[aria-label="AI 웹 답변"]').innerHTML(), /근처에서 진료 잘 보는 곳 알려줘/);
  assert.match(clientHtml, /manual-web-\d+\.jpg/);
  // 고객용 리포트에는 PDF 버튼이 없고, 초안 화면의 ‘고객용 PDF 저장’이 고객용 화면을 인쇄 창으로 보낸다
  assert.doesNotMatch(clientHtml, /PDF로 저장|id="print"/);
  assert.strictEqual(await corrected.locator('header button').count(), 0);
  assert.strictEqual(await studio.locator('.bar small').innerText(), '초안 · 내부용');
  await studio.addInitScript(() => { window.print = () => { window.printed = true; }; });   // 인쇄 창 대신 호출만 기록
  await studio.locator('button', { hasText: '고객용 PDF 저장' }).click();
  const sheet = studio.frameLocator('iframe[title="고객용 PDF"]');
  await studio.waitForTimeout(1500);
  assert.strictEqual(await sheet.locator('body').evaluate(() => window.printed), true);
  assert.strictEqual(await studio.title(), (await corrected.title()));                       // PDF 파일 이름은 고객용 제목
  assert.match(await sheet.locator('#report-title').innerText(), /월간 리포트/);
  assert.strictEqual(await sheet.locator('[data-num], .edit-only, [contenteditable]').count(), 0);
  assert.match(await sheet.locator('#remarks').innerText(), /휴진 일정/);
  assert.strictEqual(await corrected.locator('.evidence-panel[aria-label="AI 웹 답변"] figure').count(), 4);
  assert.match(await corrected.locator('.evidence-panel[aria-label="AI 웹 답변"] .evidence-navigation').innerText(), /1 \/ 4/);
  const plain = await open('full.html');
  assert.strictEqual(await plain.locator('#remarks-panel').count(), 0);                       // 비어 있으면 고객용에 칸이 없다
  const [saved] = await Promise.all([studio.waitForEvent('download'), studio.locator('button', { hasText: '초안 저장' }).click()]);
  await saved.saveAs(path.join(dir, 'corrected-studio.html'));                               // 파이썬 쪽에서 이어서 확인
  await studio.locator('button', { hasText: '원래 값으로' }).click();
  await studio.waitForTimeout(600);
  assert.match(await live().locator('#metrics').innerText(), /18\.4%/);
  assert.doesNotMatch(await studio.locator('aside').innerText(), /사람이 수정/);

  // 칸 빼기 — 칸마다 ×가 있고, 누르면 그 칸이 초안과 고객용에서 빠진다. 왼쪽 ‘뺀 칸’에서 되살린다
  assert.strictEqual(await full.locator('.box-x').count(), 0);                               // 고객용에는 × 가 없다
  assert.ok(await live().locator('.box-x').count() >= 15);
  assert.strictEqual(await live().locator('.ga-panel').count(), 1);
  const cardsBefore = await live().locator('#metrics .card').count();
  await live().locator('.ga-panel > .box-x').click();
  await studio.waitForTimeout(600);
  assert.strictEqual(await live().locator('.ga-panel, .ga-chart').count(), 0);
  await live().locator('#metrics .card .box-x').first().click();
  await studio.waitForTimeout(600);
  assert.strictEqual(await live().locator('#metrics .card').count(), cardsBefore - 1);       // 남은 카드가 자리를 메운다
  assert.match(await studio.locator('aside').innerText(), /뺀 칸[\s\S]*홈페이지 유입 분석/);
  const [trimmed] = await Promise.all([studio.waitForEvent('download'), studio.locator('button', { hasText: '고객용 HTML 저장' }).click()]);
  await trimmed.saveAs(path.join(dir, 'trimmed-client.html'));
  const trimmedPage = await open('trimmed-client.html');
  assert.strictEqual(await trimmedPage.locator('.ga-panel, .ga-chart, .box-x').count(), 0);
  assert.strictEqual(await trimmedPage.locator('#metrics .card').count(), cardsBefore - 1);
  assert.ok(await trimmedPage.locator('#gsc').count() > 0);                                   // 다른 칸은 그대로
  await trimmedPage.screenshot({ path: path.join(dir, 'trimmed-client.png'), fullPage: true });
  await studio.screenshot({ path: path.join(dir, 'studio-boxes.png') });
  while (await studio.locator('aside button', { hasText: '되살리기' }).count()) {
    await studio.locator('aside button', { hasText: '되살리기' }).first().click();
    await studio.waitForTimeout(600);
  }
  assert.strictEqual(await live().locator('.ga-panel').count(), 1);
  assert.strictEqual(await live().locator('#metrics .card').count(), cardsBefore);
  assert.strictEqual(await studio.locator('aside button', { hasText: '되살리기' }).count(), 0);

  // 콘텐츠 발행 전(세팅 월) 양식 — 고객용: 내용이 있는 카드만, 전월 비교 없이 출발선 수치
  const setupPage = await open('setup.html');
  assert.deepStrictEqual(await setupPage.locator('header nav a').allTextContents(), ['요약', '작업 내역', '콘텐츠 기획', 'AEO/GEO', '익월 계획']);
  assert.match(await setupPage.locator('.setup-badge').innerText(), /콘텐츠 발행 전/);
  assert.match(await setupPage.locator('#report-period').innerText(), /8월 12일\(착수\)/);
  assert.deepStrictEqual(await setupPage.locator('.work h3').allTextContents(), ['발행 채널 결정', '워드프레스 개설']);
  assert.strictEqual(await setupPage.locator('.work .docs a').getAttribute('href'), 'https://docs.google.com/document/d/abc123/edit');
  assert.strictEqual(await setupPage.locator('.planner tbody tr').count(), 2);
  assert.match(await setupPage.locator('#ai h2').innerText(), /출발선/);
  assert.match(await setupPage.locator('#metrics').innerText(), /발행 전 기준/);
  assert.doesNotMatch(await setupPage.locator('#metrics').innerText(), /전월/);
  assert.match(await setupPage.locator('#cited').innerText(), /샘플의원 어때\?/);
  assert.match(await setupPage.locator('#plan-title').innerText(), /^9월 계획$/);
  assert.strictEqual(await setupPage.locator('[data-prose^="sw-"], [contenteditable], .upcoming-panel:visible, #traffic, #published').count(), 0);
  assert.strictEqual(await full.locator('[data-setup], .work, .setup-badge').count(), 0);     // 정규 양식에는 흔적이 없다

  // 초안: 카드의 줄을 고치고, 상태를 적고, 빈 카드를 넣어 채운다
  const setupStudio = await open('setup-studio.html');
  const inner = () => setupStudio.frames().find(item => item !== setupStudio.mainFrame());
  assert.strictEqual(await inner().locator('.work').count(), 6);                              // 기본 카드는 모두 보인다
  assert.strictEqual(await setupStudio.locator('aside .capture').count(), 0);                 // AI 웹 답변 캡처 칸은 없다
  await inner().locator('[data-prose="sw-1-items"]').click();
  await setupStudio.keyboard.type('핵심 페이지 5개를 진단하였습니다.');
  await setupStudio.keyboard.press('Enter');
  await setupStudio.keyboard.type('가이드를 전달하였습니다.');
  await inner().locator('[data-prose="sw-1-state"]').click();
  await setupStudio.keyboard.type('완료');
  await inner().locator('[data-prose="sw-0-title"]').click();                                 // 포커스를 옮겨 기록을 닫는다
  await setupStudio.locator('button', { hasText: '빈 카드 추가' }).click();
  await setupStudio.waitForTimeout(600);
  assert.strictEqual(await inner().locator('.work').count(), 7);
  await inner().locator('[data-prose="sw-6-title"]').click();
  await setupStudio.keyboard.type('킥오프 미팅');
  await inner().locator('[data-prose="sw-6-items"]').click();
  await setupStudio.keyboard.type('킥오프 미팅을 진행하였습니다.');
  await inner().locator('[data-prose="sw-0-title"]').click();
  await setupStudio.waitForTimeout(200);
  assert.match(await setupStudio.locator('aside').innerText(), /작업 내역[\s\S]*처음 문안으로 되돌리기/);
  const [setupSaved] = await Promise.all([setupStudio.waitForEvent('download'), setupStudio.locator('button', { hasText: '고객용 HTML 저장' }).click()]);
  await setupSaved.saveAs(path.join(dir, 'setup-corrected.html'));
  const setupClient = await open('setup-corrected.html');
  assert.deepStrictEqual(await setupClient.locator('.work h3').allTextContents(), ['발행 채널 결정', '기본 테크니컬 SEO·GEO 진단', '워드프레스 개설', '킥오프 미팅']);
  assert.deepStrictEqual(await setupClient.locator('.work').nth(1).locator('li').allTextContents(), ['핵심 페이지 5개를 진단하였습니다.', '가이드를 전달하였습니다.']);
  assert.strictEqual(await setupClient.locator('.work').nth(1).locator('.state').innerText(), '완료');
  const [setupDraft] = await Promise.all([setupStudio.waitForEvent('download'), setupStudio.locator('button', { hasText: '초안 저장' }).click()]);
  await setupDraft.saveAs(path.join(dir, 'setup-corrected-studio.html'));

  // 경쟁 비교 그룹 — 그룹별 카드와 그래프(설정이 없는 고객사의 리포트에는 흔적이 없다)
  const grouped = await open('grouped.html');
  const cardTitles = await grouped.locator('#metrics .card h3').allTextContents();
  assert.ok(cardTitles.includes('브랜드 점유율 · 모니터링 그룹') && cardTitles.includes('브랜드 순위 · AEO 노출 그룹'));
  assert.strictEqual(cardTitles.length, 7);
  assert.strictEqual(await grouped.locator('#metrics .coverage-card').evaluate(node => getComputedStyle(node).gridRowStart), 'span 3');
  assert.match(await grouped.locator('#metrics .card', { hasText: '브랜드 순위 · 모니터링 그룹' }).locator('strong').innerText(), /^\d+위$/);
  assert.deepStrictEqual(await grouped.locator('.competitor-groups h4').allInnerTexts(), [`모니터링 그룹 ${await grouped.locator('.competitor-groups section').first().locator('.competitor').count()}곳`, 'AEO 노출 그룹 1곳']);
  assert.strictEqual(await grouped.locator('.competitor-groups section .competitor.own').count(), 2);     // 그룹마다 첫 줄은 우리 브랜드
  assert.match(await grouped.locator('#competitors .note').innerText(), /서로 비교하지 않습니다/);
  assert.match(await grouped.locator('#definitions').innerText(), /비교 그룹/);
  assert.strictEqual(await full.locator('.competitor-groups').count(), 0);
  await grouped.screenshot({ path: path.join(dir, 'grouped.png'), fullPage: true });
  const groupedStudio = await open('grouped-studio.html');
  const groupedFrame = groupedStudio.frames().find(item => item !== groupedStudio.mainFrame());
  assert.ok(await groupedFrame.locator('.competitor-groups [data-num]').count() > 0);                       // 그룹 그래프의 수치도 본문에서 고친다

  assert.deepStrictEqual(problems, []);
  await browser.close();
  console.log('OK');
})().catch(error => { console.error(error); process.exit(1); });
