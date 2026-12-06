#!/usr/bin/env python3
"""Estrae il sito ufficiale di una gara dalla sua pagina AIMS.

Cerca un indirizzo web esplicito nella sezione «Contact details».
Non inferisce un sito dal dominio di una email.
"""
import re
from bs4 import BeautifulSoup

BLOCKLIST = (
    "facebook", "instagram", "twitter", "x.com", "youtube", "linkedin", "tiktok",
    "marathon-photos", "runnetglobal", "hiracers", "todotrofeo", "aims-worldrunning",
    "google", "whatsapp", "strava",
)
URL_RE = re.compile(r"(?:https?://)?(?:www\.)[\w.-]+\.[a-z]{2,}(?:/[\w./-]*)?", re.I)


def extract_website(html):
    soup = BeautifulSoup(html, "html.parser")
    marker = soup.find(string=re.compile(r"Contact details", re.I))
    if not marker:
        return None
    block = marker.parent.find_parent()
    if not block:
        return None
    text = block.get_text(" ", strip=True)
    for candidate in URL_RE.findall(text):
        if not any(bad in candidate.lower() for bad in BLOCKLIST):
            return "https://" + candidate.lstrip("/").removeprefix("http://").removeprefix("https://")
    return None
