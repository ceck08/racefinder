import unittest
from unittest.mock import patch
from collect import aims_distances, synchronize
from regions import assign_regions


def race(rid, title="Corsa di prova", **values):
    return {"id":rid,"title":title,"date":"2027-01-21","city":"Milano","country":"Italia",
            "source":"https://www.fidal.it/calendario/corsa/COD99999","distance":"10","distanceKm":10,**values}


class TestMerge(unittest.TestCase):
    def test_exact_authoritative_redate_preserves_id_and_website_but_not_old_signup(self):
        old = race("preserve", website="https://example.com",registration={"status":"open"})
        newest = race("new",date="2027-02-02",sourceId="COD99999",provider="fidal")
        rows,(new, changed, removed)=synchronize([old],[newest],[],set(),"2026-12-06")
        self.assertEqual((new,changed,removed),(0,1,0))
        self.assertEqual(rows[0]["id"],"preserve")
        self.assertEqual(rows[0]["date"],"2027-02-02")
        self.assertNotIn("registration",rows[0])
        self.assertEqual(rows[0]["website"],"https://example.com")

    def test_confirmed_cancellation_and_different_distances_or_formulas(self):
        shared = {"source":"https://aims-worldrunning.org/races/99999.html","provider":"aims"}
        old = race("cancel")
        existing = race("both",competition="both",**shared)
        feed = [race("incoming"), race("fifteen",distance="15",distanceKm=15,**shared)]
        rows,_=synchronize([old,existing],[],feed,{"COD99999"},"2026-12-06")
        self.assertEqual({row["id"] for row in rows},{"both","fifteen"})

    def test_no_guess_and_road_distance_categories(self):
        self.assertEqual(aims_distances("Corsa verde",{"R"}),[])
        self.assertEqual(aims_distances("Corsa 5K, 15 km e 10.5 km",{"H","M","R"}),[5.0,10.5,15.0,21.0975,42.195])

    def test_region_only_if_verified_and_not_ambiguous(self):
        a,b,c = race("a"),race("b",city="Comune fittizio"),race("c",city="Milano",province="TO")
        self.assertEqual(assign_regions([a,b,c],({"milano":{"Lombardia"}},{"TO":{"Piemonte"}})),1)
        self.assertEqual(a["region"],"Lombardia")
        self.assertNotIn("region",b)
        self.assertNotIn("region",c)
