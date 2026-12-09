# Job Export website (job-export.com)

Recruiting and placement site for Job Export, built on the R6 Higherd-family Figma design with the R7 structure from the 8 Dec 2026 handover.

**STAGING.** `site.json` → `"staging": true` puts `noindex,nofollow` on every page, a `Disallow: /` robots.txt and a staging banner. Forms stay disabled until `forms.*.endpoint` is set.

## Build and preview

```
python build.py                                  # writes docs/ for GitHub Pages (links under site.json base_path)
python build.py --base-path "" --out .preview    # local build without the base path
python -m http.server 5540 --directory .preview  # local preview at http://localhost:5540/de/
python build.py --selftest                       # builds tests/fixtures into a temp folder and checks the SEO/privacy gates
```

No dependencies beyond Python 3.10+. `docs/` is published by GitHub Pages (main branch, /docs) at https://higherdcoding.github.io/job-export/ while `staging` is true. When job-export.com points here: set `base_path` to `""`, add `docs/CNAME`, rebuild.

## Layout

| Path | What it is |
|---|---|
| `site.json` | Domain, staging flag, locales, form endpoints, SEO policy, Higherd links |
| `content/de.json`, `content/en.json` | Every page: path, nav label, SEO fields, sections. Same `id` in both files = hreflang pair |
| `data/jobs.json` | Real jobs only (empty). Schema: `schemas/job.schema.json` |
| `data/talent.json` | Consented, pseudonymous talent previews only (empty). Schema: `schemas/talent.schema.json` |
| `data/talent_hubs.json` | Approved skill-hub copy (empty). Schema: `schemas/talent_hub.schema.json` |
| `src/static/` | CSS, JS, self-hosted Inter, images |
| `tests/fixtures/` | Fictitious records for `--selftest` only. Never copy into `data/` |
| `handover/` | Local only (gitignored): R7 handover, R6 Figma exports, STAGING_REPORT.md |

## Route map

| Page | DE | EN |
|---|---|---|
| Home | `/de/` | `/en/` |
| Find specialists (hub) | `/de/fachkraefte/` | `/en/specialists/` |
| Energy / industry | `/de/fachkraefte/elektrotechnik/` | `/en/specialists/electrical-engineering/` |
| Construction / engineering | `/de/fachkraefte/bau-ingenieurwesen/` | `/en/specialists/construction-engineering/` |
| Nursing (Pflege) | `/de/fachkraefte/pflege/` | `/en/specialists/nursing/` |
| How placement works | `/de/so-funktioniert-die-vermittlung/` | `/en/how-placement-works/` |
| Matching & Analytics (only subpage) | `/de/so-funktioniert-die-vermittlung/matching-analytics/` | `/en/how-placement-works/matching-analytics/` |
| For professionals (Chosen) | `/de/fuer-fachkraefte/` | `/en/for-professionals/` |
| Contact | `/de/kontakt/` | `/en/contact/` |
| Job listing *(only when ≥1 live job)* | `/de/stellen/` | `/en/jobs/` |
| Job detail *(live/closed jobs)* | `/de/stellen/<slug>-<job_id>/` | `/en/jobs/<slug>-<job_id>/` |
| Talent hub *(approved + enough previews)* | `/de/talente/<skill-area>/` | `/en/talent/<skill-area>/` |
| Talent preview *(consent + review)* | `/de/talente/profil/<id>/` | `/en/talent/profile/<id>/` |
| EN-US | disabled in `site.json` until US recruiting is operational | |

## Publishing rules the build enforces

- **Jobs:** a page only for `status` `published` or `closed` with complete employer authorization, location and a working apply URL/email. `valid_through` in the past turns into closed.
- **JobPosting JSON-LD:** only on live job detail pages. Never on listings, sector pages, demos or talent pages.
- **Closed jobs:** `seo.expired_job_policy = "archive"` → page stays with a "closed" notice, `noindex`, no markup, no apply button, removed from the sitemap. `"remove"` → no page (404). Static hosting cannot send 410.
- **Talent previews:** only with `consent.preview_public` and approved human review; `noindex` unless `consent.seo_index` and a long enough human summary. Revoked consent removes the page on the next build. Records holding personal fields (name, email, phone, CV, photo, birth date …) are refused.
- **Talent hubs:** only with approved hub copy and at least `min_profiles_per_talent_hub` public previews.
- **Sector pages:** "Offene Stellen" / "Fachkräfte / Kompetenzen" blocks appear only when real records exist. No placeholders.
- **Sitemap:** indexable pages only, with hreflang alternates and `lastmod` from the content/records.
- **Hreflang/canonical:** one canonical per page; DE/EN pairs plus `x-default` → DE.

## Funnel events

`site.js` pushes to `window.dataLayer` (no tracking script is loaded until consent/analytics are approved):
`employer_role_request_submit`, `candidate_interest_submit` (only after a real 2xx), `case_demo_open` (UC06/UC07/UC09/HWI, links carry `utm_source=job-export`), `job_detail_view`, `apply_click`, `talent_preview_view`, `introduction_request`.

## Dropi (Higherd customer assistant)

`src/static/js/dropi.js`, `src/static/css/dropi.css` and `src/static/img/dropi.webp` are the master copies of Dropi, shared with higherd.de (`r4/dropi/` in higherd-corporate) and hi-gherd.com (`assets/dropi/` in Higherd). Copy changes to both. The copy (tip per page, routes on this site, fallback to other Higherd sites) is `dropi` in `content/{de,en}.json`. One animation only (Dropi arrives once per visit); events `dropi_tip_shown`, `dropi_open`, `dropi_route_click`.
