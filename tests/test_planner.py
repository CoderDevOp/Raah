"""Final tests. They use no internet and do not touch your saved journeys.

Run from the main project folder:  python -m unittest discover tests
"""
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))
import requests

from backend import api as app
from backend import build_db, chat, live_apis, storage

# ---------- TEST PLACES ----------
# One address in each of the 18 cities, and the next Monday at least a week away.
PLACES = {name: {"name": name, "lat": lat, "lon": lon} for name, lat, lon in [
    ("Hauz Khas", 28.5498, 77.2078), ("Baga Beach", 15.5574, 73.7510),
    ("Hawa Mahal", 26.9239, 75.8267), ("Park Street", 22.5530, 88.3520),
    ("Bandra", 19.0544, 72.8406), ("Indiranagar", 12.9784, 77.6408),
    ("Charminar", 17.3616, 78.4747), ("Marina Beach", 13.0500, 80.2824),
    ("Shaniwar Wada", 18.5195, 73.8553), ("Sabarmati Ashram", 23.0608, 72.5809),
    ("City Palace", 24.5760, 73.6835), ("Taj Mahal", 27.1751, 78.0421),
    ("Hazratganj", 26.8500, 80.9462), ("Dashashwamedh Ghat", 25.3076, 83.0107),
    ("Rock Garden", 30.7525, 76.8101), ("Golden Temple", 31.6200, 74.8765),
    ("Fort Kochi", 9.9658, 76.2421), ("Hadimba Temple", 32.2483, 77.1805)]}
MONDAY = date.today() + timedelta(days=14 - date.today().weekday())


def request(start, end, **choices):
    return app.PlanRequest(start=PLACES[start], end=PLACES[end], travel_date=MONDAY, **choices)


def minutes(a, b):
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


class PlannerTests(unittest.TestCase):
    # ---------- BEFORE EACH TEST ----------
    # Switch the internet off and use a temporary file for saved journeys.
    def setUp(self):
        offline = patch.object(live_apis.requests, "get", side_effect=requests.ConnectionError)
        folder = tempfile.TemporaryDirectory()
        saved = patch.object(storage, "SAVED_FILE", Path(folder.name) / "test.db")
        self.addCleanup(folder.cleanup)
        for change in (offline, saved):
            change.start()
            self.addCleanup(change.stop)

    # ---------- IS A JOURNEY VALID? ----------
    # Parts must join up, leave enough time to change, and add up to the total.
    def check(self, journey):
        legs, rules = journey["legs"], app.network.rules
        self.assertEqual((legs[0]["from"]["id"], legs[-1]["to"]["id"]), ("START", "END"))
        self.assertEqual(journey["fare"], sum(leg["fare"] for leg in legs))
        for a, b in zip(legs, legs[1:]):
            needed = (rules[a["mode"]]["exit_buffer_min"] if a["mode"] in rules else 0) + (
                rules[b["mode"]]["board_buffer_min"] if b["mode"] in rules else 0)
            # A late trip is boarded from its own station, so skip the check there.
            if not b["delay"]:
                self.assertGreaterEqual(minutes(a["arrive"], b["depart"]), needed)
            self.assertEqual(a["to"]["id"], b["from"]["id"])
        for leg in legs:
            if leg["trip_id"]:
                stop = next(s for s in app.network.stops[leg["trip_id"]]
                            if s["station_id"] == leg["from"]["id"])
                began = datetime.fromisoformat(leg["depart"]) - timedelta(
                    minutes=leg["delay"] + stop["depart_min"])
                self.assertEqual((began.hour, began.minute), (0, 0))
                self.assertIn(str(began.isoweekday()), app.network.trips[leg["trip_id"]]["days"])

    # ---------- CITY MAP ----------
    # Every city is listed, can be used as a place, and has a direct service.
    def test_city_map(self):
        data = app.cities()
        self.assertEqual(len(data["cities"]), len(app.network.cities))
        linked = {city for link in data["links"] for city in (link["a"], link["b"])}
        for city in data["cities"]:
            self.assertEqual(app.nearest_city(app.Place(**{k: city[k] for k in ("name", "lat", "lon")})), city["id"])
            self.assertIn(city["id"], linked)

    # ---------- CHATBOT ----------
    # These use the keyword rules only, so the AI model is not needed.
    def talk(self, *messages):
        known = {}
        for message in messages:
            reply = app.chat_message(app.ChatRequest(message=message, known=known))
            known = reply["known"]
        return reply

    def test_chat_understands_one_message(self):
        search = self.talk("Delhi to Manali on 4 March under 9000 with 2 friends, no flights")["search"]
        self.assertIn("Delhi", search["start"]["name"])
        self.assertIn("Manali", search["end"]["name"])
        self.assertTrue(search["travel_date"].endswith("-03-04"))
        self.assertEqual((search["budget"], search["travellers"], search["modes"]), (9000, 3, ["bus", "train"]))
        self.assertTrue(app.plan(app.PlanRequest(**search))["found"])

    def test_chat_remembers_earlier_messages(self):
        reply = self.talk("I want to go to Goa", "Pune", "only trains", "after 6 pm", "cheapest")
        search = reply["search"]
        self.assertIn("Pune", search["start"]["name"])
        self.assertIn("Goa", search["end"]["name"])
        self.assertEqual((search["modes"], search["leave_after"], reply["prefer"]), (["train"], "18:00", "Cheapest"))
        back = self.talk("Pune to Goa", "return trip")["search"]
        self.assertIn("Goa", back["start"]["name"])

    def test_chat_reads_dates(self):
        tuesday = date(2026, 12, 29)
        for text, expected in [("tomorrow", "2026-12-30"), ("day after tomorrow", "2026-12-31"),
                               ("on friday", "2027-01-01"), ("next tuesday", "2027-01-05"),
                               ("5th jan", "2027-01-05"), ("jan 5", "2027-01-05"), ("31 dec", "2026-12-31"),
                               ("5/1", "2027-01-05"), ("this weekend", "2027-01-02"), ("31 feb", "None"),
                               ("hello", "None")]:
            self.assertEqual(str(chat.read_date(text, tuesday)), expected, text)

    def test_chat_handles_odd_messages(self):
        for message in ("hello", "???", "to London from Delhi", "Delhi to Delhi", "999 people", "how do I book?",
                        "what if my bus is cancelled?", "9" * 300, "under 0", "after 99 pm"):
            reply = self.talk(message)
            self.assertIsNone(reply["search"], message)
            self.assertTrue(reply["reply"])
            app.ChatRequest(message="next", known=reply["known"])      # must stay valid

    def test_chat_does_not_mix_up_arriving_and_leaving(self):
        self.assertNotIn("leave_after", self.talk("Pune to Goa, I must reach by evening")["search"])
        self.assertEqual(self.talk("Pune to Goa in the evening")["search"]["leave_after"], "17:00")

    def test_chat_ignores_places_invented_by_the_ai(self):
        invented = {"from": "Delhi", "to": "Goa", "travellers": None}
        with patch.object(chat.ai_model, "ask", return_value=invented):
            self.assertIsNone(self.talk("tell me a joke")["search"])

    # ---------- SEARCH AND RANKING ----------
    # Split into three parts, so that they can run at the same time.
    def every_pair(self, part):
        for start in list(PLACES)[part::3]:
            for end in PLACES:
                if start != end:
                    with self.subTest(start=start, end=end):
                        reply = app.plan(request(start, end))
                        for route in reply["all_routes"]:
                            self.check(route["journey"])
                        picks = reply["recommendations"]
                        self.assertTrue(picks)
                        for pick in picks:
                            self.check(pick["journey"])

    def test_every_city_pair_part_1(self):
        self.every_pair(0)

    def test_every_city_pair_part_2(self):
        self.every_pair(1)

    def test_every_city_pair_part_3(self):
        self.every_pair(2)

    def test_all_routes_are_different_and_count_stops(self):
        reply = app.plan(request("Hauz Khas", "City Palace"))
        routes = [route["journey"] for route in reply["all_routes"]]
        self.assertGreater(len(routes), 3)
        # The recommended journeys come first, and no journey is listed twice.
        picks = reply["recommendations"]
        self.assertEqual(reply["all_routes"][:len(picks)], picks)
        plans = [str(r["plan"]) for r in routes]
        self.assertEqual(len(plans), len(set(plans)))
        for r in routes:
            changes = [s for s in r["stops"] if s["kind"] == "change"]
            self.assertEqual(len(changes), len([x for x in r["legs"] if x["trip_id"]]) - 1)

    def test_every_trip_has_an_alternative(self):
        # Every new destination needs a second way in, so that changes can be shown.
        for start, end in [("Hauz Khas", "Hadimba Temple"), ("Hauz Khas", "Taj Mahal"),
                           ("Bandra", "Shaniwar Wada"), ("Indiranagar", "Fort Kochi"),
                           ("Hawa Mahal", "City Palace"), ("Hazratganj", "Dashashwamedh Ghat")]:
            search = request(start, end)
            plan = app.plan(search)["recommendations"][0]["journey"]["plan"]
            for index in range(len(plan["trips"])):
                options = app.change(app.ChangeRequest(search=search, plan=plan, kind="trip",
                                                       index=index))["options"]
                self.assertGreater(len(options), 1, (start, end))

    def test_labels_are_correct(self):
        picks = app.plan(request("Hawa Mahal", "Baga Beach"))["recommendations"]
        best = {label: p["journey"] for p in picks for label in p["labels"]}
        self.assertEqual(set(best), {"Cheapest", "Fastest", "Most comfortable", "Balanced"})
        for j in best.values():
            self.assertLessEqual(best["Cheapest"]["fare"], j["fare"])
            self.assertLessEqual(best["Fastest"]["minutes"], j["minutes"])
            self.assertGreaterEqual(best["Most comfortable"]["comfort"], j["comfort"])

    def test_choices_are_respected(self):
        reply = app.plan(request("Hauz Khas", "Baga Beach", modes=["train", "bus"], budget=9000,
                                 leave_after="10:00"))
        self.assertTrue(reply["recommendations"])
        for pick in reply["recommendations"]:
            j = pick["journey"]
            self.assertNotIn("flight", [leg["mode"] for leg in j["legs"]])
            self.assertLessEqual(j["fare"], 9000)
            self.assertGreaterEqual(j["depart"][11:], "10:00")

    def test_impossible_budget_is_explained(self):
        reply = app.plan(request("Hauz Khas", "Baga Beach", budget=10))
        self.assertEqual(reply["recommendations"], [])
        self.assertIn("lowest fare", reply["message"])

    def test_taxi_is_shared_by_four(self):
        taxi = {"mode": "taxi", "fare": 100}
        self.assertEqual([app.group_fare(taxi, n) for n in (1, 4, 5)], [100, 100, 200])

    def test_bad_requests_are_rejected(self):
        far = app.PlanRequest(start={"name": "Leh", "lat": 34.15, "lon": 77.58},
                              end=PLACES["Bandra"], travel_date=MONDAY)
        past = request("Bandra", "Hauz Khas").model_copy(update={"travel_date": date(2020, 1, 1)})
        for bad in (far, past, request("Bandra", "Bandra")):
            with self.assertRaises(app.HTTPException):
                app.plan(bad)

    def test_bad_data_stops_the_build(self):
        stations = {s["station_id"]: s for s in build_db.read_csv("stations.csv")}
        with self.assertRaises(ValueError):
            build_db.check_hop("test", "flight", "DEL-AIR", "BOM-AIR", 30, stations)

    # ---------- CHANGING, PROBLEMS AND SAVING ----------
    # Follow the steps of a real user: change, break, change again, then save.
    def full_story(self, start, end):
        search = request(start, end, travellers=2)
        for pick in app.plan(search)["recommendations"]:
            self.save_and_compare(search, pick["journey"])
            self.try_changes(search, pick["journey"])
            self.try_problems(search, pick["journey"])

    def test_story_jaipur_to_goa(self):
        self.full_story("Hawa Mahal", "Baga Beach")

    def test_story_chennai_to_jaipur(self):
        self.full_story("Marina Beach", "Hawa Mahal")

    def test_story_kolkata_to_goa(self):
        self.full_story("Park Street", "Baga Beach")

    def test_story_delhi_to_manali(self):
        self.full_story("Hauz Khas", "Hadimba Temple")

    def test_story_delhi_to_bengaluru(self):
        self.full_story("Hauz Khas", "Indiranagar")

    def save_and_compare(self, search, journey):
        saved = app.save(app.SaveRequest(search=search, plan=journey["plan"]))
        self.assertEqual(saved["journey"], journey)
        self.assertEqual(app.open_saved(saved["id"])["journey"], journey)

    def try_changes(self, search, journey):
        plan = journey["plan"]
        done = [leg for leg in journey["legs"] if leg["part"]["kind"] == "done"]
        for kind in ("trip", "connection"):
            for index in range(len(plan[kind + "s"])):
                for option in app.change(app.ChangeRequest(
                        search=search, plan=plan, kind=kind, index=index))["options"]:
                    self.check(option["journey"])
                    self.assertEqual(option["journey"]["legs"][:len(done)], done)
                    self.assertEqual(option["journey"]["plan"]["trips"][:index], plan["trips"][:index])

    def try_problems(self, search, journey, again=True):
        plan = journey["plan"]
        for index, trip in enumerate(plan["trips"]):
            place = next(i for i, leg in enumerate(journey["legs"])
                         if leg["part"] == {"kind": "trip", "index": index})
            for delay in (None, 30, 240):
                reply = app.disruption(app.DisruptRequest(
                    search=search, plan=plan, index=index, delay=delay))
                self.assertTrue(reply["kept"] or reply["options"])
                results = [o["journey"] for o in reply["options"]] + [reply["kept"]] * bool(reply["kept"])
                for new in results:
                    self.check(new)
                    # What was already travelled stays the same and is locked.
                    keys = ("mode", "depart", "arrive", "fare")
                    self.assertEqual([[leg[k] for k in keys] for leg in new["legs"][:place]],
                                     [[leg[k] for k in keys] for leg in journey["legs"][:place]])
                    self.assertTrue(all(leg["part"]["kind"] == "done" for leg in new["legs"][:place]))
                    used = [(t["trip_id"], t["day"]) for t in new["plan"]["trips"]]
                    if delay is None:
                        self.assertNotIn((trip["trip_id"], trip["day"]), used)
                    self.save_and_compare(search, new)
                if again:           # change the result, then break it a second time
                    self.try_changes(search, results[0])
                    self.try_problems(search, results[0], again=False)

    def test_one_hour_delay_still_catches_the_connection(self):
        search = request("Hawa Mahal", "Baga Beach")
        fastest = next(p["journey"] for p in app.plan(search)["recommendations"]
                       if "Fastest" in p["labels"])
        ask = lambda delay: app.disruption(app.DisruptRequest(
            search=search, plan=fastest["plan"], index=0, delay=delay))
        self.assertEqual(ask(60)["kept"]["arrive"], fastest["arrive"])
        self.assertIsNone(ask(240)["kept"])
        self.assertIn("miss the flight", ask(240)["message"])

    def test_only_the_owner_can_delete(self):
        search = request("Hauz Khas", "Baga Beach")
        journey = app.plan(search)["recommendations"][0]["journey"]
        saved = app.save(app.SaveRequest(search=search, plan=journey["plan"]))
        with self.assertRaises(app.HTTPException):
            app.delete_saved(saved["id"], "wrong key")
        app.delete_saved(saved["id"], saved["key"])
        with self.assertRaises(app.HTTPException):
            app.open_saved(saved["id"])


if __name__ == "__main__":
    unittest.main()
