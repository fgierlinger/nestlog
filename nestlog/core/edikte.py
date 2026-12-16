"""Reading the Ediktsdatei, where Austrian courts publish their foreclosure auctions.

The site is plain HTML from Lotus Domino. The search lists one edict per row; each edict
has its own page with the values as "label: value" rows and its files as links.
"""

import datetime as dt
import html
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, unquote, urljoin
from zoneinfo import ZoneInfo

BASE = "https://edikte.justiz.gv.at/edikte/ex/exedi3.nsf/"
USER_AGENT = "Mozilla/5.0 (compatible; nestlog; +https://github.com/fgierlinger/nestlog)"
TIMEOUT = 30
VIENNA = ZoneInfo("Europe/Vienna")

# Houses, shares of houses and flats: Ein-, Zwei-, Mehrfamilienhaus, Reihenhaus, Hausanteil,
# Wohnungseigentumsobjekt, Eigentumswohnung, Maisonette, Dachterrassen-, Dachgeschoß- and
# Gartenwohnung.
CATEGORIES = ["EH", "ZH", "MH", "RH", "HAN", "WE", "EW", "MAI", "DTW", "DGW", "GW"]
# Edicts that announce an auction still to come; the others (Zuschlag, Entfall des Termins,
# Schriftliche Anbote) do not.
UPCOMING = {"Versteigerung", "Verschiebung"}


def http_get(url: str) -> tuple[int, bytes]:
    """GET a page or file. HTTP errors are answers; network errors raise OSError."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def search_url() -> str:
    """All auctions of houses and flats in Austria, as many as the site gives (4999)."""
    query = " | ".join(f"[VKat]=({code})" for code in CATEGORIES)
    return (
        f"{BASE}suchedi?SearchView&subf=eex&SearchOrder=4&SearchMax=4999"
        f"&retfields=~VKat={quote(' | '.join(CATEGORIES), safe='|')}"
        f"&ftquery=&query={quote(f'({query})', safe='')}"
    )


def edict_url(edict_id: str) -> str:
    return f"{BASE}alldoc/{edict_id}!OpenDocument"


class EdictParseError(Exception):
    """The page is not what nestlog expects, e.g. because the site changed."""


@dataclass(frozen=True)
class SearchRow:
    edict_id: str
    kind: str
    address: str
    category: str
    label: str

    @property
    def upcoming(self) -> bool:
        return self.kind in UPCOMING


@dataclass(frozen=True)
class Edict:
    edict_id: str
    kind: str
    title: str
    court: str
    case_number: str
    register_key: str
    changed_on: dt.date | None = None
    auction_at: dt.datetime | None = None
    place: str = ""
    street: str = ""
    post_code: str = ""
    town: str = ""
    category: str = ""
    description: str = ""
    plot_area: Decimal | None = None
    living_area: Decimal | None = None
    estimate: int | None = None
    minimum_bid: int | None = None
    sale_price: int | None = None  # the Meistbot of a Zuschlag
    files: list[tuple[str, str, str]] = field(default_factory=list)  # (kind, name, url)
    photo_urls: list[str] = field(default_factory=list)

    @property
    def url(self) -> str:
        return edict_url(self.edict_id)


_ROW = re.compile(
    r'<a href="alldoc/([0-9a-f]{32})!OpenDocument"[^>]*>([^<]*)</a></td>\s*'
    r"<td>(.*?)</td>\s*<td>(.*?)</td>",
    re.S,
)


def parse_search(page: str) -> list[SearchRow]:
    if 'id="treffer"' not in page:
        raise EdictParseError("No search result on the page.")
    rows = []
    for edict_id, link, place, label in _ROW.findall(page):
        address, _, category = place.partition("<br>")
        rows.append(
            SearchRow(
                edict_id=edict_id,
                kind=_text(link).split(" (")[0].strip(),
                address=_text(address),
                category=_text(category),
                label=_text(label),
            )
        )
    return rows


_FIELD = re.compile(
    r'<span class="col-sm-3 text-right">(?:<strong>)?([^<]*?):?(?:</strong>)?</span>\s*'
    r'<p class="col-sm-9">(.*?)</p>',
    re.S,
)
_HEADING = re.compile(r'<div class="page-header[^"]*"><h1><small>(.*?)</small>', re.S)
_LINK = re.compile(r'<a href="(/edikte/[^"]*/\$file/[^"]*)"[^>]*>(.*?)</a>', re.S)
# A Zuschlag names the property in one line:
# "<strong>01008&nbsp;KG</strong> EZ <strong>2240</strong><br>BLNr. 22".
_SOLD_PROPERTY = re.compile(
    r"<strong>(\d+)&nbsp;[^<]*</strong>\s*EZ\s*<strong>(\d+)</strong>(?:\s*<br>\s*BLNr\.\s*(\d+))?"
)
_SALE_PRICE = re.compile(r"Meistbot von\s*<strong>([\d.,]+)</strong>")
_WHEN = re.compile(r"(\d{1,2}\.\d{1,2}\.\d{4})(?:\s+um\s+(\d{1,2})[:.](\d{2}))?")
# Upload rows whose files are worth keeping, and the kind nestlog files them under.
FILE_KINDS = {
    "Langgutachten": "Langgutachten",
    "Anlagen": "Anlagen",
    "Lageplan": "Lageplan",
    "Ortplan": "Ortsplan",
    "Ortsplan": "Ortsplan",
    "Grundriss(e)": "Grundriss",
    "Grundriss": "Grundriss",
}


def parse_edict(page: str, edict_id: str) -> Edict:
    fields: dict[str, str] = {}
    for label, value in _FIELD.findall(page):
        fields.setdefault(_text(label).rstrip(":").strip(), value)
    register, ez = _text(fields.get("Grundbuch", "")), _text(fields.get("EZ", ""))
    blnr = _text(fields.get("BLNr", ""))
    sold = _SOLD_PROPERTY.search(page)
    if (not register or not ez) and sold:
        register, ez, blnr = sold.group(1), sold.group(2), sold.group(3) or ""
    if not register or not ez:
        raise EdictParseError("No land register entry on the edict page.")
    sale_price = _SALE_PRICE.search(page)
    heading = _HEADING.search(page)
    kind, _, title = _text(heading.group(1) if heading else "").partition(" - ")
    post_code, _, town = _text(fields.get("PLZ/Ort", "")).partition(" ")
    description = next(
        (value for label, value in fields.items() if label.startswith("Beschreibung")), ""
    )
    files = [
        (FILE_KINDS[label], unquote(url.rsplit("/", 1)[1]), urljoin(BASE, url))
        for label, value in fields.items()
        if label in FILE_KINDS
        for url, _text_ in _LINK.findall(value)
    ]
    photos = [urljoin(BASE, url) for url, _ in _LINK.findall(fields.get("Foto(s)", ""))]
    return Edict(
        edict_id=edict_id,
        kind=kind.strip(),
        title=title.strip(),
        court=re.sub(r"\s*\(\d+\)$", "", _text(fields.get("Dienststelle", ""))),
        case_number=_text(fields.get("Aktenzeichen", "")),
        register_key="/".join(part for part in (register.split(" ")[0], ez, blnr) if part),
        changed_on=_date(fields.get("Letzte Änderung am") or fields.get("Bekannt gemacht am", "")),
        auction_at=_when(
            fields.get("Neuer Versteigerungstermin") or fields.get("Versteigerungstermin", "")
        ),
        place=_text(fields.get("Neuer Ort") or fields.get("Versteigerungsort", "")),
        street=_text(fields.get("Liegenschaftsadresse", "")),
        post_code=post_code,
        town=town.strip(),
        category=_text(fields.get("Kategorie(n)", "")),
        description=_text(description),
        plot_area=_area(fields.get("Grundstücksgröße")),
        living_area=_area(fields.get("Objektgröße")),
        estimate=_euros(fields.get("Schätzwert")),
        minimum_bid=_euros(fields.get("Geringstes Gebot")),
        sale_price=_euros(sale_price.group(1)) if sale_price else None,
        files=files,
        photo_urls=photos,
    )


def _text(fragment: str) -> str:
    """HTML as plain text: line breaks kept, other tags dropped, spaces tidied."""
    text = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _date(value: str) -> dt.date | None:
    match = _WHEN.search(_text(value))
    return dt.datetime.strptime(match.group(1), "%d.%m.%Y").date() if match else None


def _when(value: str) -> dt.datetime | None:
    match = _WHEN.search(_text(value))
    if not match:
        return None
    day = dt.datetime.strptime(match.group(1), "%d.%m.%Y")
    hour, minute = int(match.group(2) or 0), int(match.group(3) or 0)
    return day.replace(hour=hour, minute=minute, tzinfo=VIENNA)


def _number(value: str | None) -> Decimal | None:
    match = re.search(r"\d[\d.]*(,\d+)?", _text(value or ""))
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def _area(value: str | None) -> Decimal | None:
    return _number(value)


def _euros(value: str | None) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None
