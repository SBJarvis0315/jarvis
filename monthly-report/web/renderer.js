const $ = (id) => document.getElementById(id);
const put = (id, value) => { $(id).textContent = value; };
const render = (id, html) => { $(id).innerHTML = html; };
const escape = (value) => String(value).replace(/[&<>"']/g, character => ({
  '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;',
})[character]);
const percent = value => value.toFixed(1) + '%';
const percentageChange = (previous, current) => {
  const change = Math.round((current - previous) * 10) / 10;
  if (!change) return '전월과 동일';
  const sign = change > 0 ? '+' : '−';
  return `전월 대비 ${sign}${Math.abs(change).toFixed(1)}%p`;
};
const rankChange = (previous, current) => {
  if (previous === current) return '전월과 동일';
  return `전월 대비 ${Math.abs(previous - current)}계단`;
};
const table = (headers, rows) => `<div class="table-wrap"><table><thead><tr>${headers.map(item => `<th scope="col">${escape(item)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr><th scope="row">${escape(row[0])}</th>${row.slice(1).map(value => `<td>${escape(value)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const terms = report.terms;
// 편집본에서만 수치를 본문에서 바로 고칠 수 있게 표시합니다. 고객용 HTML 에는 아무 흔적도 남지 않습니다.
const num = (field, label, column, raw, shown) => !report.editing ? escape(shown)
  : `<span data-num data-field="${escape(field)}" data-label="${escape(label)}" data-column="${column}" data-raw="${escape(raw ?? '')}" data-shown="${escape(shown)}">${escape(shown)}</span>`;
const monthHeaders = [report.previousMonth + '월', report.month + '월'];

put('report-client', report.client);
put('report-title', `${report.month}월 월간 리포트`);
const lastDay = new Date(report.year, report.month, 0).getDate();
put('report-period', `${report.year}년 ${report.month}월 1일–${lastDay}일`);
document.title = outputTitle;
render('readout', report.summary.map(([title, description, field]) => `<article><strong>${escape(title)}</strong><p data-prose="${escape(field ?? '')}">${escape(description)}</p></article>`).join(''));
render('metrics', report.aiMetrics.map(([title, previous, current, caption, type]) => {
  const isRank = type === 'rank';
  const value = num('metrics', title, 2, current, isRank ? current + '위' : percent(current));
  const before = num('metrics', title, 1, previous, previous == null ? '—' : isRank ? previous + '위' : percent(previous));
  const notes = caption.map((line, i) => `<small>${caption.length === 1 && i === 0 ? num('metrics', title, 3, line, line) : escape(line)}</small>`).join('');
  const editingBefore = report.editing ? `<small class="edit-only">전월 ${before}</small>` : '';
  // 표시값(소수 첫째 자리)으로 반올림했을 때 같으면 화살표도 붙이지 않습니다.
  const moved = previous == null ? 0 : isRank ? previous - current : Math.round((current - previous) * 10) / 10;
  const trend = !moved ? 'steady' : moved > 0 ? 'up' : 'down';
  const change = previous == null ? '전월 비교 자료 없음' : isRank ? rankChange(previous, current) : percentageChange(previous, current);
  const arrow = trend === 'steady' ? '' : `<span class="trend-arrow ${trend}" aria-hidden="true"></span><span class="visually-hidden">${trend === 'up' ? '상승' : '하락'}</span>`;
  if (type === 'coverage') {
    return `<article class="card coverage-card"><h3>${escape(title)}</h3>
      <div class="coverage-chart" style="--coverage:${current}%">
        <div class="coverage-ring" aria-hidden="true"></div><strong>${value}</strong>
      </div>
      ${notes}
      <div class="coverage-comparison"><small>전월 ${before}</small><div class="delta ${trend}">${change}${arrow}</div></div>
    </article>`;
  }
  return `<article class="card"><h3>${escape(title)}</h3><strong>${value}</strong><div class="delta ${trend}">${change}${arrow}</div>${editingBefore}${notes}</article>`;
}).join(''));
const newQuestionCount = report.newQuestions.reduce((total, [, questions]) => total + questions.length, 0);
render('new-questions', `<h3>이번 달 새로 노출된 질문 <strong>${newQuestionCount}개</strong></h3>
  <p class="note">${escape(terms.newQuestionsNote)}</p>
  <ul class="question-topics">${report.newQuestions.map(([topic, questions]) => `<li>${escape(topic)} <b>${questions.length}개</b></li>`).join('')}</ul>
  <div class="question-groups">${report.newQuestions.map(([topic, questions]) =>
    `<section><h4>${escape(topic)}</h4><ul>${questions.map(question => `<li>${escape(question)}</li>`).join('')}</ul></section>`
  ).join('')}</div>`);
render('legend', monthHeaders.map(month => `<span>${escape(month)}</span>`).join(''));
function draw(mode) {
  const chart = $('comparison');
  chart.classList.remove('chart-visible');
  render('comparison', report[mode].map(([name, previous, current]) => {
    const moved = previous == null ? 0 : Math.round((current - previous) * 10) / 10;
    const trend = !moved ? 'steady' : moved > 0 ? 'up' : 'down';
    const change = previous == null ? '—' : percentageChange(previous, current).replace('전월 대비 ', '');
    return `<div class="chart-row"><div class="chart-label"><span>${escape(name)}</span><span>${num(mode, name, 1, previous, previous == null ? "—" : percent(previous))} → ${num(mode, name, 2, current, percent(current))}</span><span class="row-change ${trend}">${change}</span></div><div class="tracks" aria-hidden="true"><div class="track"><i style="width:${previous ?? 0}%"></i></div><div class="track"><i style="width:${current}%"></i></div></div></div>`;
  }).join(''));
}
const intersection = new IntersectionObserver(entries => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    entry.target.classList.add('chart-visible');
    intersection.unobserve(entry.target);
  }
}, { threshold: 0.12 });
const startingMode = report.channels.length ? 'channels' : 'categories';
draw(startingMode);
intersection.observe($('comparison'));
const coverageCard = document.querySelector('.coverage-card');
if (coverageCard) intersection.observe(coverageCard);
document.querySelectorAll('[data-mode]').forEach(button => {
  button.hidden = !report[button.dataset.mode].length;
  button.setAttribute('aria-pressed', String(button.dataset.mode === startingMode));
  button.addEventListener('click', () => {
  document.querySelectorAll('[data-mode]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
  draw(button.dataset.mode);
  requestAnimationFrame(() => $('comparison').classList.add('chart-visible'));
  });
});
const answerDialog = $('answer-dialog');
function showCapture(title, source, description) {
  put('answer-title', title);
  $('answer-image').src = source;
  $('answer-image').alt = description;
  answerDialog.showModal();
}
const competitorScale = Math.max(10, ...report.competitors.map(([, , current]) => Math.ceil(parseFloat(current) / 5) * 5));
const competitorBars = report.competitors.map(([name, previous, current], index) => `<div class="competitor ${index === 0 ? 'own' : ''}">
  <div class="chart-label"><span>${escape(name)}</span><span>${num('competitors', name, 1, parseFloat(previous), previous)} → ${num('competitors', name, 2, parseFloat(current), current)}</span></div>
  <div class="tracks" aria-hidden="true"><div class="track"><i style="width:${parseFloat(previous) / competitorScale * 100}%"></i></div><div class="track"><i style="width:${parseFloat(current) / competitorScale * 100}%"></i></div></div>
</div>`).join('');
render('competitors', `<h3>${escape(terms.competitorsTitle)}</h3><div class="legend">${$('legend').innerHTML}</div><div class="chart-visible">${competitorBars}</div>`);
render('definitions', `<dl>${terms.definitions.filter(([name]) => report.aiMetrics.some(([title]) => title === name)).map(([name, text]) => `<dt>${escape(name)}</dt><dd>${escape(text)}</dd>`).join('')}</dl>`);
put('comparison-note', terms.comparisonNote);
const webEvidence = (report.webEvidence ?? []).filter(item =>
  item.image && item.question && item.platform && item.observedOn && (item.mentioned || item.citedUrl)
);
const webSlides = webEvidence;
const sohaNote = '더 많은 답변은 <a href="https://www.soha-ai.com/login" target="_blank" rel="noopener noreferrer">소하 AI</a>에서 확인할 수 있습니다.';
const webNote = 'AI 서비스에서 직접 확인한 답변 중 일부를 캡처했습니다.';
const galleries = [
  ['Soha 노출 사례', sohaNote, report.sohaEvidence ?? []],
  ['AI 웹 답변', webNote, webSlides],
];
render('ai-evidence', galleries.filter(([, , items]) => items.length).map(([heading, note, items]) => {
  const slides = items.slice(0, 3);
  return `<section class="panel evidence-panel" aria-label="${heading}">
    <div class="panel-head"><h3>${heading}</h3></div>
    <p class="note">${note}</p>
    <div class="evidence-track" aria-label="${heading} 캡처 목록">${slides.map((item, index) => {
      const badges = [item.mentioned && terms.mentionBadge, item.citedUrl && '자사 콘텐츠 인용'].filter(Boolean);
      return `<figure ${index ? 'hidden' : ''}>
        ${`<button class="evidence-image" type="button" data-capture="${escape(item.image)}" data-title="${escape(item.question)}" data-description="${escape(item.platform)} 답변 화면" aria-label="답변 캡처 확대">
          <img src="${escape(embeddedImages[item.image])}" alt="${escape(item.platform)} 답변 캡처">
        </button>`}
        <figcaption><span class="tag">${escape(item.platform)}</span>${item.observedOn ? ` <time datetime="${escape(item.observedOn)}">${escape(item.observedOn)}</time>` : ''}
          <p class="evidence-question">${escape(item.question)}</p>
          ${badges.map(badge => `<span class="tag">${escape(badge)}</span>`).join(' ')}
        </figcaption>
      </figure>`;
    }).join('')}</div>
    ${slides.length > 1 ? `<div class="evidence-navigation"><button type="button" data-slide="-1" aria-label="이전 캡처" disabled>‹</button><span aria-live="polite">1 / ${slides.length}</span><button type="button" data-slide="1" aria-label="다음 캡처">›</button></div>` : ''}
  </section>`;
}).join(''));
document.querySelectorAll('.evidence-panel').forEach(panel => {
  const track = panel.querySelector('.evidence-track');
  const navigation = panel.querySelector('.evidence-navigation');
  if (!navigation) return;
  const previous = navigation.querySelector('[data-slide="-1"]');
  const next = navigation.querySelector('[data-slide="1"]');
  const counter = navigation.querySelector('span');
  const slides = [...track.children];
  let current = 0;
  for (const button of [previous, next]) {
    button.addEventListener('click', () => {
      current = Math.max(0, Math.min(slides.length - 1, current + Number(button.dataset.slide)));
      slides.forEach((slide, index) => { slide.hidden = index !== current; });
      previous.disabled = current === 0;
      next.disabled = current === slides.length - 1;
      counter.textContent = `${current + 1} / ${slides.length}`;
      if (button.disabled) (button === next ? previous : next).focus();
    });
  }
});
if (report.search) render('gsc', table(['지표', ...monthHeaders, '증감'], report.search.rows)
  + `<p class="source-note">${escape(report.search.note)}</p>`);

const analytics = report.analytics;
if (analytics) {
  const numeric = value => Number(String(value).replace(/[^0-9.]/g, ''));
  const countMax = Math.max(1, ...analytics.rows.filter(([, previous]) => !previous.includes('%')).flatMap(([, previous, current]) => [numeric(previous), numeric(current)]));
  const colors = ['#34567e', '#6583a6', '#8da6bc', '#a7b6c4', '#68847f', '#ac9a83', '#aaa0a9'];
  const summary = analytics.rows.map(([label, previous, current, change]) => {
    const max = previous.includes('%') ? 100 : countMax;
    return `<div class="ga-metric"><div class="ga-line"><b>${escape(label)}</b><span>${escape(previous)} → <b>${escape(current)}</b></span></div>
      <div class="tracks" aria-hidden="true"><div class="track"><i style="width:${numeric(previous) / max * 100}%"></i></div><div class="track"><i style="width:${numeric(current) / max * 100}%"></i></div></div>
      <div class="ga-change">${escape(change)}</div></div>`;
  }).join('');
  let boundary = 0;
  const stops = analytics.channels.map(([, , , share], i) => {
    const from = boundary;
    boundary = Math.min(100, boundary + numeric(share));
    return `${colors[i % colors.length]} ${from}% ${boundary}%`;
  });
  const labels = analytics.channels.map(([label, previous, current, share, change], i) =>
    `<li><span class="ga-dot" style="--dot:${colors[i % colors.length]}" aria-hidden="true"></span><div><b>${escape(label)}</b><small>${escape(previous)} → ${escape(current)}세션 / ${escape(change)}</small></div><strong>${escape(share)}</strong></li>`
  ).join('');
  const total = analytics.rows.find(([label]) => label === '세션')?.[2] ?? '';
  const body = `<div class="ga-tables">
    ${analytics.rows.length ? `<section class="ga-chart"><h4>주요 지표 전월 비교</h4><div class="legend">${$('legend').innerHTML}</div><div class="chart-visible">${summary}</div></section>` : ''}
    ${analytics.channels.length ? `<section class="ga-chart"><h4>${monthHeaders[1]} 유입 채널 비중</h4>
      <div class="ga-donut" style="--segments:${[...stops, `#e8ecf0 ${boundary}% 100%`].join(', ')}"><div><strong>${escape(total)}</strong><small>전체 세션</small></div></div>
      <ul class="ga-channels">${labels}</ul>
    </section>` : ''}
  </div>${analytics.note ? `<p class="source-note">${escape(analytics.note)}</p>` : ''}`;
  render('ga', `<article class="panel ga-panel"><h3>홈페이지 유입 분석 <span class="tag">GA4</span></h3>${body}</article>`);
}
put('plan-title', report.nextMonth + '월 개선 계획');
render('plans', report.plans.map(([title, content, measure], i) => `<article><h3 data-prose="plan-${i}-0">${escape(title)}</h3><p data-prose="plan-${i}-1">${escape(content)}</p><small><b>확인할 지표</b><br><span data-prose="plan-${i}-2">${escape(measure)}</span></small></article>`).join(''));
// 특이사항: 기획 매니저가 편집본에서 적었을 때만 고객용에 나옵니다.
if (report.remarks || report.editing) put('remarks', report.remarks ?? ''); else $('remarks-panel').remove();
put('publication-summary', `${report.month}월 발행 콘텐츠`);
put('upcoming-summary', `${report.nextMonth}월 발행 예정 콘텐츠`);
// 네이버는 그 유형을 발행하는 고객사에만 나옵니다.
const contentGroups = [['롱폼', 'long'], ['숏폼', 'short'], ['네이버', 'naver']].filter(([, key]) => key !== 'naver' || publishedPosts.naver?.length);
render('content-lists', contentGroups.map(([label, key]) => {
  const posts = publishedPosts[key];
  return `<section class="publication-group"><h3>${label} ${posts.length}건</h3>
    <ul class="publication-rows">${posts.map(([title, url, rank, image]) => `<li>
      <a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(title)}</a>
      <span class="rank-badge ${rank ? '' : 'unrecorded'}">${escape(rank || '순위 기록 없음')}</span>
      <span class="capture-cell">${image ? `<button type="button" data-capture="${escape(image)}" data-title="${escape(title)}" aria-haspopup="dialog">캡처 보기</button>` : ''}</span>
    </li>`).join('')}</ul></section>`;
}).join(''));
document.querySelectorAll('[data-capture]').forEach(button => button.addEventListener('click', () => {
  showCapture(button.dataset.title, embeddedImages[button.dataset.capture], button.dataset.description || '검색 노출 순위 캡처');
}));
// 익월 발행 예정: 유형마다 건수, 글 제목, 안내 문구. 기획 전인 유형은 건수와 안내 문구만 나옵니다.
// 편집본에서는 건수·글 목록(한 줄에 하나)·안내 문구를 모두 바로 고칠 수 있습니다.
const listed = ['롱폼', '숏폼', '네이버'];
const upcomingShown = report.editing ? upcomingPosts : upcomingPosts.filter(([, count, titles, note]) => count || titles.length || note);
render('upcoming-lists', upcomingShown.length ? `<div class="grid publication-grid">${upcomingShown.map(([label, count, titles, note]) => report.editing
  ? `<div class="upcoming-kind"><h3>${escape(label)} <span data-prose="up-count-${escape(label)}">${count || ''}</span>건</h3>
      ${listed.includes(label) ? `<div class="upcoming-titles" data-prose="up-titles-${escape(label)}">${escape(titles.join('\n'))}</div>` : ''}
      <p class="note" data-prose="up-note-${escape(label)}">${escape(note)}</p></div>`
  : `<div><h3>${escape(label)} ${count}건</h3>${titles.length ? `<ul>${titles.map(title => `<li>${escape(title)}</li>`).join('')}</ul>` : ''}${note ? `<p class="note">${escape(note)}</p>` : ''}</div>`
).join('')}</div>` : '<p class="note">추후 공유 예정</p>');
$('print').addEventListener('click', () => window.print());


if (!report.search) $('gsc').closest('article').remove();
if (!report.sohaEvidence.length && !webEvidence.length) $('ai-evidence').hidden = true;
// 한쪽만 측정하는 고객사는 제목도 그쪽에 맞춥니다.
if (report.search && !report.analytics) {
  document.querySelector('#traffic .eyebrow').textContent = 'SEARCH';
  document.querySelector('#traffic h2').textContent = '구글 검색';
} else if (!report.search && report.analytics) {
  document.querySelector('#traffic .eyebrow').textContent = 'TRAFFIC';
  document.querySelector('#traffic h2').textContent = '홈페이지 유입';
}
if (!report.search && !report.analytics) {
  $('traffic').remove();
  document.querySelector('nav a[href="#traffic"]')?.remove();
}
if (!report.aiMetrics.length && !report.newQuestions.length && !report.sohaEvidence.length && !report.webEvidence.length && !report.channels.length && !report.categories.length && !report.competitors.length) {
  $('ai').remove();
  document.querySelector('nav a[href="#ai"]')?.remove();
} else {
  if (!report.aiMetrics.length) { $('metrics').hidden = true; document.querySelector('.metric-guide').hidden = true; }
  if (!report.newQuestions.length) $('new-questions').hidden = true;
  if (!report.channels.length && !report.categories.length) $('comparison').closest('article').hidden = true;
  if (!report.competitors.length) $('competitors').closest('article').hidden = true;
}
if (!report.summary.length) { $('readout').remove(); document.querySelector('nav a[href="#top"]')?.remove(); }
if (!publishedPosts.long.length && !publishedPosts.short.length && !publishedPosts.naver?.length) $('published').remove();
if (!report.plans.length && !upcomingPosts.length) { $('plan').remove(); document.querySelector('nav a[href="#plan"]')?.remove(); }
