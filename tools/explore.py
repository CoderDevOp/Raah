"""List the direct services between two cities.

Run:  python -m tools.explore Delhi Mumbai
"""
import sqlite3
import sys

from backend.config import DB_FILE
from backend.search import clock

# ---------- DATABASE QUERY ----------
# Finds trips that stop in the first city and later in the second.
# stop_times is joined to itself: "a" is where we board, "b" is where we get off.
QUERY = """
SELECT t.trip_id, t.mode, a.depart_min, b.arrive_min,
       b.fare_from_start - a.fare_from_start, sa.name, sb.name, t.days
FROM stop_times a
JOIN stop_times b ON b.trip_id = a.trip_id AND b.seq > a.seq
JOIN trips t      ON t.trip_id = a.trip_id
JOIN stations sa  ON sa.station_id = a.station_id
JOIN stations sb  ON sb.station_id = b.station_id
JOIN cities ca    ON ca.city_id = sa.city_id
JOIN cities cb    ON cb.city_id = sb.city_id
WHERE ca.name = ? COLLATE NOCASE AND cb.name = ? COLLATE NOCASE
ORDER BY a.depart_min
"""


# ---------- RUN ----------
# Read the two city names, run the query and print the results.
if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: python -m tools.explore <from city> <to city>")
    if not DB_FILE.exists():
        sys.exit("planner.db not found. Run: python -m backend.build_db")
    db = sqlite3.connect(DB_FILE)
    rows = db.execute(QUERY, sys.argv[1:]).fetchall()
    db.close()
    if not rows:
        print("No direct service. Step 2 will find routes with changes.")
    for trip, mode, dep, arr, fare, start, end, days in rows:
        print(f"{trip:7} {mode:6} {clock(dep):10} -> {clock(arr):10} "
              f"Rs {fare:<5} {start} -> {end} (days {days})")
