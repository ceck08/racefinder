#!/usr/bin/env python3
"""Aggiorna RaceFinder dai calendari ufficiali FIDAL e AIMS.

Le distanze sono riportate se esplicite nelle fonti. Le schede manuali e i
preferiti restano stabili. Una risposta vuota o non riconosciuta non cancella
le gare: un annullamento richiede un riferimento federale esplicito.
"""
import json, re, sys, time, unicodedata, urllib.request
from urllib.parse import urljoin, urlsplit
from datetime import date, timedelta
from pathlib import Path

from bs4 import BeautifulSoup

from websites import extract_website
from fidal import fetch_fidal
from regions import ANPR_URL, assign_regions, load_regions

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "docs" / "races.json"
AIMS_URL = "https://aims-worldrunning.org/calendar.html"
TODAY = date.today().isoformat()

EUROPE = {
    "ITA": "Italia", "FRA": "Francia", "ESP": "Spagna", "GER": "Germania",
    "POR": "Portogallo", "GBR": "Regno Unito", "IRL": "Irlanda", "NED": "Paesi Bassi",
    "BEL": "Belgio", "SUI": "Svizzera", "AUT": "Austria", "POL": "Polonia",
    "CZE": "Cechia", "SVK": "Slovacchia", "HUN": "Ungheria", "CRO": "Croazia",
    "SLO": "Slovenia", "SRB": "Serbia", "GRE": "Grecia", "BUL": "Bulgaria",
    "ROU": "Romania", "TUR": "Turchia", "UKR": "Ucraina", "NOR": "Norvegia",
    "SWE": "Svezia", "DEN": "Danimarca", "FIN": "Finlandia", "ISL": "Islanda",
    "EST": "Estonia", "LAT": "Lettonia", "LTU": "Lituania", "MLT": "Malta",
    "CYP": "Cipro", "LUX": "Lussemburgo", "MON": "Monaco", "ALB": "Albania",
    "BIH": "Bosnia ed Erzegovina", "MKD": "Macedonia del Nord", "MNE": "Montenegro",
    "GEO": "Georgia", "ARM": "Armenia", "ISR": "Israele", "SMR": "San Marino",
}
MONTHS = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
          "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12}


def slug(text):
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60]


def norm(text):
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def fetch(url, timeout=16):
    req = urllib.request.Request(url, headers={"User-Agent": "RaceFinder collector (catalogo gare pubblico)"})
    return urllib.request.urlopen(req, timeout=timeout).read()


def distance_label(km):
    if abs(km - 21.0975) < 0.01:
        return "half"
    if abs(km - 42.195) < 0.01:
        return "marathon"
    return format(km, ".8g")


def race_km(race):
    try:
        if race.get("distanceKm"):
            return float(race["distanceKm"])
        key = race["distance"]
        if key == "half":
            return 21.0975
        if key == "marathon":
            return 42.195
        return float(key)
    except (KeyError, TypeError, ValueError):
        return None


def aims_distances(title, categories):
    km = set()
    if "H" in categories:
        km.add(21.0975)
    if "M" in categories:
        km.add(42.195)
    for value, units in re.findall(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,4})?)\s*(km|k|miles?|mi)\b", title, re.I):
        number = float(value.replace(",", "."))
        if units.lower().startswith("mi"):
            number = round(number * 1.609344, 6)
        if not 0.5 <= number <= 300:
            continue
        if "H" in categories and abs(number - 21.0975) < 0.15:
            continue
        if "M" in categories and abs(number - 42.195) < 0.25:
            continue
        km.add(number)
    return sorted(km)


def parse_aims(html):
    soup = BeautifulSoup(html, "html.parser")
    if not soup.select_one(".calendar-month-header") or not soup.select_one(".calendar-item"):
        raise ValueError("Struttura del calendario AIMS non riconosciuta")
    races, year, month = [], None, None
    for el in soup.select(".calendar-month-header, .calendar-item"):
        if "calendar-month-header" in el.get("class", []):
            m = re.search(r"([A-Za-z]+)\s+(\d{4})", el.get_text(" ", strip=True))
            if m and m.group(1).lower() in MONTHS:
                month, year = MONTHS[m.group(1).lower()], int(m.group(2))
            else:
                year = month = None
            continue
        date_el = el.select_one(".calendar-date")
        if not date_el or "calendar-date-ok" not in date_el.get("class", []):
            continue
        day_m = re.fullmatch(r"\s*(\d{1,2})\s*", date_el.get_text())
        if not day_m or not year:
            continue
        link = el.select_one(".calendar-race-name a[href]")
        code_el = el.select_one(".calendar-country-code a")
        sup = el.select_one(".calendar-supinfo")
        if not link or not code_el or not sup:
            continue
        code = code_el.get_text(strip=True)
        if code not in EUROPE:
            continue
        title = link.get_text(" ", strip=True)
        if re.search(r"\b(trail|fell running|race walk|racewalk|cross country|relay)\b", title, re.I):
            continue
        if re.search(r"\b(BOclassic|elite only|elite invitational)\b", title, re.I):
            continue
        categories = set(re.findall(r"(?<![A-Z])[MHUR](?![A-Z])", sup.get_text(" ", strip=True).replace(code, "")))
        if not categories.intersection({"M", "H", "R", "U"}):
            continue
        try:
            race_date = date(year, month, int(day_m.group(1))).isoformat()
        except ValueError:
            continue
        source = urljoin(AIMS_URL, link["href"])
        if urlsplit(source).scheme != "https" or urlsplit(source).hostname not in {"aims-worldrunning.org", "www.aims-worldrunning.org"}:
            continue
        for km in aims_distances(title, categories):
            key = distance_label(km)
            races.append({"title": title, "country": EUROPE[code], "date": race_date,
                          "source": source, "provider": "aims", "distanceKm": km,
                          "id": f"aims-{slug(title)}-{race_date}-{key}", "distance": key})
    if not races:
        raise ValueError("AIMS non ha restituito gare europee utilizzabili; conservato il catalogo esistente")
    return races


def guess_city(title, known_cities):
    t = norm(title)
    for city in sorted(known_cities, key=len, reverse=True):
        if re.search(rf"\b{re.escape(norm(city))}\b", t):
            return city
    return None


def slot(race):
    """Distinguish editions, countries and measured distances."""
    km = race_km(race)
    return race["date"], race["country"], distance_label(km) if km else race["distance"]


def source_key(race):
    source = race.get("source") or ""
    url = urlsplit(source)
    return url.hostname, url.path.rstrip("/"), slot(race)


def fidal_id(race):
    code = race.get("sourceId")
    if code and re.fullmatch(r"COD\d+", code):
        return code
    src = urlsplit(race.get("source") or "")
    host = src.hostname or ""
    if host == "fidal.it" or host.endswith(".fidal.it"):
        m = re.search(r"/(COD\d+)/?$", src.path)
        if m:
            return m[1]
    return None


def event_name(title):
    # FIDAL uses Roman ordinals before a title; past imports sometimes
    # appended the same ordinal or wrote it as "7a".
    title = re.sub(r"^\s*(?:[IVXLCDM]+\^|[0-9]+[aª°^])\s*", "", title, flags=re.I)
    title = re.sub(r"\s+[IVXLCDM]+\s*$", "", title)
    title = re.sub(r"\b(\d+)\s*k(?:m)?\b", r"\1k", title, flags=re.I)
    return re.sub(r"^(?:la|il|lo) ", "", norm(title))


def same_title(left, right):
    left, right = event_name(left), event_name(right)
    return left == right or (
        len(left) > 8 and len(right) > 8
        and (f" {left} " in f" {right} " or f" {right} " in f" {left} ")
    )


def plausible_duplicate(race, existing):
    left, right = race.get("competition"), existing.get("competition")
    if left and right and left != right and "both" not in (left, right):
        return False
    if slot(race) != slot(existing):
        return False
    if race.get("source") and source_key(race) == source_key(existing):
        return True
    if not same_title(race["title"], existing["title"]):
        return False
    if race.get("city") and existing.get("city"):
        # Don't collapse genuinely different same-day events in different cities
        # on title similarity alone.
        return norm(race["city"]) == norm(existing["city"])
    return True


def matching_fidal(race, existing):
    left, right = race.get("competition"), existing.get("competition")
    if left and right and left != right and "both" not in (left, right):
        return False
    if slot(race)[1:] != slot(existing)[1:]:
        return False
    code = fidal_id(race)
    if code and code == fidal_id(existing):
        return True
    if existing["date"] == race["date"]:
        return plausible_duplicate(race, existing)
    # Update old exact name/city entries from the same year, not guessed matches.
    if not (race.get("city") and existing.get("city")):
        return False
    left, right = date.fromisoformat(race["date"]), date.fromisoformat(existing["date"])
    return (left.year == right.year and abs((left-right).days) <= 45
            and norm(race["city"]) == norm(existing["city"])
            and event_name(race["title"]) == event_name(existing["title"]))


def synchronize(races, incoming_fidal, incoming_aims, cancelled, today):
    before = len(races)
    prune_before = (date.fromisoformat(today) - timedelta(days=7)).isoformat()
    races = [r for r in races if r["date"] >= prune_before and fidal_id(r) not in cancelled]
    removed = before - len(races)
    added = updated = 0
    known_cities = {r["city"] for r in races if r.get("city")}
    for r in incoming_fidal:
        if r["date"] < today or fidal_id(r) in cancelled:
            continue
        matches = [item for item in races if matching_fidal(r, item)]
        exact = [item for item in matches if fidal_id(item) == fidal_id(r)]
        match = exact[0] if len(exact) == 1 else matches[0] if len(matches) == 1 else None
        if match is not None:
            previous = match.copy()
            # Preserve organizer details and favorites. Replace the stale federal
            # PDF or exact federal record with the current federation detail.
            match.update(sourceId=r["sourceId"], distanceKm=r["distanceKm"], distance=r["distance"])
            if not match.get("city"):
                match["city"] = r.get("city")
            if r.get("province"):
                match["province"] = r["province"]
            host = urlsplit(match.get("source") or "").hostname or ""
            if host == "fidal.it" or host.endswith(".fidal.it"):
                match["source"] = r["source"]
                match["provider"] = "fidal"
            if match["date"] != r["date"]:
                # Avoid displaying a previously verified form for an old date.
                match["date"] = r["date"]
                match.pop("registration", None)
            updated += previous != match
            continue
        if any(item["id"] == r["id"] or plausible_duplicate(r, item) for item in races):
            continue
        races.append({**r, "addedAt": today})
        added += 1
        if r.get("city"):
            known_cities.add(r["city"])
    for r in incoming_aims:
        if r["date"] < today or any(item["id"] == r["id"] or plausible_duplicate(r, item) for item in races):
            continue
        # AIMS race-detail URLs identify an event independently of the edition date.
        host, path, _ = source_key(r)
        prev = [
            item for item in races
            if (item.get("provider") == "aims" or item["id"].startswith("aims-"))
            and not fidal_id(item) and slot(item)[1:] == slot(r)[1:]
            and source_key(item)[:2] == (host, path)
            and item["date"][:4] == r["date"][:4]
            and abs((date.fromisoformat(item["date"]) - date.fromisoformat(r["date"])).days) <= 45
        ]
        if len(prev) == 1:
            prev[0].update(date=r["date"], distanceKm=r["distanceKm"], distance=r["distance"])
            prev[0].pop("registration", None)
            updated += 1
            continue
        city = guess_city(r["title"], known_cities)
        races.append({**r, **({"city": city} if city else {}), "addedAt": today})
        added += 1
    return races, (added, updated, removed)


def enrich_aims(races, fetcher, max_pages=12, budget_seconds=28):
    # Bound external lookups and only accept an explicit published website.
    # A missing website never invents an organizer or a registration link.
    targets = {}
    cutoff = TODAY
    for race in races:
        if race.get("website") or race["date"] < cutoff:
            continue
        url = race.get("source", "")
        host = urlsplit(url).hostname
        if host not in {"aims-worldrunning.org", "www.aims-worldrunning.org"}:
            continue
        if url not in targets and len(targets) >= max_pages:
            continue
        targets.setdefault(url, []).append(race)
    deadline = time.monotonic() + budget_seconds
    for url, batch in targets.items():
        if time.monotonic() >= deadline:
            break
        try:
            site = extract_website(fetcher(url))
            if site:
                for r in batch:
                    r["website"] = site
        except Exception as exc:
            print(f"AIMS: pagina non disponibile ({url}): {exc}", file=sys.stderr)
        time.sleep(0.25)


def main():
    races = json.loads(CATALOG.read_text())
    fidal, aims, cancelled, errors = [], [], set(), []
    try:
        fidal, cancelled = fetch_fidal(fetch, date.fromisoformat(TODAY))
    except Exception as exc:
        errors.append(f"FIDAL: {exc}")
    try:
        aims = parse_aims(fetch(AIMS_URL))
    except Exception as exc:
        errors.append(f"AIMS: {exc}")
    for error in errors:
        print(f"::warning::{error}", file=sys.stderr)
    print(f"Fonti: {len(fidal)} schede FIDAL, {len(aims)} schede AIMS")
    if len(errors) == 2:
        print("Nessuna fonte aggiornata; catalogo preservato.", file=sys.stderr)
        return 1
    result, (added, updated, removed) = synchronize(races, fidal, aims, cancelled, TODAY)
    if aims:
        enrich_aims(result, lambda url: fetch(url, timeout=6))
    try:
        labels = assign_regions(result, load_regions(fetch(ANPR_URL)))
        print(f"Regioni assegnate da ANPR: {labels}")
    except Exception as exc:
        print(f"::warning::ANPR non disponibile, regioni già archiviate conservate: {exc}", file=sys.stderr)
    result.sort(key=lambda r: (r["date"], r["title"], r["id"]))
    new_content = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    if new_content != CATALOG.read_text():
        CATALOG.write_text(new_content)
    print(f"Catalogo: {len(races)} → {len(result)}; aggiunte {added}, aggiornate {updated}, ritirate {removed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
