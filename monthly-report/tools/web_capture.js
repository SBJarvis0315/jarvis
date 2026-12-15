// AI 서비스(로그인 없이 열리는 공개 화면)에 질문을 직접 넣고, 실제 답변 화면을 그대로 찍습니다.
// 입력: 환경변수 BRAND, DOMAIN, JOBS(JSON: [{service, question, file}])
// 출력: 한 줄에 하나씩 "SHOT {json}" 또는 "SKIP {json}". 답변을 고치거나 꾸미지 않습니다.
//
// 배지는 캡처에 실제로 보이는 것만 붙입니다.
//  - 언급(mentioned): 브랜드명이 **답변 문장** 안에 있고, 그 자리가 캡처에 보일 때.
//    출처 칩·각주·출처 목록·링크 글자·사진 출처에 적힌 이름은 문장이 아니라 출처 표시라서 언급으로 세지 않습니다.
//  - 인용(cited): 출처의 실제 주소가 자사 도메인으로 확인되고, 그 출처 표시(링크나 출처 카드)가 캡처에 보일 때.
const SERVICES = {
  ChatGPT: { url: 'https://chatgpt.com/', input: '#prompt-textarea, div[contenteditable="true"], textarea',
             answer: '[data-message-author-role="assistant"]' },
  Gemini: { url: 'https://gemini.google.com/app', input: 'rich-textarea .ql-editor, div[contenteditable="true"]',
            answer: 'model-response, message-content' },
};
// 답변 문장이 아닌 자리(출처 표시와 버튼)
const NOT_ANSWER = 'source-inline-chip, sources-carousel-inline, source-footnote, sources-list, .caption, a[href], button, sup, [data-testid*="citation"]';
const GEMINI_CHIP = 'source-inline-chip button';
const GEMINI_CARD = '.cdk-overlay-pane inline-source-card a[href]';
const BOX = 'outline:3px solid #e11d2e;outline-offset:3px;border-radius:4px';
const INNER_BOX = 'outline:3px solid #e11d2e;outline-offset:-3px;border-radius:12px';

// 글자 사이 공백만 허용한 브랜드 패턴(‘비컴 성형외과’처럼 띄어 쓴 이름도 같은 이름으로 봅니다).
const brandSource = brand => [...(brand || '').replace(/\s+/g, '')].map(ch => ch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('\\s*');

// ── 아래 함수들은 페이지 안에서 실행됩니다 ──────────────────────────────────────────────────────────
// 답변 문장 속 브랜드명과 자사 사이트 링크에 빨간 테두리를 두르고, 처음 나오는 자리가 화면 가운데 오게 합니다.
// 답변 글자는 바꾸지 않고 테두리만 더합니다. 반환: {brand: 문장 속 브랜드명 수, link: 자사 링크 주소}
function mark(node, [source, domain, style, skip]) {
  const ours = href => {
    try { const host = new URL(href).hostname.replace(/^www\./, ''); return Boolean(domain) && (host === domain || host.endsWith('.' + domain)); }
    catch (error) { return false; }
  };
  const brands = [], links = [];
  if (source) {
    const brand = new RegExp(source);
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    const found = [];
    while (walker.nextNode()) {
      const text = walker.currentNode;
      if (text.parentElement && !text.parentElement.closest(skip) && brand.test(text.nodeValue)) found.push(text);
    }
    for (const text of found) {
      const match = brand.exec(text.nodeValue);
      const range = document.createRange();
      range.setStart(text, match.index);
      range.setEnd(text, match.index + match[0].length);
      const span = document.createElement('span');
      span.style.cssText = style;
      span.dataset.ownMark = 'brand';
      try { range.surroundContents(span); brands.push(span); } catch (error) { /* 감쌀 수 없는 자리는 넘어갑니다 */ }
    }
  }
  for (const link of node.querySelectorAll('a[href^="http"]')) {
    if (!ours(link.href)) continue;
    link.style.cssText += ';' + style;
    link.dataset.ownMark = 'link';
    links.push(link);
  }
  const visible = list => list.find(item => item.getBoundingClientRect().height) || list[0];
  (visible(brands) || visible(links))?.scrollIntoView({ block: 'center' });
  return { brand: brands.length, link: links.length ? links[0].href : '' };
}

// 테두리를 두른 자리가 지금 화면에 실제로 보이는지(다른 창에 가려지지 않았는지) 확인합니다.
function seen() {
  const shown = kind => [...document.querySelectorAll(`[data-own-mark="${kind}"]`)].some(item => {
    const box = item.getBoundingClientRect();
    if (!box.width || !box.height || box.top < 0 || box.bottom > innerHeight || box.left < 0 || box.right > innerWidth) return false;
    const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    return Boolean(top) && (item.contains(top) || top.contains(item));
  });
  return { brand: shown('brand'), link: shown('link'), card: shown('card') };
}

// 열려 있는 Gemini 출처 카드 중 자사 주소인 것. mark 가 있으면 그 카드에 테두리를 두릅니다.
function ownCard([domain, selector, style]) {
  for (const link of document.querySelectorAll(selector)) {
    try {
      const host = new URL(link.href).hostname.replace(/^www\./, '');
      if (!domain || !(host === domain || host.endsWith('.' + domain))) continue;
    } catch (error) { continue; }
    if (style) { link.style.cssText += ';display:block;' + style; link.dataset.ownMark = 'card'; }
    return link.href;
  }
  return '';
}
// ───────────────────────────────────────────────────────────────────────────────────────────────

// Gemini 의 출처 칩은 링크가 아니라 버튼입니다. 칩에 마우스를 올리면 뜨는 출처 카드의 주소로 자사 출처인지 확인합니다.
async function ownChip(page, answer, domain) {
  const chips = answer.locator(GEMINI_CHIP);
  const count = Math.min(await chips.count(), 30);
  for (let index = 0; index < count; index++) {
    try {
      await page.mouse.move(4, 4);
      await page.waitForFunction(selector => !document.querySelector(selector), GEMINI_CARD, { timeout: 2000 }).catch(() => {});
      const chip = chips.nth(index);
      await chip.evaluate(node => node.scrollIntoView({ block: 'center' }));
      await chip.hover({ timeout: 3000 });
      await page.waitForSelector(GEMINI_CARD, { timeout: 2500 });
      const url = await page.evaluate(ownCard, [domain, GEMINI_CARD, '']);
      if (url) return { index, url };
    } catch (error) { /* 카드가 뜨지 않는 칩은 넘어갑니다 */ }
  }
  await page.mouse.move(4, 4);
  return null;
}

// 자사 출처 칩과 그 출처 카드(사이트 이름·글 제목)가 함께 보이게 화면을 맞춥니다.
async function showChip(page, answer, index, domain) {
  const chip = answer.locator(GEMINI_CHIP).nth(index);
  await page.mouse.move(4, 4);
  await chip.evaluate(node => node.scrollIntoView({ block: 'center' }));
  await page.waitForTimeout(700);
  await chip.hover({ timeout: 3000 });
  await page.waitForSelector(GEMINI_CARD, { timeout: 3000 });
  await chip.evaluate((node, style) => { node.style.cssText += ';' + style; }, BOX);
  await page.evaluate(ownCard, [domain, GEMINI_CARD, INNER_BOX]);
  await page.waitForTimeout(600);
}

const stripFragment = url => String(url || '').split('#')[0];

async function main() {
  const { chromium } = require('playwright');
  const { BRAND, DOMAIN } = process.env;
  const BRAND_SOURCE = brandSource(BRAND);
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

      // 답변 문장 속 브랜드명·자사 링크를 찾고, 캡처에 실제로 보이는 것만 배지로 남깁니다.
      const found = await answer.evaluate(mark, [BRAND_SOURCE, DOMAIN || '', BOX, NOT_ANSWER]);
      let mentioned = false, cited = '';
      if (found.brand || found.link) {
        await page.waitForTimeout(1200);
        const shown = await page.evaluate(seen);
        mentioned = shown.brand;
        cited = shown.link ? stripFragment(found.link) : '';
      }
      if (!mentioned && !cited && job.service === 'Gemini' && DOMAIN) {
        // 문장에 브랜드가 없으면, 출처 칩 가운데 자사 주소로 확인되는 것이 있는지 봅니다.
        const chip = await ownChip(page, answer, DOMAIN);
        if (chip) {
          await showChip(page, answer, chip.index, DOMAIN).catch(() => {});
          if ((await page.evaluate(seen)).card) cited = stripFragment(chip.url);
        }
      }
      if (!mentioned && !cited) {
        skip(found.brand || found.link ? '브랜드가 나온 자리를 화면에 담지 못했습니다.'
          : '답변 문장에 브랜드 언급이 없고, 자사 사이트를 출처로 쓴 표시도 없습니다.');
        continue;
      }
      await page.screenshot({ path: job.file, type: 'jpeg', quality: 82 });
      console.log('SHOT ' + JSON.stringify({ file: job.file, mentioned, cited }));
    } catch (error) {
      skip('화면을 열지 못했습니다: ' + String(error.message || error).split('\n')[0].slice(0, 120));
    } finally {
      await context.close();
    }
  }
  await browser.close();
}

if (require.main === module) main();
module.exports = { mark, seen, ownCard, ownChip, showChip, brandSource, NOT_ANSWER, BOX, SERVICES };
