(function () {
  var root = document.currentScript && document.currentScript.parentNode;
  if (!root || !('IntersectionObserver' in window)) return;
  root.classList.add('js');
  var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  function count(el) {
    var to = parseFloat(el.dataset.to), t0 = null;
    if (reduce || isNaN(to)) return;
    function f(t) { t0 = t0 || t; var p = Math.min((t - t0) / 1600, 1); el.textContent = Math.round(to * (1 - Math.pow(1 - p, 4))); if (p < 1) requestAnimationFrame(f); }
    el.textContent = '0'; requestAnimationFrame(f);
  }
  var io = new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (!e.isIntersecting) return;
      e.target.classList.add('in'); io.unobserve(e.target);
      e.target.querySelectorAll('.dp-count').forEach(count);
    });
  }, { threshold: 0.15, rootMargin: '0px 0px -8% 0px' });
  root.querySelectorAll('[data-r]').forEach(function (el) { io.observe(el); });

  var px = [].slice.call(root.querySelectorAll('[data-px]'));
  var bar = root.querySelector('.dp-progress');
  var tl = root.querySelector('.dp-tl-track');
  var ticking = false;
  function frame() {
    ticking = false;
    var vh = innerHeight, r = root.getBoundingClientRect();
    if (bar) bar.style.setProperty('--p', Math.min(Math.max(-r.top / (r.height - vh), 0), 1));
    if (!reduce) px.forEach(function (img) {
      var b = img.parentNode.getBoundingClientRect();
      if (b.bottom < 0 || b.top > vh) return;
      img.style.transform = 'translate3d(0,' + ((b.top + b.height / 2 - vh / 2) * -parseFloat(img.dataset.px)).toFixed(1) + 'px,0)';
    });
    if (tl) { var t = tl.getBoundingClientRect(); tl.style.setProperty('--tl', Math.min(Math.max((vh * 0.85 - t.top) / (vh * 0.6), 0), 1)); }
  }
  addEventListener('scroll', function () { if (!ticking) { ticking = true; requestAnimationFrame(frame); } }, { passive: true });
  addEventListener('resize', frame); frame();
})();
