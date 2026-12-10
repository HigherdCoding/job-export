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

  // A page may let Dropi ask its question inline ([data-hero-ask], the Job Export home hero on phones).
  // While that is on screen the floating Dropi and its tip step aside: one Dropi talks at a time.
  // What the visitor sends there opens the chat here; nothing opens by itself.
  var ask = document.querySelector('[data-hero-ask]'), askOn = false, tipWaiting = false;
  var chat = panel.querySelector('.dropi__chat');
  function aside() { root.classList.toggle('dropi--aside', askOn && panel.hidden); }

  function showTip() {
    if (askOn) { tipWaiting = true; return; }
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
    aside();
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
    aside();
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

  if (ask && 'IntersectionObserver' in window) {
    var askText = ask.querySelector('[data-hero-ask-text]'), typedOnce = false;
    new IntersectionObserver(function (entries) {
      // a hidden block (desktop: display none) has no offsetParent and never counts as on screen
      askOn = entries[0].isIntersecting && ask.offsetParent !== null;
      aside();
      if (askOn) {
        hideTip();
        if (!typedOnce) { typedOnce = true; type(askText); }
      } else if (tipWaiting) { tipWaiting = false; showTip(); }
    }, { threshold: 0.25 }).observe(ask);
  }

  // Dropi's answer: the visitor's words as a chat line, and the first route whose keywords they used
  // moved to the top. The text stays in this page: it is not tracked and not sent anywhere.
  var routeList = panel.querySelector('.dropi__routes');
  var routeOrder = routeList ? Array.prototype.slice.call(routeList.children) : [];
  function answer(text) {
    var low = text.toLowerCase(), list = routeList, hit = null;
    routeOrder.forEach(function (li) { list.appendChild(li); });   // each answer starts from the usual order
    Array.prototype.forEach.call(list.querySelectorAll('a[data-keys]'), function (a) {
      a.classList.remove('is-match');
      if (hit || a.parentNode.hidden) return;
      if (a.getAttribute('data-keys').split('|').some(function (k) { return low.indexOf(k) > -1; })) hit = a;
    });
    if (hit) { hit.classList.add('is-match'); list.insertBefore(hit.parentNode, list.firstChild); }
    chat.querySelector('.dropi__me span').textContent = text;
    chat.querySelector('.dropi__reply').textContent = hit
      ? chat.getAttribute('data-reply-match').replace('{route}', hit.textContent)
      : chat.getAttribute('data-reply');
    chat.hidden = false;
    var tip = panel.querySelector('.dropi__text');
    if (tip) tip.hidden = true;
    return hit;
  }

  var askForm = ask && ask.querySelector('[data-hero-ask-form]');
  if (askForm && chat) {
    askForm.addEventListener('submit', function (e) {
      e.preventDefault();
      var input = askForm.querySelector('input'), text = input.value.trim();
      if (!text) { input.focus(); return; }
      var hit = answer(text);
      input.value = '';
      input.blur();
      root.classList.remove('dropi--away');
      open();
      track('dropi_ask_sent', { dropi_match: hit ? hit.getAttribute('data-dropi-route') : 'none' });
    });
  }

  // Dropi "writes" the question once. The untyped rest stays in place, invisible, so nothing moves.
  function type(el) {
    if (!el || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    var full = el.textContent, i = 0;
    var done = document.createElement('span'), caret = document.createElement('i'), rest = document.createElement('span');
    caret.className = 'hero-ask__caret';
    rest.className = 'hero-ask__rest';
    el.textContent = '';
    el.appendChild(done); el.appendChild(caret); el.appendChild(rest);
    function step() {
      done.textContent = full.slice(0, i);
      rest.textContent = full.slice(i);
      if (i++ < full.length) setTimeout(step, 42);
      else setTimeout(function () { el.textContent = full; }, 900);
    }
    rest.textContent = full;
    setTimeout(step, 500);
  }

  // the tip: after a pause or once a third of the page has been read, whichever comes first
  var timer = setTimeout(showTip, delay);
  function onScroll() {
    var h = document.documentElement.scrollHeight - innerHeight;
    if (h > 0 && scrollY / h > 0.33) { clearTimeout(timer); showTip(); removeEventListener('scroll', onScroll); }
  }
  addEventListener('scroll', onScroll, { passive: true });
})();
