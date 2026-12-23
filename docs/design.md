# nestlog design

Status: **agreed**, 2026-12-05. Next phase: clickable mockup (`mockup/`), then
implementation.

## Purpose and scope

A private logbook for one household (two people) hunting for a house. Every
house we inquire about on willhaben becomes an entry that collects the listing,
its price history, the mails with the makler, documents, our own notes and
the decision we reached together, with the reasons.

Out of scope: multiple households, sign-up, billing, sending mail from the app,
automatic fetching of document download links.

## Principles

* Free software (AGPL-3.0), open data formats (SQLite, `.eml`, plain files).
* Few moving parts: one image, one database file, no broker.
* Self-hosted: everything runs on the operator's machine; the only outside
  services are the mailbox, the listing pages and the LLM provider.
* No lock-in: the mail source is any IMAP folder and the LLM provider is
  swappable.
* All installation-specific values (addresses, credentials, hostnames) are
  configuration, never code.
* Personal data never enters this public repository (see `CONTRIBUTING.md`).

## Architecture

```
willhaben / makler ──mail──▶ your mailbox
                                │ a mail rule files inquiry mails into one folder
                                ▼
                      IMAP server (the provider's, or a local bridge)
                                │ IMAP poll, read-only
                                ▼
 ┌──────────────────────────── nestlog stack ─────────────────────────────┐
 │ web: Django + HTMX (gunicorn)      scheduler: same image               │
 │   UI, auth, admin                    • IMAP poll (every few minutes)   │
 │                                      • listing fetch (daily)           │
 │                                      • LLM jobs (summary, verdict,     │
 │                                        valuation, address suggestion)  │
 │                                      • nightly snapshot                │
 │ data volume: db.sqlite3, mails/*.eml, documents/, photos/, backups/    │
 └────────────────────────────────────────────────────────────────────────┘
                                │ HTTP
                                ▼
              your reverse proxy (TLS) ──▶ browsers and phones
```

How to run it is described in [`deployment.md`](deployment.md).

* **Stack:** Python, Django, HTMX, server-rendered, mobile-first. The Django
  admin is the fallback UI.
* **Background work:** a scheduler process in the same image (no Celery, no
  Redis). Jobs are idempotent and record their last success. The scheduler
  reports every minute that it is alive and which version it runs; the Admin
  page shows this and warns when web and scheduler run different versions.
* **Storage:** SQLite plus files on disk in one volume.
* **UI language:** English, with Austrian formats: dates `dd.mm.yyyy`,
  `€ 549.000`, `128,5 m²`. **LLM output language:** the language of the
  source material (German for Austrian listings).

## Mail intake

1. All willhaben inquiries use one or more dedicated inquiry addresses
   (configured, not in code). A rule in the mailbox files every mail to those
   addresses into one IMAP folder.
2. Outgoing mails to a makler are BCC'd to an inquiry address, so both
   directions are logged.
3. nestlog connects to that folder over IMAP: the mail provider's server, or a
   local bridge for providers without direct IMAP (Proton Mail Bridge as a
   service in the stack). Setup per provider: `mail.md`.
4. The scheduler reads the folder every 5 minutes, read-only (`EXAMINE`,
   `BODY.PEEK`), stores each new message as a raw `.eml` file and records its
   Message-ID. It never marks, deletes or moves mail; the mailbox stays the
   source of truth and a backup. A rebuilt folder (new UIDVALIDITY) is read
   again; Message-IDs keep every mail unique.
5. TLS: normal certificate verification; for a self-signed certificate either a
   pinned SHA-256 fingerprint or verification switched off (only for a bridge
   on the stack's private network).
6. Every part a mail sends as an **attachment** becomes a document of the
   mail's house; pictures in the mail body (inline: logos, signatures) are
   ignored. Documents belong to their mail and move with it; the same file
   twice on a house is listed once. The kind comes from the file name (exposé;
   Grundriss/Plan/Pläne → floor plan; Energieausweis → energy certificate;
   everything else → other) and can be corrected on the house's edit page;
   the house page shows it as a label. The analysis reads exposés, floor plans
   and energy certificates (marked ✦); "Other" (contracts, expert reports) is
   not sent, for cost. PDFs and images can also be uploaded by hand, several at once: chosen, or
   dropped on the Documents panel (one analysis for the lot). Links in
   mails are not listed or fetched.
   Mails stored before documents existed are read again at the next check.
7. Prices in mails are ignored; the daily listing check records prices.

### Matching a mail to a house

Tried in order; the first confident match wins:

1. A willhaben listing ID or URL in subject or body, of a listing nestlog
   already follows. willhaben's copy of an inquiry ("Anfrage zu …" from
   `no-reply@willhaben.at`) carries it as `willhaben-Code: <id>` and counts as
   our outgoing inquiry. A mail naming a listing nestlog does not know stays in
   the inbox.
2. `In-Reply-To` / `References` pointing to a mail already assigned. (A
   makler's first answer refers to willhaben's relay mail, which we never see,
   so this only matches later replies.)
3. The listing title of exactly one active house in the subject; the part
   before " - " counts as the title too ("Exposé - Einfamilienhaus Leni"
   matches "Einfamilienhaus Leni - Ein Zuhause mit vielen Möglichkeiten"). Two
   matching houses: no match.
4. The sender is a known makler (a sender of mails already assigned) with
   exactly one active house.
5. An LLM suggestion. It is never applied automatically.

Everything that is not matched by 1-4 lands in the **Unassigned inbox**, where
a suggestion (if any) is offered and assigned with one click.

* Matching runs after every mail check, for new mails and again for every
  waiting one (oldest first), so a house created later pulls in its mails.
* Each assigned mail records how: willhaben code, reply, title, makler, by hand
  (who), or "new house from this mail". **Not this house** sends a mail back
  to the inbox and excludes it from automatic matching.
* A mail about no house (willhaben's newsletters, search-agent tips, ads) goes
  in the bin from the inbox: it leaves the inbox and its count and is never
  matched, but is kept under "Discarded" and can be restored.
* A new house, from a mail or a link, gets no analysis by itself: the first one
  starts when the makler's documents arrive, or when you press "Analyse". A ✦
  document in a mail older than `NESTLOG_MAIL_ANALYSIS_MAX_AGE_DAYS` (default
  14) starts none, so a backlog of old inquiries does not start a pile of paid
  analyses.

A new house is only ever created by hand: "New house from this mail" in the
inbox (with a willhaben listing ID the listing is read as for a pasted link and
the house starts as **Inquired**), a pasted willhaben link, or fully manual for
houses from other sources. Mails never create houses by themselves, because
the inquiry address also receives willhaben's newsletters and tips. A house's
willhaben link can also be added or replaced later on its edit page (the
listing is then read at once); a listing that already belongs to another house
is refused.

## Data model

| Entity | Fields (essentials) |
| --- | --- |
| **House** | title; address (free text, as precise as the source allows: street, neighbourhood or town; always editable by hand); address precision (approximate / exact, set automatically: approximate when taken from the listing's location, exact when found in mails or documents or entered by hand); key facts (living area, plot, rooms, year built, heating, HWB); one photo; notes; decision status; listing state (active / offline); `price_check_failing_since` |
| **Listing** | house; URL; willhaben listing ID (unique, so one listing never becomes two houses) |
| **ListingSnapshot** | house; fetched at; description; key fields (price, living area, plot size, rooms, year built, HWB/fGEE, location); photos. Stored on first fetch and on every change |
| **PricePoint** | house; date; price; source (fetcher / mail / manual). The earliest price is the original price, the latest the current price |
| **Mail** | raw `.eml` path; Message-ID; direction (in / out); from; to; subject; date; house (empty = unassigned); suggested house |
| **Document** | house; file; kind (exposé, floor plan, energy certificate, other); source (attachment of mail X / upload) |
| **TimelineEntry** | house; kind (call / viewing / note); author; date; text; photos |
| **StatusChange** | house; from; to; user; note; at |
| **Vote** | house; user; value (👍 / 🤔 / 👎); reason; at; status at the time |
| **Analysis** | house; generated at; model; source list; summary; questions for the makler; advice and what to look for; verdict (+ / ~ / −) with explanation; valuation assumptions and result; suggested address |
| **ValuationOverride** | house; assumption; value; user; at |
| **SearchProfile** | one per household: budget (max, comfortable), financing notes, region and commute anchors, must-haves, nice-to-haves, deal-breakers; last changed by and at. A change does not re-run analyses (cost); an analysis older than the last change says so |
| **User** | the two accounts |

The house page shows one **timeline** merged from mails, timeline entries,
status changes, votes and price changes, newest first.

## Decision workflow

Statuses: **Watching → Inquired → Documents received → Viewing scheduled →
Viewed → Shortlisted → Offer made → Bought**, and **Rejected** from any status.

* Houses added by hand (pasted link or manual) start as **Watching**: we keep
  an eye on them but have not contacted the makler. Houses created from an
  inquiry mail start as **Inquired**.
* The first mail about a Watching house moves it to **Inquired**
  automatically, recorded as a change by nestlog.
* A mail with a PDF attachment assigned to an **Inquired** house moves it to
  **Documents received**, recorded as a change by nestlog. Only that one step;
  never backwards or past it.
* Both steps apply however the mail reached the house: matched automatically,
  assigned by hand, or "New house from this mail".

* "Move to <next>" advances one step; "Change status" jumps to any status,
  forwards or backwards, to skip steps or correct a mistake.
* Each person votes for themselves at any time (👍 / 🤔 / 👎, reason
  optional); a newer vote replaces the older one, the history keeps both with
  the status at the time. A 👎 never rejects by itself.
* Either person can **reject** alone, but must give a reason.
* Moving to **Offer made** requires 👍 from all active accounts. If a 👍 is
  withdrawn afterwards, nothing changes automatically; the house shows a
  notice.
* **Bought** only follows **Offer made**.
* A rejected house changes status only by being **reopened**, with a reason;
  it returns to the status it had before the rejection.
* Every status change and vote is recorded with who, when and why; changes
  nestlog makes by itself are shown as "nestlog".
* The listing state (offline / sold) is a separate flag set by the fetcher and
  never changes the decision status.

## Listing fetcher

* Daily at 06:00, for every house with a willhaben listing that is not
  Rejected or Bought, at most once per listing and day.
* Reads the structured data embedded in the listing page (`__NEXT_DATA__`),
  not the visible HTML.
* Stores a PricePoint only when the price changed; stores a ListingSnapshot
  when title, description, key fields or photos changed. Photos are downloaded
  in full size once and reused by later snapshots.
* Values entered by hand win: the listing fills only empty house fields, and
  an address taken from the listing is marked *approximate*.
* A 404 or a listing that is no longer active sets the listing offline (with
  the date); it is checked again daily and comes back online by itself.
* When a page cannot be read (changed format, server or network error): one
  attempt per day, no retry storm, and the house shows "Could not read the
  listing since <date>". Prices can always be entered by hand.
* Automated fetching may conflict with willhaben's terms of use; one request per
  house per day for personal use keeps the footprint minimal.

The house list shows the original price struck through next to the current
price; the full history is on the house page and in the timeline.

## Court auctions

* Daily at 06:30 nestlog reads the Ediktsdatei's search for upcoming court
  auctions (Zwangsversteigerungen) of houses and flats in all of Austria: Ein-,
  Zwei- and Mehrfamilienhaus, Reihenhaus, Hausanteil and the flat categories.
* Only edicts that announce an auction still to come are read: "Versteigerung"
  and "Verschiebung" (postponed, with the new date). Each edict's page is read
  once, with a pause between pages.
* An Auction is one land register entry (KG and EZ, plus BLNr for a flat): a
  postponement updates the auction it belongs to instead of adding one.
* The first photo is downloaded and scaled to 1600 px; the other files stay on
  the court's site until the couple watch the auction.
* The Auctions tab shows the auctions still listed and not yet held, soonest
  first. An auction is not a House until the couple decide to watch it.
* The object label becomes the title unless it only names the case
  ("Exekutionssache …", "Objekt 1"); then category and town do.
* Which auctions suit the couple:
  1. Price rule, free: an auction whose Geringstes Gebot is above the maximum
     price is not suitable and never goes to the LLM. Without prices the rule
     is skipped.
  2. A first verdict from Claude Haiku 5.5 (+ / ~ / − and one sentence),
     whatever model the analyses use. It reads the search criteria and the
     edict's text and numbers, not its files: about $0.0004 an auction. Up to
     20 auctions per scheduler round; a failed check is tried again a day later.
  3. When the criteria change, auctions nobody has decided on are judged again.
* **Suitable** (the tab's default) shows auctions within budget judged + or ~.
  An auction waiting for its check is not suitable yet, so a fresh batch never
  floods the tab with houses in the wrong region; the tab says how many wait.
  Without an API key nothing is checked and the price rule alone decides.
  **All** shows every upcoming auction with the reason it does not fit. The tab
  counts the suitable ones.
  Admin shows what the checks cost, apart from the analyses.
* Each auction has two buttons, shared between the two of you:
  * **Watch** makes a House (status Watching, origin "from an auction") with
    the title, exact address, areas, the first photo and the Schätzwert as its
    price; the house page shows the auction date, Geringstes Gebot, court and
    case. The scheduler then downloads the edict's files to the house
    (Langgutachten as *Valuation report*, read by the analysis like an exposé;
    floor plans; site plans and other files as *Other*) and asks for an
    automatic analysis, which also gets the auction's data. A file that cannot
    be read is tried again in the next round. Until the files are in, the
    house page says they are being fetched (instead of offering "Analyse now",
    which would run without the Gutachten) and reloads once they arrive.
  * **Not for us** sets the auction aside; it can be undone under the
    *Not for us* filter.
  Both show in Activity with who decided; decided auctions leave Suitable and
  its count and are not judged again.
* A watched auction is followed. Its edict's page is read again daily while
  it is listed, and edicts at its address are read when they appear. A new
  date (a Verschiebung), a corrected edict, a sale (Zuschlag, with the
  Meistbot), a called-off auction (Entfall des Termins), or the auction
  disappearing without a word shows in the house's timeline and in Activity,
  from "Ediktsdatei". Auctions nobody watches change silently.

## LLM analysis

* Provider behind a small interface; Anthropic (Claude Opus 5.5 by default,
  configurable), others when needed. Configured by API key, never in code.
  Structured outputs give a fixed JSON shape; server-side fallbacks cover a
  refusal on models that offer one.
* Inputs: the latest listing snapshot with its photos (floor plans and energy
  certificates are often photos), the couple's calls, viewings and notes with
  their photos; at most 40 images in all, scaled to 1024 px: the couple's
  photos first (newest viewing first), then ✦ images, then listing photos; the house's facts,
  notes and price history, and the search profile; the house's mails (20
  newest, quoted history cut, willhaben's copies left out) and its ✦ documents
  (exposé, Gutachten, floor plans, energy certificates as PDFs: first 15 pages
  each, 40 in all, in that order; ✦ images count as photos). On the edit page
  each PDF can get a from–to page range instead, e.g. to skip a Gutachten's
  introduction; such a range is read in full, however long, and does not count
  towards the 40 (`NESTLOG_ANALYSIS_MAX_PAGES`). The analysis is told which pages
  it got.
  The analysis lists what it read ("Read: listing, 3 mails, 2 documents",
  opening to the details), and the Documents panel notes a document that is
  cut or skipped. A new ✦ document starts an automatic analysis; other new
  mails only show "New since this analysis: …".
* Runs in the scheduler, never in a web request: automatically only when a ✦
  document arrives (at most one automatic analysis per house and day, for
  cost), and on demand ("Analyse again"). A changed listing only shows "New
  since this analysis: listing changed". The house page shows progress
  and updates itself (HTMX polling every 3 s). A failure is shown with its
  reason and can be retried.
* Every version is kept with its inputs, model, tokens and cost (USD, at the
  prices of the time). The house shows its total; an admin page lists all
  costs. A search profile changed after the analysis is pointed out; it does
  not re-run analyses.
* Output, in the source language:
  * **Summary** of the house.
  * **Questions for the makler.**
  * **Advice for us and what to look for** (for example at the viewing).
  * **Verdict** +, ~ or − with a long explanation, judged against the search
    profile.
  * **Address suggestion** from mails or documents. It never overwrites an
    address entered by hand; it is offered for confirmation.
* The Google Maps link is built from the best known address. It is only a
  link: no Maps API, no embedded map. The page shows the address precision.

### Valuation (simplified Sachwert)

```
land value     = plot m² × land price €/m²
building value = living area m² × construction cost €/m² × condition factor
estimate       = land value + building value      (shown as a range of ±8 %)
```

* **Land price:** Statistik Austria, "Baugrundstückspreise <year>" (.ods,
  published each May on the "Immobilien-Durchschnittspreise" page): building
  plot prices in €/m² per municipality and district, geometric means of the
  last five years' transactions adjusted to the latest year. The scheduler
  downloads the file itself (daily it asks only for the next year's file);
  the data is not stored in this repository. A changed file layout is
  reported on the Admin page and the previous year's data is kept.
* **Finding the municipality:** from the willhaben listing (province, district,
  municipality); Vienna by its postcode (1220 → 22nd district), because the
  file has districts only there; otherwise the district average. Houses
  without a listing get a municipality picked by hand on the edit page.
* **Construction cost and condition factor** are proposed by the LLM in the
  analysis call, each with a reason; it proposes a land price only when no
  official one is known.
* **Overrides:** each of the three values can be changed by hand in the
  panel; the newest change wins, records who and when, survives new analyses
  and can be reset. Plot and living area are the house's key facts.
* The panel shows the calculation, the range with the asking price marked, and
  the difference from the asking price. It says clearly that this is a
  simplified estimate, not a professional valuation, and that large plots come
  out too high.

## Users and access

* Two accounts, created with a management command; no sign-up.
* Username and password. The session is long-lived and renews on activity
  (sliding expiry), so phones stay logged in. Passkeys may follow.
* Votes, status changes and entries record who made them.
* Notifications: in-app only (unread markers and an activity feed on the start
  page). A push channel can be added later.

## Screens

1. **Houses** (start page): list / pipeline board toggle. Each house shows its
   first listing photo, price, original price struck through, m², plot,
   rooms, location, verdict and status.
2. **Maklers**: every makler's company, with its people under it and each
   person's houses (status, price, link; rejected ones folded away), a call
   and a mail link. There is no makler record: two houses share a company when
   their company names match ignoring case and spaces, and a person when the
   names match within it; houses without a company come last. A search box
   finds a caller by name, company, mail or a few digits of the phone number,
   however the number is written (+43 664 …, 0664/…).
3. **Activity**: feed of what happened across all houses, in its own tab:
   mails, status changes, votes, price changes, calls, viewings and notes, new
   houses, analyses and listings gone offline, grouped by day. What the other
   person or nestlog did since your last visit is marked new and counted on the
   tab; your own actions never are. Admin's warnings (storage, the nightly
   snapshot, mail, the scheduler, land prices) sit on top. In the houses list,
   a dot marks each house with something new to you since you last opened it.
4. **Auctions**: upcoming court auctions from the Ediktsdatei, soonest first,
   with photo, verdict and reason, auction date, place, category, Schätzwert,
   Geringstes Gebot, areas and a link to the edict; Suitable, All or Not for
   us; Watch or Not for us on each.
5. **House detail**: summary, verdict, valuation, key facts, Maps link, price
   history, timeline, documents and links, status and votes.
6. **Unassigned inbox.**
7. **Add house**: paste a willhaben link, or enter by hand.
8. **Quick entry**: call, viewing or note, one-handed on a phone, with photos.
9. **Search criteria**: one shared set for the household; either person can
   change it and the change applies to both.

## Backup

Backing up is the host's job: it copies the whole data volume. So that the
copy never catches the database mid-write, a nightly job writes a consistent
database snapshot (SQLite's own backup) to `backups/` in the volume and keeps
the last 14. Admin and Activity warn when it is missing or the volume runs out
of space. See [backup.md](backup.md).

## Repository and release process

See `CONTRIBUTING.md` for the rules. In short: conventional commits, work on
branches, squash merge only, `main` holds only approved code, and every merge
to `main` produces a release through commitizen (version bump,
`CHANGELOG.md`, tag, GitHub Release, container image).

## Later ideas

* **Share to nestlog** from the willhaben app: on Android as a share target of
  the installed web app (needs HTTPS), on iOS through a Shortcut that opens
  nestlog with the link.
