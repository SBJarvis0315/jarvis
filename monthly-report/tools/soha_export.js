// 소하 '프롬프트 > 다운로드'와 같은 CSV(응답 텍스트·인용 출처 포함)를 분석 회차별로 내려받습니다. 읽기만 하고 아무것도 바꾸지 않습니다.
// 입력: 환경변수 SOHA_ID, SOHA_PW, SITE(사이트 ID), RUNS(JSON: {"2026-11-30": "회차 ID"}), OUT(저장할 폴더)
// 출력: 한 줄에 하나씩 "SAVED 날짜", 실패는 "STOP 사유". 계정 값은 출력하지 않습니다.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const BASE = 'https://www.soha-ai.com';

(async () => {
  const { SOHA_ID, SOHA_PW, SITE, OUT } = process.env;
  const runs = JSON.parse(process.env.RUNS || '{}');
  const browser = await chromium.launch();
  const stop = async reason => { console.log('STOP ' + reason); await browser.close(); };
  try {
    const context = await browser.newContext({ locale: 'ko-KR' });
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
    for (const [day, runId] of Object.entries(runs)) {
      const reply = await context.request.post(BASE + '/api/answer-engine-insights/prompts/export', {
        timeout: 120000,
        data: { siteId: SITE, runIds: [runId], search: '', mentionFilter: 'all', includeResponses: true, includeCitations: true },
      });
      if (!reply.ok()) return await stop(`${day} 답변 원문을 내려받지 못했습니다(${reply.status()}).`);
      fs.writeFileSync(path.join(OUT, `${day}.csv`), await reply.body());
      console.log('SAVED ' + day);
    }
    await browser.close();
  } catch (error) {
    await stop('답변 원문을 내려받는 중 화면이 멈췄습니다.');
  }
})();
