"""Invented .ods files with the structure of Statistik Austria's Baugrundstückspreise (2025).

One sheet per province; four title/header rows; a district row ("Bezirksdurchschnitt")
followed by its municipalities; a source note at the end. Values use a decimal comma
and a space as thousands separator ("1 345,4").
"""

import io
import zipfile
from xml.sax.saxutils import escape

SHEETS = {
    "Niederösterreich": [
        ("321", "Tulln", "", "Bezirksdurchschnitt", "237,5"),
        ("", "", "32135", "Tulln an der Donau", "346,2"),
        ("", "", "32144", "Zwentendorf an der Donau", "98,4"),
        ("306", "Baden", "", "Bezirksdurchschnitt", "289,0"),
        ("", "", "30628", "Pfaffstätten", "512,7"),
    ],
    "Salzburg": [
        ("501", "Salzburg(Stadt)", "", "Bezirksdurchschnitt", "1 345,4"),
        ("", "", "50101", "Salzburg", "1 345,4"),
    ],
}
NOTE = (
    "Q: STATISTIK AUSTRIA. Erstellt am 28.05.2026. - Datenbasis 2021-2025. "
    "Alle Ergebnisse sind geometrische Mittel."
)
CELL = '<table:table-cell office:value-type="string"><text:p>{}</text:p></table:table-cell>'


def _row(*values):
    cells = "".join(CELL.format(escape(v)) if v else "<table:table-cell/>" for v in values)
    return f"<table:table-row>{cells}</table:table-row>"


def land_price_ods(sheets=SHEETS, header=("B.Nr.", "Bezirk", "G. Nr.", "Gemeinde", "Euro/m²")):
    tables = []
    for name, rows in sheets.items():
        body = [
            _row("Grundstückspreise Bezirke und Gemeinden"),
            _row("Durchschnittspreise pro Quadratmeter Baugrundstück"),
            _row(name),
            _row(*header),
            *(_row(*r) for r in rows),
            _row(NOTE),
        ]
        tables.append(f'<table:table table:name="{escape(name)}">{"".join(body)}</table:table>')
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        f"<office:body><office:spreadsheet>{''.join(tables)}</office:spreadsheet></office:body>"
        "</office:document-content>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as ods:
        ods.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        ods.writestr("content.xml", content)
    return buffer.getvalue()
