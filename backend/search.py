"""Step 2: find complete journeys, including changes.
Step 4 added real road distances and door-to-door journeys.

Run:  python -m backend.search Jaipur Goa 2027-01-04
"""
import copy
import heapq
import math
import sqlite3
import sys
from datetime import date, timedelta

from backend.build_db import distance_km, read_csv
from backend.config import DATA, DB_FILE

# ---------- SETTINGS ----------
# Simple limits and estimates. Change these to change how the search behaves.
MAX_CHANGES = 2            # at most 3 long-distance trips
MAX_WAIT_MIN = 12 * 60     # never wait longer than 12 hours for the next trip
MAX_WALK_KM = 1.2
WALK_MIN_PER_KM = 15
TAXI_BASE_FARE = 60
TAXI_FARE_PER_KM = 17
TAXI_KM_PER_HOUR = 28
TAXI_PICKUP_MIN = 5
TAXI_SEATS = 4
ROAD_FACTOR = 1.35         # roads are longer than a straight line
TRAFFIC_FACTOR = 1.4       # OSRM assumes empty roads, so we add 40% for traffic
WALK_COMFORT = 2           # comfort is from 1 (poor) to 5 (excellent)
TAXI_COMFORT = 4


# ---------- SHOW TIME ----------
# Turns minutes back into a normal clock time.
def clock(minutes):
    """1500 -> '01:00 +1d'"""
    day, rest = divmod(minutes, 1440)
    return f"{rest // 60:02}:{rest % 60:02}" + (f" +{day}d" if day else "")


# ---------- LOAD DATA ----------
# Read the database once and keep it in memory, so searching is fast.
class Network:
    def __init__(self, db_file=DB_FILE):
        db = sqlite3.connect(db_file)
        db.row_factory = sqlite3.Row
        self.cities = {r["name"].lower(): r["city_id"] for r in db.execute("SELECT * FROM cities")}
        self.stations = {r["station_id"]: dict(r) for r in db.execute("SELECT * FROM stations")}
        self.rules = {r["mode"]: dict(r) for r in db.execute("SELECT * FROM mode_rules")}
        self.trips = {r["trip_id"]: dict(r) for r in db.execute("SELECT * FROM trips")}

        self.stops = {}             # trip -> its stops in order
        self.trips_at = {}          # station -> (trip, stop position) we can board
        for r in db.execute("SELECT * FROM stop_times ORDER BY trip_id, seq"):
            trip_stops = self.stops.setdefault(r["trip_id"], [])
            self.trips_at.setdefault(r["station_id"], []).append((r["trip_id"], len(trip_stops)))
            trip_stops.append(dict(r))

        self.links_from = {}        # station -> metro and city bus links
        for r in db.execute("SELECT * FROM frequent_links"):
            self.links_from.setdefault(r["from_station"], []).append(dict(r))

        self.stations_in = {}       # city -> its stations
        for station_id, s in self.stations.items():
            self.stations_in.setdefault(s["city_id"], []).append(station_id)
        db.close()

        # Delayed or cancelled trips, as (trip id, day). We never suggest these.
        self.disrupted = set()

        self.roads = {}             # (from, to) -> real road (km, minutes)
        if (DATA / "road_distances.csv").exists():
            for r in read_csv("road_distances.csv"):
                self.roads[r["from_station"], r["to_station"]] = (float(r["km"]), float(r["minutes"]))

    # ---------- ADD THE USER'S ADDRESSES ----------
    # The start and end addresses become two extra "stations" called START and
    # END. We change a copy, so one user's search never affects another's.
    def with_places(self, start, start_city, end, end_city):
        net = copy.copy(self)
        net.stations = dict(self.stations)
        net.stations_in = {city: list(ids) for city, ids in self.stations_in.items()}
        net.roads = dict(self.roads)
        for key, place, city in (("START", start, start_city), ("END", end, end_city)):
            net.stations[key] = {"station_id": key, "name": place["name"], "city_id": city,
                                 "type": "address", "lat": place["lat"], "lon": place["lon"]}
            net.stations_in[city].append(key)
        return net


# ---------- ONE PART OF A JOURNEY ----------
# Every walk, taxi, metro, train or flight is stored in this same format.
def make_leg(mode, name, start, end, depart, arrive, fare, comfort, source, trip_id=None,
             delay=0):
    return {"mode": mode, "name": name, "from": start, "to": end, "depart": depart,
            "arrive": arrive, "fare": fare, "comfort": comfort, "source": source,
            "trip_id": trip_id, "delay": delay}


# ---------- WALK AND TAXI ----------
# Taxis use the real road distance if we have it, otherwise an estimate.
def walk_leg(net, a, b, now):
    km = distance_km(net.stations[a], net.stations[b])
    if km > MAX_WALK_KM:
        return None
    return make_leg("walk", "Walk", a, b, now, now + math.ceil(km * WALK_MIN_PER_KM), 0,
                    WALK_COMFORT, "Estimate")


def taxi_leg(net, a, b, now):
    if (a, b) in net.roads:
        km, driving = net.roads[a, b]
        driving *= TRAFFIC_FACTOR
        source = "Road distance from OSRM, fare estimated"
    else:
        km = distance_km(net.stations[a], net.stations[b]) * ROAD_FACTOR
        driving = km / TAXI_KM_PER_HOUR * 60
        source = "Estimate"
    minutes = TAXI_PICKUP_MIN + math.ceil(driving)
    fare = round(TAXI_BASE_FARE + km * TAXI_FARE_PER_KM)
    return make_leg("taxi", "Taxi", a, b, now, now + minutes, fare, TAXI_COMFORT, source)


# ---------- METRO AND CITY BUS ----------
# Finds the next departure of a service that runs every few minutes.
def next_departure(link, ready):
    day = ready // 1440
    first = day * 1440 + link["first_min"]
    last = day * 1440 + link["last_min"]
    if ready <= first:
        return first
    departure = first + math.ceil((ready - first) / link["every_min"]) * link["every_min"]
    # After the last service of the day, wait for the first one tomorrow.
    return departure if departure <= last else first + 1440


# Finds the quickest metro/bus/walking way across a city (Dijkstra's algorithm):
# always continue from the station we can reach earliest.
def public_transport(net, start, goal, now):
    queue = [(now, 0, start, [])]
    done = set()
    order = 0                       # breaks ties when two times are equal
    while queue:
        time, _, here, legs = heapq.heappop(queue)
        if here == goal:
            return legs
        if here in done:
            continue
        done.add(here)

        options = [walk_leg(net, here, other, time)
                   for other in net.stations_in[net.stations[here]["city_id"]] if other != here]
        for link in net.links_from.get(here, []):
            rule = net.rules[link["mode"]]
            depart = next_departure(link, time + rule["board_buffer_min"])
            options.append(make_leg(
                link["mode"], f"{link['operator']} {link['name']}", here, link["to_station"],
                depart, depart + link["minutes"], link["fare"], link["comfort"], link["source"]))

        for leg in filter(None, options):
            exit_time = net.rules[leg["mode"]]["exit_buffer_min"] if leg["mode"] != "walk" else 0
            order += 1
            heapq.heappush(queue, (leg["arrive"] + exit_time, order, leg["to"], legs + [leg]))
    return None


# ---------- JOIN WALKS ----------
# Two walks in a row are shown to the user as one longer walk.
def join_walks(legs):
    joined = []
    for leg in legs:
        if joined and joined[-1]["mode"] == leg["mode"] == "walk":
            joined[-1] = {**joined[-1], "to": leg["to"], "arrive": leg["arrive"]}
        else:
            joined.append(leg)
    return joined


# ---------- CHANGE STATIONS ----------
# Lists ways to get from one station to another in the same city.
# Each option is (time we are ready, legs).
def transfers(net, a, b, now, allow_taxi=True):
    if a == b:
        return [(now, [])]
    walk = walk_leg(net, a, b, now)
    if walk:
        return [(walk["arrive"], [walk])]
    options = []
    if allow_taxi:
        taxi = taxi_leg(net, a, b, now)
        options.append((taxi["arrive"], [taxi]))
    public = public_transport(net, a, b, now)
    if public:
        last = public[-1]
        ready = last["arrive"]
        if last["mode"] != "walk":
            ready += net.rules[last["mode"]]["exit_buffer_min"]
        options.append((ready, join_walks(public)))
    return options


# ---------- LEAVE HOME ----------
# Works backwards from the time we must be at the station. A walk or taxi
# always takes the same time. For metro, try leaving 10 minutes earlier each
# time until we arrive in time.
def leave_home(net, station, must_be_ready, allow_taxi):
    options = []
    direct = [walk_leg(net, "START", station, 0)]
    if not direct[0] and allow_taxi:
        direct = [taxi_leg(net, "START", station, 0)]
    for leg in filter(None, direct):
        leave = must_be_ready - leg["arrive"]
        options.append([{**leg, "depart": leave, "arrive": must_be_ready}])
    if not direct[0] or direct[0]["mode"] != "walk":
        for early in range(10, 181, 10):
            choices = transfers(net, "START", station, must_be_ready - early, allow_taxi=False)
            if choices and choices[0][0] <= must_be_ready:
                options.append(choices[0][1])
                break
    return [legs for legs in options if legs[0]["depart"] >= 0]


# ---------- FIND TRIPS TO BOARD ----------
# Lists long-distance trips leaving a station between two times.
# Time 0 is midnight at the start of the travel date.
def departures(net, station, earliest, latest, travel_date):
    for trip_id, position in net.trips_at.get(station, []):
        trip, stop = net.trips[trip_id], net.stops[trip_id][position]
        if position == len(net.stops[trip_id]) - 1:
            continue                # last stop, nobody boards here
        first_day = math.ceil((earliest - stop["depart_min"]) / 1440)
        last_day = (latest - stop["depart_min"]) // 1440
        for day in range(first_day, last_day + 1):
            if (trip_id, day) in net.disrupted:
                continue
            weekday = (travel_date + timedelta(days=day)).isoweekday()
            if str(weekday) in trip["days"]:
                yield trip, position, day * 1440


# ---------- MAIN SEARCH ----------
# Take a trip, see where it goes, then look for the next trip from there.
# Repeat until we reach the destination or run out of allowed changes.
# With door_to_door, it also travels from START and finishes at END.
# With onward, the user is already on the way: (station, time, legs so far).
# "modes" limits the long-distance trips, e.g. {"train", "bus"}. None means all.
def find_journeys(net, from_city, to_city, travel_date, max_changes=MAX_CHANGES,
                  travellers=1, modes=None, allow_taxi=True,
                  door_to_door=False, onward=None, max_wait=MAX_WAIT_MIN):
    found = []

    def ride(trip, position, shift, legs, visited, trips_used):
        """Board this trip and try getting off at each later stop."""
        stops = net.stops[trip["trip_id"]]
        board = stops[position]
        for stop in stops[position + 1:]:
            city = net.stations[stop["station_id"]]["city_id"]
            if city in visited:     # never go back to a city, so no loops
                continue
            leg = make_leg(trip["mode"], f"{trip['operator']} {trip['name']}",
                           board["station_id"], stop["station_id"],
                           shift + board["depart_min"], shift + stop["arrive_min"],
                           stop["fare_from_start"] - board["fare_from_start"],
                           trip["comfort"], trip["source"], trip["trip_id"])
            if city == to_city and door_to_door:
                now = leg["arrive"] + net.rules[leg["mode"]]["exit_buffer_min"]
                for _, last_part in transfers(net, stop["station_id"], "END", now, allow_taxi):
                    found.append(summarise(legs + [leg] + last_part, travellers))
            elif city == to_city:
                found.append(summarise(legs + [leg], travellers))
            elif trips_used <= max_changes:
                now = leg["arrive"] + net.rules[leg["mode"]]["exit_buffer_min"]
                change(leg["to"], now, legs + [leg], visited | {city}, trips_used)

    def change(here, now, legs, visited, trips_used):
        """Find every next trip we can safely catch from this station."""
        for station in net.stations_in[net.stations[here]["city_id"]]:
            if station not in net.trips_at:
                continue            # metro stations have no long-distance trips
            options = transfers(net, here, station, now, allow_taxi)
            for trip, position, shift in departures(net, station, now, now + max_wait, travel_date):
                if modes and trip["mode"] not in modes:
                    continue
                depart = shift + net.stops[trip["trip_id"]][position]["depart_min"]
                must_be_ready = depart - net.rules[trip["mode"]]["board_buffer_min"]
                # Try every transfer that arrives in time. If none does, skip the trip.
                for ready, transfer in options:
                    if ready <= must_be_ready:
                        ride(trip, position, shift, legs + transfer, visited, trips_used + 1)

    if onward:
        here, now, legs = onward
        change(here, now, legs, {net.stations[here]["city_id"]}, 0)
        return remove_worse(found)

    # Start with every trip leaving the first city on the travel date.
    for station in net.stations_in[from_city]:
        for trip, position, shift in departures(net, station, 0, 1439, travel_date):
            if modes and trip["mode"] not in modes:
                continue
            if not door_to_door:
                ride(trip, position, shift, [], {from_city}, 1)
                continue
            depart = shift + net.stops[trip["trip_id"]][position]["depart_min"]
            must_be_ready = depart - net.rules[trip["mode"]]["board_buffer_min"]
            for first_part in leave_home(net, station, must_be_ready, allow_taxi):
                ride(trip, position, shift, first_part, {from_city}, 1)
    return remove_worse(found)


# ---------- SAME CITY ----------
# If both addresses are in one city, we only need a walk, metro, bus or taxi.
def find_local_journeys(net, leave, travellers=1, allow_taxi=True):
    options = transfers(net, "START", "END", leave, allow_taxi)
    return remove_worse([summarise(legs, travellers) for _, legs in options])


# ---------- GROUP FARE ----------
# Tickets are bought per person, but one taxi is shared by up to 4 people.
def group_fare(leg, travellers):
    if leg["mode"] == "taxi":
        return leg["fare"] * math.ceil(travellers / TAXI_SEATS)
    return leg["fare"] * travellers


# ---------- COMFORT SCORE ----------
# Average comfort of the vehicles out of 10, then take away points for
# long journeys, changes, and extra local rides or walks.
def comfort_score(legs, minutes, changes):
    moving = sum(leg["arrive"] - leg["depart"] for leg in legs)
    average = sum(leg["comfort"] * (leg["arrive"] - leg["depart"]) for leg in legs) / max(moving, 1)
    local_legs = sum(1 for leg in legs if not leg["trip_id"])
    score = average * 2 - 0.1 * minutes / 60 - 0.5 * changes - 0.2 * local_legs
    return round(min(10, max(0, score)), 1)


# ---------- TOTALS ----------
# Adds up the time, fare, changes and comfort for a finished journey.
def summarise(legs, travellers=1):
    changes = max(0, sum(1 for leg in legs if leg["trip_id"]) - 1)
    minutes = legs[-1]["arrive"] - legs[0]["depart"]
    return {"legs": legs, "depart": legs[0]["depart"], "arrive": legs[-1]["arrive"],
            "minutes": minutes, "changes": changes, "travellers": travellers,
            "fare": sum(group_fare(leg, travellers) for leg in legs),
            "comfort": comfort_score(legs, minutes, changes)}


# ---------- REMOVE POOR OPTIONS ----------
# Drop a journey if another leaves no earlier, arrives no later, costs no more,
# has no more changes and is no less comfortable. There is then no reason to choose the dropped one.
def remove_worse(journeys):
    def key(j):
        return j["fare"], j["arrive"], -j["depart"], j["changes"], -j["comfort"]

    kept = []
    for j in sorted(journeys, key=key):
        if not any(all(a <= b for a, b in zip(key(k), key(j))) for k in kept):
            kept.append(j)
    return sorted(kept, key=lambda j: (j["minutes"], j["fare"]))


# ---------- PRINT A JOURNEY ----------
# Shows each part of the journey and the gap before the next one.
def show(net, title, journey):
    hours, minutes = divmod(journey["minutes"], 60)
    people = journey["travellers"]
    print(f"\n{title}: {hours}h {minutes:02}m | Rs {journey['fare']} for {people} | "
          f"{journey['changes']} change(s) | comfort {journey['comfort']}/10")
    previous = None
    for leg in journey["legs"]:
        if previous and leg["depart"] > previous["arrive"]:
            print(f"      gap of {leg['depart'] - previous['arrive']} min (includes boarding time)")
        print(f"  {clock(leg['depart']):9} -> {clock(leg['arrive']):9} {leg['mode']:6} "
              f"Rs {group_fare(leg, people):<6} {net.stations[leg['from']]['name']} -> "
              f"{net.stations[leg['to']]['name']}  [{leg['source']}]")
        previous = leg


# ---------- RUN ----------
# Read the cities and date you typed, search, and print the 5 quickest journeys.
if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        sys.exit("Usage: python -m backend.search <from city> <to city> [YYYY-MM-DD]")
    if not DB_FILE.exists():
        sys.exit("planner.db not found. Run: python -m backend.build_db")
    network = Network()
    names = [name.lower() for name in sys.argv[1:3]]
    for name in names:
        if name not in network.cities:
            sys.exit(f"Unknown city '{name}'. Choose from: {', '.join(network.cities)}")
    if names[0] == names[1]:
        sys.exit("Please choose two different cities.")
    try:
        day = date.fromisoformat(sys.argv[3]) if len(sys.argv) == 4 else date.today() + timedelta(days=1)
    except ValueError:
        sys.exit("Please write the date as YYYY-MM-DD, for example 2027-01-04.")

    results = find_journeys(network, network.cities[names[0]], network.cities[names[1]], day)
    print(f"{names[0].title()} to {names[1].title()} on {day:%A, %d %B %Y}: "
          f"{len(results)} useful journeys found, showing the 5 quickest")
    for i, result in enumerate(results[:5], start=1):
        show(network, f"Option {i}", result)
