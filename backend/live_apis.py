"""Step 4: talk to the free live APIs (no key or account needed).

Photon finds places by name. OSRM gives real road distances.
If either one is down, the app carries on with our own data.
"""
import requests

# ---------- SETTINGS ----------
# API addresses, and how long to wait before giving up.
PHOTON_URL = "https://photon.komoot.io/api/"
OSRM_URL = "https://router.project-osrm.org/table/v1/driving/"
INDIA_BOX = "68,6,98,37"            # west, south, east, north
TIMEOUT_SECONDS = 5
HEADERS = {"User-Agent": "journey-planner-prototype"}

# ---------- MEMORY ----------
# Remember earlier answers, so we do not ask a free service twice.
_places_seen = {}
_roads_seen = {}


def remember(store, key, value):
    if len(store) >= 1000:          # keep the memory small
        store.clear()
    store[key] = value


# ---------- PLACE SEARCH ----------
# Turns text such as "Baga Beach" into places with coordinates.
def search_places(net, text):
    key = text.strip().lower()
    if key in _places_seen:
        return _places_seen[key]
    try:
        reply = requests.get(PHOTON_URL, timeout=TIMEOUT_SECONDS, headers=HEADERS,
                             params={"q": text, "limit": 8, "lang": "en", "bbox": INDIA_BOX})
        reply.raise_for_status()
        places = []
        for item in reply.json()["features"]:
            info = item["properties"]
            if info.get("countrycode") != "IN" or not info.get("name"):
                continue
            area = [info.get(k) for k in ("district", "city", "state")]
            area = [a for a in dict.fromkeys(area) if a and a != info["name"]]
            lon, lat = item["geometry"]["coordinates"]
            places.append({"name": info["name"], "area": ", ".join(area),
                           "lat": lat, "lon": lon, "source": "OpenStreetMap (live)"})
    except (requests.RequestException, ValueError, KeyError):
        return own_places(net, key)
    if not places:
        return own_places(net, key)
    remember(_places_seen, key, places)
    return places


# ---------- PLACE SEARCH BACKUP ----------
# Used when Photon fails or finds nothing: look through our own stations.
def own_places(net, key):
    city_names = {city_id: name.title() for name, city_id in net.cities.items()}
    return [{"name": s["name"], "area": city_names[s["city_id"]],
             "lat": s["lat"], "lon": s["lon"], "source": "Our station list"}
            for s in net.stations.values()
            if key in s["name"].lower() or key in city_names[s["city_id"]].lower()][:8]


# ---------- ROAD DISTANCES ----------
# Asks OSRM for the road distance and time from every start to every end.
# Returns {(start number, end number): (km, minutes)}, or None if it fails.
def road_table(starts, ends):
    points = [f"{lon:.5f},{lat:.5f}" for lat, lon in starts + ends]
    key = (tuple(points), len(starts))
    if key in _roads_seen:
        return _roads_seen[key]
    try:
        reply = requests.get(
            OSRM_URL + ";".join(points), timeout=TIMEOUT_SECONDS, headers=HEADERS,
            params={"sources": ";".join(str(i) for i in range(len(starts))),
                    "destinations": ";".join(str(len(starts) + i) for i in range(len(ends))),
                    "annotations": "duration,distance"})
        reply.raise_for_status()
        data = reply.json()
        table = {}
        for i in range(len(starts)):
            for j in range(len(ends)):
                metres, seconds = data["distances"][i][j], data["durations"][i][j]
                if metres is not None and seconds is not None:
                    table[i, j] = (metres / 1000, seconds / 60)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return None
    remember(_roads_seen, key, table)
    return table
