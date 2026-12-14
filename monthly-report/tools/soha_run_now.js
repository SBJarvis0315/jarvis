// 소하 팀 계정으로 로그인해, 연결된 고객사 사이트마다 '지금 분석 실행'을 누릅니다.
// 계정 값은 환경변수로만 받고 출력하지 않습니다. 결과는 "RESULT {json}" 또는 "STOP 사유" 한 줄입니다.
//   TARGETS  눌러야 할 고객사 이름 목록(JSON 배열)
//   MONTH, DAY  오늘(한국 시간)
//   DRY=1    확인 창까지만 열고 '취소'합니다(실제 분석을 시작하지 않습니다)
const { chromium } = require('playwright');

const BASE = 'https://www.soha-ai.com';
const SETTINGS = BASE + '/dashboard/settings/sites';
const squash = text => String(text || '').replace(/\s+/g, '').toLowerCase();
const sameName = (a, b) => { a = squash(a); b = squash(b); return !!a && !!b && (a === b || a.includes(b) || b.includes(a)); };
// "12월 14일", "2026-12-14", "2026. 12. 14" → [월, 일]
const monthDay = text => {
  let m = /(\d{1,2})\s*월\s*(\d{1,2})\s*일/.exec(text);
  if (m) return [Number(m[1]), Number(m[2])];
  m = /\d{4}\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})/.exec(text);
  return m ? [Number(m[1]), Number(m[2])] : null;
};

(async () => {
  const { SOHA_ID, SOHA_PW } = process.env;
  const targets = JSON.parse(process.env.TARGETS || '[]');
  const today = [Number(process.env.MONTH), Number(process.env.DAY)];
  const dry = process.env.DRY === '1';
  const isToday = md => !!md && md[0] === today[0] && md[1] === today[1];
  const browser = await chromium.launch();
  const stop = async reason => { console.log('STOP ' + reason); await browser.close(); };
  try {
    const context = await browser.newContext({ locale: 'ko-KR', timezoneId: 'Asia/Seoul', viewport: { width: 1400, height: 1000 } });
    const page = await context.newPage();
    await page.goto(BASE + '/login', { waitUntil: 'networkidle' });
    await page.locator('input[type="email"]').first().fill(SOHA_ID);
    await page.locator('input[type="password"]').first().fill(SOHA_PW);
    await page.locator('button[type="submit"]').first().click();
    try {
      await page.waitForURL(/\/dashboard/, { timeout: 30000 });
    } catch (error) {
      // 왜 막혔는지 알 수 있게, 머문 주소와 화면의 안내 문구만 덧붙입니다(계정 값은 넣지 않습니다).
      const where = new URL(page.url()).pathname;
      const seen = (await page.locator('[role="alert"], [data-sonner-toast], form p, form [class*="error"], form [class*="destructive"]').allInnerTexts().catch(() => []))
        .flatMap(text => text.split('\n')).map(text => text.replace(/\s+/g, ' ').trim())
        .filter((text, i, all) => /실패|올바르지|인증|잠|차단|제한|오류/.test(text) && all.indexOf(text) === i).join(' / ').split(SOHA_ID).join('***').slice(0, 160);
      return await stop(`팀 계정으로 로그인하지 못했습니다(저장한 값이 다르거나 추가 인증이 필요합니다). 머문 화면: ${where}${seen ? ' · 화면 안내: ' + seen : ''}`);
    }

    const open = async () => {
      await page.goto(SETTINGS, { waitUntil: 'networkidle' }).catch(() => {});
      await page.locator('button:has-text("지금 분석 실행")').first().waitFor({ timeout: 20000 }).catch(() => {});
      await page.waitForTimeout(1500);
    };
    const switcher = () => page.locator('[data-sidebar="header"] button, [data-slot="sidebar-header"] button').first();
    const menu = async () => {
      const box = page.locator('[role="menu"]').first();
      if (!(await box.isVisible().catch(() => false))) {
        await box.waitFor({ state: 'detached', timeout: 3000 }).catch(() => {});
        await switcher().click();
        await box.waitFor({ state: 'visible', timeout: 8000 });
      }
      return page.locator('[role="menu"] [role="menuitem"]:has(img)');
    };
    const readSites = async () => (await (await menu()).evaluateAll(nodes => nodes.map(node => {
      const lines = [...node.querySelectorAll('div')].filter(part => !part.children.length).map(part => part.textContent.trim()).filter(Boolean);
      return { name: lines[0] || '', domain: lines[1] || '' };
    }))).filter(site => site.name);

    await open();
    const sites = await readSites();
    await page.keyboard.press('Escape');
    await page.locator('[role="menu"]').first().waitFor({ state: 'detached', timeout: 5000 }).catch(() => {});
    if (!sites.length) return await stop('팀 계정에 연결된 사이트 목록을 읽지 못했습니다(화면 구성이 달라졌을 수 있습니다).');

    const results = [];
    const used = new Set();
    for (const target of targets) {
      const found = sites.filter(site => sameName(site.name, target));
      if (found.length !== 1) {
        results.push({ client: target, result: '보류', detail: found.length ? '이름이 비슷한 사이트가 여러 개입니다.' : '팀 계정에 이 고객사 사이트가 연결되어 있지 않습니다.' });
        continue;
      }
      const site = found[0];
      used.add(site.name);
      const row = { client: target, site: site.name, domain: site.domain };
      results.push(row);
      try {
        // 1) 이 고객사 사이트로 전환
        const key = site.domain || site.name;
        if (!(await switcher().innerText().catch(() => '')).includes(key)) {
          const items = await menu();
          await items.filter({ hasText: key }).first().click();
          await page.waitForTimeout(2500);
          await open();
        }
        const current = await switcher().innerText().catch(() => '');
        const button = page.locator('button:has-text("지금 분석 실행")').first();
        const card = await button.evaluate(node => {
          let box = node;
          for (let i = 0; i < 6 && box.parentElement; i++) box = box.parentElement;
          return box.innerText;
        }).catch(() => '');
        const mine = text => (site.domain && text.includes(site.domain)) || squash(text).includes(squash(site.name));
        if (!mine(current) || !mine(card)) { Object.assign(row, { result: '확인 필요', detail: '사이트 설정 화면이 이 고객사 것이 아닙니다(전환 실패).' }); continue; }

        // 2) 누르지 않는 조건
        const body = await page.locator('main, body').first().innerText();
        const running = /분석\s*중\s*(\d+)\s*%/.exec(body);
        if (running) { Object.assign(row, { result: '이미 분석 중', detail: running[1] + '%' }); continue; }
        const last = /마지막 분석\s*:?\s*([^\n]+)/.exec(body);
        row.last = last ? last[1].trim() : '';
        if (isToday(monthDay(row.last))) { row.result = '당일 분석 완료'; continue; }
        if (!(await button.isEnabled())) { Object.assign(row, { result: '확인 필요', detail: '버튼이 꺼져 있습니다(오늘 분석 기록은 없습니다).' }); continue; }

        // 3) 누르고 확인 창 읽기
        await button.click();
        const dialog = page.locator('[role="alertdialog"], [role="dialog"]').first();
        await dialog.waitFor({ timeout: 8000 });
        const text = (await dialog.innerText()).replace(/\s+/g, ' ').trim();
        row.dialog = text.slice(0, 200);
        const next = /다음 자동 실행\s*:?\s*(.{0,30})/.exec(text);
        const cancel = () => dialog.getByRole('button', { name: /취소|닫기/ }).first().click();
        if (next && (isToday(monthDay(next[1])) || /오늘/.test(next[1]))) { await cancel(); row.result = '당일 자동 실행 예정'; continue; }
        if (next && !monthDay(next[1])) { await cancel(); Object.assign(row, { result: '확인 필요', detail: '다음 자동 실행 날짜를 읽지 못해 누르지 않았습니다.' }); continue; }
        if (dry) { await cancel(); Object.assign(row, { result: '시험', detail: '누를 수 있는 상태입니다(취소했습니다).' }); continue; }
        await dialog.getByRole('button', { name: /^\s*(실행|분석 실행|지금 실행|확인)\s*$/ }).first().click();

        // 4) 진행률이 0%보다 커질 때까지 최대 60초 (100%까지 기다리지 않습니다)
        let percent = null;
        for (let i = 0; i < 30; i++) {
          await page.waitForTimeout(2000);
          const now = /분석\s*중\s*(\d+)\s*%/.exec(await page.locator('main, body').first().innerText().catch(() => ''));
          if (now) { percent = Number(now[1]); if (percent > 0) break; }
        }
        if (percent > 0) Object.assign(row, { result: '분석 시작 확인', detail: percent + '%' });
        else Object.assign(row, { result: '확인 필요', detail: percent === 0 ? '실행을 눌렀지만 60초 동안 0%입니다.' : '실행을 눌렀지만 진행 표시를 보지 못했습니다.' });
      } catch (error) {
        Object.assign(row, { result: '실패', detail: String(error.message || error).split('\n')[0].slice(0, 160) });
        await page.keyboard.press('Escape').catch(() => {});
      }
    }
    const others = sites.filter(site => !used.has(site.name)).map(site => site.name);
    console.log('RESULT ' + JSON.stringify({ results, others }));
    await browser.close();
  } catch (error) {
    await stop('소하 화면 구성이 달라졌습니다: ' + String(error.message || error).split('\n')[0].slice(0, 160));
  }
})();
