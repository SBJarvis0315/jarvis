// AI 서비스(로그인 없이 열리는 공개 화면)에 질문을 직접 넣고, 실제 답변 화면을 그대로 찍습니다.
// 입력: 환경변수 BRAND, DOMAIN, JOBS(JSON: [{service, question, file}])
// 출력: 한 줄에 하나씩 "SHOT {json}" 또는 "SKIP {json}". 답변을 고치거나 꾸미지 않습니다.
const { chromium } = require('playwright');

const SERVICES = {
  ChatGPT: { url: 'https://chatgpt.com/', input: '#prompt-textarea, div[contenteditable="true"], textarea',
             answer: '[data-message-author-role="assistant"]' },
  Gemini: { url: 'https://gemini.google.com/app', input: 'rich-textarea .ql-editor, div[contenteditable="true"]',
            answer: 'model-response, message-content' },
};

(async () => {
  const { BRAND, DOMAIN } = process.env;
  // AI 는 ‘비컴 성형외과’처럼 띄어 쓰기도 합니다. 글자 사이 공백만 허용해 같은 이름으로 봅니다.
  const BRAND_SOURCE = [...(BRAND || '').replace(/\s+/g, '')].map(ch => ch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s*');
  const brandPattern = BRAND_SOURCE ? new RegExp(BRAND_SOURCE) : null;
  const BOX = 'outline:3px solid #e11d2e;outline-offset:3px;border-radius:4px';
  const jobs = JSON.parse(process.env.JOBS || '[]');
  const browser = await chromium.launch();
  const blocked = new Set();  // 로그인 없이는 더 못 쓰게 막힌 서비스는 남은 질문을 바로 건너뜁니다.
  const LOGIN_WALL = /계속하려면 로그인|Log in to continue|로그인하여 계속/;
  for (const job of jobs) {
    const skip = reason => console.log('SKIP ' + JSON.stringify({ file: job.file, reason }));
    const service = SERVICES[job.service];
    if (!service) { skip('지원하지 않는 서비스입니다.'); continue; }
    if (blocked.has(job.service)) { skip(`${job.service} 가 로그인을 요구합니다(로그인 없이 쓸 수 있는 횟수를 넘겼습니다).`); continue; }
    // 질문마다 새 창(이전 대화·로그인 정보 없음)
    const context = await browser.newContext({
      locale: 'ko-KR', timezoneId: 'Asia/Seoul', viewport: { width: 1180, height: 1000 }, deviceScaleFactor: 2,
      userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    });
    try {
      const page = await context.newPage();
      await page.goto(service.url, { waitUntil: 'domcontentloaded', timeout: 40000 });
      await page.waitForTimeout(4000);
      const input = page.locator(service.input).first();
      await input.click({ timeout: 15000 });
      await page.keyboard.type(job.question, { delay: 15 });
      await page.keyboard.press('Enter');

      // 답변 글자가 더 늘지 않을 때까지 기다립니다(최대 2분).
      // 답변 영역을 못 찾으면 대화 본문 전체를 봅니다(질문에는 브랜드명을 넣지 않으므로 답변에서만 나옵니다).
      let answer = page.locator(service.answer).last();
      let last = -1, still = 0, text = '';
      for (let i = 0; i < 60 && still < 4; i++) {
        await page.waitForTimeout(2000);
        if (i === 5 && !(await page.locator(service.answer).count())) answer = page.locator('main').last();
        if (i >= 2 && i <= 6 && LOGIN_WALL.test(await page.locator('body').innerText().catch(() => ''))
            && !(await page.locator(service.answer).count())) { blocked.add(job.service); break; }
        text = await answer.innerText({ timeout: 1000 }).catch(() => '');
        if (text.length > job.question.length + 200 && text.length === last) still++; else still = 0;
        last = text.length;
      }
      if (blocked.has(job.service)) { skip(`${job.service} 가 로그인을 요구합니다(로그인 없이 쓸 수 있는 횟수를 넘겼습니다).`); continue; }
      if (still < 4) { skip('답변이 끝나지 않았거나 로그인·확인 절차에 막혔습니다.'); continue; }

      const mentioned = Boolean(brandPattern) && brandPattern.test(text);
      const cited = await answer.evaluate((node, domain) => [...node.querySelectorAll('a[href^="http"]')].map(a => a.href).find(href => {
        try { const host = new URL(href).hostname.replace(/^www\./, ''); return host === domain || host.endsWith('.' + domain); } catch (error) { return false; }
      }) || '', DOMAIN || '').catch(() => '');
      if (!mentioned && !cited) { skip('답변에 브랜드 언급이나 자사 인용이 없습니다.'); continue; }

      // 우리 고객사가 나온 자리(브랜드명, 자사 사이트 링크)에 빨간 테두리를 두르고, 처음 나오는 곳이 보이게 화면을 맞춥니다.
      // 답변 글자는 바꾸지 않고 테두리만 더합니다.
      await answer.evaluate((node, [source, domain, style]) => {
        const marks = [];
        if (source) {
          const brand = new RegExp(source);
          const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
          const found = [];
          while (walker.nextNode()) if (brand.test(walker.currentNode.nodeValue)) found.push(walker.currentNode);
          for (const text of found) {
            const match = brand.exec(text.nodeValue);
            const range = document.createRange();
            range.setStart(text, match.index);
            range.setEnd(text, match.index + match[0].length);
            const span = document.createElement('span');
            span.style.cssText = style;
            try { range.surroundContents(span); marks.push(span); } catch (error) { /* 감쌀 수 없는 자리는 넘어갑니다 */ }
          }
        }
        for (const link of node.querySelectorAll('a[href^="http"]')) {
          try {
            const host = new URL(link.href).hostname.replace(/^www\./, '');
            if (domain && (host === domain || host.endsWith('.' + domain))) { link.style.cssText += ';' + style; marks.push(link); }
          } catch (error) { /* 주소가 아닌 링크 */ }
        }
        (marks.find(mark => mark.getBoundingClientRect().height) || marks[0])?.scrollIntoView({ block: 'center' });
      }, [mentioned ? BRAND_SOURCE : '', DOMAIN || '', BOX]);
      await page.waitForTimeout(1200);
      await page.screenshot({ path: job.file, type: 'jpeg', quality: 82 });
      console.log('SHOT ' + JSON.stringify({ file: job.file, mentioned, cited }));
    } catch (error) {
      skip('화면을 열지 못했습니다: ' + String(error.message || error).split('\n')[0].slice(0, 120));
    } finally {
      await context.close();
    }
  }
  await browser.close();
})();
