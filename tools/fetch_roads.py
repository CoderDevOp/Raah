"""Step 4: save real road distances between the main stations of each city.

Run once:  python -m tools.fetch_roads
Run it again only if you add or move an airport, railway station or bus stand.
"""
import csv
import time

from backend.config import DATA
from backend.live_apis import road_table
from backend.search import Network

# ---------- RUN ----------
# Ask OSRM once per city, then save everything to data/road_distances.csv.
if __name__ == "__main__":
    net = Network()
    rows = []
    for city, stations in net.stations_in.items():
        main = [s for s in stations if s in net.trips_at]
        points = [(net.stations[s]["lat"], net.stations[s]["lon"]) for s in main]
        table = road_table(points, points)
        if table is None:
            raise SystemExit(f"OSRM did not answer for {city}. Nothing saved, try again later.")
        for (i, j), (km, minutes) in table.items():
            if i != j:
                rows.append([main[i], main[j], round(km, 1), round(minutes)])
        time.sleep(1)               # be polite to a free service
    with open(DATA / "road_distances.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["from_station", "to_station", "km", "minutes"])
        writer.writerows(rows)
    print(f"Saved {len(rows)} road distances from OSRM")
