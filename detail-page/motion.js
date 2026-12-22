/* 상세페이지 모션 시범판. render.py 가 vendor 라이브러리를 window.__dpMotion 에 넣은 뒤 이 파일을 붙인다.
   - 사용자가 '동작 줄이기'를 켰으면 아무것도 하지 않는다(기본 페이드만 남음).
   - 워드프레스 테마가 이미 부드러운 스크롤(Lenis)을 돌리면 우리 것은 켜지 않는다. */
(function () {
  var root = document.getElementById('dp'), L = window.__dpMotion;
  if (!root || !L || !window.matchMedia) return;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var gsap = L.gsap, ST = L.ScrollTrigger;
  gsap.registerPlugin(ST);
  root.classList.add('dp-motion');
  var $ = function (s, c) { return Array.prototype.slice.call((c || root).querySelectorAll(s)); };
  var desktop = matchMedia('(min-width:1025px)').matches;
  var EASE = 'expo.out', taken = [];

  function splitLines(el) {
    if (!el) return [];
    if (!el.dataset.split) {
      el.dataset.split = '1';
      el.innerHTML = el.innerHTML.split(/<br\s*\/?>/i)
        .map(function (p) { return '<span class="dp-ln"><span>' + p + '</span></span>'; }).join('');
    }
    return $('.dp-ln>span', el);
  }
  function bar(cls) {
    var b = document.createElement('div'); b.className = 'dp-prog ' + (cls || ''); b.innerHTML = '<span></span>'; return b;
  }

  /* 1. 히어로: 사진이 천천히 가라앉고, 제목은 줄마다 아래에서 올라온다 */
  var hero = root.querySelector('.dp-hero');
  if (hero) {
    var bgImg = hero.querySelector('.dp-hero-bg img'), title = hero.querySelector('.dp-hero-title');
    var rest = $('[data-r]', hero).filter(function (x) { return x !== title; });
    taken = taken.concat($('[data-r]', hero));
    gsap.set(title, { '--o': 1, '--ty': '0px' });
    var tl = gsap.timeline({ delay: 0.1 });
    if (bgImg) tl.fromTo(bgImg, { '--hs': 1.2 }, { '--hs': 1.04, duration: 2.6, ease: EASE }, 0);
    tl.fromTo(splitLines(title), { '--ly': '110%' }, { '--ly': '0%', duration: 1.5, ease: EASE, stagger: 0.13 }, 0.35)
      .fromTo(rest, { '--o': 0, '--ty': '26px' }, { '--o': 1, '--ty': '0px', duration: 1.3, ease: EASE, stagger: 0.09 }, 0.25);
    if (bgImg) gsap.to(bgImg, { '--hy': '16%', ease: 'none', scrollTrigger: { trigger: hero, start: 'top top', end: 'bottom top', scrub: true } });
    var inner = hero.querySelector('.dp-hero-in');
    if (inner) gsap.to(inner, { '--fo': 0.15, '--fy': '-60px', ease: 'none', scrollTrigger: { trigger: hero, start: 'top top', end: 'bottom top', scrub: true } });
  }

  /* 2. 섹션 제목: 줄 단위 마스크로 올라오기 */
  $('.dp-head .dp-title, .dp-motto, .dp-outro h2').forEach(function (el) {
    if (el.closest('.dp-hero')) return;
    gsap.fromTo(splitLines(el), { '--ly': '110%' }, {
      '--ly': '0%', duration: 1.4, ease: EASE, stagger: 0.1,
      scrollTrigger: { trigger: el, start: 'top 90%', once: true }
    });
  });

  /* 3. 실사진: 들어올 때 가장자리가 열리고, 지나가는 동안 살짝 깊이감 */
  $('figure img').forEach(function (img) {
    if (!/real-/.test(img.getAttribute('src') || '') || img.closest('.dp-hero')) return;
    var fig = img.closest('figure'); fig.classList.add('dp-pz');
    gsap.fromTo(img, { '--ps': 1.18, '--py': '-6%' }, {
      '--ps': 1.05, '--py': '6%', ease: 'none',
      scrollTrigger: { trigger: fig, start: 'top bottom', end: 'bottom top', scrub: true }
    });
    gsap.fromTo(fig, { '--ci': '9%' }, { '--ci': '0%', duration: 1.6, ease: EASE, scrollTrigger: { trigger: fig, start: 'top 90%', once: true } });
  });

  /* 4. 큰 배경 글자: 스크롤 방향으로 흘러가기 */
  $('.dp-watermark').forEach(function (w) {
    gsap.fromTo(w, { '--wx': '8%' }, { '--wx': '-12%', ease: 'none', scrollTrigger: { trigger: w.parentNode, start: 'top bottom', end: 'bottom top', scrub: true } });
  });

  /* 5. 4단계 그림: 데스크톱은 화면에 고정한 채 한 단계씩 켜고, 모바일은 손으로 넘기기 */
  $('.dp-process').forEach(function (sec) {
    var ol = sec.querySelector('.dp-steps4'), items = ol ? $(':scope > li', ol) : [];
    if (items.length < 3) return;
    taken = taken.concat(items);
    if (desktop) {
      var head = sec.querySelector('.dp-head'), box = document.createElement('div');
      box.className = 'dp-pinbox'; head.parentNode.insertBefore(box, head);
      box.appendChild(head); var p = bar(); box.appendChild(p); box.appendChild(ol);
      var fits = box.offsetHeight < window.innerHeight * 0.92;
      if (!fits) { p.remove(); items.forEach(function (li, i) { reveal(li, i); }); return; }
      items.forEach(function (li, i) { gsap.set(li, { '--o': i ? 0.2 : 1, '--ty': i ? '18px' : '0px' }); });
      items[0].classList.add('dp-on');
      var seq = gsap.timeline({
        scrollTrigger: {
          trigger: box, start: 'center center', end: '+=' + items.length * 42 + '%', pin: true, scrub: 0.7, anticipatePin: 1,
          onUpdate: function (s) {
            var k = Math.min(items.length - 1, Math.floor(s.progress * items.length + 0.15));
            items.forEach(function (li, i) { li.classList.toggle('dp-on', i <= k); });
          }
        }
      });
      seq.fromTo(p.firstChild, { '--p': 1 / items.length }, { '--p': 1, ease: 'none', duration: items.length - 1 }, 0);
      items.slice(1).forEach(function (li, i) { seq.to(li, { '--o': 1, '--ty': '0px', duration: 0.55, ease: 'power2.out' }, i + 0.2); });
    } else {
      slider(ol, items);
    }
  });

  /* 6. 병원 시스템 카드: 모바일에서 넘기기 */
  if (!desktop) $('.dp-sys').forEach(function (ul) { var it = $(':scope > li', ul); taken = taken.concat(it); slider(ul, it); });

  function slider(list, items) {
    var wrap = document.createElement('div'); wrap.className = 'swiper dp-sw';
    list.parentNode.insertBefore(wrap, list); wrap.appendChild(list);
    list.classList.add('swiper-wrapper'); items.forEach(function (li) { li.classList.add('swiper-slide'); gsap.set(li, { '--o': 1, '--ty': '0px' }); });
    var p = bar('dp-prog-sw'); wrap.parentNode.insertBefore(p, wrap.nextSibling);
    var n = items.length;
    p.firstChild.style.setProperty('--p', 1 / n);
    new L.Swiper(wrap, {
      slidesPerView: 1.15, spaceBetween: 14, speed: 650, grabCursor: true, watchSlidesProgress: true,
      breakpoints: { 560: { slidesPerView: 2.15, spaceBetween: 16 } },
      on: { progress: function (s, prog) { p.firstChild.style.setProperty('--p', 1 / n + (1 - 1 / n) * prog); } }
    });
    gsap.fromTo(wrap, { '--o': 0 }, { '--o': 1 });
  }

  /* 7. 타임라인: 스크롤에 맞춰 선이 그어진다 */
  $('.dp-tl').forEach(function (ol) {
    var line = document.createElement('span'); line.className = 'dp-tl-line'; line.setAttribute('aria-hidden', 'true');
    ol.insertBefore(line, ol.firstChild);
    gsap.fromTo(line, { '--p': 0 }, { '--p': 1, ease: 'none', scrollTrigger: { trigger: ol, start: 'top 80%', end: 'bottom 55%', scrub: 0.6 } });
  });

  /* 8. 나머지 블록: 부드럽게 떠오르기 (기존 data-r 대체) */
  function reveal(el, i) {
    var d = parseFloat(el.style.getPropertyValue('--d')) || i || 0;
    gsap.fromTo(el, { '--o': 0, '--ty': '34px' }, {
      '--o': 1, '--ty': '0px', duration: 1.25, ease: EASE, delay: Math.min(d, 6) * 0.09,
      scrollTrigger: { trigger: el, start: 'top 90%', once: true }
    });
  }
  $('[data-r]').forEach(function (el) { if (taken.indexOf(el) < 0) reveal(el, 0); });

  /* 9. 부드러운 스크롤: 테마가 이미 쓰고 있으면 건드리지 않는다 */
  function smooth() {
    var h = document.documentElement;
    if (!L.Lenis || h.classList.contains('lenis') || window.Lenis || window.lenis) return;
    var lenis = new L.Lenis({ lerp: 0.085, smoothWheel: true });
    lenis.on('scroll', ST.update);
    gsap.ticker.add(function (t) { lenis.raf(t * 1000); });
    gsap.ticker.lagSmoothing(0);
  }
  if (document.readyState === 'complete') smooth(); else window.addEventListener('load', smooth);
  window.addEventListener('load', function () { ST.refresh(); });
})();
