/* Dropi – the Higherd customer assistant (shared by job-export.com, higherd.de and hi-gherd.com).
   Same file on every site; only the markup each site renders differs (its tip and its own routes).

   Markup (rendered by the site, hidden until this script runs):
     <div class="dropi" data-dropi hidden>
       <div class="dropi__panel" id="dropi-panel" hidden> … routes on this site … other Higherd sites … </div>
       <div class="dropi__bubble" hidden><button data-dropi-open>tip</button><button data-dropi-quiet>×</button></div>
       <button class="dropi__btn" aria-controls="dropi-panel" aria-expanded="false"><img …></button>
     </div>

   Behaviour: Dropi appears once with a single entrance animation (none with reduced motion). After a
   pause or some scrolling it offers one page tip; the panel lists where to go on THIS site first and the
   other Higherd sites only as the fallback ("nicht dabei?"). Closing the tip keeps Dropi quiet for the
   session. Events go to window.dataLayer: dropi_tip_shown, dropi_open, dropi_route_click. */
(function () {
  'use strict';
  var root = document.querySelector('[data-dropi]');
  if (!root) return;
  var btn = root.querySelector('.dropi__btn');
  var panel = root.querySelector('.dropi__panel');
  var bubble = root.querySelector('.dropi__bubble');
  if (!btn || !panel) return;

  var page = root.getAttribute('data-page') || location.pathname;
  var delay = parseInt(root.getAttribute('data-tip-delay'), 10) || 6000;
  var store = (function () { try { sessionStorage.setItem('dropi:t', '1'); return sessionStorage; } catch (e) { return null; } })();
  function get(k) { return store ? store.getItem('dropi:' + k) : null; }
  function set(k) { if (store) store.setItem('dropi:' + k, '1'); }
  function track(name, extra) {
    var ev = { event: name, dropi_page: page };
    for (var k in extra || {}) ev[k] = extra[k];
    (window.dataLayer = window.dataLayer || []).push(ev);
  }

  // the route to the page we are on is not offered again
  var here = location.pathname.replace(/index\.html$/, '');
  Array.prototype.forEach.call(panel.querySelectorAll('.dropi__routes a'), function (a) {
    var p = a.pathname.replace(/index\.html$/, '');
    if (p === here && !a.hash) a.parentNode.hidden = true;
  });

  root.hidden = false;
  if (!get('seen')) { root.classList.add('dropi--in'); set('seen'); }

  function showTip() {
    if (!bubble || !panel.hidden || get('quiet') || get('tip:' + page)) return;
    bubble.hidden = false;
    set('tip:' + page);
    track('dropi_tip_shown');
  }
  function hideTip() { if (bubble) bubble.hidden = true; }

  function open() {
    hideTip();
    panel.hidden = false;
    btn.setAttribute('aria-expanded', 'true');
    root.classList.add('dropi--open');
    var links = panel.querySelectorAll('a'), first = null;
    for (var i = 0; i < links.length && !first; i++) if (!links[i].closest('[hidden]')) first = links[i];
    if (first) first.focus({ preventScroll: true });
    track('dropi_open');
  }
  function close(back) {
    if (panel.hidden) return;
    panel.hidden = true;
    btn.setAttribute('aria-expanded', 'false');
    root.classList.remove('dropi--open');
    if (back) btn.focus({ preventScroll: true });
  }

  btn.addEventListener('click', function () { panel.hidden ? open() : close(true); });
  root.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target.closest('[data-dropi-open],[data-dropi-close],[data-dropi-quiet],a') : null;
    if (!t) return;
    if (t.hasAttribute('data-dropi-open')) open();
    else if (t.hasAttribute('data-dropi-close')) close(true);
    else if (t.hasAttribute('data-dropi-quiet')) { hideTip(); set('quiet'); }
    else if (t.tagName === 'A') {
      track('dropi_route_click', { dropi_target: t.getAttribute('data-dropi-route') || t.href, dropi_external: t.target === '_blank' });
      if (t.target !== '_blank') close(false);
    }
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { close(true); hideTip(); } });
  document.addEventListener('click', function (e) { if (!root.contains(e.target)) close(false); });

  // out of the way while someone types in a form (on phones the keyboard would push Dropi over the field)
  document.addEventListener('focusin', function (e) {
    var f = e.target;
    root.classList.toggle('dropi--away', !root.contains(f) && /^(INPUT|TEXTAREA|SELECT)$/.test(f.tagName));
  });

  // the tip: after a pause or once a third of the page has been read, whichever comes first
  var timer = setTimeout(showTip, delay);
  function onScroll() {
    var h = document.documentElement.scrollHeight - innerHeight;
    if (h > 0 && scrollY / h > 0.33) { clearTimeout(timer); showTip(); removeEventListener('scroll', onScroll); }
  }
  addEventListener('scroll', onScroll, { passive: true });
})();
