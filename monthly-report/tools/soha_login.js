// 소하 로그인 → 읽기 전용 · 한 사이트 고정으로만 연결을 승인합니다.
// 계정 값은 환경변수로만 받고 아무것도 출력하지 않습니다. 결과는 "CODE …" 또는 "STOP 사유" 한 줄입니다.
const { chromium } = require('playwright');

(async () => {
  const { SOHA_ID, SOHA_PW, AUTH_URL, REDIRECT, SITE } = process.env;
  const browser = await chromium.launch();
  const stop = async reason => { console.log('STOP ' + reason); await browser.close(); };
  try {
    const page = await (await browser.newContext({ locale: 'ko-KR', viewport: { width: 1280, height: 1400 } })).newPage();
    let code = null;
    const grab = url => { if (url.startsWith(REDIRECT)) code = new URL(url).searchParams.get('code') || code; };
    page.on('request', request => grab(request.url()));
    page.on('framenavigated', frame => grab(frame.url()));
    await page.route(REDIRECT + '**', route => { grab(route.request().url()); route.fulfill({ status: 200, contentType: 'text/plain', body: 'ok' }); });

    await page.goto(AUTH_URL, { waitUntil: 'networkidle' });
    await page.locator('input[type="email"]').first().fill(SOHA_ID);
    await page.locator('input[type="password"]').first().fill(SOHA_PW);
    await page.locator('button[type="submit"]').first().click();
    try {
      await page.waitForURL('**/mcp/authorize**', { timeout: 30000 });
    } catch (error) {
      return await stop('아이디·비밀번호로 로그인하지 못했습니다(계정 표의 값이 바뀌었거나 추가 인증이 필요합니다).');
    }
    await page.waitForTimeout(2500);
    const hidden = name => page.locator(`input[type="hidden"][name="${name}"]`).first().inputValue().catch(() => '');

    // 이 고객사 사이트 하나로 고정
    await page.locator('button:has-text("전체 사이트")').first().click().catch(() => {});
    await page.waitForTimeout(600);
    // SITE 가 비어 있으면 이 계정의 사이트가 하나뿐일 때만 그 사이트로 고정합니다.
    const all = page.locator('[role="option"], [role="menuitem"]');
    const names = (await all.allTextContents()).map(text => text.trim()).filter(text => text && !text.includes('전체 사이트'));
    const matches = SITE ? names.filter(text => text.includes(SITE)) : names;
    if (!matches.length) return await stop(SITE ? `이 소하 계정에 ${SITE} 사이트가 없습니다.` : '이 소하 계정에 등록된 사이트가 없습니다.');
    if (matches.length > 1) return await stop('이 소하 계정에 사이트가 여러 개입니다. clients.json 에 이 고객사의 domain 을 정해 주세요: ' + matches.join(', '));
    await all.filter({ hasText: matches[0] }).first().click();
    await page.waitForTimeout(600);

    // 읽기 전용
    if ((await hidden('canWrite')) !== 'false') {
      const row = page.locator('label:has-text("읽기 전용"), div:has(> :text("읽기 전용"))').first();
      await row.locator('button, input[type="checkbox"]').first().click({ force: true }).catch(() => {});
      await page.waitForTimeout(600);
    }
    if ((await hidden('canWrite')) !== 'false') return await stop('읽기 전용으로 바꾸지 못해 승인하지 않았습니다.');
    if (!(await hidden('siteId'))) return await stop('사이트를 고정하지 못해 승인하지 않았습니다.');

    await page.locator('button[type="submit"]:has-text("승인")').first().click();
    for (let i = 0; i < 30 && !code; i++) await page.waitForTimeout(500);
    if (!code) return await stop('승인 뒤 연결 코드를 받지 못했습니다.');
    console.log('CODE ' + code);
    await browser.close();
  } catch (error) {
    await stop('로그인 화면 구성이 달라졌습니다: ' + String(error.message || error).split('\n')[0].slice(0, 160));
  }
})();
