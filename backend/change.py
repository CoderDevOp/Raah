"""Step 6: change one part of a journey and recalculate everything after it.

A journey is stored as a short plan:
  trips        the flights, trains and buses, in order
  connections  how we travel before, between and after them:
               "walk", "public" (metro or city bus) or "taxi"
There is always one more connection than trips:
  home -> connection 0 -> trip 0 -> connection 1 -> trip 1 -> connection 2 -> end

After a delay or cancellation, the plan also has "done": the parts already
travelled, and the station and time where the user is now. These never change,
and the trips and connections above then start from that station.
"""
from backend.search import departures, group_fare, leave_home, make_leg, summarise, transfers

# ---------- SETTINGS ----------
# How long the user may wait for a service after changing something.
MAX_WAIT_AFTER_CHANGE = 24 * 60


# ---------- NAME A CONNECTION ----------
def kind_of(legs):
    modes = {leg["mode"] for leg in legs}
    if "taxi" in modes:
        return "taxi"
    return "public" if modes & {"metro", "bus"} else "walk"


# ---------- JOURNEY TO PLAN ----------
# Turns a full journey into the short plan described at the top of this file.
def make_plan(net, journey):
    trips, connections, between = [], [], []
    done = journey.get("done")
    for leg in journey["legs"][len(done["legs"]) if done else 0:]:
        if not leg["trip_id"]:
            between.append(leg)
            continue
        board = next(s for s in net.stops[leg["trip_id"]] if s["station_id"] == leg["from"])
        trips.append({"trip_id": leg["trip_id"], "from_station": leg["from"],
                      "to_station": leg["to"], "delay": leg["delay"],
                      "day": (leg["depart"] - leg["delay"] - board["depart_min"]) // 1440})
        connections.append(kind_of(between))
        between = []
    connections.append(kind_of(between))
    return {"trips": trips, "connections": connections, "done": done,
            "disrupted": [{"trip_id": t, "day": d} for t, d in sorted(net.disrupted)]}


# ---------- TRIP TO LEG ----------
# Turns one trip of the plan into a leg with real times and a fare.
# A delay moves both the departure and the arrival.
def trip_leg(net, t):
    trip = net.trips[t["trip_id"]]
    stops = {s["station_id"]: s for s in net.stops[t["trip_id"]]}
    a, b = stops[t["from_station"]], stops[t["to_station"]]
    shift = t["day"] * 1440 + t["delay"]
    return make_leg(trip["mode"], f"{trip['operator']} {trip['name']}", t["from_station"],
                    t["to_station"], shift + a["depart_min"], shift + b["arrive_min"],
                    b["fare_from_start"] - a["fare_from_start"], trip["comfort"],
                    trip["source"], t["trip_id"], t["delay"])


# ---------- OTHER TRIPS ----------
# Lists every trip between the same two cities in a time window.
def other_trips(net, old, earliest, latest, travel_date, modes):
    from_city = net.stations[old["from_station"]]["city_id"]
    to_city = net.stations[old["to_station"]]["city_id"]
    found = []
    for station in net.stations_in[from_city]:
        for trip, position, shift in departures(net, station, earliest, latest, travel_date):
            if modes and trip["mode"] not in modes:
                continue
            for stop in net.stops[trip["trip_id"]][position + 1:]:
                if net.stations[stop["station_id"]]["city_id"] == to_city:
                    found.append({"trip_id": trip["trip_id"], "from_station": station,
                                  "to_station": stop["station_id"], "day": shift // 1440,
                                  "delay": 0})
    return found


# ---------- CHOOSE A CONNECTION ----------
# Pick a way that arrives in time. Use the wanted kind if possible, otherwise
# the cheapest. With "must_match", only the wanted kind is allowed.
def pick_connection(options, deadline, wanted, must_match, travellers):
    in_time = [legs for ready, legs in options if deadline is None or ready <= deadline]
    matching = [legs for legs in in_time if kind_of(legs) == wanted]
    if matching:
        return matching[0]
    if must_match or not in_time:
        return None
    return min(in_time, key=lambda legs: sum(group_fare(leg, travellers) for leg in legs))


# ---------- REBUILD THE JOURNEY ----------
# Goes through the plan from the start and works out every time again.
#   fixed_trips        this many trips from the start must stay exactly the same
#   forced_connection  the connection number the user chose, if any
# Later trips stay the same if we can still catch them. If not, we use the one
# that arrives first, trying the same mode of transport before others.
# Returns None if the journey is no longer possible. The number of the trip
# that cannot be caught is then added to "missed".
def rebuild(net, plan, travel_date, travellers, fixed_trips, forced_connection=None,
            modes=None, allow_taxi=True, leave_after=None, missed=None):
    legs, connections = [], plan["connections"]
    here, now = "START", leave_after or 0
    done = plan.get("done")
    if done:
        here, now, legs = done["station"], done["time"], list(done["legs"])

    for number, old in enumerate(plan["trips"]):
        def connect(trip):
            """Find a way to reach this trip in time, or None."""
            leg = trip_leg(net, trip)
            deadline = leg["depart"] - net.rules[leg["mode"]]["board_buffer_min"]
            if done and number == 0 and trip["delay"] and trip["from_station"] == here:
                return [leg]        # already at the station, waiting for the late trip
            if number == 0 and not done:
                # We leave home for the normal time, because a delay is not known yet.
                deadline -= leg["delay"]
                options = [(deadline, first) for first in
                           leave_home(net, trip["from_station"], deadline, allow_taxi)
                           if first[0]["depart"] >= now]
            else:
                options = transfers(net, here, trip["from_station"], now, allow_taxi)
            way = pick_connection(options, deadline, connections[number],
                                  forced_connection == number, travellers)
            return None if way is None else way + [leg]

        part = None
        wait = trip_leg(net, old)["depart"] - now
        if number < fixed_trips or number == 0 or wait <= MAX_WAIT_AFTER_CHANGE:
            part = connect(old)
        if part is None and number >= fixed_trips:
            latest = 1439 if number == 0 and not done else now + MAX_WAIT_AFTER_CHANGE
            others = other_trips(net, old, now, latest, travel_date, modes)
            old_mode = net.trips[old["trip_id"]]["mode"]
            others.sort(key=lambda t: (net.trips[t["trip_id"]]["mode"] != old_mode,
                                       trip_leg(net, t)["arrive"]))
            part = next(filter(None, map(connect, others)), None)
        if part is None:
            if missed is not None:
                missed.append(number)
            return None
        legs += part
        here = part[-1]["to"]
        now = part[-1]["arrive"] + net.rules[part[-1]["mode"]]["exit_buffer_min"]

    last = len(plan["trips"])
    way = pick_connection(transfers(net, here, "END", now, allow_taxi), None,
                          connections[last], forced_connection == last, travellers)
    return None if way is None else {**summarise(legs + way, travellers), "done": done}


# ---------- LIST THE CHOICES ----------
# Tries every alternative for one part. Each choice comes back as a complete,
# recalculated journey, so the user sees the real effect before choosing.
def change_options(net, plan, kind, index, travel_date, travellers, modes, allow_taxi, leave_after):
    settings = {"modes": modes, "allow_taxi": allow_taxi, "leave_after": leave_after}
    results = []
    if kind == "connection":
        for way in ("walk", "public", "taxi"):
            if way == plan["connections"][index]:
                continue
            ways = plan["connections"][:index] + [way] + plan["connections"][index + 1:]
            results.append(rebuild(net, {**plan, "connections": ways}, travel_date, travellers,
                                   fixed_trips=index, forced_connection=index, **settings))
    else:
        old = plan["trips"][index]
        if index == 0 and plan.get("done"):
            earliest = plan["done"]["time"]
            latest = earliest + MAX_WAIT_AFTER_CHANGE
        elif index == 0:
            earliest, latest = leave_after or 0, 1439
        else:
            earliest = trip_leg(net, plan["trips"][index - 1])["arrive"]
            latest = earliest + MAX_WAIT_AFTER_CHANGE
        for new in other_trips(net, old, earliest, latest, travel_date, modes):
            if new == old:
                continue
            trips = plan["trips"][:index] + [new] + plan["trips"][index + 1:]
            results.append(rebuild(net, {**plan, "trips": trips}, travel_date, travellers,
                                   fixed_trips=index + 1, **settings))
    return [journey for journey in results if journey]


# ---------- WHAT ELSE CHANGED ----------
# Explains the knock-on effects, e.g. "Later flight moves from 14:30 to 18:30".
def side_effects(net, old_plan, new_plan, kind, index, show_time):
    notes = []
    for i, (old, new) in enumerate(zip(old_plan["trips"], new_plan["trips"])):
        if old == new or (kind == "trip" and i == index):
            continue
        a, b = trip_leg(net, old), trip_leg(net, new)
        if a["mode"] == b["mode"]:
            notes.append(f"Later {b['mode']} moves from {show_time(a['depart'])} "
                         f"to {show_time(b['depart'])}")
        else:
            notes.append(f"Later {a['mode']} is replaced by the {show_time(b['depart'])} {b['mode']}")
    words = {"walk": "on foot", "public": "by metro or city bus", "taxi": "by taxi"}
    for i, (old, new) in enumerate(zip(old_plan["connections"], new_plan["connections"])):
        if old == new or (kind == "connection" and i == index):
            continue
        place = "Travel from home" if i == 0 and not old_plan.get("done") else (
            "Travel to the destination" if i == len(new_plan["trips"]) else "Transfer")
        notes.append(f"{place} is now {words[new]}")
    return notes
