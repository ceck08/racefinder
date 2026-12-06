import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fidal import fetch_fidal, parse_fidal_month


def entry(cod, title, note, *, day="20/01", city="Licata (AG)", kind="STRADA"):
    return (
        f'<tr><td></td><td><b>{day}</b></td><td><abbr>N</abbr></td>'
        f'<td><a href="/calendario/II^-Prova/{cod}">{title}</a><br><font>{note}</font></td>'
        f'<td>{kind}</td><td>{city}</td></tr>'
    )


def page(rows, year=2027, month=1, level="COD"):
    options = "".join(
        f'<select name="{name}"><option value="{value}" selected>selection</option></select>'
        for name, value in (("anno", year), ("mese", month), ("new_tipo", 6), ("livello", level))
    )
    return (
        f'{options}<div class="table_btm"><table><thead><tr><th></th><th>Data</th>'
        '<th>Livello</th><th>Denominazione</th><th>Tipologia</th><th>Località</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>'
    )


class FidalTests(unittest.TestCase):
    def test_exact_distances_and_stable_source(self):
        rows, cancelled = parse_fidal_month(page([
            entry("COD11", "Milano evento", "5/10 km, 15,5 km, 21.0975km e 42,195km"),
            entry("COD12", "Roma evento", "1609 m", city="Roma RM"),
            entry("COD13", "Gara senza distanza", "validazione richiesta"),
        ]), 2027, 1, date(2027, 1, 1))
        self.assertEqual([x["distance"] for x in rows], ["5", "10", "15.5", "half", "marathon"])
        self.assertEqual([x["distanceKm"] for x in rows], [5, 10, 15.5, 21.0975, 42.195])
        self.assertEqual({x["sourceId"] for x in rows}, {"COD11"})
        self.assertEqual(len({x["id"] for x in rows}), 5)
        self.assertTrue(all(x["source"] == "https://www.fidal.it/calendario/II%5E-Prova/COD11" for x in rows))
        self.assertEqual(cancelled, set())

    def test_invalid_nonroad_and_cancelled_not_active(self):
        rows, cancelled = parse_fidal_month(page([
            entry("COD20", "Annullata - gara", "10km"),
            entry("COD20", "Gara duplicated from stale row", "10km"),
            entry("COD21", "Gara rinviata", "10km"),
            entry("COD22", "Campionato di marcia", "10km"),
            entry("COD23", "Staffetta 10 km", "10km"),
            entry("COD24", "Gara", "10km", kind="MARCIA SU STRADA"),
            entry("COD25", "Gara", "10km", kind="TRAIL"),
            entry("COD26", "BOclassic", "10km"),
            entry("COD27", "Gara", "10km", city="Helsinki --"),
            entry("COD28", "Gara", "10km", day="42/01"),
            entry("COD29", "Gara", "10km", day="02/01"),
            entry("COD30", "Gara valida su strada", "10km", city="Roma RM"),
            entry("COD31", "Festival con partenza non specificata", "10km", day="20-21/01"),
            entry("COD32", "Gara con annotazione incoerente - 30KM", "10km"),
        ]), 2027, 1, date(2027, 1, 10))
        self.assertEqual([x["sourceId"] for x in rows], ["COD30"])
        self.assertEqual(rows[0]["date"], "2027-01-20")
        self.assertEqual(rows[0]["city"], "Roma")
        self.assertEqual(rows[0]["province"], "RM")
        self.assertEqual(cancelled, {"COD20"})

    def test_validation_fails_closed(self):
        with self.assertRaises(ValueError):
            parse_fidal_month("<html>Website temporarily unavailable</html>", 2027, 1, date(2027, 1, 1))
        with self.assertRaises(ValueError):
            parse_fidal_month(page([], month=2), 2027, 1, date(2027, 1, 1))
        with self.assertRaises(ValueError):
            parse_fidal_month(page(["<tr><td>changed structure</td></tr>"]), 2027, 1, date(2027, 1, 1))

    @patch("fidal.time.sleep")
    def test_horizon_rollover_partial_failure_and_cancel(self, _sleep):
        called = []

        def fetch(url):
            q = parse_qs(urlsplit(url).query)
            year, month = int(q["anno"][0]), int(q["mese"][0])
            called.append((year, month))
            if month == 2:
                raise TimeoutError("synthetic transport outage")
            if month == 12:
                return page([entry("COD37", "Future Road", "5km", day="24/12")], year, month)
            if month == 1:
                return page([entry("COD38", "Annullata - gara", "5km", day="24/01")], year, month)
            return page([], year, month)

        with self.assertLogs("fidal", level="WARNING") as logs:
            rows, cancelled = fetch_fidal(fetch, date(2026, 12, 6))
        self.assertTrue(any("2027-02" in msg for msg in logs.output))
        self.assertEqual(len(called), 13)
        self.assertEqual(called[0], (2026, 12))
        self.assertEqual(called[-1], (2027, 12))
        self.assertEqual({x["sourceId"] for x in rows}, {"COD37"})
        self.assertEqual(cancelled, {"COD38"})


if __name__ == "__main__":
    unittest.main()
