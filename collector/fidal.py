"""Conservative import from the public FIDAL road-race calendar."""

import logging
import re
import time
from datetime import date
from decimal import Decimal
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

BASE = "https://www.fidal.it"
LOGGER = logging.getLogger(__name__)
MAX_MONTHS = 13
MONTH_PAUSE_SECONDS = 0.25
HEADERS = ("data", "livello", "denominazione", "tipologia", "località")
SOURCE_ID = re.compile(r"/(COD\d+)/?$", re.I)
CANCELLED = re.compile(r"\bannullat[aoei]\b|\bcancellat[aoei]\b|\bsoppress[aoei]\b", re.I)
AVOID = re.compile(
    r"\b(?:marcia|race\s*walk(?:ing)?|nordic\s*walking|camminata|staffett[ae]|"
    r"relay|cross\s+country|trail|vertical|a\s+tappe|su\s+pista)\b|"
    r"\b(?:solo|riservat[ao])\s+(?:agli?\s+|alle?\s+)?(?:atleti\s+)?(?:élite|elite)\b|"
    r"\bBOclassic\b",  # Organiser's public amateur race is 5K, not its elite 10K.
    re.I,
)
NUMBER = r"\d{1,3}(?:[.,]\d{1,4})?"
DISTANCE_LIST = re.compile(
    rf"(?<![\d.,x×])(?P<km>{NUMBER}(?:\s*[/+&]\s*{NUMBER})*)\s*(?:km|chilometr[io])\b",
    re.I,
)
ITALIAN_PROVINCES = frozenset("""
AG AL AN AO AP AQ AR AT AV BA BG BI BL BN BO BR BS BT BZ CA CB CE CH CI CL CN CO
CR CS CT CZ EN FC FE FG FI FM FR GE GO GR IM IS KR LC LE LI LO LT LU MB MC ME MI
MN MO MS MT NA NO NU OG OR OT PA PC PD PE PG PI PN PO PR PT PU PV PZ RA RC RE RG
RI RM RN RO SA SI SO SP SR SS SU SV TA TE TN TO TP TR TS TV UD VA VB VC VE VI VR
VS VT VV
""".split())


def distance_key(km):
    """Stable distance identity (not the rounded display label)."""
    if km == Decimal("21.0975"):
        return "half"
    if km == Decimal("42.195"):
        return "marathon"
    return format(km.normalize(), "f")


def _race_date(label, year, month):
    # Multi-day festival listings do not identify the start day of each distance.
    date_match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", label)
    if not date_match or int(date_match[2]) != month:
        return None
    try:
        return date(year, month, int(date_match[1]))
    except ValueError:
        return None


def _city(label):
    # Last field is a provincial code, parenthesised or plain. Reject overseas
    # FIDAL listings (e.g. location ending in '--').
    city_match = re.fullmatch(r"(.+?)\s*(?:\(([A-Z]{2})\)|\s+([A-Z]{2}))", label)
    if not city_match or (city_match[2] or city_match[3]) not in ITALIAN_PROVINCES:
        return None
    city = city_match[1].strip()
    return (city, city_match[2] or city_match[3]) if city and city.lower() != "sedi varie" else None


def _source(href):
    parsed = urlsplit(urljoin(BASE, href or ""))
    if parsed.scheme not in ("http", "https") or parsed.netloc not in ("www.fidal.it", "fidal.it"):
        return None
    path = unquote(parsed.path)
    match = SOURCE_ID.search(path)
    if not path.startswith("/calendario/") or not match:
        return None
    return match[1].upper(), BASE + quote(path.rstrip("/"), safe="/-._~()")


def _distances(annotation):
    distances = set()
    for match in DISTANCE_LIST.finditer(annotation):
        for number in re.split(r"[/+&]", match["km"]):
            km = Decimal(number.strip().replace(",", "."))
            if Decimal("0.1") <= km <= Decimal("1000"):
                distances.add(km)
    return sorted(distances)


def _check_select(soup, name, expected):
    options = soup.select(f'select[name="{name}"] option[selected]')
    if len(options) != 1 or options[0].get("value", "") != expected:
        # A select whose empty option is the browser default may omit selected.
        if expected or options or not soup.select_one(f'select[name="{name}"] option[value=""]'):
            raise ValueError(f"FIDAL: unexpected {name} filter")


def parse_fidal_month(html, year, month, today, *, level="COD"):
    """Read only explicitly measured road records and explicit cancellations."""
    soup = BeautifulSoup(html, "html.parser")
    for name, value in (("anno", str(year)), ("mese", str(month)), ("new_tipo", "6"), ("livello", level)):
        _check_select(soup, name, value)

    tables = [
        table for table in soup.select(".table_btm table")
        if tuple(th.get_text(" ", strip=True).casefold() for th in table.select("thead th") if th.get_text(strip=True)) == HEADERS
    ]
    if len(tables) != 1:
        raise ValueError("FIDAL: expected road calendar table not found")
    table = tables[0]
    rows = table.select("tbody > tr")
    active = {}
    cancelled = set()

    for row in rows:
        cells = row.find_all("td", recursive=False)
        if len(cells) != 6:
            # Empty legitimate table notices are sometimes a single colspan.
            if len(cells) == 1 and cells[0].has_attr("colspan") and re.search(
                r"nessun[aoe]?\s+(?:gara|manifestazione|risultat[oi])|nessun evento",
                cells[0].get_text(" ", strip=True), re.I,
            ):
                continue
            raise ValueError("FIDAL: unexpected road calendar row")
        if cells[4].get_text(" ", strip=True).upper() != "STRADA":
            continue
        link = cells[3].find("a", href=True)
        if not link:
            raise ValueError("FIDAL: road listing without detail link")
        origin = _source(link["href"])
        if not origin:
            raise ValueError("FIDAL: unrecognised event link")
        source_id, source_url = origin
        title = link.get_text(" ", strip=True)
        note = " ".join(tag.get_text(" ", strip=True) for tag in cells[3].select("font"))
        if CANCELLED.search(title) or re.match(r"^\s*(?:gara\s+)?(?:annullat[aoei]|cancellat[aoei])\b", note, re.I):
            cancelled.add(source_id)
            continue
        if not title or AVOID.search(f"{title} {note}") or re.search(r"\brinviat[aoei]\b|\bda\s+(?:definire|approvare|confermare)\b", f"{title} {note}", re.I):
            continue
        event_day = _race_date(cells[1].get_text(" ", strip=True), year, month)
        location = _city(cells[5].get_text(" ", strip=True))
        if not event_day or event_day < today or not location:
            continue
        city, province = location
        named = _distances(title)
        if re.search(r"[-–]\s*miglio giovanile\s*$", title, re.I) and not named:
            continue
        for km in _distances(note):
            if named and not any(abs(km-declared) < Decimal("0.15") for declared in named):
                # An exact distance in the title conflicts with the listing's
                # annotation. Leave the event for a manual organizer check.
                continue
            distance = distance_key(km)
            key = f"fidal-{source_id.lower()}-{distance}"
            active[key] = dict(
                id=key, title=title, city=city, province=province, country="Italia", date=event_day.isoformat(),
                distance=distance, distanceKm=float(km), source=source_url,
                sourceId=source_id, provider="fidal",
            )
    return [race for race in active.values() if race["sourceId"] not in cancelled], cancelled


def fetch_fidal(fetch, today: date):
    """Read this month plus twelve future months, without treating errors as removals.

    The caller supplies its timeout-aware, publicly accessible HTTP fetcher.
    A temporarily unavailable month is skipped and reported. Explicit cancellation
    is the only negative signal; rows absent from the source remain untouched.
    """
    running = {}
    cancelled = set()
    validated = 0
    for offset in range(MAX_MONTHS):
        index = today.year * 12 + today.month - 1 + offset
        year, month = divmod(index, 12)
        month += 1
        query = urlencode({
            "anno": year, "livello": "COD", "mese": month, "new_categoria": "",
            "new_regione": "", "new_tipo": "6", "submit": "Invia",
        })
        try:
            rows, withdrawn = parse_fidal_month(fetch(f"{BASE}/calendario.php?{query}"), year, month, today)
        except (OSError, ValueError) as error:
            LOGGER.warning("FIDAL %04d-%02d not imported: %s", year, month, error)
        else:
            validated += 1
            running.update((row["id"], row) for row in rows)
            cancelled.update(withdrawn)
        if offset < MAX_MONTHS - 1:
            time.sleep(MONTH_PAUSE_SECONDS)
    if not validated:
        raise ValueError("FIDAL: no validated calendar months")
    return [race for race in running.values() if race["sourceId"] not in cancelled], cancelled
