# Mail intake

nestlog reads the mails about your houses from **one IMAP folder**: willhaben's
copy of each inquiry, the makler's answers, and the mails you send. It stores
each mail once, as the original `.eml` file in the data volume, and shows it in
the **Inbox** until it belongs to a house.

* It only reads. It never marks a mail as read, moves or deletes it; the
  mailbox stays the original and a backup.
* The scheduler checks the folder **every 5 minutes**.
* **Admin** shows how the last check went, for example
  `Mail: last check 08.12.2026 14:05 · 312 mails · 4 unassigned`, or why it
  failed (server unreachable, sign-in failed, certificate changed).
* Without `NESTLOG_IMAP_HOST`, nestlog reads no mail; everything else works.

## How mails find their house

After every check, nestlog places each waiting mail on its house. It tries, in
this order, and stops at the first clear answer:

1. **willhaben code or link**: willhaben's copy of an inquiry ("Anfrage zu …")
   carries `willhaben-Code: <id>`. If no house has that listing yet, nestlog
   creates one from it, as **Inquired**. If the listing is gone, the house is
   still created, with title, address and price from the mail.
2. **Reply**: the mail answers a mail that is already on a house.
3. **Listing title** in the subject, of exactly one active house ("Exposé -
   Einfamilienhaus Leni" finds "Einfamilienhaus Leni - Ein Zuhause …").
4. **Known makler**: the sender already wrote about exactly one active house.

Everything else waits in the **Inbox**: "Assign to" puts it on a house, "New
house from this mail" creates one. Waiting mails are tried again at every
check, so creating a house also pulls in the other mails about it.

* Each mail on a house says how it got there ("matched by title", "assigned by
  alex"). **Not this house** sends a wrongly matched mail back to the Inbox;
  nestlog then leaves it to you.
* The status follows the mails, however they got there: the first mail moves a
  **Watching** house to **Inquired**, a mail with a PDF moves an **Inquired**
  house to **Documents received**. The history shows these steps as made by
  "nestlog". Houses further along, rejected or bought keep their status.
* **Attachments** become **documents** of the mail's house (Documents panel),
  with their kind from the file name (exposé, floor plan, energy certificate,
  other), which you can correct on the house's edit page. Kinds marked ✦ are
  read by the analysis; "Other" is not. Pictures in the mail body (logos,
  signatures) are skipped. You can also upload PDFs and images by hand.
* A house created from a mail gets no LLM analysis by itself. The makler's
  exposé, floor plan or energy certificate starts one, when its mail is at most
  `NESTLOG_MAIL_ANALYSIS_MAX_AGE_DAYS` old (default 14), so a backlog of old
  inquiries does not start a pile of paid analyses. "Analyse" on the house
  always works.
* The **Contact** panel on each house shows the makler: company, person,
  phone (tap to call) and mail (tap to write). The listing gives company and
  person, a makler's mail its address and sender name ("Person | Company"),
  and the analysis what is still missing, usually the phone from the exposé
  or a signature. What you type under Edit → Contact stays.
* The analysis also reads the **key facts, the asking price and the exact
  address** from the listing, mails and documents, and fills them in:
  * Empty key facts are filled and marked "✦ from the exposé" (or the mail's
    date). A newer analysis may update what an earlier one filled.
  * Values you entered in Edit are marked "set by …" and are never changed;
    values from willhaben stay too. Clear a field in Edit to let the analysis
    fill it again.
  * The asking price goes into the price history (source "Document"), only
    when the house has no price yet.
  * An empty address, or willhaben's approximate one, is replaced by the exact
    address (street and house number). An address you typed stays; a
    different one found later is offered instead: "Address in the mail of
    29.09.2026: … · Use · Dismiss".

## 1. Inquiry addresses and the folder

1. Use one or more addresses only for listing inquiries, for example
   `inquiries@example.org`. An alias, plus-addressing or a catch-all domain all
   work.
2. Create a **filter** in your mailbox that moves every mail **to or from**
   these addresses into one folder, for example `nestlog`. "From" catches the
   mails you send, so both sides of a conversation are logged.
3. When you write to a makler, BCC an inquiry address. Send yourself one test
   mail that way and check that the copy lands in the folder; whether a filter
   sees BCC copies differs between providers.
4. Move older inquiry mails into the folder once by hand, so nestlog also picks
   up the houses you already asked about.

## 2. Settings

Set these in the stack's `.env` (in Dockge: the environment of the stack).

| Variable | Meaning |
| --- | --- |
| `NESTLOG_IMAP_HOST` | IMAP server, e.g. `imap.gmail.com` or the Bridge service name |
| `NESTLOG_IMAP_PORT` | Optional; default 993 for `ssl`, 143 for `starttls` |
| `NESTLOG_IMAP_TLS` | `ssl` (default; encrypted from the start) or `starttls` (encryption is switched on after connecting; Proton Mail Bridge) |
| `NESTLOG_IMAP_USER`, `NESTLOG_IMAP_PASSWORD` | Sign-in. Use an app password where the provider offers one, never your main password |
| `NESTLOG_IMAP_FOLDER` | The folder from step 1, as the server names it; default `INBOX` |
| `NESTLOG_IMAP_TLS_VERIFY` | `false` accepts any certificate. Only for a server on a private network, e.g. Bridge in the same stack |
| `NESTLOG_IMAP_TLS_FINGERPRINT` | Instead of `TLS_VERIFY=false`: accept exactly this certificate, `sha256:AB:CD:…` |
| `NESTLOG_INQUIRY_ADDRESSES` | Your inquiry addresses, comma-separated. Mails from them are shown as sent |
| `NESTLOG_MAIL_ANALYSIS_MAX_AGE_DAYS` | Documents in older mails start no analysis; default 14 |

### Certificates

With a normal provider (Gmail, Fastmail, your own server with a real
certificate) leave both TLS settings unset: the certificate is checked as usual.

A self-signed certificate, as Proton Mail Bridge uses, fails that check. Choose
one:

* **`NESTLOG_IMAP_TLS_VERIFY=false`**: accepts any certificate. Fine when the
  connection never leaves the Docker network of the stack.
* **A pinned fingerprint**: accepts only that certificate and refuses a
  different one. To find it, set
  `NESTLOG_IMAP_TLS_FINGERPRINT=sha256:00`, redeploy, and wait for the next
  check: Admin then says which fingerprint the server showed. Check that it is
  the one you expect, copy it into the setting and redeploy. When the Bridge is
  set up again, its certificate changes and Admin tells you.

## Proton Mail

Proton offers IMAP only through **Proton Mail Bridge**, which needs a **paid**
Proton plan. Bridge signs in to Proton once, keeps the session in its own
volume, and offers the mailbox over IMAP with a password it generates; nestlog
never sees your Proton password.

There is no official Bridge image. Use the community image
[`dancwilliams/protonmail-bridge`](https://github.com/dancwilliams/protonmail-bridge-docker),
an actively maintained fork of the older `shenxn/protonmail-bridge`, which no
longer works with current Bridge versions. Its tags follow the Proton Bridge
version: pin an immutable `v3.x.x-N` tag (Bridge version, build number) from
the repository's tag list rather than `latest`. Add it as a third service to
the stack. It needs **no published ports**: nestlog reaches it by its service
name on the stack's own network.

```yaml
services:
  # web and scheduler as in deployment.md
  protonmail-bridge:
    image: dancwilliams/protonmail-bridge:v3.x.x-N   # pin a tag
    volumes: [protonmail:/root]                       # must stay /root
    restart: unless-stopped
    # Optional: encrypt the keyring that holds the Proton session.
    # Set it before the first init; adding it later means signing in again.
    # environment:
    #   - KEYRING_PASSPHRASE=${BRIDGE_KEYRING_PASSPHRASE}
volumes:
  data:
  protonmail:
```

**Sign in once**, in a terminal on the host, in the stack's directory (Dockge:
the folder of the stack, usually `/opt/stacks/nestlog`):

```sh
docker compose run --rm protonmail-bridge init
```

Wait for the Bridge prompt, then:

1. `login`, and follow the questions (Proton user name, password, 2FA code).
   You type them into the Bridge only.
2. `info`: shows the IMAP **user name and password** the Bridge generated, and
   its IMAP security (STARTTLS).
3. `exit` (and `Ctrl+C` if the container does not stop), then start the stack
   again (`docker compose up -d`, or Deploy in Dockge).

Bridge's certificate is self-signed and issued for `127.0.0.1`, so the normal
check fails for the host name `protonmail-bridge`: use
`NESTLOG_IMAP_TLS_VERIFY=false` or a pinned fingerprint (see
[Certificates](#certificates)).

**In Proton** (web app, Settings → Filters): add a filter with the conditions
"recipient is" and "sender is" each inquiry address ("if any condition is met")
and the action "move to folder" `nestlog`. Over IMAP, Proton folders are called
`Folders/<name>`, labels `Labels/<name>`.

**Settings:**

```sh
NESTLOG_IMAP_HOST=protonmail-bridge
NESTLOG_IMAP_TLS=starttls
NESTLOG_IMAP_USER=<user name from info>
NESTLOG_IMAP_PASSWORD=<password from info>
NESTLOG_IMAP_FOLDER=Folders/nestlog
NESTLOG_IMAP_TLS_VERIFY=false              # or a pinned fingerprint, see above
NESTLOG_INQUIRY_ADDRESSES=inquiries@example.org
```

## Gmail

1. Turn on **2-Step Verification** for the Google account. Without it, Google
   offers no app passwords.
2. Create an **app password** at <https://myaccount.google.com/apppasswords>
   (name it "nestlog"). Google shows it once.
3. In Gmail: Settings → See all settings → Forwarding and POP/IMAP → **Enable
   IMAP**.
4. Create a **filter** with "Has the words"
   `to:inquiries@example.org OR from:inquiries@example.org`, action **Apply the
   label** `nestlog`. Over IMAP, every label is a folder.

```sh
NESTLOG_IMAP_HOST=imap.gmail.com
NESTLOG_IMAP_TLS=ssl
NESTLOG_IMAP_USER=you@gmail.com
NESTLOG_IMAP_PASSWORD=<app password, without spaces>
NESTLOG_IMAP_FOLDER=nestlog
NESTLOG_INQUIRY_ADDRESSES=inquiries@example.org
```

Google may not offer app passwords for work accounts (Google Workspace, when
the administrator disallows them) or accounts under Advanced Protection.

## Other providers

Any provider that allows IMAP with a password or app password works the same
way: host, `NESTLOG_IMAP_TLS=ssl`, user, app password, folder. For example
Fastmail (`imap.fastmail.com`, app password), mailbox.org, Posteo, or your own
mail server.

**Not supported:** Outlook.com, Hotmail and Microsoft 365. Since
September 2024 Microsoft accepts only OAuth sign-in for IMAP, no passwords or
app passwords. A workaround is to forward the inquiry mails to a mailbox that
offers IMAP.

## When something fails

Admin shows the reason next to the mail line:

| Admin says | Check |
| --- | --- |
| Cannot reach the mail server | Host and port; is the Bridge container running? |
| Sign-in failed | User and (app) password; for Bridge, the values from `info` |
| Folder '…' not found on the server | The folder name as the server calls it (`Folders/nestlog` on Proton) |
| The mail server does not offer STARTTLS | `NESTLOG_IMAP_TLS` and port don't fit: `ssl` on 993, `starttls` on 143 (Bridge) |
| Secure connection failed: … CERTIFICATE_VERIFY_FAILED | A self-signed certificate: see [Certificates](#certificates) |
| The mail server's certificate has the fingerprint … | The certificate changed (e.g. Bridge set up again): check and update the pin |

The scheduler log (`docker compose logs scheduler`) has the details.
