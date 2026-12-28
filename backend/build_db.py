"""Step 1: read the CSV files in data/, check them, and build planner.db.

Run:  python -m backend.build_db
Run it again whenever you edit a CSV. It rebuilds the database from scratch.
"""
import csv
import math
import sqlite3

from backend.config import DATA, DB_FILE

# ---------- SETTINGS ----------
# Speed limits used to catch mistakes in the data.
# Fastest believable average speed for each mode, in km/h (straight line).
MAX_SPEED = {"flight": 900, "train": 130, "bus": 80, "metro": 80}

# ---------- DATABASE TABLES ----------
# The empty tables. Old ones are deleted first so every build starts fresh.
SCHEMA = """
DROP TABLE IF EXISTS stop_times;
DROP TABLE IF EXISTS trips;
DROP TABLE IF EXISTS frequent_links;
DROP TABLE IF EXISTS mode_rules;
DROP TABLE IF EXISTS stations;
DROP TABLE IF EXISTS cities;

CREATE TABLE cities (
    city_id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL
);
CREATE TABLE stations (
    station_id TEXT PRIMARY KEY, name TEXT NOT NULL,
    city_id TEXT NOT NULL REFERENCES cities,
    type TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL
);
CREATE TABLE mode_rules (
    mode TEXT PRIMARY KEY, board_buffer_min INTEGER NOT NULL,
    exit_buffer_min INTEGER NOT NULL, note TEXT
);
-- One trip = one vehicle leaving at one time, e.g. the 06:00 Delhi-Mumbai flight.
CREATE TABLE trips (
    trip_id TEXT PRIMARY KEY, route_id TEXT NOT NULL,
    mode TEXT NOT NULL REFERENCES mode_rules,
    operator TEXT NOT NULL, name TEXT NOT NULL, comfort INTEGER NOT NULL,
    days TEXT NOT NULL,              -- 1=Monday ... 7=Sunday
    source TEXT NOT NULL             -- shown to the user, e.g. "Sample data"
);
-- Times are minutes after midnight on the day the trip starts.
-- 1500 therefore means 01:00 on the next day.
CREATE TABLE stop_times (
    trip_id TEXT NOT NULL REFERENCES trips, seq INTEGER NOT NULL,
    station_id TEXT NOT NULL REFERENCES stations,
    arrive_min INTEGER NOT NULL, depart_min INTEGER NOT NULL,
    fare_from_start INTEGER NOT NULL,
    PRIMARY KEY (trip_id, seq)
);
CREATE INDEX idx_stop_station ON stop_times (station_id, depart_min);
-- Metro and city buses run every few minutes, so we store the frequency.
CREATE TABLE frequent_links (
    link_id TEXT NOT NULL, mode TEXT NOT NULL REFERENCES mode_rules,
    operator TEXT NOT NULL, name TEXT NOT NULL,
    from_station TEXT NOT NULL REFERENCES stations,
    to_station TEXT NOT NULL REFERENCES stations,
    minutes INTEGER NOT NULL, fare INTEGER NOT NULL,
    first_min INTEGER NOT NULL, last_min INTEGER NOT NULL,
    every_min INTEGER NOT NULL, comfort INTEGER NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY (from_station, to_station, link_id)
);
"""


# ---------- SMALL HELPERS ----------
# Read a CSV, convert clock time to minutes, and measure distance.
def read_csv(name):
    # utf-8-sig also accepts files that were saved by Excel
    with open(DATA / name, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def to_minutes(clock):
    """'06:30' -> 390"""
    hours, minutes = clock.split(":")
    return int(hours) * 60 + int(minutes)


def distance_km(a, b):
    """Straight-line distance between two stations (haversine formula)."""
    lat1, lon1, lat2, lon2 = (
        math.radians(float(v)) for v in (a["lat"], a["lon"], b["lat"], b["lon"])
    )
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * math.asin(math.sqrt(h))


# ---------- RETURN JOURNEY ----------
# We write only Delhi -> Mumbai. This works out Mumbai -> Delhi.
def reverse_stops(stops):
    """Build the return direction by running the outward stops backwards."""
    total_time = stops[-1]["arrive"]
    total_fare = stops[-1]["fare"]
    return [
        {
            "station": s["station"],
            "arrive": total_time - s["depart"],
            "depart": total_time - s["arrive"],
            "fare": total_fare - s["fare"],
        }
        for s in reversed(stops)
    ]


# ---------- DATA CHECK ----------
# Finds typing mistakes, such as a 30-minute Delhi-Mumbai flight.
def check_hop(label, mode, a, b, minutes, stations):
    """Stop the build if a hop has an unknown station or impossible timing."""
    for station_id in (a, b):
        if station_id not in stations:
            raise ValueError(f"{label}: unknown station {station_id}")
    if minutes <= 0:
        raise ValueError(f"{label}: {a} to {b} must take more than 0 minutes")
    speed = distance_km(stations[a], stations[b]) / (minutes / 60)
    if speed > MAX_SPEED[mode]:
        raise ValueError(f"{label}: {a} to {b} needs {speed:.0f} km/h, too fast for a {mode}")


# ---------- MAIN BUILD ----------
# Read the CSVs, create all trips, then save them in the database.
def build(db_file=DB_FILE):
    # ---------- 1. Read stations and stops ----------
    # Group the stops by route so each route is easy to look up.
    stations = {s["station_id"]: s for s in read_csv("stations.csv")}

    stops_by_route = {}
    for r in read_csv("route_stops.csv"):
        stops_by_route.setdefault(r["route_id"], []).append({
            "seq": int(r["seq"]), "station": r["station_id"],
            "arrive": int(r["arrive_min"]), "depart": int(r["depart_min"]),
            "fare": int(r["fare_from_start"]),
        })

    # ---------- 2. Create trips ----------
    # Check each route, then make one trip for every departure time.
    trips, stop_times = [], []
    for route in read_csv("routes.csv"):
        route_id = route["route_id"]
        outward = sorted(stops_by_route[route_id], key=lambda s: s["seq"])
        for a, b in zip(outward, outward[1:]):
            check_hop(route_id, route["mode"], a["station"], b["station"],
                      b["arrive"] - a["depart"], stations)
            if b["fare"] <= a["fare"]:
                raise ValueError(f"{route_id}: fare must increase at every stop")

        # One row in routes.csv becomes many trips: each departure, both directions.
        for direction, stops, times, name in (
            ("O", outward, route["out_departures"], route["name"]),
            ("R", reverse_stops(outward), route["return_departures"], route["return_name"]),
        ):
            for number, clock in enumerate(filter(None, times.split(";")), start=1):
                trip_id = f"{route_id}-{direction}{number}"
                start = to_minutes(clock)
                trips.append((trip_id, route_id, route["mode"], route["operator"],
                              name, int(route["comfort"]), route["days"],
                              "Sample data"))
                for seq, s in enumerate(stops, start=1):
                    stop_times.append((trip_id, seq, s["station"], start + s["arrive"],
                                       start + s["depart"], s["fare"]))

    # ---------- 3. Create metro and city bus links ----------
    # Each link works in both directions, so we add it twice.
    links = []
    for r in read_csv("frequent_links.csv"):
        a, b, minutes = r["from_station"], r["to_station"], int(r["minutes"])
        check_hop(r["link_id"], r["mode"], a, b, minutes, stations)
        for start, end in ((a, b), (b, a)):
            links.append((r["link_id"], r["mode"], r["operator"], r["name"], start, end,
                          minutes, int(r["fare"]), to_minutes(r["first_departure"]),
                          to_minutes(r["last_departure"]), int(r["every_min"]),
                          int(r["comfort"]), "Sample data"))

    # ---------- 4. Save to the database ----------
    # Create the tables, insert the rows and print how many were added.
    db = sqlite3.connect(db_file)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:
            db.executemany("INSERT INTO cities VALUES (:city_id, :name, :state)",
                           read_csv("cities.csv"))
            db.executemany("INSERT INTO stations VALUES "
                           "(:station_id, :name, :city_id, :type, :lat, :lon)",
                           stations.values())
            db.executemany("INSERT INTO mode_rules VALUES "
                           "(:mode, :board_buffer_min, :exit_buffer_min, :note)",
                           read_csv("mode_rules.csv"))
            db.executemany(f"INSERT INTO trips VALUES ({','.join('?' * 8)})", trips)
            db.executemany(f"INSERT INTO stop_times VALUES ({','.join('?' * 6)})", stop_times)
            db.executemany(f"INSERT INTO frequent_links VALUES ({','.join('?' * 13)})", links)
        for table in ("cities", "stations", "trips", "stop_times", "frequent_links"):
            count = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table:15} {count:4} rows")
    finally:
        db.close()


# ---------- RUN ----------
# This part runs when you type: python -m backend.build_db
if __name__ == "__main__":
    build()
    print(f"\nAll checks passed. Created {DB_FILE.name}")
