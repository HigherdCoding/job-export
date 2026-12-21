#!/usr/bin/env python3
"""Job Export static site generator.

Pre-renders every public page to docs/ so search engines get complete HTML.

  python build.py              build docs/ from site.json, content/ and data/
  python build.py --selftest   build tests/fixtures into a temp folder and check the SEO gates

Content (content/*.json) is authored copy and may contain simple inline HTML.
Records (data/jobs.json, data/talent.json) are escaped and pass publishing,
consent and privacy gates before any page is generated for them.
"""
import datetime as dt
import html
import json
import os
import re
import shutil
import sys
import tempfile
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

ROOT = os.path.dirname(os.path.abspath(__file__))
TODAY = dt.date.today()
WARNINGS = []

# Fields that must never appear in a candidate record that feeds public pages.
FORBIDDEN_TALENT_KEYS = {
    "name", "first_name", "last_name", "full_name", "email", "phone", "mobile",
    "address", "street", "birth_date", "date_of_birth", "age", "photo", "image",
    "cv", "cv_url", "linkedin", "linkedin_url", "nationality", "health",
    "medical", "religion", "id_number", "passport", "salary_expectation",
}


def esc(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def slugify(s):
    s = s.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


def parse_date(s):
    if not s:
        return None
    return dt.date.fromisoformat(str(s)[:10])


def with_utm(url, campaign):
    parts = urlsplit(url)
    q = dict(parse_qsl(parts.query))
    q.update({"utm_source": "job-export", "utm_medium": "referral", "utm_campaign": campaign})
    return urlunsplit(parts._replace(query=urlencode(q)))


# --------------------------------------------------------------------------
# Records: jobs and talent previews
# --------------------------------------------------------------------------

JOB_REQUIRED = ["job_id", "status", "locale", "title", "description_html", "sector",
                "employment_type", "location", "hiring_organization",
                "employer_authorization", "date_posted", "apply", "last_updated",
                "source_provenance", "owner"]


def job_state(job):
    """Return 'live', 'closed' or None (not public). Explains why in WARNINGS."""
    jid = job.get("job_id", "?")
    if job.get("status") not in ("published", "closed"):
        return None
    missing = [k for k in JOB_REQUIRED if not job.get(k)]
    if missing:
        WARNINGS.append(f"job {jid}: not built, missing {', '.join(missing)}")
        return None
    auth = job["employer_authorization"]
    if not (auth.get("authorized") and auth.get("authorized_by") and auth.get("authorized_at")):
        WARNINGS.append(f"job {jid}: not built, employer authorization not recorded")
        return None
    loc = job["location"]
    if job.get("work_model") != "remote" and not (loc.get("city") and loc.get("country")):
        WARNINGS.append(f"job {jid}: not built, city/country missing for on-site job")
        return None
    if job["status"] == "closed":
        return "closed"
    vt = parse_date(job.get("valid_through"))
    if vt and vt < TODAY:
        WARNINGS.append(f"job {jid}: valid_through {vt} has passed, treated as closed")
        return "closed"
    apply = job["apply"]
    if not (apply.get("url") or apply.get("email")):
        WARNINGS.append(f"job {jid}: not built, no working apply destination")
        return None
    return "live"


def job_slug(job):
    return f"{slugify(job.get('slug') or job['title'])}-{slugify(job['job_id'])}"


def talent_state(t):
    """Return (public_preview, indexable) for a talent record."""
    tid = t.get("talent_id", "?")
    bad = FORBIDDEN_TALENT_KEYS.intersection(k.lower() for k in t.keys())
    if bad:
        WARNINGS.append(f"talent {tid}: BLOCKED, record holds personal fields {sorted(bad)}")
        return False, False
    consent = t.get("consent", {})
    review = t.get("review", {})
    if consent.get("revoked") or not consent.get("preview_public"):
        return False, False
    if not (review.get("approved") and review.get("approved_by") and review.get("approved_at")):
        WARNINGS.append(f"talent {tid}: preview consent given but human review not approved")
        return False, False
    indexable = bool(consent.get("seo_index") and len(t.get("summary", "")) >= CFG["seo"]["min_talent_summary_chars"])
    return True, indexable


# --------------------------------------------------------------------------
# Page building blocks
# --------------------------------------------------------------------------

def link(l, cls="link"):
    if not l:
        return ""
    href = l["href"]
    attrs = ""
    if l.get("external"):
        attrs = ' target="_blank" rel="noopener"'
    if l.get("event"):
        attrs += f' data-track="{esc(l["event"])}"'
        if l.get("event_label"):
            attrs += f' data-track-label="{esc(l["event_label"])}"'
    arrow = " <span aria-hidden=\"true\">↗</span>" if l.get("external") else " <span aria-hidden=\"true\">→</span>"
    if cls.startswith("btn"):
        arrow = ""
    return f'<a class="{cls}" href="{esc(href)}"{attrs}>{l["label"]}{arrow}</a>'


def eyebrow(s, cls=""):
    return f'<p class="eyebrow{" " + cls if cls else ""}">{s}</p>' if s else ""


def title_html(t, level=2, cls=""):
    if not t:
        return ""
    if isinstance(t, list):
        t = "<br>".join(t)
    c = f' class="{cls}"' if cls else ""
    return f"<h{level}{c}>{t}</h{level}>"


def img(i, cls="", eager=False):
    if not i:
        return ""
    w = f' width="{i["width"]}" height="{i["height"]}"' if i.get("width") else ""
    loading = "" if eager else ' loading="lazy"'
    return f'<img class="{cls}" src="{esc(i["src"])}" alt="{esc(i.get("alt", ""))}"{w}{loading} decoding="async">'


def frame(i, cls="", caption=None, chip=None, eager=False):
    """The R4 media card: picture, caption strip with an indigo rule and a small label."""
    if not i:
        return ""
    cap = caption if caption is not None else i.get("caption", "")
    chip_html = f'<br><span class="chip">{chip}</span>' if chip else ""
    figcap = f"<figcaption>{cap}{chip_html}</figcaption>" if cap or chip else ""
    return f'<figure class="frame">{img(i, cls, eager)}{figcap}</figure>'


def sec(inner, tone="white", sid=None, extra=""):
    idattr = f' id="{sid}"' if sid else ""
    return f'<section class="sec sec--{tone} {extra}"{idattr}><div class="wrap">{inner}</div></section>'


def head(s, level=2):
    """Centred R4 section head: short indigo rule, title, lead."""
    if not s.get("title"):
        return ""
    lead = f'<p class="lead">{s["lead"]}</p>' if s.get("lead") else ""
    return f'<header class="sec-head">{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"), level)}{lead}</header>'


def note(s):
    return f'<p class="note">{s["note"]}</p>' if s.get("note") else ""


ICONS = [  # simple line icons in the R4 manner (white on the brand square)
    '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    '<path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6"/>',
    '<path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7z"/>',
    '<circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/>',
]


def icon(n):
    return (f'<span class="icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{ICONS[n % len(ICONS)]}</svg></span>')


def sheet_html(sh):
    """The signature: a sample job profile whose requirements are marked checked or open.
    It shows the promise of the site - you see what was checked and what is still open."""
    rows = sh["rows"]
    ok = sum(1 for r in rows if r[1] == "ok")
    meter = "".join(f'<i class="{"is-ok" if r[1] == "ok" else "is-open"}" style="--i:{k}"></i>' for k, r in enumerate(rows))
    lis = "".join(
        f'<li class="sheet__row {"is-ok" if st == "ok" else "is-open"}" style="--i:{k}">'
        f'<span>{txt}</span><em>{sh["ok"] if st == "ok" else sh["open"]}</em></li>'
        for k, (txt, st) in enumerate(rows))
    count = sh["count"].format(ok=ok, open=len(rows) - ok)
    return f'''<figure class="sheet" aria-label="{esc(sh["aria"].format(ok=ok, open=len(rows) - ok))}">
  <div class="sheet__head"><span class="sheet__kicker">{sh["kicker"]}</span><span class="sheet__count">{count}</span></div>
  <p class="sheet__role">{sh["role"]}</p>
  <p class="sheet__meta">{sh["meta"]}</p>
  <div class="sheet__meter" aria-hidden="true">{meter}</div>
  <ul class="sheet__rows">{lis}</ul>
  <figcaption class="sheet__foot">{sh["foot"]}</figcaption>
</figure>'''


def r_hero(s, ctx):
    lines = s["title"] if isinstance(s["title"], list) else [s["title"]]
    h1 = '<h1 class="hero__title">' + "<br>".join(lines) + "</h1>"
    pic = ""
    if s.get("sheet"):
        photo = ""
        if s.get("image"):
            photo = f'<div class="hero__photo">{img(s["image"], "", True)}</div>'
        pic = f'<div class="hero__visual{" hero__visual--photo" if photo else ""}">{photo}{sheet_html(s["sheet"])}</div>'
    elif s.get("image"):
        pic = frame(s["image"], "hero__img", chip=s.get("image_label", ctx["ui"].get("photo_label")), eager=True)
    elif s.get("panel"):
        items = "".join(f"<li>{x}</li>" for x in s["panel"]["items"])
        pic = f'''<aside class="hero__panel">{eyebrow(s["panel"]["eyebrow"])}<ul class="ticks">{items}</ul>
  <p class="small">{s["panel"].get("note", "")}</p></aside>'''
    ctas = link(s.get("primary"), "btn btn--primary") + link(s.get("secondary"), "btn btn--soft")
    ask = ""
    if s.get("dropi_ask") and ctx.get("dropi"):
        # phones only (site.css): Dropi, faded behind, "writes" the question and the visitor answers it.
        # Whatever they send opens the Dropi chat in the corner (dropi.js); nothing opens by itself.
        # Without JS the form just goes to the enquiry; the field has no name, so the text stays out of the URL.
        a = s["dropi_ask"]
        ask = f'''<div class="hero-ask" data-hero-ask>
      <img class="hero-ask__dropi" src="/static/img/dropi.webp" alt="" width="64" height="81">
      <p class="hero-ask__bubble" id="hero-ask-q"><span class="sr-only">{esc(ctx["dropi"]["name"])}: {esc(a["ask"])}</span><span class="hero-ask__text" aria-hidden="true" data-hero-ask-text>{esc(a["ask"])}</span></p>
      <form class="hero-ask__form" action="{esc(a["fallback"])}" data-hero-ask-form>
        <input class="hero-ask__input" type="text" maxlength="300" autocomplete="off" enterkeyhint="send" aria-labelledby="hero-ask-q" placeholder="{esc(a["placeholder"])}">
        <button class="hero-ask__send" type="submit" aria-label="{esc(a["send"])}"><svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h13M13 6l6 6-6 6"/></svg></button>
      </form>
    </div>'''
    inner = f'''{eyebrow(s.get("eyebrow"), "hero__eyebrow")}{h1}
<div class="hero {'hero--text' if not pic else ''}">
  <div class="hero__copy">
    {f'<p class="strong">{s["note"]}</p>' if s.get("note") else ""}
    <p class="lead">{s.get("lead", "")}</p>
    {ask}
    <div class="ctas">{ctas}</div>
    {f'<p class="small">{s["foot"]}</p>' if s.get("foot") else ""}
  </div>{pic}
</div>'''
    return sec(inner, "mist", s.get("id"), extra="sec--hero")


def r_cards(s, ctx):
    cards = []
    for n, c in enumerate(s["cards"]):
        roles = ""
        if c.get("roles"):
            roles = f'<p class="card__label">{c.get("roles_label", "")}</p><p class="muted">{c["roles"]}</p>'
        cards.append(f'''<article class="card">
  {icon(c.get("icon", n))}{eyebrow(c.get("eyebrow"))}{title_html(c["title"], 3)}
  <p class="muted">{c.get("text", "")}</p>{roles}
  {link(c.get("link"))}
</article>''')
    cols = s.get("cols", len(cards))
    inner = f'''{head(s)}<div class="grid grid--{cols}">{"".join(cards)}</div>{note(s)}'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def r_options(s, ctx):
    cards = []
    for c in s["cards"]:
        result = f'<p class="option__result"><span class="check" aria-hidden="true"></span>{c["result"]}</p>' if c.get("result") else ""
        cards.append(f'''<article class="option">
  {img(c.get("image"), "option__img")}
  <div class="option__body">
    {eyebrow(c["tag"])}{title_html(c["title"], 3)}
    <p class="muted">{c["text"]}</p>{result}
    {link(c.get("link"))}
  </div>
</article>''')
    inner = f'''{head(s)}<div class="grid grid--2">{"".join(cards)}</div>{note(s)}'''
    return sec(inner, s.get("tone", "mist"), s.get("id"))


def r_steps(s, ctx):
    items = []
    for i, it in enumerate(s["items"], 1):
        label = it.get("num", f"{i:02d}")
        tag = label.split("/", 1)[1].strip() if "/" in label else ""
        items.append(f'''<li class="step">
  <span class="step__n" aria-hidden="true">{i:02d}</span>
  {eyebrow(tag)}<h3>{it["title"]}</h3>
  <p class="muted">{it["text"]}</p>
  {f'<p class="step__result">{it["result"]}</p>' if it.get("result") else ""}
</li>''')
    cols = s.get("cols", min(len(items), 4))
    inner = f'''{head(s)}<ol class="grid grid--{cols} steps{' steps--rail' if len(items) <= cols else ''}">{"".join(items)}</ol>{note(s)}
{f'<div class="ctas" style="justify-content:center">{link(s.get("cta"), "btn btn--primary")}</div>' if s.get("cta") else ""}'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def r_split(s, ctx):
    box = s.get("box", {})
    items = "".join(f"<li>{x}</li>" for x in box.get("items", []))
    inner = f'''<div class="split">
  <div>{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"))}
    {"".join(f'<p class="lead">{p}</p>' for p in s.get("paragraphs", []))}
    {f'<p class="small">{s["note"]}</p>' if s.get("note") else ""}
    {f'<div class="ctas">{link(s.get("cta"), "btn btn--dark")}</div>' if s.get("cta") else ""}
  </div>
  <aside class="box box--mint">{title_html(box.get("eyebrow"), 3)}<ul class="ticks">{items}</ul>
    {f'<p class="small">{box["note"]}</p>' if box.get("note") else ""}</aside>
</div>'''
    if s.get("band"):
        b = s["band"]
        inner += f'''<div class="band">{eyebrow(b["eyebrow"])}<p class="band__text">{b["text"]}</p>{link(b["link"])}</div>'''
    return sec(inner, s.get("tone", "mist"), s.get("id"))


def r_chosen(s, ctx):
    items = "".join(f'<li><h3>{it["title"]}</h3><p class="muted">{it["text"]}</p></li>' for it in s["items"])
    card = s["card"]
    inner = f'''{head(s)}
<div class="chosen">
  <ol class="chosen__steps">{items}</ol>
  <div class="chosen__media">
    {frame(s["image"], "chosen__img", caption=s.get("caption", ""))}
    <div class="profile-card" aria-label="{esc(card["aria"])}">
      <img class="wow" src="/static/img/wow-drop.png" alt="" aria-hidden="true" width="64" height="64">
      <p class="profile-card__title">{card["title"]}</p>
      <p class="profile-card__status"><span class="pill pill--open">{card["status"]}</span></p>
    </div>
  </div>
</div>
{note(s)}
{f'<div class="ctas">{link(s.get("link"), "btn btn--dark")}</div>' if s.get("link") else ""}'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def case_link(c):
    l = dict(c["link"])
    l["href"] = with_utm(l["href"], c["campaign"])
    l.update({"external": True, "event": "case_demo_open", "event_label": c["campaign"]})
    return l


def r_cases(s, ctx):
    """Use cases live on hi-gherd.com: shown here, opened there (new tab, UTM)."""
    ui = ctx["ui"]
    foot = ""
    if s.get("footer"):
        f = s["footer"]
        foot = f'<div class="cases__foot"><p class="strong">{f["label"]}</p>{link(f["link"])}<p class="small">{f.get("note", "")}</p></div>'
    cards = s["cards"]
    if s.get("layout") != "gallery":
        items = "".join(f'''<article class="card case">{img(c.get("image"), "case__img")}<div class="case__body">
  {eyebrow(c["tag"])}<h3>{c["title"]}</h3><p class="muted">{c["text"]}</p><span class="chip">{ui["case_label"]}</span>{link(case_link(c))}</div>
</article>''' for c in cards)
        return sec(f'{head(s)}<div class="grid grid--{len(cards)}">{items}</div>{foot}', s.get("tone", "white"), s.get("id"))
    n = len(cards)
    gid = s.get("id", "cases")
    tabs = "".join(f'<li role="presentation"><button class="gallery__tab" type="button" role="tab" id="{gid}-tab-{i}" '
                   f'aria-controls="{gid}-panel-{i}" aria-selected="{"true" if i == 0 else "false"}"><span>{i + 1:02d}</span>{c.get("short", c["tag"])}</button></li>'
                   for i, c in enumerate(cards))
    panels = "".join(f'''<article class="gallery__panel" id="{gid}-panel-{i}" role="tabpanel" aria-labelledby="{gid}-tab-{i}">
  {img(c.get("image"), "gallery__img")}
  <div class="gallery__body">
    <p class="eyebrow">{ui["step_of"].format(i=i + 1, n=n)} · {c["tag"]}</p>
    <h3>{c["title"]}</h3><p class="muted">{c["text"]}</p>
    <p><span class="chip">{ui["case_label"]}</span></p>
    {link(case_link(c))}
    <div class="gallery__nav"><button type="button" data-prev>← {ui["back"]}</button><button type="button" data-next>{ui["next"]} →</button></div>
  </div>
</article>''' for i, c in enumerate(cards))
    inner = f'''<header class="sec-head sec-head--left">{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"))}{f'<p class="lead">{s["lead"]}</p>' if s.get("lead") else ""}</header>
<div class="gallery" data-gallery>
  <ol class="gallery__rail" role="tablist" style="--n:{n}">{tabs}</ol>
  {panels}
</div>{foot}'''
    return sec(inner, s.get("tone", "white"), gid)


def r_paths(s, ctx):
    """Which kind of client are you? People fast (here) or digitalisation (Higherd)."""
    def side(p, cls):
        items = "".join(f"<li>{x}</li>" for x in p.get("items", []))
        btn = "btn btn--primary" if cls == "here" else "btn btn--soft"
        return f'''<div class="path path--{cls}">{eyebrow(p.get("eyebrow"))}{title_html(p["title"], 3)}
  <p class="muted">{p["text"]}</p><ul class="ticks">{items}</ul>
  <div class="ctas">{link(p.get("link"), btn)}</div></div>'''
    inner = f'''{head(s)}<div class="paths">{side(s["here"], "here")}{side(s["there"], "there")}</div>{note(s)}'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def r_ai(s, ctx):
    """The Higherd AI advert from the hi-gherd.com home page, pointed at the use case that shows it."""
    l = dict(s["link"])
    l["href"] = with_utm(l["href"], s.get("campaign", "higherd-ai"))
    l.update({"external": True, "event": "case_demo_open", "event_label": s.get("campaign", "higherd-ai")})
    p = s["phone"]
    chat = "".join(f'<div class="bubble bubble--{m["from"]}">{f"<b>{m["who"]}</b>" if m.get("who") else ""}{m["text"]}</div>' for m in p["messages"])
    acts = "".join(f'<div class="phone__act">{a}</div>' for a in p.get("actions", []))
    inner = f'''<div class="ai">
  <div>
    <span class="ai__badge">{s["badge"]}</span>
    <h2 class="ai__title">{s["title"]}<span>{s["title2"]}</span></h2>
    <p class="lead">{s["text"]}</p>
    <div class="ctas">{link(l, "btn btn--primary")}</div>
    {f'<p class="small">{s["note"]}</p>' if s.get("note") else ""}
  </div>
  <figure class="phone-wrap" style="margin:0">
    <div class="phone" aria-hidden="true"><div class="phone__screen">
      <div class="phone__top"><small>{p["kicker"]}</small><b>Higherd AI</b></div>
      <div class="phone__body">
        <div class="phone__who"><i></i><div><b>{p["name"]}</b><span>{p["role"]}</span></div></div>
        <p class="phone__h">{p["heading"]}</p>
        {chat}{acts}
        <div class="phone__cta">{p["cta"]}</div>
      </div>
    </div></div>
    <figcaption class="phone__cap">{p["caption"]}</figcaption>
  </figure>
</div>'''
    return sec(inner, "ai", s.get("id"), extra="sec--ai")


def r_form(s, ctx):
    kind = s["kind"]
    form_cfg = CFG["forms"][kind]
    enabled = bool(form_cfg.get("endpoint"))
    fields = []
    for f in s["fields"]:
        fid = f"{kind}-{f['name']}"
        req = " required" if f.get("required") else ""
        star = ' <span aria-hidden="true">*</span>' if f.get("required") else ""
        if f.get("type") == "textarea":
            ctrl = f'<textarea id="{fid}" name="{f["name"]}" rows="4" placeholder="{esc(f.get("placeholder", ""))}"{req}></textarea>'
        elif f.get("type") == "select":
            opts = "".join(f'<option value="{esc(o)}">{esc(o)}</option>' for o in f["options"])
            ctrl = f'<select id="{fid}" name="{f["name"]}"{req}><option value="">{esc(f.get("placeholder", ""))}</option>{opts}</select>'
        else:
            ctrl = f'<input id="{fid}" name="{f["name"]}" type="{f.get("type", "text")}" placeholder="{esc(f.get("placeholder", ""))}" autocomplete="{f.get("autocomplete", "off")}"{req}>'
        fields.append(f'<div class="field"><label for="{fid}">{f["label"]}{star}</label>{ctrl}</div>')
    status = ctx["ui"]["form_disabled"] if not enabled else ""
    disabled = "" if enabled else " disabled"
    box = s.get("box")
    boxhtml = ""
    if box:
        items = "".join(f"<li>{x}</li>" for x in box["items"])
        boxhtml = f'<aside class="box box--mint">{eyebrow(box["eyebrow"])}{title_html(box["title"], 3)}<ul class="ticks">{items}</ul><p class="small">{box.get("note", "")}</p></aside>'
    endpoint = f' action="{esc(form_cfg["endpoint"])}" method="post"' if enabled else ""
    inner = f'''<div class="split split--form">
  <div>{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"), s.get("level", 2))}
    <p class="lead">{s.get("lead", "")}</p>{boxhtml}</div>
  <form class="form" data-form="{kind}" data-event="{form_cfg["event"]}"{endpoint} novalidate>
    <fieldset{disabled}>
      <legend class="sr-only">{s.get("legend", s.get("title", ""))}</legend>
      {"".join(fields)}
      <div class="field field--check"><input id="{kind}-privacy" name="privacy" type="checkbox" required>
        <label for="{kind}-privacy">{ctx["ui"]["privacy_consent"]}</label></div>
      <button class="btn btn--primary" type="submit">{s["submit"]}</button>
    </fieldset>
    <p class="form__status" role="status" aria-live="polite">{status}</p>
  </form>
</div>'''
    return sec(inner, s.get("tone", "mist"), s.get("id", "anfrage" if ctx["locale"] == "de" else "request"))


def r_checklist(s, ctx):
    items = "".join(f'<li class="check"><h3>{it["title"]}</h3><p class="muted">{it["text"]}</p></li>' for it in s["items"])
    inner = f'''{head(s)}<ul class="grid grid--{s.get("cols", 3)} checks">{items}</ul>{note(s)}'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def r_text(s, ctx):
    paras = "".join(f"<p>{p}</p>" for p in s.get("paragraphs", []))
    aside = ""
    if s.get("aside"):
        a = s["aside"]
        items = "".join(f"<li>{x}</li>" for x in a.get("items", []))
        aside = f'<aside class="box box--mint">{eyebrow(a.get("eyebrow"))}{title_html(a.get("title"), 3)}<ul class="ticks">{items}</ul>{f"<p class=small>{a.get("note")}</p>" if a.get("note") else ""}</aside>'
    inner = f'''<div class="split">
  <div class="prose">{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"))}{paras}</div>{aside}
</div>'''
    return sec(inner, s.get("tone", "white"), s.get("id"))


def r_figure(s, ctx):
    items = "".join(f'<li><h3><span class="num">{i}</span> {it["title"]}</h3><p class="muted">{it["text"]}</p></li>' for i, it in enumerate(s["items"], 1))
    inner = f'''{head(s, s.get("level", 2))}
<div class="split split--figure">
  {frame(s["image"], "screen__img", eager=s.get("level") == 1)}
  <ol class="qlist">{items}</ol>
</div>{note(s)}'''
    return sec(inner, s.get("tone", "mist"), s.get("id"))


def r_cta(s, ctx):
    links = "".join(f"<p>{link(l)}</p>" for l in s.get("links", []))
    inner = f'''<div class="cta">
  <div>{eyebrow(s.get("eyebrow"))}{title_html(s.get("title"))}<p class="lead">{s.get("text", "")}</p>
    {f'<div class="cta__links">{links}</div>' if links else ""}</div>
  <div class="ctas">{link(s.get("primary"), "btn btn--primary")}{link(s.get("secondary"), "btn btn--soft")}</div>
</div>'''
    return sec(inner, "cta", s.get("id"), extra="sec--cta")


def r_records(s, ctx):
    """Open jobs and consented talent previews for one sector. Renders nothing without real records."""
    sector, loc, ui = s["sector"], ctx["locale"], ctx["ui"]
    every = sector == "*"
    jobs = [j for j in ctx["live_jobs"] if (every or j["sector"] == sector) and j["locale"] == loc]
    talent = [] if every else [t for t in ctx["public_talent"] if t["sector"] == sector and t["locale"] == loc]
    if not jobs and not talent:
        return ""
    out = ""
    if jobs:
        cards = "".join(job_card(j, ctx) for j in jobs)
        out += f'<h2>{ui["open_jobs"]}</h2><div class="grid grid--3">{cards}</div>'
    if talent:
        cards = "".join(talent_card(t, ctx) for t in talent)
        out += f'<h2 class="mt">{ui["talent_previews"]}</h2><div class="grid grid--3">{cards}</div>'
    return sec(out, "white", "records")


RENDERERS = {"hero": r_hero, "cards": r_cards, "options": r_options, "steps": r_steps,
             "split": r_split, "chosen": r_chosen, "cases": r_cases, "form": r_form,
             "checklist": r_checklist, "text": r_text, "figure": r_figure, "cta": r_cta,
             "records": r_records, "paths": r_paths, "ai": r_ai}


def job_card(j, ctx):
    ui = ctx["ui"]
    loc = j["location"]
    where = ", ".join(x for x in (loc.get("city"), loc.get("country_name") or loc.get("country")) if x)
    return f'''<article class="card card--cream rec">
  <p class="eyebrow">{esc(ui["employment"].get(j["employment_type"], j["employment_type"]))}</p>
  <h3><a href="{esc(j["url"])}">{esc(j["title"])}</a></h3>
  <p class="muted">{esc(where)} · {esc(ui["work_model"].get(j.get("work_model", "onsite"), ""))}</p>
  <p class="small">{esc(ui["posted"])} {esc(j["date_posted"])}</p>
  <a class="link" href="{esc(j["url"])}">{ui["view_job"]} <span aria-hidden="true">→</span></a>
</article>'''


def talent_card(t, ctx):
    ui = ctx["ui"]
    checked = sum(1 for c in t.get("credentials", []) if c.get("review_status") in ("document_checked", "expert_verified"))
    return f'''<article class="card card--mint rec">
  <p class="eyebrow">{esc(t.get("region", ""))} · {esc(t.get("country", ""))}</p>
  <h3><a href="{esc(t["url"])}" data-track="talent_preview_view">{esc(t["role"])}</a></h3>
  <p class="muted">{esc(", ".join(t.get("task_skills", [])[:4]))}</p>
  <p class="small">{esc(ui["credentials_checked"].format(n=checked))} · {esc(ui["last_verified"])} {esc(t.get("last_verified", ""))}</p>
  <a class="link" href="{esc(t["url"])}" data-track="talent_preview_view">{ui["view_profile"]} <span aria-hidden="true">→</span></a>
</article>'''


# --------------------------------------------------------------------------
# Layout
# --------------------------------------------------------------------------

SITES = {
    "de": dict(label="Higherd Websites", workforce="Workforce Software", wf="https://hi-gherd.com/site/", projects="Projekte",
               pr="https://www.higherd.de/", people="Menschen und Jobs", here="Sie sind hier", login="Anmelden", demo="Demo buchen"),
    "en": dict(label="Higherd sites", workforce="Workforce software", wf="https://hi-gherd.com/site/en/", projects="Projects",
               pr="https://www.higherd.de/en/", people="People and jobs", here="You are here", login="Log in", demo="Book a demo"),
}


def sites_menu(ctx, loc):
    """The Higherd sites menu, the same one hi-gherd.com and higherd.de show."""
    t = SITES["de" if loc == "de" else "en"]
    chev = '<svg class="hg-menu__chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>'
    return (f'<details class="hg-menu"><summary>{t["label"]}{chev}</summary><div class="hg-menu__panel"><ul class="hg-menu__list">'
            f'<li><a class="hg-menu__item" href="{t["wf"]}"><b>{t["workforce"]}</b><small>hi-gherd.com</small></a></li>'
            f'<li><a class="hg-menu__item" href="{t["pr"]}"><b>{t["projects"]}</b><small>higherd.de</small></a></li>'
            f'<li><a class="hg-menu__item" href="{ctx["home"][loc]}" aria-current="true"><b>{t["people"]}</b><small>job-export.com · {t["here"]}</small></a></li></ul>'
            f'<div class="hg-menu__acts"><a href="{t["wf"]}login/">{t["login"]}</a><a class="hg-menu__demo" href="{t["wf"]}demo/">{t["demo"]}</a></div></div></details>')


def nav_html(ctx, current):
    ui, pages = ctx["ui"], ctx["pages_by_id"]

    def p(pid):
        return pages[pid]["path"]

    def cur(pid, *more):
        return ' aria-current="page"' if current in (pid,) + more else ""

    sectors = "".join(f'<li><a href="{p(x)}"{cur(x)}>{pages[x]["nav"]}</a></li>' for x in ("sector-electrical", "sector-construction", "sector-nursing"))
    return f'''<nav class="nav" aria-label="{ui["nav_label"]}">
  <ul class="nav__list">
    <li class="nav__item has-sub"><a href="{p("specialists")}"{cur("specialists", "sector-electrical", "sector-construction", "sector-nursing")}>{pages["specialists"]["nav"]}</a>
      <ul class="sub">{sectors}</ul></li>
    <li class="nav__item has-sub"><a href="{p("how")}"{cur("how", "matching")}>{pages["how"]["nav"]}</a>
      <ul class="sub"><li><a href="{p("matching")}"{cur("matching")}>{pages["matching"]["nav"]}</a></li></ul></li>
    <li class="nav__item"><a href="{p("professionals")}"{cur("professionals")}>{pages["professionals"]["nav"]}</a></li>
    <li class="nav__item"><a href="{p("contact")}"{cur("contact")}>{pages["contact"]["nav"]}</a></li>
  </ul>
</nav>'''


def dropi_html(ctx, page):
    """Dropi, the Higherd customer assistant (static/js/dropi.js): one tip for this page, the ways
    on this site first, the other Higherd sites only as the fallback."""
    d, pages, links = ctx["dropi"], ctx["pages_by_id"], CFG["higherd_links"]
    if not d:
        return ""
    img = '<img src="/static/img/dropi.webp" alt="" width="{w}" height="{h}">'
    tip = d["tips"].get(page["id"], d["default_tip"])
    routes = "".join(
        f'<li><a href="{pages[r["page"]]["path"]}{"#" + r["hash"] if r.get("hash") else ""}" data-dropi-route="{r["page"]}"'
        f'{(" data-keys=" + chr(34) + esc("|".join(r["keys"])) + chr(34)) if r.get("keys") else ""}>{esc(r["label"])}</a></li>'
        for r in d["routes"] if r["page"] in pages)
    other = "".join(
        f'<li><a href="{esc(with_utm(links[e["link"]], "dropi"))}" target="_blank" rel="noopener" data-dropi-route="{e["link"]}">{esc(e["label"])}</a></li>'
        for e in d["elsewhere"])
    return f'''<div class="dropi" data-dropi data-page="{page["id"]}" hidden>
  <div class="dropi__panel" id="dropi-panel" role="dialog" aria-labelledby="dropi-title" hidden>
    <button class="dropi__x" type="button" data-dropi-close aria-label="{d["close"]}">×</button>
    <div class="dropi__head">{img.format(w=38, h=48)}<p class="dropi__title" id="dropi-title">{esc(d["hello"])}</p></div>
    <p class="dropi__text">{esc(tip)}</p>
    <div class="dropi__chat" data-reply="{esc(d.get("reply", ""))}" data-reply-match="{esc(d.get("reply_match", ""))}" aria-live="polite" hidden>
      <p class="dropi__me"><b>{esc(d.get("you", ""))}</b><span></span></p>
      <p class="dropi__reply"></p>
    </div>
    <ul class="dropi__routes">{routes}</ul>
    <p class="dropi__more">{esc(d["more"])}</p>
    <ul class="dropi__else">{other}</ul>
  </div>
  <div class="dropi__bubble" role="status" hidden>
    <button class="dropi__tip" type="button" data-dropi-open>{esc(tip)}<strong>{esc(d["show"])} →</strong></button>
    <button class="dropi__x" type="button" data-dropi-quiet aria-label="{d["quiet"]}">×</button>
  </div>
  <button class="dropi__btn" type="button" aria-controls="dropi-panel" aria-expanded="false" aria-label="{d["open"]}">{img.format(w=64, h=81)}</button>
</div>'''


def layout(ctx, page, body, alternates, jsonld=None):
    ui, loc = ctx["ui"], ctx["locale"]
    seo = page["seo"]
    path = page["path"]
    canonical = CFG["base_url"] + path
    robots = seo.get("robots", "index,follow")
    if CFG["staging"]:
        robots = "noindex,nofollow"
    alt_links = ""
    if seo.get("robots", "index,follow").startswith("index"):
        for l, href in alternates.items():
            alt_links += f'<link rel="alternate" hreflang="{CFG["locales"][l]["hreflang"]}" href="{CFG["base_url"]}{href}">\n'
        if "de" in alternates and len(alternates) > 1:
            alt_links += f'<link rel="alternate" hreflang="x-default" href="{CFG["base_url"]}{alternates["de"]}">\n'
    lang_links = []
    for l in ("de", "en"):
        target = alternates.get(l) or ctx["home"][l]
        attr = ' aria-current="true"' if l == loc else ""
        lang_links.append(f'<a href="{target}" hreflang="{l}" lang="{l}"{attr}>{l.upper()}</a>')
    ld = ""
    for block in (jsonld or []):
        ld += '<script type="application/ld+json">' + json.dumps(block, ensure_ascii=False).replace("</", "<\\/") + "</script>\n"
    staging = f'<div class="staging" role="note">{ui["staging_banner"]}</div>' if CFG["staging"] else ""
    pages = ctx["pages_by_id"]
    links = CFG["higherd_links"]
    return f'''<!DOCTYPE html>
<html lang="{CFG["locales"][loc]["lang"]}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(seo["title"])}</title>
<meta name="description" content="{esc(seo["description"])}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{canonical}">
{alt_links}<meta property="og:type" content="website">
<meta property="og:title" content="{esc(seo["title"])}">
<meta property="og:description" content="{esc(seo["description"])}">
<meta property="og:url" content="{canonical}">
<meta property="og:locale" content="{CFG["locales"][loc]["lang"].replace("-", "_")}">
<link rel="icon" href="/static/img/favicon.svg" type="image/svg+xml">
<link rel="preload" href="/static/fonts/inter-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/static/css/site.css?v={ctx["version"]}">
<link rel="stylesheet" href="/static/css/dropi.css?v={ctx["version"]}">
{ld}</head>
<body data-page="{page["id"]}">
<a class="skip" href="#main">{ui["skip"]}</a>
{staging}
<header class="header">
  <div class="wrap header__inner">
    <a class="logo" href="{ctx["home"][loc]}" aria-label="Job Export – {ui["home"]}">
      <span class="logo__mark" aria-hidden="true"><i></i><i></i></span>
      <span class="logo__text">JOB EXPORT<small>Powered by Higherd</small></span>
    </a>
    <button class="menu-btn" type="button" aria-expanded="false" aria-controls="site-nav">{ui["menu"]}</button>
    <div class="header__nav" id="site-nav">
      {nav_html(ctx, page["id"])}
      {sites_menu(ctx, loc)}
      <div class="lang" aria-label="{ui["language"]}">{" · ".join(lang_links)}</div>
      <a class="btn btn--primary btn--sm" href="{pages["contact"]["path"]}#{"anfrage" if loc == "de" else "request"}">{ui["cta_employer"]}</a>
    </div>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="footer">
  <div class="footer__bg" aria-hidden="true"><i></i><i></i><i></i></div>
  <div class="footer__band"><div class="wrap">
    <div><p class="footer__kicker">{ui["footer_kicker"]}</p><h2>{ui["footer_band_title"]}</h2><p>{ui["footer_band_text"]}</p></div>
    <ul class="footer__chips">{"".join(f"<li><b>{a}</b><span>{b}</span></li>" for a, b in ui["footer_chips"])}</ul>
  </div></div>
  <div class="wrap footer__grid">
    <div><p class="footer__brand"><span class="logo__mark" aria-hidden="true"><i></i><i></i></span>JOB EXPORT</p><p class="footer__claim">{ui["footer_claim"]}</p></div>
    <div class="footer__cols">
      <div><p class="footer__h">{ui["footer_recruiting"]}</p>
        <ul><li><a href="{pages["specialists"]["path"]}">{pages["specialists"]["nav"]}</a></li>
        <li><a href="{pages["sector-electrical"]["path"]}">{pages["sector-electrical"]["nav"]}</a></li>
        <li><a href="{pages["sector-construction"]["path"]}">{pages["sector-construction"]["nav"]}</a></li>
        <li><a href="{pages["sector-nursing"]["path"]}">{pages["sector-nursing"]["nav"]}</a></li></ul></div>
      <div><p class="footer__h">{ui["footer_process"]}</p>
        <ul><li><a href="{pages["how"]["path"]}">{pages["how"]["nav"]}</a></li>
        <li><a href="{pages["matching"]["path"]}">{pages["matching"]["nav"]}</a></li>
        <li><a href="{pages["professionals"]["path"]}">{pages["professionals"]["nav"]}</a></li>
        <li><a href="{pages["contact"]["path"]}">{pages["contact"]["nav"]}</a></li></ul></div>
      <div><p class="footer__h">{ui["footer_optional"]}</p>
        <ul><li><a href="{with_utm(links["technology"], "footer")}" target="_blank" rel="noopener">{ui["footer_tech"]}</a></li>
        <li><a href="{with_utm(links["dach_projects"], "footer")}" target="_blank" rel="noopener">{ui["footer_dach"]}</a></li></ul>
        <p class="small">{ui["footer_legal"]}</p></div>
    </div>
  </div>
  <div class="wrap footer__base"><p>{ui["footer_base"]}</p></div>
</footer>
{dropi_html(ctx, page)}
<script src="/static/js/site.js?v={ctx["version"]}" defer></script>
<script src="/static/js/dropi.js?v={ctx["version"]}" defer></script>
</body>
</html>
'''


def breadcrumbs_ld(ctx, page):
    trail = []
    p = page
    while p:
        trail.insert(0, p)
        p = ctx["pages_by_id"].get(p.get("parent")) if p.get("parent") else None
    if len(trail) < 2:
        return None
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": t.get("nav") or t["seo"]["title"], "item": CFG["base_url"] + t["path"]}
        for i, t in enumerate(trail, 1)]}


def page_intro(title, eyebrow_txt, lead, crumbs):
    nav = " / ".join(f'<a href="{h}">{esc(t)}</a>' for t, h in crumbs)
    return sec(f'<p class="crumbs">{nav}</p>{eyebrow(eyebrow_txt)}<h1>{title}</h1><p class="lead lead--wide">{lead}</p>', "mist", extra="sec--intro")


# --------------------------------------------------------------------------
# Record pages
# --------------------------------------------------------------------------

def job_posting_ld(j):
    loc = j["location"]
    org = j["hiring_organization"]
    ld = {
        "@context": "https://schema.org/", "@type": "JobPosting",
        "title": j["title"], "description": j["description_html"],
        "identifier": {"@type": "PropertyValue", "name": org["name"], "value": j["job_id"]},
        "datePosted": j["date_posted"], "employmentType": j["employment_type"],
        "hiringOrganization": {k: v for k, v in {"@type": "Organization", "name": org["name"], "sameAs": org.get("same_as"), "logo": org.get("logo")}.items() if v},
        "directApply": bool(j["apply"].get("direct_apply")),
    }
    if j.get("valid_through"):
        ld["validThrough"] = j["valid_through"]
    if j.get("work_model") == "remote":
        ld["jobLocationType"] = "TELECOMMUTE"
        ld["applicantLocationRequirements"] = {"@type": "Country", "name": loc.get("country")}
    else:
        addr = {"@type": "PostalAddress", "addressLocality": loc["city"], "addressCountry": loc["country"]}
        for k, sk in (("region", "addressRegion"), ("postal_code", "postalCode"), ("street", "streetAddress")):
            if loc.get(k):
                addr[sk] = loc[k]
        ld["jobLocation"] = {"@type": "Place", "address": addr}
    if j.get("salary"):
        s = j["salary"]
        ld["baseSalary"] = {"@type": "MonetaryAmount", "currency": s["currency"], "value": {
            "@type": "QuantitativeValue", "minValue": s.get("min"), "maxValue": s.get("max"), "unitText": s.get("unit", "YEAR")}}
    return ld


def render_job(ctx, j, state, alternates):
    ui = ctx["ui"]
    loc = j["location"]
    where = ", ".join(x for x in (loc.get("city"), loc.get("region"), loc.get("country_name") or loc.get("country")) if x)
    facts = [(ui["f_location"], where), (ui["f_work_model"], ui["work_model"].get(j.get("work_model", "onsite"), "")),
             (ui["f_employment"], ui["employment"].get(j["employment_type"], j["employment_type"])),
             (ui["f_employer"], j["hiring_organization"]["name"]), (ui["posted"], j["date_posted"])]
    if j.get("valid_through"):
        facts.append((ui["f_valid"], j["valid_through"]))
    dl = "".join(f"<div><dt>{esc(a)}</dt><dd>{esc(b)}</dd></div>" for a, b in facts if b)
    lists = ""
    for key, label in (("duties", ui["f_duties"]), ("skills", ui["f_skills"]), ("credentials", ui["f_credentials"])):
        if j.get(key):
            lists += f'<h2>{label}</h2><ul class="ticks">{"".join(f"<li>{esc(x)}</li>" for x in j[key])}</ul>'
    if state == "live":
        a = j["apply"]
        href = a.get("url") or f"mailto:{a['email']}"
        apply = f'<a class="btn btn--primary" href="{esc(href)}" data-track="apply_click" data-track-label="{esc(j["job_id"])}">{ui["apply"]}</a>'
        status = ""
    else:
        apply = ""
        status = f'<p class="closed" role="status">{ui["job_closed"]}</p>'
    crumbs = [(ui["home"], ctx["home"][ctx["locale"]]), (ui["jobs"], CFG["routes"][ctx["locale"]]["jobs"])]
    body = page_intro(esc(j["title"]), esc(where), status or esc(j.get("summary", "")), crumbs)
    body += sec(f'''<div class="split split--job" data-view="job_detail_view" data-view-label="{esc(j["job_id"])}">
  <article class="prose">{j["description_html"]}{lists}</article>
  <aside class="box box--cream"><dl class="facts">{dl}</dl>{apply}
    <p class="small">{ui["job_source"]}</p></aside>
</div>''', "white")
    page = {"id": "job", "path": j["url"], "seo": {
        "title": f'{j["title"]} – {where} | Job Export',
        "description": (j.get("summary") or re.sub("<[^>]+>", " ", j["description_html"]))[:155],
        "robots": "index,follow" if state == "live" else "noindex,follow"}}
    ld = [job_posting_ld(j)] if state == "live" else []
    return layout(ctx, page, body, alternates if state == "live" else {}, ld)


def render_jobs_list(ctx, jobs):
    ui, loc = ctx["ui"], ctx["locale"]
    path = CFG["routes"][loc]["jobs"]
    by_sector = {}
    for j in jobs:
        by_sector.setdefault(j["sector"], []).append(j)
    body = page_intro(ui["jobs_h1"], ui["jobs_eyebrow"], ui["jobs_lead"], [(ui["home"], ctx["home"][loc])])
    for sector, items in by_sector.items():
        sp = ctx["pages_by_id"].get(ctx["sector_page"].get(sector))
        head = f'<h2><a href="{sp["path"]}">{sp["nav"]}</a></h2>' if sp else ""
        body += sec(head + f'<div class="grid grid--3">{"".join(job_card(j, ctx) for j in items)}</div>', "white")
    page = {"id": "jobs", "path": path, "seo": {"title": ui["jobs_title"], "description": ui["jobs_lead"], "robots": "index,follow"}}
    # No JobPosting markup on listing pages.
    return layout(ctx, page, body, ctx["jobs_alternates"])


def render_talent(ctx, t, indexable):
    ui, loc = ctx["ui"], ctx["locale"]
    creds = "".join(f'<li><span>{esc(c["name"])}</span> <em class="tag tag--{esc(c.get("review_status", "self_reported"))}">{esc(ui["review_status"].get(c.get("review_status", "self_reported"), ""))}</em></li>' for c in t.get("credentials", []))
    facts = [(ui["f_region"], f'{t.get("region", "")}, {t.get("country", "")}'), (ui["f_languages"], ", ".join(t.get("languages", []))),
             (ui["f_availability"], t.get("availability", {}).get("label", "")), (ui["last_verified"], t.get("last_verified", ""))]
    dl = "".join(f"<div><dt>{esc(a)}</dt><dd>{esc(b)}</dd></div>" for a, b in facts if b.strip(", "))
    # introduction requests go to the employer form with a reference, never to the person directly
    req =f'{ctx["pages_by_id"]["contact"]["path"]}?ref={esc(t["talent_id"])}#{"anfrage" if loc == "de" else "request"}'
    crumbs = [(ui["home"], ctx["home"][loc])]
    hub = ctx["hub_paths"].get((t["skill_area"], loc))
    if hub:
        crumbs.append((ui["talent"], hub))
    body = page_intro(esc(t["role"]), ui["anon_profile"], esc(t.get("summary", "")), crumbs)
    body += sec(f'''<div class="split" data-view="talent_preview_view" data-view-label="{esc(t["talent_id"])}">
  <div class="prose"><h2>{ui["f_skills"]}</h2><ul class="ticks">{"".join(f"<li>{esc(x)}</li>" for x in t.get("task_skills", []))}</ul>
    {f'<h2>{ui["f_tools"]}</h2><p>{esc(", ".join(t["tools"]))}</p>' if t.get("tools") else ""}
    <h2>{ui["f_credentials"]}</h2><ul class="creds">{creds}</ul></div>
  <aside class="box box--mint"><dl class="facts">{dl}</dl>
    <a class="btn btn--primary" href="{req}" data-track="introduction_request" data-track-label="{esc(t["talent_id"])}">{ui["request_intro"]}</a>
    <p class="small">{ui["talent_privacy"]}</p></aside>
</div>''', "white")
    page = {"id": "talent", "path": t["url"], "seo": {"title": f'{t["role"]} – {ui["anon_profile"]} | Job Export',
            "description": t.get("summary", "")[:155], "robots": "index,follow" if indexable else "noindex,follow"}}
    return layout(ctx, page, body, {})


def render_hub(ctx, hub, profiles):
    ui, loc = ctx["ui"], ctx["locale"]
    body = page_intro(hub["h1"], hub.get("eyebrow", ui["talent"]), hub["lead"], [(ui["home"], ctx["home"][loc])])
    body += sec("".join(f"<p>{p}</p>" for p in hub.get("paragraphs", [])) +
                f'<div class="grid grid--3 mt">{"".join(talent_card(t, ctx) for t in profiles)}</div>', "white")
    page = {"id": "hub", "path": hub["path"], "seo": {"title": hub["title"], "description": hub["description"], "robots": "index,follow"}}
    return layout(ctx, page, body, hub.get("alternates", {}))


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

BASE = ""  # URL prefix when the site is served from a subfolder (e.g. GitHub Pages project site)
_ROOT_LINK = re.compile(r'((?:href|src|action)=")/(?!/)')


def write(out, path, content):
    if BASE and path.endswith((".html", "/")):
        content = _ROOT_LINK.sub(lambda m: m.group(1) + BASE + "/", content).replace('url=/', 'url=' + BASE + '/')
    target = os.path.join(out, path.strip("/").replace("/", os.sep), "index.html") if path.endswith("/") else os.path.join(out, path.strip("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def build(root=ROOT, out=None, data_dir=None, base_path=None):
    global CFG, BASE
    WARNINGS.clear()
    CFG = load_json(os.path.join(root, "site.json"))
    BASE = (CFG.get("base_path", "") if base_path is None else base_path).rstrip("/")
    out = out or os.path.join(root, "docs")
    data_dir = data_dir or os.path.join(root, "data")
    version = dt.datetime.now().strftime("%Y%m%d%H%M")

    # keep CNAME (custom domain) if present; rebuild everything else
    cname = os.path.join(out, "CNAME")
    keep = open(cname).read() if os.path.exists(cname) else None
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(root, "src", "static"), os.path.join(out, "static"))
    if keep:
        open(cname, "w").write(keep)

    content = {l: load_json(os.path.join(root, "content", f"{l}.json")) for l in ("de", "en")}
    jobs = load_json(os.path.join(data_dir, "jobs.json"), [])
    talent = load_json(os.path.join(data_dir, "talent.json"), [])
    hubs = load_json(os.path.join(data_dir, "talent_hubs.json"), [])

    # pair pages across locales by id
    alternates = {}
    for l, c in content.items():
        for p in c["pages"]:
            alternates.setdefault(p["id"], {})[l] = p["path"]
    home = {l: next(p["path"] for p in c["pages"] if p["id"] == "home") for l, c in content.items()}

    # records
    live, closed = [], []
    for j in jobs:
        st = job_state(j)
        if not st:
            continue
        j["url"] = CFG["routes"][j["locale"]]["jobs"] + job_slug(j) + "/"
        (live if st == "live" else closed).append(j)
    job_alts = {}
    for j in live:
        job_alts.setdefault(j["job_id"], {})[j["locale"]] = j["url"]

    pub_talent, index_talent = [], set()
    for t in talent:
        ok, idx = talent_state(t)
        if not ok:
            continue
        t["url"] = CFG["routes"][t["locale"]]["talent_profile"] + slugify(t["talent_id"]) + "/"
        pub_talent.append(t)
        if idx:
            index_talent.add(t["talent_id"] + t["locale"])

    sitemap = []  # (url, lastmod, alternates)
    for l, c in content.items():
        ctx = {"locale": l, "ui": c["ui"], "dropi": c.get("dropi"), "pages_by_id": {p["id"]: p for p in c["pages"]}, "home": home,
               "version": version, "live_jobs": live, "public_talent": pub_talent,
               "sector_page": {"electrical": "sector-electrical", "construction": "sector-construction", "nursing": "sector-nursing"},
               "hub_paths": {}, "jobs_alternates": {}}
        for p in c["pages"]:
            body = "".join(RENDERERS[s["type"]](s, ctx) for s in p["sections"])
            ld = [b for b in [breadcrumbs_ld(ctx, p)] if b]
            write(out, p["path"], layout(ctx, p, body, alternates[p["id"]], ld))
            if p["seo"].get("sitemap", True) and p["seo"].get("robots", "index,follow").startswith("index"):
                sitemap.append((p["path"], p["seo"].get("last_modified"), alternates[p["id"]]))

        # jobs: listing only exists when there is at least one live job in this locale
        loc_live = [j for j in live if j["locale"] == l]
        list_alts = {x: CFG["routes"][x]["jobs"] for x in ("de", "en") if any(j["locale"] == x for j in live)}
        ctx["jobs_alternates"] = list_alts
        if loc_live:
            write(out, CFG["routes"][l]["jobs"], render_jobs_list(ctx, loc_live))
            sitemap.append((CFG["routes"][l]["jobs"], max(j["last_updated"] for j in loc_live), list_alts))
        for j in loc_live:
            write(out, j["url"], render_job(ctx, j, "live", job_alts[j["job_id"]]))
            sitemap.append((j["url"], j["last_updated"], job_alts[j["job_id"]]))
        if CFG["seo"]["expired_job_policy"] == "archive":
            for j in (x for x in closed if x["locale"] == l):
                write(out, j["url"], render_job(ctx, j, "closed", {}))

        # talent hubs: need human-written hub copy and enough consented previews
        for h in (x for x in hubs if x["locale"] == l and x.get("approved")):
            profs = [t for t in pub_talent if t["locale"] == l and t["skill_area"] == h["skill_area"]]
            if len(profs) < CFG["seo"]["min_profiles_per_talent_hub"]:
                WARNINGS.append(f"talent hub {h['path']}: only {len(profs)} public previews, not built")
                continue
            ctx["hub_paths"][(h["skill_area"], l)] = h["path"]
            write(out, h["path"], render_hub(ctx, h, profs))
            sitemap.append((h["path"], h.get("last_modified"), h.get("alternates", {})))
        for t in (x for x in pub_talent if x["locale"] == l):
            write(out, t["url"], render_talent(ctx, t, t["talent_id"] + l in index_talent))
            if t["talent_id"] + l in index_talent:
                sitemap.append((t["url"], t.get("last_verified"), {}))

    # root: language entry
    write(out, "/", f'''<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>Job Export</title>
<meta name="robots" content="{"noindex,nofollow" if CFG["staging"] else "noindex,follow"}">
<link rel="canonical" href="{CFG["base_url"]}{home["de"]}">
<meta http-equiv="refresh" content="0; url={home["de"]}"></head>
<body><p><a href="{home["de"]}">Deutsch</a> · <a href="{home["en"]}">English</a></p></body></html>''')

    # 404 page (GitHub Pages serves docs/404.html)
    de = content["de"]["ui"]
    write(out, "/404.html", f'''<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>404 | Job Export</title>
<link rel="stylesheet" href="/static/css/site.css?v={version}"></head><body>
<main class="sec sec--mist"><div class="wrap"><p class="eyebrow">404</p><h1>{de["not_found"]}</h1>
<p class="lead"><a class="link" href="{home["de"]}">Job Export (DE)</a> · <a class="link" href="{home["en"]}">Job Export (EN)</a></p></div></main></body></html>''')

    # sitemap + robots
    urls = []
    for path, lastmod, alts in sitemap:
        alt = "".join(f'\n    <xhtml:link rel="alternate" hreflang="{CFG["locales"][l]["hreflang"]}" href="{CFG["base_url"]}{h}"/>' for l, h in alts.items()) if len(alts) > 1 else ""
        lm = f"\n    <lastmod>{lastmod}</lastmod>" if lastmod else ""
        urls.append(f"  <url>\n    <loc>{CFG['base_url']}{path}</loc>{lm}{alt}\n  </url>")
    write(out, "/sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(urls) + "\n</urlset>\n")
    if CFG["staging"]:
        robots = "# STAGING: nothing may be crawled\nUser-agent: *\nDisallow: /\n"
    else:
        robots = "User-agent: *\nDisallow: /*?*sort=\nDisallow: /*?*filter=\nDisallow: /*?*ref=\n" + f"\nSitemap: {CFG['base_url']}/sitemap.xml\n"
    write(out, "/robots.txt", robots)
    write(out, "/.nojekyll", "")

    # route map for review
    pages_n = sum(len(c["pages"]) for c in content.values())
    return {"pages": pages_n, "live_jobs": len(live), "closed_jobs": len(closed),
            "public_talent": len(pub_talent), "sitemap": [p for p, _, _ in sitemap], "warnings": list(WARNINGS)}


# --------------------------------------------------------------------------
# Self-test: SEO and privacy gates
# --------------------------------------------------------------------------

def selftest():
    tmp = tempfile.mkdtemp(prefix="jobexport-test-")
    res = build(out=tmp, data_dir=os.path.join(ROOT, "tests", "fixtures"), base_path="")
    fails = []

    def read(path):
        p = os.path.join(tmp, path.strip("/").replace("/", os.sep), "index.html")
        return open(p, encoding="utf-8").read() if os.path.exists(p) else None

    def check(cond, msg):
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            fails.append(msg)

    files = []
    for dp, _, fn in os.walk(tmp):
        files += [os.path.join(dp, f) for f in fn if f == "index.html"]
    with_jp = [f for f in files if '"JobPosting"' in open(f, encoding="utf-8").read()]
    live = read("/de/stellen/ingenieur-schutztechnik-frankfurt-fx-101/")
    check(live is not None and '"JobPosting"' in live, "live job detail page has JobPosting JSON-LD")
    check(all(os.sep + "stellen" + os.sep in f or os.sep + "jobs" + os.sep in f for f in with_jp), "JobPosting appears on job detail pages only")
    lst = read("/de/stellen/")
    check(lst is not None and '"JobPosting"' not in lst, "job listing exists and has no JobPosting markup")
    closed = read("/de/stellen/bauueberwachung-tiefbau-fx-102/")
    check(closed is not None and '"JobPosting"' not in closed and "noindex" in closed and "apply_click" not in closed,
          "closed job: archived, noindex, no markup, no apply action")
    check(read("/de/stellen/elektriker-ohne-freigabe-fx-103/") is None, "job without employer authorization is not built")
    check(read("/de/stellen/draft-job-fx-104/") is None, "draft job is not built")
    sm = open(os.path.join(tmp, "sitemap.xml"), encoding="utf-8").read()
    check("fx-102" not in sm and "fx-101" in sm, "sitemap lists live jobs only")
    prof = read("/de/talente/profil/tp-a1/")
    check(prof is not None and "noindex" in prof and '"JobPosting"' not in prof, "consented preview without SEO consent is noindex")
    check(read("/de/talente/profil/tp-b2/") is None, "revoked consent: no profile page")
    check(read("/de/talente/profil/tp-c3/") is None, "record with personal fields is blocked")
    check("tp-a1" not in sm, "noindex profile is not in sitemap")
    check(read("/de/talente/schutz-und-leittechnik/") is None, "talent hub with too few profiles is not built")
    sector = read("/de/fachkraefte/elektrotechnik/")
    check(sector is not None and "fx-101" in sector and "fx-102" not in sector, "sector page links live job, not closed job")
    home = read("/de/")
    check('hreflang="en"' in home and 'rel="canonical"' in home, "home has canonical and hreflang")
    check(all("noindex,nofollow" in open(f, encoding="utf-8").read() for f in files) == CFG["staging"], "staging flag sets noindex on every page")
    forms = [f for f in files if 'data-form=' in open(f, encoding="utf-8").read()]
    check(all("<fieldset disabled>" in open(f, encoding="utf-8").read() for f in forms), "forms without endpoint are disabled")
    shutil.rmtree(tmp)
    print(f"\n{len(fails)} failed" if fails else "\nall checks passed")
    return 1 if fails else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    args = sys.argv[1:]
    opt = lambda k: args[args.index(k) + 1] if k in args else None
    r = build(out=opt("--out"), base_path=opt("--base-path"))
    print(f"built {r['pages']} content pages, {r['live_jobs']} live jobs, {r['closed_jobs']} closed jobs, {r['public_talent']} talent previews")
    print(f"sitemap: {len(r['sitemap'])} urls")
    for w in r["warnings"]:
        print("WARN", w)
