"""Step 7: simulate a delay or cancellation and find what the user can do.

We assume that the user finds out at the station, at the departure time.
So everything before that trip has already happened and cannot change.
"""
from backend.change import MAX_WAIT_AFTER_CHANGE, rebuild, trip_leg
from backend.search import find_journeys, remove_worse


# ---------- SIMULATE A PROBLEM ----------
# "delay" is in minutes. None means that the trip is cancelled.
# Returns:
#   kept          the same journey with new times, or None if it is broken
#   missed        the number of the first trip we can no longer catch, or None
#   alternatives  other ways to finish the journey
def disrupt(net, plan, index, delay, end_city, travel_date, travellers, modes, allow_taxi,
            leave_after):
    settings = {"modes": modes, "allow_taxi": allow_taxi, "leave_after": leave_after}
    trips = plan["trips"]
    before = rebuild(net, plan, travel_date, travellers, fixed_trips=len(trips), **settings)
    if before is None:
        return None

    # ---------- 1. Where is the user now? ----------
    # At the station, with all the earlier parts of the journey done.
    broken = trips[index]
    skip = len(plan["done"]["legs"]) if plan.get("done") else 0
    leg_number = [i for i, leg in enumerate(before["legs"]) if leg["trip_id"] and i >= skip][index]
    legs_done = before["legs"][:leg_number]
    now = before["legs"][leg_number]["depart"]
    done = {"station": broken["from_station"], "time": now, "legs": legs_done}
    net.disrupted.add((broken["trip_id"], broken["day"]))

    # ---------- 2. Can the user keep the same journey? ----------
    # Only for a delay. Work out the times again and see if a trip is missed.
    kept, missed = None, []
    if delay is not None:
        late_trip = {**broken, "delay": delay}
        late_plan = {**plan, "trips": trips[:index] + [late_trip] + trips[index + 1:]}
        kept = rebuild(net, late_plan, travel_date, travellers, fixed_trips=len(trips),
                       missed=missed, **settings)

    # ---------- 3. Find other ways ----------
    # Search from this station. For a delay, also search from where the late
    # trip ends, because the user can take it and change the plan after it.
    def search_from(station, time, legs):
        return find_journeys(net, None, end_city, travel_date, travellers=travellers,
                             modes=modes, allow_taxi=allow_taxi, door_to_door=True,
                             onward=(station, time, legs), max_wait=MAX_WAIT_AFTER_CHANGE)

    found = search_from(broken["from_station"], now, legs_done)
    if delay is not None and index < len(trips) - 1:
        late_leg = trip_leg(net, late_trip)
        ready = late_leg["arrive"] + net.rules[late_leg["mode"]]["exit_buffer_min"]
        found += search_from(broken["to_station"], ready, legs_done + [late_leg])
    found = remove_worse(found)

    # If the journey still works, only a way that arrives earlier is useful.
    if kept:
        found = [j for j in found if j["arrive"] < kept["arrive"]]
    # Lock the finished parts, so that later changes cannot touch them.
    for journey in found + ([kept] if kept else []):
        journey["done"] = done
    return {"kept": kept, "missed": missed[0] if missed else None, "alternatives": found}
