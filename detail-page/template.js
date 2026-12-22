(function () {
  var root = document.currentScript && document.currentScript.parentNode;
  if (!root || !('IntersectionObserver' in window)) return;
  root.classList.add('js');
  var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  function count(el) {
    var to = parseFloat(el.dataset.to), t0 = null, dec = ((el.dataset.to || '').split('.')[1] || '').length;
    if (reduce || isNaN(to)) return;
    function f(t) { t0 = t0 || t; var p = Math.min((t - t0) / 1800, 1); el.textContent = (to * (1 - Math.pow(1 - p, 4))).toFixed(dec); if (p < 1) requestAnimationFrame(f); }
    if (!/^\d+(\.\d+)?$/.test(el.dataset.to)) return;
    el.textContent = (0).toFixed(dec); requestAnimationFrame(f);
  }
  var io = new IntersectionObserver(function (es) {
    es.forEach(function (e) {
      if (!e.isIntersecting) return;
      e.target.classList.add('dp-in'); io.unobserve(e.target);
      e.target.querySelectorAll('.dp-count').forEach(count);
    });
  }, { threshold: 0.12, rootMargin: '0px 0px -6% 0px' });
  root.querySelectorAll('[data-r]').forEach(function (el) { io.observe(el); });
  var hero = root.querySelector('.dp-hero');
  if (hero) requestAnimationFrame(function () { hero.classList.add('dp-in-view'); });
})();
