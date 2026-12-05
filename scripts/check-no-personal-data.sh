#!/bin/sh
# Fail if tracked files look like personal data: mails, samples, real documents.
# PDFs and images are only allowed under explicitly listed fixture/mockup paths.
set -eu

bad=$(git ls-files | grep -Ei '(^|/)samples/|\.(eml|msg|mbox)$|\.(pdf|jpe?g|png|heic|docx?)$' \
  | grep -Ev '^(mockup|tests/fixtures|nestlog/static)/' || true)

if [ -n "$bad" ]; then
  echo "Possible personal data in the repository:" >&2
  echo "$bad" >&2
  echo "Use invented data under tests/fixtures/ or mockup/ instead." >&2
  exit 1
fi
echo "No personal data found."
