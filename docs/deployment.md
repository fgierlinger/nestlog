# Deploying nestlog

Status: **in progress**. The web app (login, adding and editing houses by
hand or from a willhaben link, price history, photos, the decision workflow
with votes and the pipeline board, admin, health check) and the
scheduler with the daily willhaben check exist; mail intake and the LLM
analysis follow. Variables marked *planned* do nothing yet.

## What you need

* A host with Docker and Docker Compose.
* A reverse proxy that terminates TLS in front of nestlog. nestlog holds
  private correspondence and financial details: keep it on a private network
  or behind a VPN rather than on the public internet.
* A mailbox reachable over IMAP, with a rule that files inquiry mails into one
  folder (see below).
* An API key for the LLM provider (Anthropic by default, Mistral optional).

## Stack

```yaml
services:
  web:
    image: ghcr.io/fgierlinger/nestlog:X.Y.Z   # pin a released version
    command: web
    env_file: .env
    volumes: [data:/data]
    ports: ["8000:8000"]                       # or attach to the proxy network
  scheduler:
    image: ghcr.io/fgierlinger/nestlog:X.Y.Z
    command: scheduler
    env_file: .env
    volumes: [data:/data]
    healthcheck:
      disable: true                            # it runs no web server
volumes:
  data:
```

Both services run the same image and share one data volume:
`db.sqlite3`, `photos/`, `listing-photos/`, later `mails/`, `documents/` and
`backups/`. The web service applies database migrations on start; the
scheduler waits for them.

The scheduler runs the background jobs:

| Job | When |
| --- | --- |
| Listing check: reads every house's willhaben listing, records price changes, keeps a snapshot with photos when the listing changed, marks offline listings | daily at 06:00 (Europe/Vienna) |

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
| `NESTLOG_IMAP_HOST`, `NESTLOG_IMAP_PORT` | *Planned.* IMAP server |
| `NESTLOG_IMAP_USER`, `NESTLOG_IMAP_PASSWORD` | *Planned.* IMAP credentials (an app password where possible) |
| `NESTLOG_IMAP_FOLDER` | *Planned.* Folder the mail rule files inquiry mails into |
| `NESTLOG_IMAP_TLS` | *Planned.* `ssl`, `starttls` or `none` (only for a bridge on a private network) |
| `NESTLOG_INQUIRY_ADDRESSES` | *Planned.* Comma-separated inquiry addresses, used to tell incoming from outgoing mail |
| `NESTLOG_LLM_PROVIDER` | *Planned.* `anthropic` (default) or `mistral` |
| `NESTLOG_LLM_API_KEY` | *Planned.* API key for that provider |
| `NESTLOG_LLM_MODEL` | *Planned.* Optional model override |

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

1. Pick one or more addresses you use only for listing inquiries. A catch-all
   domain or plus-addressing makes this easy.
2. Create a rule in the mailbox that moves every mail to those addresses into
   one folder, for example `nestlog`.
3. BCC an inquiry address on mails you send to a makler, so they are logged
   too.
4. Point nestlog at the folder. It only reads; it never deletes or moves mail.

### Example: Proton Mail

Proton offers IMAP only through Proton Mail Bridge, which needs a paid plan.
Run the Bridge as a third service in the stack, keep its IMAP port on the
stack's internal network only, and set `NESTLOG_IMAP_HOST` to the Bridge
service, `NESTLOG_IMAP_TLS` to match the Bridge's settings, and the
credentials to the ones the Bridge shows. The Bridge login is interactive and
done once; its session persists in its own volume.

## Backups

The scheduler writes a nightly snapshot to `/data/backups/` and keeps the last
14. Copy that directory off the host with your usual backup tool. To restore,
stop the stack, put the snapshot's files back into the data volume and start
it again.

## Upgrades

Change the pinned image version, read the release notes in `CHANGELOG.md`, and
restart the stack. Database migrations run on start.
