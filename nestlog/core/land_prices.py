"""Average building-plot prices per municipality from Statistik Austria.

Statistik Austria publishes "Baugrundstückspreise <year>" each May as an .ods file:
one sheet per province, a district row ("Bezirksdurchschnitt") followed by its
municipalities, prices in €/m² (geometric means of 2021-2025 transactions, adjusted
to the latest year). nestlog downloads the file itself; the data is not part of the
repository.
"""

import datetime as dt
import io
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db import transaction

from nestlog.core import willhaben
from nestlog.core.models import LandPrice, LandPriceImport

log = logging.getLogger(__name__)

URL = "https://www.statistik.at/fileadmin/pages/222/Baugrundstueckspreise{year}.ods"
SOURCE = "Statistik Austria, Baugrundstückspreise {year}"
HEADER = ["B.Nr.", "Bezirk", "G. Nr.", "Gemeinde", "Euro/m²"]
DISTRICT_ROW = "Bezirksdurchschnitt"

_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_TEXT_P = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}p"


class LandPriceFormatError(Exception):
    """The file does not have the expected layout; nothing is imported."""


@dataclass(frozen=True)
class Row:
    province: str
    district_code: str
    district: str
    municipality_code: str  # empty for the district average
    municipality: str
    eur_per_m2: Decimal


def update_land_prices(today: dt.date) -> None:
    """Import the next year's file if it is published. Called daily by the scheduler."""
    newest = LandPrice.objects.order_by("-year").values_list("year", flat=True).first()
    candidates = [newest + 1] if newest else [today.year, today.year - 1]
    for year in candidates:
        try:
            status, body = willhaben.http_get(URL.format(year=year))
        except OSError as error:
            _failed(year, f"could not be downloaded: {error}")
            return
        if status == 404:
            continue
        if status != 200:
            _failed(year, f"could not be downloaded: HTTP {status}")
            return
        try:
            rows = parse_land_prices(body)
        except LandPriceFormatError as error:
            _failed(year, f"could not be read: {error}")
            return
        with transaction.atomic():
            LandPrice.objects.all().delete()
            LandPrice.objects.bulk_create(LandPrice(year=year, **vars(r)) for r in rows)
            LandPriceImport.objects.create(year=year, rows=len(rows))
            LandPriceImport.objects.exclude(error="").delete()
        log.info("Imported %d land prices for %s", len(rows), year)
        return
    # Got through, nothing new published: earlier problems are over.
    LandPriceImport.objects.exclude(error="").delete()


def _failed(year: int, error: str) -> None:
    """Shown on the Admin page until a later check gets through."""
    log.warning("Land prices %s %s", year, error)
    LandPriceImport.objects.create(year=year, error=error)


def parse_land_prices(data: bytes) -> list[Row]:
    try:
        root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("content.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as error:
        raise LandPriceFormatError(f"not an .ods file: {error}") from error
    rows = []
    for sheet in root.iter(_TABLE + "table"):
        province = sheet.get(_TABLE + "name", "")
        lines = [
            cells for cells in (_cells(r) for r in sheet.iter(_TABLE + "table-row")) if any(cells)
        ]
        try:
            start = next(i for i, cells in enumerate(lines) if cells[:5] == HEADER) + 1
        except StopIteration:
            raise LandPriceFormatError(f"sheet {province!r} has no header {HEADER}") from None
        district_code = district = ""
        for cells in lines[start:]:
            if len(cells) < 5:
                continue  # the source note at the end
            b_nr, bezirk, g_nr, gemeinde, price = cells[:5]
            if b_nr:
                district_code, district = b_nr, bezirk
            value = _decimal(price)
            if value is None or not district_code:
                raise LandPriceFormatError(f"unexpected row in {province!r}: {cells[:5]}")
            rows.append(
                Row(
                    province=province,
                    district_code=district_code,
                    district=district,
                    municipality_code="" if gemeinde == DISTRICT_ROW else g_nr,
                    municipality="" if gemeinde == DISTRICT_ROW else gemeinde,
                    eur_per_m2=value,
                )
            )
    if not rows:
        raise LandPriceFormatError("no prices found")
    return rows


def _cells(row) -> list[str]:
    cells = []
    for cell in row:
        if cell.tag not in (_TABLE + "table-cell", _TABLE + "covered-table-cell"):
            continue
        repeat = min(int(cell.get(_TABLE + "number-columns-repeated", "1")), 10)
        text = " ".join("".join(p.itertext()) for p in cell.findall(_TEXT_P)).strip()
        cells.extend([text] * repeat)
    while cells and not cells[-1]:
        cells.pop()
    return cells


def _decimal(text: str) -> Decimal | None:
    cleaned = re.sub(r"[\s  ]", "", text).replace(".", "").replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None
