# Deploying nestlog

Status: **in progress**. The web app (login, adding and editing houses by
hand or from a willhaben link, price history, photos, the decision workflow
with votes and the pipeline board, admin, health check) and the
scheduler with the daily willhaben check and the LLM analysis exist; mail
intake follows. Variables marked *planned* do nothing yet.

## What you need

* A host with Docker and Docker Compose.
* A reverse proxy that terminates TLS in front of nestlog. nestlog holds
  private correspondence and financial details: keep it on a private network
  or behind a VPN rather than on the public internet.
* A mailbox reachable over IMAP, with a rule that files inquiry mails into one
  folder (see below).
* An API key for the LLM provider: an Anthropic API key from the Console
  (console.anthropic.com), billed separately from any Claude subscription.
  Without a key nestlog works, but makes no analyses.

## Stack

```yaml
x-nestlog: &nestlog
  image: ghcr.io/fgierlinger/nestlog:X.Y.Z     # pin a released version; change only here
  env_file: .env
  volumes: [data:/data]
  restart: unless-stopped

services:
  web:
    <<: *nestlog
    command: web
    ports: ["8000:8000"]                       # or attach to the proxy network
  scheduler:
    <<: *nestlog
    command: scheduler
    healthcheck:
      disable: true                            # it runs no web server
volumes:
  data:
```

**Both services must run the same version.** Avoid `:latest`: Docker keeps
whichever `latest` it pulled first, so the two services can drift apart
silently. The shared block above sets the image once. **Admin** in the app
shows the scheduler's version and warns when it differs from the web app's, and
a house whose analysis waits more than two minutes says that the scheduler has
not picked it up.

Both services run the same image and share one data volume:
`db.sqlite3`, `photos/`, `listing-photos/`, `mails/`, `documents/` and later
`backups/`. The web service applies database migrations on start; the
scheduler waits for them.

The scheduler runs the background jobs:

| Job | When |
| --- | --- |
| Listing check: reads every house's willhaben listing, records price changes, keeps a snapshot with photos when the listing changed, marks offline listings | daily at 06:00 (Europe/Vienna) |
| Land prices: downloads Statistik Austria's building plot prices (one small request a day for next year's file; the full file once a year) | daily at 05:00 |
| Analyses: runs waiting LLM analyses | every minute |

A job that missed its time (container stopped) runs once as soon as the
scheduler is back. Its log shows each run and every listing that could not be
read.

## Configuration

| Variable | Purpose |
| --- | --- |
| `NESTLOG_SECRET_KEY` | Django secret key (required) |
| `NESTLOG_ALLOWED_HOSTS` | Host name(s) the app is served under, comma-separated; `localhost` is always allowed for the healthcheck |
| `NESTLOG_CSRF_TRUSTED_ORIGINS` | Full origins behind a TLS proxy, e.g. `https://nestlog.example.org`; needed for logins |
| `NESTLOG_DATA_DIR` | Data directory; `/data` in the image |
| `NESTLOG_DEBUG` | `true` only for local development |
| `NESTLOG_IMAP_HOST`, `NESTLOG_IMAP_PORT`, `NESTLOG_IMAP_TLS` | Mail server; without a host, nestlog reads no mail. See [mail.md](mail.md) |
| `NESTLOG_IMAP_USER`, `NESTLOG_IMAP_PASSWORD`, `NESTLOG_IMAP_FOLDER` | Sign-in (an app password where possible) and the folder to read |
| `NESTLOG_IMAP_TLS_VERIFY`, `NESTLOG_IMAP_TLS_FINGERPRINT` | For a self-signed certificate (Proton Mail Bridge): accept any, or exactly this one |
| `NESTLOG_INQUIRY_ADDRESSES` | Your inquiry addresses, comma-separated; mails from them count as sent |
| `NESTLOG_MAIL_ANALYSIS_MAX_AGE_DAYS` | Houses created from mails older than this (days, default 14) get no automatic analysis |
| `NESTLOG_LLM_PROVIDER` | `anthropic` (default; the only provider so far) |
| `NESTLOG_LLM_API_KEY` | API key for that provider; without it, no analyses |
| `NESTLOG_LLM_MODEL` | Model, default `claude-opus-5-5`; also `claude-sonnet-5-5` or `claude-haiku-5-5` |
| `NESTLOG_LLM_SUGGEST_MODEL` | Small model that suggests a house for unmatched mails in the Inbox, default `claude-haiku-5-5` (about $0.0005 per mail) |

Keep `.env` out of version control, or encrypt it (for example with SOPS).

## Users

There is no sign-up. Create the accounts once; both get admin rights, so the
Django admin at `/admin/` works as a fallback UI:

```sh
docker compose run --rm web manage createuser <name>
```

The password is prompted, or read from `NESTLOG_PASSWORD` for scripted setups.
Sessions last 180 days and renew on every visit, so phones stay logged in.

The container answers `GET /healthz` without login; the image's healthcheck
uses it.

## Mail source

nestlog reads inquiry mails from one IMAP folder, read-only, every 5 minutes.
[mail.md](mail.md) explains the setup: the filter and folder, the settings,
Proton Mail with Bridge as a third service in the stack, Gmail, and other
providers.

## LLM analysis and privacy

The scheduler runs analyses: automatically when a house's listing brings new
data or a new exposé, floor plan or energy certificate arrives (at most once
per house and day; not for houses from mails older than
`NESTLOG_MAIL_ANALYSIS_MAX_AGE_DAYS`), and whenever someone presses "Analyse
again". Each house shows what its analyses cost; prices are kept in the code
(`nestlog/core/pricing.py`) and each analysis stores its cost at the time.

What is sent to the provider: the listing (text and up to 20 photos, scaled
down to 1024 px), the facts, notes and price history of the house, the search
criteria **including the financing notes**, the house's **mails** with the
makler (the 20 newest, quoted history cut off; willhaben's copies of your
inquiries, which carry your phone number, are left out) and its exposés, floor
plans and energy certificates (**up to 15 pages each, 40 in all**; documents of
kind "Other" such as contracts are not sent). Your own mails are sent too, with
whatever you wrote in them. For **Inbox suggestions**, each unmatched mail
(subject, sender, date, the first 3,000 characters of its text and its
attachment names) is sent once to the small model, with the titles and
addresses of your active houses. Under Anthropic's commercial API terms, API data is
not used to train models. Leave out of the notes and criteria what you do not
want to send.

A PDF page costs about as much as 3,000–4,500 tokens (its text and an image of
it), so an exposé of 15 pages adds roughly $0.20 to an Opus analysis.

## Backups

The scheduler writes a nightly snapshot to `/data/backups/` and keeps the last
14. Copy that directory off the host with your usual backup tool. To restore,
stop the stack, put the snapshot's files back into the data volume and start
it again.

## Upgrades

Change the pinned image version, read the release notes in `CHANGELOG.md`, and
restart the stack. Database migrations run on start.
