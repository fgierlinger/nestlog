# Contributing

## Branches

* `main` holds only reviewed and approved code. Nobody pushes to it directly;
  a ruleset enforces this.
* All work happens on a branch named `<type>/<short-topic>`, for example
  `feat/mail-intake` or `docs/design`, and reaches `main` through a pull
  request.

## Commit messages

Every commit follows [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<optional scope>): <summary in imperative mood>
```

Types: `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci`,
`chore`, `style`. A breaking change adds `!` after the type or a
`BREAKING CHANGE:` footer. `cz commit` helps write them.

## Merge strategy: squash merge only

The repository allows only squash merges. The pull request **title** becomes
the commit on `main`, so it must be a conventional commit message; CI checks
it.

Why squash and not rebase:

* One pull request is one reviewed change, which is what "`main` holds only
  approved code" means.
* commitizen derives the version bump and `CHANGELOG.md` from the commits on
  `main`. With squash, that is one entry per pull request instead of one per
  intermediate commit ("wip", "fix typo").
* Branch history can be messy without polluting `main`; `main` stays linear
  and every change can be reverted with a single commit.

Rebase merge would only pay off if every branch commit were meant to be its own
changelog entry.

## Pull request checks

All must pass before merging:

* Pull request title is a conventional commit.
* No personal data: no mails (`.eml`, `.msg`), real documents or `samples/`
  content in the repository (`scripts/check-no-personal-data.sh`).
* ruff (lint and format), pytest, `manage.py makemigrations --check`, and a
  Docker image build (once the application exists).

## Releases

On every merge to `main`, the release workflow runs commitizen:

1. `cz bump` determines the next version from the new commits (SemVer,
   `major_version_zero` keeps us on `0.x` until we decide otherwise), updates
   `pyproject.toml` and `CHANGELOG.md`, commits `bump: version X → Y` and tags
   `vX.Y.Z`.
2. A GitHub Release is created with that version's changelog section.
3. The container image is built and pushed as
   `ghcr.io/fgierlinger/nestlog:X.Y.Z`.

Merges that contain only non-releasing types (`docs`, `ci`, `chore`, ...) do not
create a release.

The bump commit is pushed to `main` by a GitHub App that is the only bypass
actor of the `main` ruleset. Setup, once:

1. Create a GitHub App owned by you with permission *Contents: read and write*,
   install it on this repository only.
2. Store its ID as the variable `RELEASE_APP_ID` and its private key as the
   secret `RELEASE_APP_PRIVATE_KEY` in the repository settings.
3. Add the App as a bypass actor to the `main` ruleset.

## Personal data

This repository is public. Real mails, documents, addresses, the inquiry
mail addresses and API keys never go into it. Keep test mails in `samples/`
(ignored by git) and use invented data in tests and the mockup.
