# nestlog

Your house-hunting logbook. Mails from willhaben inquiries automatically create
an entry per house, with a summary, up-to-date price, all communication with
the makler and relevant documents. A simple workflow records how you and your
partner reached a decision.

## Status

Early development. Design: [`docs/design.md`](docs/design.md). Running it:
[`docs/deployment.md`](docs/deployment.md).

## Development

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync                                   # install dependencies
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .
mkdir -p data && NESTLOG_DEBUG=true uv run python manage.py migrate
NESTLOG_DEBUG=true uv run python manage.py createuser <name>
NESTLOG_DEBUG=true uv run python manage.py runserver
```

`docker compose up --build` runs the container locally (copy `.env.example`
to `.env` first).

## Licence

[GNU Affero General Public License v3.0](LICENSE).
