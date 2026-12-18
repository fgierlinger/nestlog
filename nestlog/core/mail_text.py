"""The readable text of a mail: the plain part, or the HTML part turned into text.
And the links of its HTML part, which the text alone loses."""

import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

BLOCKS = {"p", "div", "br", "tr", "li", "table", "h1", "h2", "h3", "h4", "blockquote"}
HIDDEN = {"style", "script", "head", "title"}
LINK_SCHEMES = {"http", "https", "mailto", "tel"}


def mail_text(message) -> str:
    body = message.get_body(preferencelist=("plain", "html"))
    if body is None:
        return ""
    try:
        content = body.get_content()
    except (LookupError, UnicodeError):
        return ""
    if body.get_content_type() == "text/html":
        content = html_text(content)
    return _tidy(content)


def mail_links(message) -> list[dict]:
    """Each web, mail and phone link of the HTML part once: {"text", "url"}.
    A link with no words (a logo, an icon) is named by its site."""
    body = message.get_body(preferencelist=("html",))
    if body is None:
        return []
    try:
        content = body.get_content()
    except (LookupError, UnicodeError):
        return []
    parser = _Links()
    parser.feed(content)
    parser.close()
    links, seen = [], set()
    for url, words in parser.links:
        url = url.strip()
        scheme = urlsplit(url).scheme.lower()
        if scheme not in LINK_SCHEMES or url in seen:
            continue
        seen.add(url)
        text = " ".join(words.split())
        if not text:
            text = urlsplit(url).hostname or url.split(":", 1)[-1]
        links.append({"text": text, "url": url})
    return links


def html_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in HIDDEN:
            self.hidden += 1
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.open: list[str] | None = None  # [url, words] of the link being read

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.open = [dict(attrs).get("href") or "", ""]

    def handle_data(self, data):
        if self.open is not None:
            self.open[1] += data

    def handle_endtag(self, tag):
        if tag == "a" and self.open is not None:
            self.links.append((self.open[0], self.open[1]))
            self.open = None


def _tidy(text: str) -> str:
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
