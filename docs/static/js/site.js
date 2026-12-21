/* Job Export – navigation, funnel events, forms.
   Events go to window.dataLayer only. No analytics script is loaded here:
   tag manager / analytics are added after consent and approval. */
(function () {
  "use strict";
  var dl = (window.dataLayer = window.dataLayer || []);
  function track(event, label) {
    dl.push({ event: event, label: label || undefined, page: location.pathname, lang: document.documentElement.lang });
  }

  // mobile menu
  var btn = document.querySelector(".menu-btn");
  var nav = document.getElementById("site-nav");
  if (btn && nav) {
    btn.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && nav.classList.contains("is-open")) {
        nav.classList.remove("is-open");
        btn.setAttribute("aria-expanded", "false");
        btn.focus();
      }
    });
  }

  // click events (case_demo_open, apply_click, talent_preview_view, introduction_request)
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-track]");
    if (a) track(a.getAttribute("data-track"), a.getAttribute("data-track-label"));
  });

  // view events (job_detail_view, talent_preview_view)
  document.querySelectorAll("[data-view]").forEach(function (el) {
    track(el.getAttribute("data-view"), el.getAttribute("data-view-label"));
  });

  // carry an introduction reference into the employer form
  var ref = new URLSearchParams(location.search).get("ref");

  // forms: only post when an endpoint is configured; success only on a real 2xx
  document.querySelectorAll("form[data-form]").forEach(function (form) {
    var status = form.querySelector(".form__status");
    if (ref && /^[a-z0-9-]{2,40}$/i.test(ref)) {
      var h = document.createElement("input");
      h.type = "hidden"; h.name = "talent_ref"; h.value = ref;
      form.appendChild(h);
    }
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var fs = form.querySelector("fieldset");
      if (!form.action || (fs && fs.disabled)) return;
      if (!form.checkValidity()) { form.reportValidity(); return; }
      fs.disabled = true;
      status.className = "form__status";
      status.textContent = form.getAttribute("data-sending") || "…";
      fetch(form.action, { method: "POST", body: new FormData(form), headers: { Accept: "application/json" } })
        .then(function (r) {
          if (!r.ok) throw new Error(r.status);
          status.classList.add("is-ok");
          status.textContent = document.documentElement.lang.indexOf("de") === 0
            ? "Danke. Ihre Anfrage ist bei uns eingegangen." : "Thank you. We have received your request.";
          track(form.getAttribute("data-event"));
          form.reset();
        })
        .catch(function () {
          fs.disabled = false;
          status.textContent = document.documentElement.lang.indexOf("de") === 0
            ? "Senden hat nicht funktioniert. Bitte versuchen Sie es erneut." : "Sending failed. Please try again.";
        });
    });
  });
})();

/* Use-case gallery (R4 step-through): one example at a time with rail, Back and Next.
   Without JavaScript every example stays visible, one below the other. */
(function () {
  "use strict";
  Array.prototype.forEach.call(document.querySelectorAll("[data-gallery]"), function (g) {
    var tabs = g.querySelectorAll(".gallery__tab"), panels = g.querySelectorAll(".gallery__panel");
    if (!tabs.length) return;
    function show(i, focus) {
      Array.prototype.forEach.call(tabs, function (t, k) {
        t.setAttribute("aria-selected", k === i ? "true" : "false");
        t.tabIndex = k === i ? 0 : -1;
        panels[k].hidden = k !== i;
      });
      var p = panels[i];
      var prev = p.querySelector("[data-prev]"), next = p.querySelector("[data-next]");
      if (prev) prev.disabled = i === 0;
      if (next) next.disabled = i === panels.length - 1;
      if (focus) tabs[i].focus();
    }
    Array.prototype.forEach.call(tabs, function (t, k) {
      t.addEventListener("click", function () { show(k); });
      t.addEventListener("keydown", function (e) {
        if (e.key === "ArrowRight") { e.preventDefault(); show(Math.min(k + 1, tabs.length - 1), true); }
        if (e.key === "ArrowLeft") { e.preventDefault(); show(Math.max(k - 1, 0), true); }
      });
    });
    Array.prototype.forEach.call(panels, function (p, k) {
      var prev = p.querySelector("[data-prev]"), next = p.querySelector("[data-next]");
      if (prev) prev.addEventListener("click", function () { show(Math.max(k - 1, 0)); });
      if (next) next.addEventListener("click", function () { show(Math.min(k + 1, panels.length - 1)); });
    });
    g.classList.add("is-live");
    show(0);
  });
})();

/* Higherd sites menu: close on Escape and on a click outside (it opens without JavaScript) */
(function () {
  Array.prototype.forEach.call(document.querySelectorAll("details.hg-menu"), function (m) {
    document.addEventListener("click", function (e) { if (m.open && !m.contains(e.target)) m.open = false; });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && m.open) { m.open = false; m.querySelector("summary").focus(); } });
  });
})();
