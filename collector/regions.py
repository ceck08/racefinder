"""Lookup of Italian regions from the public ANPR municipality registry."""
import csv
import io
import re
import unicodedata
from collections import defaultdict

ANPR_URL = (
    "https://raw.githubusercontent.com/italia/anpr/master/src/archivi/"
    "ANPR_archivio_comuni.csv"
)
REGIONS = dict(zip(
    (f"{i:02d}" for i in range(1, 21)),
    (
        "Piemonte", "Valle d’Aosta", "Lombardia", "Trentino-Alto Adige",
        "Veneto", "Friuli-Venezia Giulia", "Liguria", "Emilia-Romagna",
        "Toscana", "Umbria", "Marche", "Lazio", "Abruzzo", "Molise",
        "Campania", "Puglia", "Basilicata", "Calabria", "Sicilia", "Sardegna",
    ),
))


def key(value):
    ascii_case = "".join(
        c for c in unicodedata.normalize("NFD", value.casefold()) if not unicodedata.combining(c)
    )
    return re.sub(r"[^a-z0-9]+", " ", ascii_case).strip()


def load_regions(data):
    municipalities, provinces = defaultdict(set), defaultdict(set)
    decoded = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(decoded))
    for record in reader:
        if record.get("DATACESSAZIONE") != "9999-12-31":
            continue
        region = REGIONS.get(record.get("IDREGIONE", "").zfill(2))
        if not region:
            continue
        province = record.get("SIGLAPROVINCIA", "").strip().upper()
        if province:
            provinces[province].add(region)
        for field in ("DENOMINAZIONE_IT", "DENOMTRASLITTERATA", "ALTRADENOMINAZIONE", "ALTRADENOMTRASLITTERATA"):
            name = key(record.get(field) or "")
            if name:
                municipalities[name].add(region)
    if len(municipalities) < 5000 or len(provinces) < 80:
        raise ValueError("Registro ANPR incompleto o struttura non riconosciuta")
    return municipalities, provinces


def assign_regions(races, mapping):
    municipalities, provinces = mapping
    filled = 0
    for race in races:
        if race["country"] != "Italia" or race.get("region"):
            continue
        raw = race.get("city") or ""
        prov = race.get("province") or ""
        if not prov:
            m = re.search(r"\\(([A-Z]{2})\\)\\s*$", raw)
            if m:
                prov = m[1]
        prov_set = provinces.get(prov.upper(), set())
        city_set = municipalities.get(key(re.sub(r"\\s*\\([A-Z]{2}\\)\\s*$", "", raw)), set())
        if prov_set and city_set and not prov_set.intersection(city_set):
            continue
        exact = prov_set or city_set
        if not exact and "/" in raw:
            parts = [municipalities.get(key(x), set()) for x in raw.split("/")]
            if parts and all(parts):
                exact = set.union(*parts)
        if len(exact) == 1:
            race["region"] = next(iter(exact))
            filled += 1
    return filled
