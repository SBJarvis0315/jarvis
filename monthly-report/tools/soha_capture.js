// 소하 대시보드의 '프롬프트 상세'에서 실제 답변 화면을 그대로 찍습니다(읽기만 하고 아무것도 바꾸지 않습니다).
// 입력: 환경변수 SOHA_ID, SOHA_PW, DOMAIN, BRAND, JOBS(JSON: [{id, channel, date, question, file, top?}])
// 출력: 한 줄에 하나씩 "SHOT {json}" 또는 "SKIP {json}", 전체 실패는 "STOP 사유". 계정 값은 출력하지 않습니다.
const { chromium } = require('playwright');

const BASE = 'https://www.soha-ai.com';

(async () => {
  const { SOHA_ID, SOHA_PW, DOMAIN, BRAND } = process.env;
  const jobs = JSON.parse(process.env.JOBS || '[]');
  const browser = await chromium.launch();
  const stop = async reason => { console.log('STOP ' + reason); await browser.close(); };
  try {
    const context = await browser.newContext({ locale: 'ko-KR', viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 2 });
    const page = await context.newPage();
    await page.goto(BASE + '/login', { waitUntil: 'networkidle' });
    await page.locator('input[type="email"]').first().fill(SOHA_ID);
    await page.locator('input[type="password"]').first().fill(SOHA_PW);
    await page.locator('button[type="submit"]').first().click();
    try {
      await page.waitForURL('**/dashboard/**', { timeout: 30000 });
    } catch (error) {
      return await stop('소하 화면에 로그인하지 못했습니다.');
    }

    for (const job of jobs) {
      const skip = reason => console.log('SKIP ' + JSON.stringify({ file: job.file, reason }));
      try {
        await page.goto(`${BASE}/dashboard/answer-engine-insights/prompts?prompt=${encodeURIComponent(job.id)}`, { waitUntil: 'networkidle' });
        // 다른 고객사 사이트가 열려 있으면 찍지 않습니다.
        const site = await page.locator('[data-slot="sidebar"], aside, nav').first().innerText().catch(() => '');
        // 사이드바에는 사이트 도메인 또는 사이트 이름(브랜드명)이 보입니다.
        if (DOMAIN && !site.includes(DOMAIN) && !(BRAND && site.split('\n')[0].trim() === BRAND)) {
          return await stop(`소하 화면에 열린 사이트가 ${DOMAIN} 이 아닙니다.`);
        }
        const sheet = page.locator('[role="dialog"]').first();
        await sheet.waitFor({ state: 'visible', timeout: 20000 });
        const title = (await sheet.locator('header h2').first().innerText()).trim();
        if (title !== job.question) { skip('질문 원문이 다릅니다.'); continue; }

        const answered = () => page.waitForResponse(
          response => response.url().includes(`/prompts/${job.id}`) && response.url().includes('tab=answers'), { timeout: 20000 },
        ).catch(() => null);
        await sheet.locator('[aria-label="답변 채널"] button').first().waitFor({ state: 'visible', timeout: 20000 });
        await page.waitForTimeout(800);
        // 언급된 채널은 버튼 이름 뒤에 ": 우리 브랜드 언급" 이 붙습니다.
        const group = '[aria-label="답변 채널"] button';
        const channel = sheet.locator(`${group}[title="${job.channel}"], ${group}[title^="${job.channel}:"]`).first();
        if (!(await channel.count())) { skip('이 채널 버튼이 없습니다.'); continue; }
        if ((await channel.getAttribute('aria-pressed')) !== 'true') {
          const wait = answered();
          await channel.click();
          await wait;
        }
        const label = job.date.replace(/-/g, '.');
        const picker = sheet.locator('[role="combobox"]').first();
        if ((await picker.innerText()).trim() !== label) {
          await picker.click();
          const option = page.locator('[role="option"]', { hasText: label }).first();
          if (!(await option.count())) { await page.keyboard.press('Escape'); skip('이 분석일이 목록에 없습니다.'); continue; }
          const wait = answered();
          await option.click();
          await wait;
        }
        await page.waitForLoadState('networkidle').catch(() => {});
        await page.waitForTimeout(1500);
        if ((await picker.innerText()).trim() !== label || (await channel.getAttribute('aria-pressed')) !== 'true') {
          skip('채널·분석일을 고르지 못했습니다.'); continue;
        }

        // 브랜드명이 답변 본문에 실제로 보이는지 확인하고, 화면 아래에 있으면 그 위치가 보이게 내립니다.
        // 우리 고객사가 나온 자리(브랜드명, 자사 사이트 링크)에는 빨간 테두리를 두릅니다. 글자는 바꾸지 않고 테두리만 더합니다.
        const mentioned = await sheet.evaluate((node, [brand, domain, style]) => {
          node.scrollTop = 0;
          const marks = [];
          let body = null;
          if (brand) {
            const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
            const found = [];
            while (walker.nextNode()) {
              const current = walker.currentNode;
              if (current.nodeValue.includes(brand) && current.parentElement.getBoundingClientRect().height) found.push(current);
            }
            for (const text of found) {
              const start = text.nodeValue.indexOf(brand);
              const range = document.createRange();
              range.setStart(text, start);
              range.setEnd(text, start + brand.length);
              const span = document.createElement('span');
              span.style.cssText = style;
              try { range.surroundContents(span); marks.push(span); } catch (error) { /* 감쌀 수 없는 자리는 넘어갑니다 */ }
            }
            // 첫 번째는 '브랜드 등장 순위' 표의 이름이므로 그다음(답변 본문)이 있어야 언급으로 봅니다.
            body = marks[1] || null;
          }
          for (const link of node.querySelectorAll('a[href^="http"]')) {
            try {
              const host = new URL(link.href).hostname.replace(/^www\./, '');
              if (domain && (host === domain || host.endsWith('.' + domain))) { link.style.cssText += ';' + style; marks.push(link); }
            } catch (error) { /* 주소가 아닌 링크 */ }
          }
          const target = body || marks.find(mark => mark.tagName === 'A');
          if (target) {
            const box = target.getBoundingClientRect();
            if (box.bottom > window.innerHeight - 160) node.scrollTop = box.top - window.innerHeight * 0.35;
          }
          return Boolean(body);
        }, [BRAND || '', DOMAIN || '', 'outline:3px solid #e11d2e;outline-offset:3px;border-radius:4px']);
        await page.waitForTimeout(600);
        const box = await sheet.boundingBox();
        await page.screenshot({ path: job.file, type: 'jpeg', quality: 82, clip: box });
        // job.top 이 있으면 같은 화면의 맨 위(질문·채널·분석일)도 따로 찍습니다. 본문으로 내려 찍은 장과 짝으로 씁니다.
        if (job.top) {
          await sheet.evaluate(node => { node.scrollTop = 0; });
          await page.waitForTimeout(400);
          await page.screenshot({ path: job.top, type: 'jpeg', quality: 82, clip: box });
        }
        // 찍은 뒤에 출처 목록을 펼쳐 자사 도메인 주소가 실제로 있는지 확인합니다.
        const own = () => sheet.evaluate((node, domain) => [...node.querySelectorAll('a[href^="http"]')].map(a => a.href).find(href => {
          try { const host = new URL(href).hostname.replace(/^www\./, ''); return host === domain || host.endsWith('.' + domain); } catch (error) { return false; }
        }) || '', DOMAIN || '');
        let cited = await own();
        if (!cited) {
          await sheet.getByText('출처 보기').first().click({ timeout: 3000 }).catch(() => {});
          await page.waitForTimeout(800);
          cited = await own();
        }
        if (!mentioned && !cited) { skip('화면에서 브랜드 언급이나 자사 인용이 확인되지 않습니다.'); continue; }
        console.log('SHOT ' + JSON.stringify({ file: job.file, mentioned, cited }));
      } catch (error) {
        skip('화면 구성이 달라졌습니다: ' + String(error.message || error).split('\n')[0].slice(0, 120));
      }
    }
    await browser.close();
  } catch (error) {
    await stop('소하 화면 구성이 달라졌습니다: ' + String(error.message || error).split('\n')[0].slice(0, 160));
  }
})();
