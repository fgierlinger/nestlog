"""Invented pages in the shape of the Ediktsdatei's search result and edict pages."""

FILES = "/edikte/ex/exedi3.nsf/0"


def search_page(*rows) -> bytes:
    """rows: (edict id, link text, "PLZ Ort Straße", category, label)."""
    body = "\n".join(
        f'<tr><td class="zentriert" ><script type="text/javascript">count();</script></td>'
        f'<td data-sort="01.01.2027"><a href="alldoc/{edict}!OpenDocument" '
        f"onClick=\"subOpenXMLWithHistory('alldoc/{edict}');return false;\" "
        f'id="linkalldoc{edict}" class="classalldoc{edict}">{text}</a></td>'
        f"<td>{address}<br>{category}</td><td>{label}</td></tr>"
        for edict, text, address, category, label in rows
    )
    return f"""<html><head><meta charset="utf-8"></head><body>
<span id="suchdatum">Ihre Suche hat <strong><span id="treffer">{len(rows)} Einträge</span>
</strong> gefunden.</span>
<table class="table table-striped" summary="Liste aller Einträge">
<thead><tr><th>Nr.</th><th>Edikt und Datum</th><th>Adresse und Kategorie(n)</th>
<th>Objektbezeichnung</th></tr></thead>
<tbody>
{body}
</tbody></table></body></html>""".encode()


def _row(label, value):
    return (
        f'<div class="row"><span class="col-sm-3 text-right">{label}</span>'
        f'<p class="col-sm-9">{value}</p></div>'
    )


def _upload(label, value):
    return (
        f'<div class="row">\n<span class="col-sm-3 text-right"><strong>{label}</strong></span>\n'
        f'<p class="col-sm-9">{value}</p></div>\n'
    )


def edict_page(
    kind="Versteigerung",
    label="Einfamilienhaus mit Garten",
    court="BG Beispielstadt (999)",
    case="12 E 34/26k",
    changed="10.12.2026",
    when="am 14.01.2027 um 09:30 Uhr",
    former="",
    place="Bezirksgericht Beispielstadt, Saal 3",
    register="99001&nbsp;Beispielsdorf",
    ez="123",
    blnr="",
    street="Wiesenweg 7",
    town="9999&nbsp;Beispielsdorf",
    category="Einfamilienhaus",
    description="Einfamilienhaus mit Keller, Erdgeschoss und Dachgeschoss, Baujahr 1978.",
    plot="812&nbsp;m&#178;",
    size="142,50&nbsp;m&#178;",
    estimate="320.000,00&nbsp;EUR",
    minimum="160.000,00&nbsp;EUR",
    reports=(("a1", "Gutachten%20Wiesenweg.pdf", "Langgutachten (pdf) (2048 KB)"),),
    plans=(("b1", "Grundriss%20EG.jpg", "Grundriss EG (120 KB)"),),
    photos=(("c1", "IMG_0001.JPG", "th1img_0001.jpg"), ("c2", "IMG_0002.JPG", "th1img_0002.jpg")),
) -> bytes:
    termin = "Neuer Versteigerungstermin:" if former else "Versteigerungstermin:"
    ort = "Neuer Ort:" if former else "Versteigerungsort:"
    rows = [
        _row(
            "Dienststelle:",
            f'<strong>{court}</strong> <a href="https://justiz.gv.at/X">'
            '<span class="glyphicon"></span></a>',
        ),
        _row("Aktenzeichen:", f"<strong>{case}</strong>"),
        _row("wegen:", "<strong>Zwangsversteigerung einer Liegenschaft</strong>"),
        _row("Letzte Änderung am:", changed),
        _row(termin, f"<strong>{when}</strong>"),
        _row(ort, f"<strong>{place}</strong>"),
    ]
    if former:
        rows.append(_row("Ehemaliger Termin:", former))
    rows += [
        _row("Grundbuch:", register),
        _row("EZ:", ez),
        *([_row("BLNr:", blnr)] if blnr else []),
        _row("Liegenschaftsadresse:", street),
        _row("PLZ/Ort:", town),
        _row("Kategorie(n):", category),
        _row("Beschreibung (WE):", description),
        *([_row("Grundstücksgröße:", plot)] if plot else []),
        *([_row("Objektgröße:", size)] if size else []),
        *([_row("Schätzwert:", estimate)] if estimate else []),
        _row("Vadium:", "32.000,00&nbsp;EUR"),
        *([_row("Geringstes Gebot:", minimum)] if minimum else []),
    ]
    uploads = [
        _upload(
            "Kurzgutachten:",
            f'<a href="{FILES}/k0" title="Kurzgutachten (neues Fenster)">Kurzgutachten</a>',
        )
    ]
    if reports:
        uploads.append(
            _upload(
                "Langgutachten:",
                "<br>".join(
                    f'<a href="{FILES}/{doc}/$file/{name}" target="helpwindow">{text}</a>'
                    for doc, name, text in reports
                ),
            )
        )
    uploads.append(_upload("Lageplan:", "nicht verfügbar"))
    if plans:
        uploads.append(
            _upload(
                "Grundriss(e):",
                "<br>".join(
                    f'<a href="{FILES}/{doc}/$file/{name}" target="imgwindow">{text}</a>'
                    for doc, name, text in plans
                ),
            )
        )
    if photos:
        uploads.append(
            _upload(
                "Foto(s):",
                " ".join(
                    f'<a href="{FILES}/{doc}/$file/{name}" target="imgwindow" title="Foto">'
                    f'<img src="{FILES}/{doc}/$file/{thumb}" alt="Foto" width="80" height="58"></a>'
                    for doc, name, thumb in photos
                ),
            )
        )
    return f"""<html><head><meta charset="utf-8"></head><body>
<div id="druckbereich">
<div class="page-header text-center"><h1><small>{kind} - {label}</small></h1></div>
{"".join(rows)}
<!-- Uploads --><hr>
{"".join(uploads)}
<!-- Weiter Edikte zum Fall --><hr><p><strong>Alle Edikte zum Fall:</strong></p>
</div></body></html>""".encode()


def sale_page(
    register="99001",
    ez="123",
    blnr="",
    price="330.000,00",
    published="20.01.2036",
    kind="Zuschlag ohne Überbot",
) -> bytes:
    """A Zuschlag: the property went to the highest bidder."""
    share = f"\n<br>BLNr. {blnr}\n" if blnr else "\n"
    return f"""<html><head><meta charset="utf-8"></head><body>
<div id="druckbereich">
<div class="page-header text-center"><h1><small>{kind} - Einfamilienhaus</small></h1></div>
{_row("Dienststelle:", "<strong>BG Beispielstadt (999)</strong>")}
{_row("Aktenzeichen:", "<strong>12 E 34/26k</strong>")}
{_row("Bekannt gemacht am:", published)}
<!-- Zuschlag --><hr><p>Die Liegenschaft(en) Grundbuch</p>
<div class="row"><span class="col-sm-3 text-right"></span><p class="col-sm-9">
<strong>{register}&nbsp;Beispielsdorf</strong> EZ <strong>{ez}</strong>{share}</p></div>
<p>samt Zubehör wird/werden dem Meistbietenden um das Meistbot von <strong>{price}</strong>&nbsp;EUR
zugeschlagen.</p>
</div></body></html>""".encode()
