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
// 성과·운영계획 양식은 고객사가 써 온 지표 이름으로 보여 줍니다(자료의 이름은 그대로 두어 수치 고치기·칸 빼기가 어긋나지 않습니다).
const shownLabel = title => { const [head, ...rest] = String(title).split(' · '); return [(report.brief?.labels ?? {})[head] ?? head, ...rest].join(' · '); };
const dayText = iso => { const found = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? ''); return found ? `${Number(found[2])}월 ${Number(found[3])}일` : ''; };
// 편집본에서만 수치를 본문에서 바로 고칠 수 있게 표시합니다. 고객용 HTML 에는 아무 흔적도 남지 않습니다.
const num = (field, label, column, raw, shown) => !report.editing ? escape(shown)
  : `<span data-num data-field="${escape(field)}" data-label="${escape(label)}" data-column="${column}" data-raw="${escape(raw ?? '')}" data-shown="${escape(shown)}">${escape(shown)}</span>`;
const monthHeaders = [report.previousMonth + '월', report.month + '월'];
// ── 뺀 칸: 기획 매니저가 초안에서 ×로 뺀 칸은 자료가 없는 칸과 똑같이 처리해 자리가 자연스럽게 메워집니다.
const hiddenBoxes = new Set(report.hidden ?? []);
const gone = key => hiddenBoxes.has(key);
if (hiddenBoxes.size) {
  report.summary = report.summary.filter(([title]) => !gone('summary:' + title));
  report.aiMetrics = report.aiMetrics.filter(([title]) => !gone('metric:' + title));
  if (gone('new-questions')) report.newQuestions = [];
  if (gone('comparison')) { report.channels = []; report.categories = []; }
  if (gone('type-rates')) report.typeRates = [];
  if (gone('competitors')) report.competitors = [];
  if (gone('soha-evidence')) report.sohaEvidence = [];
  if (gone('web-evidence')) report.webEvidence = [];
  if (gone('gsc')) report.search = null;
  if (gone('ga')) report.analytics = null;
  if (report.setup) {
    if (gone('planning')) report.setup.planning = [];
    if (gone('cited')) report.setup.cited = [];
  }
}
const boxTitle = title => report.editing ? ` data-box-title="${escape(title)}"` : '';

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
  const change = previous == null ? (report.setup ? '발행 전 기준' : '전월 비교 자료 없음') : isRank ? rankChange(previous, current) : percentageChange(previous, current);
  const arrow = trend === 'steady' ? '' : `<span class="trend-arrow ${trend}" aria-hidden="true"></span><span class="visually-hidden">${trend === 'up' ? '상승' : '하락'}</span>`;
  if (type === 'coverage') {
    return `<article class="card coverage-card" data-metric="${escape(title)}"><h3>${escape(shownLabel(title))}</h3>
      <div class="coverage-chart" style="--coverage:${current}%">
        <div class="coverage-ring" aria-hidden="true"></div><strong>${value}</strong>
      </div>
      ${notes}
      <div class="coverage-comparison">${report.setup && previous == null && !report.editing ? '' : `<small>전월 ${before}</small>`}<div class="delta ${trend}">${change}${arrow}</div></div>
    </article>`;
  }
  return `<article class="card" data-metric="${escape(title)}"><h3>${escape(shownLabel(title))}</h3><strong>${value}</strong><div class="delta ${trend}">${change}${arrow}</div>${editingBefore}${notes}</article>`;
}).join(''));
{ // 지표 카드가 네 장을 넘으면(그룹별 지표) 커버리지 카드를 그만큼 길게 잡아 빈칸 없이 채웁니다.
  const coverageCard = document.querySelector('#metrics .coverage-card');
  const others = report.aiMetrics.length - 1;
  if (coverageCard && others > 4) coverageCard.style.setProperty('--span', Math.ceil(others / 2));
}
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
// 닫기는 폼 제출이 아니라 직접 닫습니다(초안 화면의 미리보기 틀에서는 폼 제출이 막혀 있습니다). 바깥 어두운 곳을 눌러도 닫힙니다.
$('answer-close').addEventListener('click', () => answerDialog.close());
answerDialog.addEventListener('click', event => { if (event.target === answerDialog) answerDialog.close(); });
function showCapture(title, source, description) {
  put('answer-title', title);
  $('answer-image').src = source;
  $('answer-image').alt = description;
  answerDialog.showModal();
}
const competitorScale = Math.max(10, ...report.competitors.map(([, , current]) => Math.ceil(parseFloat(current) / 5) * 5));
const competitorBars = rows => rows.map(([name, previous, current], index) => `<div class="competitor ${index === 0 ? 'own' : ''}">
  <div class="chart-label"><span>${escape(name)}</span><span>${num('competitors', name, 1, parseFloat(previous), previous)} → ${num('competitors', name, 2, parseFloat(current), current)}</span></div>
  <div class="tracks" aria-hidden="true"><div class="track"><i style="width:${parseFloat(previous) / competitorScale * 100}%"></i></div><div class="track"><i style="width:${parseFloat(current) / competitorScale * 100}%"></i></div></div>
</div>`).join('');
// 경쟁 비교를 그룹으로 나눠 보는 고객사는 그룹마다 그래프를 하나씩 그립니다(첫 줄은 늘 우리 브랜드).
const competitorGroups = (report.competitorGroups ?? []).map(([name, members]) => [name, report.competitors.filter(([label]) => members.includes(label))]).filter(([, rows]) => rows.length);
const competitorCharts = competitorGroups.length
  ? `<div class="competitor-groups">${competitorGroups.map(([name, rows]) => `<section><h4>${escape(name)} <small>${rows.length}곳</small></h4><div class="chart-visible">${competitorBars(rows)}</div></section>`).join('')}</div>`
  : `<div class="chart-visible">${competitorBars(report.competitors)}</div>`;
render('competitors', `<h3>${escape(terms.competitorsTitle)}</h3>${competitorGroups.length && report.competitorNote ? `<p class="note">${escape(report.competitorNote)}</p>` : ''}<div class="legend">${$('legend').innerHTML}</div>${competitorCharts}`);
render('definitions', `<dl>${terms.definitions.filter(([name]) => name === 'GEO 출처 순위' || report.aiMetrics.some(([title]) => title === name || title.startsWith(name + ' · '))).map(([name, text]) => `<dt>${escape(shownLabel(name))}</dt><dd>${escape(text)}</dd>`).join('')}</dl>`);
put('comparison-note', terms.comparisonNote);
// ── 질문 유형을 따로 정한 고객사: 유형 × AI별 인용률과 언급률
if ((report.typeRates ?? []).length) {
  const one = value => Number(value).toFixed(1);
  const rateCell = (count, rate, before, answers) => rate === '' ? '<td>-</td>'
    : `<td class="${Number(count) ? '' : 'zero'}"><b>${one(rate)}%</b><small>${escape(count)}/${escape(answers)}건</small>${before === '' ? '' : `<small>${report.previousMonth}월 ${one(before)}%</small>`}</td>`;
  $('type-rates').hidden = false;
  $('type-rates').innerHTML = `<h3>질문 유형별 · AI별 인용률과 언급률</h3>
    <p class="note">인용률은 AI 답변 중 자사 웹사이트가 출처로 인용된 답변의 비율, 언급률은 답변 본문에 ${escape(terms.name)}이 언급된 답변의 비율입니다. 작은 글씨는 해당 답변 수/전체 답변 수입니다.</p>
    <div class="type-grid">${report.typeRates.map(([kind, questions, rows]) => `<section><h4>${escape(kind)}<small>질문 ${questions}개</small></h4>
      <table><thead><tr><th scope="col">AI</th><th scope="col">인용률</th><th scope="col">언급률</th></tr></thead><tbody>${rows.map(([channel, answers, cited, citeRate, citeBefore, mentioned, mentionRate, mentionBefore]) =>
        `<tr class="${channel === '전체' ? 'all' : ''}"><th scope="row">${escape(channel)}</th>${rateCell(cited, citeRate, citeBefore, answers)}${rateCell(mentioned, mentionRate, mentionBefore, answers)}</tr>`).join('')}</tbody></table></section>`).join('')}</div>`;
}
const webEvidence = (report.webEvidence ?? []).filter(item =>
  item.image && item.question && item.platform && item.observedOn && (item.mentioned || item.citedUrl)
);
const webSlides = webEvidence;
// 성과·운영계획 양식은 언제 측정·확인한 화면인지를 적습니다(Soha AI 접속 안내는 넣지 않습니다).
const measuredOn = dayText(report.brief?.measured?.[1]);
const sohaShown = (report.sohaEvidence ?? []).slice(0, 3);
const webDays = [...new Set(webSlides.map(item => dayText(item.observedOn)).filter(Boolean))];
const sohaNote = report.brief && measuredOn
  ? `${measuredOn} 측정에서 ${escape(terms.name)}${sohaShown.every(item => item.mentioned && item.citedUrl) ? '과 홈페이지가 함께 나온' : '이 언급되거나 홈페이지가 인용된'} 사례입니다.`
  : '더 많은 답변은 <a href="https://www.soha-ai.com/login" target="_blank" rel="noopener noreferrer">Soha AI</a>에서 확인할 수 있습니다.';
const webNote = report.brief && webDays.length
  ? `${webDays.join(', ')}에 별도로 확인한 사례입니다.${measuredOn ? ` ${measuredOn} 성과 집계에는 포함하지 않았습니다.` : ''}`
  : 'AI 서비스에서 직접 확인한 답변 중 일부를 캡처했습니다.';
const galleries = [
  ['Soha AI 노출 사례', sohaNote, report.sohaEvidence ?? [], 3, 'soha-evidence'],
  ['AI 웹 답변', webNote, webSlides, 10, 'web-evidence'],
];
render('ai-evidence', galleries.filter(([, , items]) => items.length).map(([heading, note, items, limit, key]) => {
  const slides = items.slice(0, limit);
  return `<section class="panel evidence-panel" aria-label="${heading}"${report.editing ? ` data-box="${key}"` : ''}>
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
put('plan-title', report.nextMonth + (report.setup ? '월 계획' : '월 개선 계획'));
// 발행 전 양식은 확인할 지표를 적지 않아도 됩니다(비우면 그 줄이 나오지 않습니다).
// 문구 칸의 번호(i)는 원래 순서를 그대로 씁니다. 뺀 계획만 건너뜁니다.
const planItems = report.plans.map((plan, i) => [plan, i]).filter(([[title]]) => !title || !gone('plan:' + title));
render('plans', planItems.map(([[title, content, measure], i]) => `<article${boxTitle(title)}><h3 data-prose="plan-${i}-0">${escape(title)}</h3><p data-prose="plan-${i}-1">${escape(content)}</p>${report.setup && !measure && !report.editing ? '' : `<small><b>확인할 지표</b><br><span data-prose="plan-${i}-2">${escape(measure)}</span></small>`}</article>`).join(''));
// 특이사항: 기획 매니저가 편집본에서 적었을 때만 고객용에 나옵니다.
if (report.remarks || report.editing) put('remarks', report.remarks ?? ''); else $('remarks-panel').remove();
put('publication-summary', `${report.month}월 발행 콘텐츠`);
put('upcoming-summary', `${report.nextMonth}월 발행 예정 콘텐츠`);
// 네이버는 그 유형을 발행하는 고객사에만 나옵니다.
const contentGroups = [['롱폼', 'long'], ['숏폼', 'short'], ['네이버', 'naver']].filter(([label, key]) => (key !== 'naver' || publishedPosts.naver?.length) && !gone('published:' + label));
render('content-lists', contentGroups.map(([label, key]) => {
  const posts = publishedPosts[key];
  return `<section class="publication-group"${boxTitle(label)}><h3>${label} ${posts.length}건</h3>
    <ul class="publication-rows">${posts.map(([title, url, rank, image]) => `<li>
      <a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(title)}</a>
      ${rank ? `<span class="rank-badge">${escape(rank)}</span>` : '<span></span>'}
      <span class="capture-cell">${image ? `<button type="button" data-capture="${escape(image)}" data-title="${escape(title)}" aria-haspopup="dialog">캡처 보기</button>` : ''}</span>
    </li>`).join('')}</ul></section>`;
}).join(''));
document.querySelectorAll('[data-capture]').forEach(button => button.addEventListener('click', () => {
  showCapture(button.dataset.title, embeddedImages[button.dataset.capture], button.dataset.description || '검색 노출 순위 캡처');
}));
// 익월 발행 예정: 유형마다 건수, 글 제목, 안내 문구. 기획 전인 유형은 건수와 안내 문구만 나옵니다.
// 편집본에서는 건수·글 목록(한 줄에 하나)·안내 문구를 모두 바로 고칠 수 있습니다.
const listed = ['롱폼', '숏폼', '네이버'];
const upcomingShown = upcomingPosts.filter(([, count, titles, note]) => count || titles.length || note);
render('upcoming-lists', upcomingShown.length ? `<div class="grid publication-grid">${upcomingShown.map(([label, count, titles, note]) => report.editing
  ? `<div class="upcoming-kind"><h3>${escape(label)} <span data-prose="up-count-${escape(label)}">${count || ''}</span>건</h3>
      ${listed.includes(label) ? `<div class="upcoming-titles" data-prose="up-titles-${escape(label)}">${escape(titles.join('\n'))}</div>` : ''}
      <p class="note" data-prose="up-note-${escape(label)}">${escape(note)}</p></div>`
  : `<div><h3>${escape(label)} ${count}건</h3>${titles.length ? `<ul>${titles.map(title => `<li>${escape(title)}</li>`).join('')}</ul>` : ''}${note ? `<p class="note">${escape(note)}</p>` : ''}</div>`
).join('')}</div>` : '<p class="note">추후 공유 예정</p>');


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
if (!contentGroups.some(([, key]) => publishedPosts[key]?.length)) $('published').remove();
if (!planItems.length && !upcomingPosts.length && !report.brief) { $('plan').remove(); document.querySelector('nav a[href="#plan"]')?.remove(); }

// ── 콘텐츠 발행 전(세팅 월) 양식: 작업 내역 · 기획/제작 현황 · 출발선 수치 ──
const setup = report.setup;
if (!setup) document.querySelectorAll('[data-setup]').forEach(node => node.remove());
else {
  document.querySelectorAll('[data-setup]').forEach(node => { node.hidden = false; });
  const drop = id => { $(id)?.remove(); document.querySelector(`nav a[href="#${id}"]`)?.remove(); };
  const started = /^(\d{4})-(\d{2})-(\d{2})$/.exec(setup.startDate ?? '');
  if (started && Number(started[1]) === report.year && Number(started[2]) === report.month)
    put('report-period', `${report.year}년 ${report.month}월 ${Number(started[3])}일(착수)–${lastDay}일`);
  const stateClass = text => /완료/.test(text) ? '' : /진행/.test(text) ? 'doing' : 'todo';
  const linkable = url => /^https?:\/\/[^\s"'<>]+$/.test(url ?? '');
  // 초안에서는 모든 카드를 줄 단위로 고칩니다. 고객용에는 제목과 내용이 있는 카드만 나옵니다.
  const cards = setup.work.map((card, index) => [card, index]).filter(([card]) => (report.editing || (card.title && card.items.length)) && !(card.title && gone('work:' + card.title)));
  render('work-list', cards.map(([card, i]) => report.editing
    ? `<article class="panel work"${boxTitle(card.title)}><div class="work-head"><h3 data-prose="sw-${i}-title">${escape(card.title)}</h3><span class="state ${stateClass(card.state)}" data-prose="sw-${i}-state">${escape(card.state)}</span></div>
        <p class="why" data-prose="sw-${i}-why">${escape(card.why)}</p>
        <div class="work-items" data-prose="sw-${i}-items">${escape(card.items.join('\n'))}</div>
        <div class="docs">참고 자료<div data-prose="sw-${i}-docs">${escape(card.docs.map(([label, url]) => url ? `${label} | ${url}` : label).join('\n'))}</div></div></article>`
    : `<article class="panel work"><div class="work-head"><h3>${escape(card.title)}</h3>${card.state ? `<span class="state ${stateClass(card.state)}">${escape(card.state)}</span>` : ''}</div>
        ${card.why ? `<p class="why">${escape(card.why)}</p>` : ''}
        <ul>${card.items.map(item => `<li>${escape(item)}</li>`).join('')}</ul>
        ${card.docs.some(([, url]) => linkable(url)) ? `<div class="docs">참고 자료 · ${card.docs.filter(([, url]) => linkable(url)).map(([label, url]) => `<a href="${escape(url)}" target="_blank" rel="noopener noreferrer">${escape(label || url)}</a>`).join(' · ')}</div>` : ''}</article>`
  ).join(''));
  if (!cards.length) drop('work');
  if (setup.planning.length) {
    put('planning-count', `기획 ${setup.planning.length}건`);
    render('planning', `<div class="table-wrap"><table class="planner"><thead><tr>${['유형', '제목', '진행 상황', '발행 예정'].map(item => `<th scope="col">${item}</th>`).join('')}</tr></thead><tbody>${setup.planning.map(([kind, title, status, due]) => `<tr><th scope="row"><span class="tag">${escape(kind)}</span></th><td>${escape(title)}</td><td>${escape(status)}</td><td>${escape(due)}</td></tr>`).join('')}</tbody></table></div>`);
  } else drop('contents');
  if ($('ai')) {
    document.querySelector('#ai .eyebrow').textContent = 'BASELINE';
    document.querySelector('#ai h2').textContent = 'AEO/GEO 출발선';
    $('metrics').classList.add('setup-metrics');
    $('new-questions').hidden = true;
    const shown = setup.cited.slice(0, 10);
    if (shown.length) render('cited', `<h3>현재 인용·언급되고 있는 질문 <span class="tag">${setup.cited.length}개</span></h3>
      <p class="note">콘텐츠 발행 전에도 이미 브랜드가 노출되고 있는 질문입니다.</p>
      <ul>${shown.map(question => `<li>${escape(question)}</li>`).join('')}${setup.cited.length > shown.length ? `<li>그 외 ${setup.cited.length - shown.length}개</li>` : ''}</ul>`);
    else $('cited').remove();
  }
  // 익월 글 목록은 위의 기획·제작 현황 표에 이미 있습니다.
  const upcomingPanel = document.querySelector('.upcoming-panel');
  if (upcomingPanel) upcomingPanel.hidden = true;
  if ($('plan') && !planItems.length && !report.remarks && !report.editing) drop('plan');
}

// ── 성과·운영계획 양식: 요약 → 성과 → 미진한 점 → 작업 → 다음 달 방향 → 목표 → 요청사항. 지표와 목록은 참고자료로 내려갑니다.
// 본문 글: 빈 줄이나 줄바꿈으로 문단을 나누고, ‘- ’로 시작하는 줄은 목록으로 묶습니다. 초안에서는 적은 그대로 보여 주고 고칩니다.
const text = (value, key) => {
  if (report.editing) return `<div class="brief-text" data-prose="${key}">${escape(value)}</div>`;
  const blocks = [];
  for (const line of String(value).split(/\n+/).map(item => item.trim()).filter(Boolean)) {
    const bullet = /^[-•·]\s+(.*)$/.exec(line);
    if (bullet && blocks.at(-1)?.list) blocks.at(-1).list.push(bullet[1]);
    else blocks.push(bullet ? { list: [bullet[1]] } : { line });
  }
  return `<div class="brief-text">${blocks.map(block => block.list
    ? `<ul>${block.list.map(item => `<li>${escape(item)}</li>`).join('')}</ul>` : `<p${/^확인할 지표\s*:/.test(block.line) ? ' class="measure"' : ''}>${escape(block.line)}</p>`).join('')}</div>`;
};
const brief = report.brief;
if (!brief) document.querySelectorAll('[data-brief]').forEach(node => node.remove());
else {
  const EYEBROW = { results: 'RESULTS', gaps: 'REVIEW', work: 'WORK', next: 'NEXT MONTH' };
  const sections = brief.sections.map(([key, title, items], order) => {
    // 초안에서는 장마다 빈 항목 하나를 더 보여 주어 바로 덧붙일 수 있게 합니다.
    const shown = items.map((item, i) => [item, i]).concat(report.editing ? [[['', ''], items.length]] : []);
    if (!shown.length) return '';
    return `<section id="b-${key}"><div class="section-head"><div><div class="eyebrow">${EYEBROW[key] ?? ''}</div><h2>${order + 1}. ${escape(title)}</h2></div></div>
      <div class="brief-list">${shown.map(([[head, body], i]) => `<article class="brief-item">${report.editing
        ? `<h3 data-prose="bf-${key}-${i}-t">${escape(head)}</h3>` : `<h3>${escape(head)}</h3>`}${text(body, `bf-${key}-${i}-b`)}</article>`).join('')}</div></section>`;
  });
  const goals = brief.goals.map((row, i) => [row, i]).concat(report.editing ? [[['', '', '', '', ''], brief.goals.length]] : []);
  // 지난달에 세운 목표가 없는 첫 달에는 목표·결과 열을 빼고 실적과 다음 달 목표만 보여 줍니다.
  const checked = report.editing || brief.goals.some(row => row[1] || row[3]);
  const columns = [[0, '지표'], ...(checked ? [[1, `${report.month}월 목표`]] : []), [2, `${report.month}월 실적`], ...(checked ? [[3, '결과']] : []), [4, `${report.nextMonth}월 목표`]];
  const state = value => /미달/.test(value) ? 'missed' : /달성/.test(value) ? 'met' : /근접/.test(value) ? 'near' : /신규/.test(value) ? 'new' : '';
  // 표 아래 각주: ‘근접’의 기준과 모자란 폭, ‘신규’의 뜻. 표에 그 말이 있을 때만 붙습니다.
  const firstNumber = value => { const found = /\d[\d,]*(?:\.\d+)?/.exec(value ?? ''); return found ? Number(found[0].replace(/,/g, '')) : null; };
  const nearRows = brief.goals.filter(row => /근접/.test(row[3] ?? '') && /%/.test(row[1] ?? '') && firstNumber(row[1]) != null && firstNumber(row[2]) != null);
  const footnote = [
    brief.goals.some(row => /근접/.test(row[3] ?? '')) ? '‘근접’은 비율 목표의 95% 이상 100% 미만입니다.' : '',
    nearRows.length ? `이번 달 목표 대비 ${nearRows.map(row => `${shownLabel(row[0])}은 ${(firstNumber(row[1]) - firstNumber(row[2])).toFixed(1)}%p`).join(', ')} 부족했습니다.` : '',
    brief.goals.some(row => /근접/.test(row[3] ?? '')) ? '순위와 격차에는 ‘근접’을 쓰지 않습니다.' : '',
    brief.goals.some(row => /신규/.test(row[3] ?? '')) ? `‘신규’는 ${report.nextMonth}월부터 목표를 세운 항목입니다.` : '',
  ].filter(Boolean).join(' ');
  const cell = (value, i, column) => {
    const inner = report.editing ? `<span data-prose="goal-${i}-${column}">${escape(value)}</span>`
      : column === 3 && value ? `<span class="goal-state ${state(value)}">${escape(value)}</span>` : escape(value);
    return column === 0 ? `<th scope="row">${inner}</th>` : `<td data-label="${escape(columns.find(([key]) => key === column)[1])}">${inner}</td>`;
  };
  const number = brief.sections.length + 1;
  const goalTitle = checked && brief.goals.some(row => row[1] || row[3]) ? `${report.month}월 목표 점검과 ${report.nextMonth}월 목표` : `${report.nextMonth}월 목표`;
  const basis = report.editing ? `<p class="basis" data-prose="bf-goalsNote">${escape(brief.goalsNote ?? '')}</p>` : brief.goalsNote ? `<p class="basis">${escape(brief.goalsNote)}</p>` : '';
  const goalSection = goals.length ? `<section id="b-goals"><div class="section-head"><div><div class="eyebrow">TARGETS</div><h2>${number}. ${goalTitle}</h2></div></div>
    <article class="panel">${basis}<div class="table-wrap"><table class="goal-table"><thead><tr>${columns.map(([, label]) => `<th scope="col">${escape(label)}</th>`).join('')}</tr></thead>
    <tbody>${goals.map(([row, i]) => `<tr>${columns.map(([column]) => cell(row[column] ?? '', i, column)).join('')}</tr>`).join('')}</tbody></table></div>${footnote ? `<p class="note goalnote">${escape(footnote)}</p>` : ''}</article></section>` : '';
  const requestSection = brief.requests || report.editing ? `<section id="b-requests"><div class="section-head"><div><div class="eyebrow">REQUESTS</div><h2>${number + 1}. 확인·요청사항</h2></div></div>
    <article class="panel">${text(brief.requests, 'bf-requests')}</article></section>` : '';
  document.documentElement.classList.add('is-brief');
  document.head.append(Object.assign(document.createElement('style'), { textContent: '@page{size:A4 portrait;margin:12mm 11mm}' }));
  render('brief', `${brief.summary || report.editing ? `<section class="panel brief-summary" id="b-summary"><h2>요약</h2>${text(brief.summary, 'bf-summary')}</section>` : ''}
    ${sections.join('')}${goalSection}${requestSection}`);
  $('brief').hidden = false;
  // 특이사항은 ‘주요 작업’ 장 끝에, 발행 예정 글은 ‘운영 방향’ 장 끝에 붙입니다.
  const remarksPanel = $('remarks-panel'), upcomingPanel = document.querySelector('.upcoming-panel');
  if (remarksPanel && $('b-work')) { remarksPanel.classList.add('brief-extra'); $('b-work').append(remarksPanel); }
  if (upcomingPanel && $('b-next') && upcomingShown.length && !gone('upcoming')) { upcomingPanel.classList.add('brief-extra'); $('b-next').append(upcomingPanel); }
  $('plan')?.remove();
  $('readout')?.remove();
}

// ── 뺀 칸 마무리: 자료와 상관없는 칸을 지우고, 칸이 하나도 남지 않은 영역은 제목·목차까지 뺍니다.
for (const [key, node] of [['definitions', document.querySelector('.metric-guide')], ['published', $('published')],
  ['upcoming', document.querySelector('.upcoming-panel')], ['notice', document.querySelector('.notice')]]) {
  if (gone(key) && node) node.remove();
}
for (const section of document.querySelectorAll('main > section[id]')) {
  if ([...section.querySelectorAll('.panel, .card, article')].some(node => !node.closest('[hidden]'))) continue;
  document.querySelector(`nav a[href="#${section.id}"]`)?.remove();
  section.remove();
}
// 성과·운영계획 양식의 마무리: 남은 지표 영역을 참고자료로 내리고 목차를 새로 씁니다.
if (brief) {
  // 지표·캡처·검색·발행 목록은 참고자료로 접어 둡니다. 초안과 인쇄에서는 펼칩니다.
  const kept = ['ai', 'traffic', 'published'].map($).filter(Boolean);
  if (kept.length) {
    const appendix = document.createElement('details');
    appendix.id = 'appendix';
    appendix.open = Boolean(report.editing);
    appendix.innerHTML = '<summary>참고자료 <small>세부 지표, AI 답변 캡처, 검색 성과, 발행 콘텐츠 목록</small></summary><div></div>';
    $('brief').after(appendix);
    appendix.lastElementChild.append(...kept);
    addEventListener('beforeprint', () => { appendix.open = true; });
    // 보충 자료: 본문의 근거가 되는 긴 목록을 접어 둡니다. 새로 노출된 질문 아래에 붙습니다.
    const notes = (brief.notes ?? []).map((item, i) => [item, i]).concat(report.editing ? [[['', ''], (brief.notes ?? []).length]] : []);
    const noteHtml = notes.map(([[head, body], i]) => report.editing
      ? `<article class="panel supp missing"><h3 data-prose="bf-notes-${i}-t">${escape(head)}</h3>${text(body, `bf-notes-${i}-b`)}</article>`
      : `<details class="panel supp missing"><summary>${escape(head)}</summary>${text(body, '')}</details>`).join('');
    if (noteHtml && $('new-questions')) $('new-questions').insertAdjacentHTML('afterend', noteHtml);
    // 병원별 비교표: 언급 답변, 언급률, 홈페이지 인용 답변, 언급 채널 수
    const brands = brief.brands;
    const panel = document.querySelector('.competitor-panel');
    if (brands?.rows.length && panel && !panel.hidden && !gone('brand-table')) {
      const [before, after] = (brief.measured ?? []).map(dayText);
      const move = (old, now, unit = '') => now === '' ? '—' : old === '' ? `${now}${unit}` : `${old} → ${now}${unit}`;
      const rows = brands.rows.map(([name, kind, said0, said, rate, cited0, cited, channels]) =>
        [name, kind, move(said0, said), rate === '' ? '—' : Number(rate).toFixed(1) + '%', move(cited0, cited), channels === '' ? '—' : channels + '개']);
      const many = terms.name === '병원명' ? '병원' : '브랜드';
      panel.insertAdjacentHTML('afterend', `<article id="brand-table" class="panel supp"><h3>${escape(brands.title)}</h3>
        <p class="note">${before && after ? `${before} → ${after} 측정. ` : ''}${escape(terms.name)} 언급과 홈페이지 인용은 해당하는 답변 수(건)입니다.${after ? ` 언급률과 언급 채널 수는 ${after} 기준입니다.` : ''}</p>
        ${table([many, '구분', '언급 응답', '언급률', '홈페이지 인용 응답', '언급 채널'], rows)}
        <p class="note">순위는 한 답변에서 각 ${many}이 처음 언급된 순서가 아니라, ${many}별 언급 응답 수로 비교합니다.</p></article>`);
      $('brand-table').querySelectorAll('tbody tr').forEach((row, i) => { if (brands.rows[i][1] === '자사') row.classList.add('own'); });
    }
    // 네이버 블로그 전체 통계: 기획 매니저가 초안에서 넣은 캡처와 요약
    const naverImages = (brief.naver?.images ?? []).filter(name => embeddedImages[name]);
    if ((naverImages.length || brief.naver?.summary) && $('published') && !gone('naver-stats')) {
      const shots = `<div>${naverImages.map((name, i) => `<button class="big-naver" type="button" aria-label="통계 캡처 ${i + 1} 확대" data-src="${escape(name)}"><img alt="${report.month}월 네이버 블로그 통계 ${i + 1}" src="${escape(embeddedImages[name])}"></button>`).join('')}</div>`;
      $('published').insertAdjacentHTML('beforebegin', `<section id="naver-stats" class="panel supp"><h3>네이버 블로그 전체 통계</h3>
        <p class="note">${report.year}년 ${report.month}월 블로그 전체 이용 현황입니다. ${report.month}월에 새로 발행한 글만의 합계가 아닙니다.</p>
        ${brief.naver.summary ? `<details open class="ncharts"><summary>${escape(brief.naver.summary)}</summary>${naverImages.length ? shots : ''}</details>` : `<div class="ncharts">${shots}</div>`}</section>`);
      document.querySelectorAll('.big-naver').forEach(button => button.addEventListener('click', () => showCapture('네이버 블로그 전체 통계', embeddedImages[button.dataset.src], button.querySelector('img').alt)));
    }
    // 발행 목록 위 안내(순위 확인일 등). 인쇄본에는 화면에서만 되는 일을 한 줄 덧붙입니다.
    const listNote = brief.publishedNote ?? '';
    if ($('publication-summary') && (listNote || report.editing)) $('publication-summary').insertAdjacentHTML('afterend',
      `<p class="note listnote"><span${report.editing ? ' data-prose="bf-publishedNote"' : ''}>${escape(listNote)}</span>${report.editing ? '' : ' <span class="p-only">제목을 선택하면 글이 열립니다. 검색 순위 캡처는 HTML에서 볼 수 있습니다.</span>'}</p>`);
    // 캡처는 참고자료의 맨 끝에 둡니다. 접어 둔 보충 자료는 인쇄할 때만 펼칩니다.
    const evidence = $('ai-evidence');
    if (evidence && !evidence.hidden) appendix.lastElementChild.append(evidence);
    appendix.querySelectorAll('details').forEach(node => {
      let wasOpen = false;
      addEventListener('beforeprint', () => { wasOpen = node.open; node.open = true; });
      addEventListener('afterprint', () => { node.open = wasOpen; });
    });
  }
  const links = [['top', '요약'], ['b-results', '성과'], ['b-gaps', '보완점'], ['b-work', '주요 작업'], ['b-next', `${report.nextMonth}월 방향`], ['b-goals', `${report.nextMonth}월 목표`], ['appendix', '참고자료']];
  document.querySelector('header nav').innerHTML = links.filter(([id]) => id === 'top' || $(id)).map(([id, label]) => `<a href="#${id}">${escape(label)}</a>`).join('');
  document.querySelector('header nav').addEventListener('click', event => { if (event.target.getAttribute?.('href') === '#appendix') $('appendix').open = true; });
}
// 초안에서만: 칸마다 × 단추를 답니다. 누르면 그 칸이 고객용에서 빠집니다(왼쪽 ‘뺀 칸’에서 되살립니다).
if (report.editing) {
  const boxes = [];
  const add = (node, key, label) => { if (node && key && !node.closest('[hidden]')) boxes.push([node, key, label]); };
  const each = (selector, read) => document.querySelectorAll(selector).forEach(node => add(node, ...read(node)));
  each('#readout article', node => { const title = node.querySelector('strong').textContent; return ['summary:' + title, '요약 · ' + title]; });
  each('#metrics .card', node => ['metric:' + node.dataset.metric, node.querySelector('h3').textContent]);
  add(document.querySelector('.metric-guide'), 'definitions', '지표 설명');
  each('.evidence-panel', node => [node.dataset.box, node.getAttribute('aria-label')]);
  add($('new-questions'), 'new-questions', '이번 달 새로 노출된 질문');
  add($('comparison')?.closest('article'), 'comparison', '전월과 이번 달 비교');
  add($('type-rates'), 'type-rates', '질문 유형별 · AI별 인용률과 언급률');
  add($('competitors')?.closest('article'), 'competitors', terms.competitorsTitle);
  add($('cited'), 'cited', '현재 인용·언급되고 있는 질문');
  add($('brand-table'), 'brand-table', '병원별 비교표');
  add($('naver-stats'), 'naver-stats', '네이버 블로그 전체 통계');
  add($('gsc')?.closest('article'), 'gsc', '구글 검색 성과');
  add(document.querySelector('.ga-panel'), 'ga', '홈페이지 유입 분석');
  add(document.querySelector('#published .panel'), 'published', `${report.month}월 발행 콘텐츠`);
  each('.publication-group', node => ['published:' + node.dataset.boxTitle, '발행 콘텐츠 · ' + node.dataset.boxTitle]);
  each('#plans article', node => node.dataset.boxTitle ? ['plan:' + node.dataset.boxTitle, '계획 · ' + node.dataset.boxTitle] : ['', '']);
  add(document.querySelector('.upcoming-panel'), 'upcoming', `${report.nextMonth}월 발행 예정 콘텐츠`);
  add(document.querySelector('.notice'), 'notice', '이번 달 리포트 안내');
  each('#work-list .work', node => node.dataset.boxTitle ? ['work:' + node.dataset.boxTitle, '작업 내역 · ' + node.dataset.boxTitle] : ['', '']);
  add($('planning'), 'planning', '콘텐츠 기획·제작 현황');
  for (const [node, key, label] of boxes) {
    const button = Object.assign(document.createElement('button'), { type: 'button', className: 'box-x', textContent: '×', title: '이 칸 빼기' });
    button.setAttribute('aria-label', `${label} 칸 빼기`);
    button.addEventListener('click', event => { event.stopPropagation(); parent.postMessage({ kind: 'leadgen-hide', key, label }, '*'); });
    node.classList.add('box');
    node.append(button);
  }
}
