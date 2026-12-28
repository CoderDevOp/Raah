"""The backend. It receives requests, runs the search and replies in JSON.

Start it with app.py in the main folder.
"""
from datetime import date, datetime, time, timedelta
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import ai_model, chat
from backend.build_db import build, distance_km
from backend.change import change_options, make_plan, rebuild, side_effects, trip_leg
from backend.config import DB_FILE, FRONTEND
from backend.disrupt import disrupt
from backend.live_apis import road_table, search_places
from backend.map_paths import road_path, train_path
from backend.rank import apply_limits, different_routes, recommend
from backend.storage import delete_trip, load_trip, save_trip
from backend.search import Network, find_journeys, find_local_journeys, group_fare

# ---------- START UP ----------
# Build the database if it is missing, then load it once for all requests.
MAX_KM_FROM_STATION = 60
if not DB_FILE.exists():
    build()
network = Network()
app = FastAPI(title="Raah", description="Prototype. Schedules are sample data.")


# ---------- WHAT THE USER SENDS ----------
# FastAPI checks every value against these rules and rejects bad ones.
class Place(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class PlanRequest(BaseModel):
    start: Place
    end: Place
    travel_date: date
    leave_after: time | None = None
    travellers: int = Field(default=1, ge=1, le=20)
    budget: int | None = Field(default=None, gt=0)
    max_hours: int | None = Field(default=None, gt=0)
    min_comfort: float | None = Field(default=None, ge=0, le=10)
    modes: set[Literal["flight", "train", "bus"]] | None = None
    allow_taxi: bool = True

    model_config = {"json_schema_extra": {"examples": [{
        "start": {"name": "Hauz Khas, Delhi", "lat": 28.5498, "lon": 77.2078},
        "end": {"name": "Baga Beach, Goa", "lat": 15.5574, "lon": 73.7510},
        "travel_date": str(date.today() + timedelta(days=7)), "travellers": 2}]}}


# The plan is the short form of a journey (see change.py). The page sends it
# back to us with the part that the user wants to change.
class PlanTrip(BaseModel):
    trip_id: str
    from_station: str
    to_station: str
    day: int = Field(ge=-3, le=30)
    delay: int = Field(default=0, ge=0, le=1440)


class DisruptedTrip(BaseModel):
    trip_id: str
    day: int


class DoneLeg(BaseModel):
    mode: Literal["flight", "train", "bus", "metro", "taxi", "walk"]
    name: str = Field(max_length=100)
    from_: str = Field(alias="from")
    to: str
    depart: int
    arrive: int
    fare: int = Field(ge=0)
    comfort: int = Field(ge=1, le=5)
    source: str = Field(max_length=100)
    trip_id: str | None = None
    delay: int = Field(default=0, ge=0, le=1440)


class DonePart(BaseModel):
    station: str
    time: int = Field(ge=0, le=60 * 1440)
    legs: list[DoneLeg] = Field(max_length=60)


class JourneyPlan(BaseModel):
    trips: list[PlanTrip] = Field(max_length=5)
    connections: list[Literal["walk", "public", "taxi"]] = Field(max_length=6)
    done: DonePart | None = None
    disrupted: list[DisruptedTrip] = Field(default=[], max_length=20)


class ChangeRequest(BaseModel):
    search: PlanRequest
    plan: JourneyPlan
    kind: Literal["trip", "connection"]
    index: int = Field(ge=0)


class SaveRequest(BaseModel):
    search: PlanRequest
    plan: JourneyPlan


class DisruptRequest(BaseModel):
    search: PlanRequest
    plan: JourneyPlan
    index: int = Field(ge=0)
    delay: int | None = Field(default=None, gt=0, le=1440)   # None = cancelled


# ---------- NEAREST CITY ----------
# Finds which of our cities an address belongs to.
def nearest_city(place):
    km, city = min((distance_km(place.model_dump(), network.stations[s]),
                    network.stations[s]["city_id"]) for s in network.trips_at)
    if km > MAX_KM_FROM_STATION:
        names = ", ".join(name.title() for name in network.cities)
        raise HTTPException(422, f"{place.name} is too far from the cities we cover: {names}.")
    return city


# ---------- LIVE ROADS FOR THIS SEARCH ----------
# Gets road distances from the start address and to the end address.
# Returns False if OSRM did not answer, so that we can tell the user.
def add_live_roads(net, start_city, end_city):
    def main_stations(city):
        return [s for s in net.stations_in[city] if s in net.trips_at]

    if start_city == end_city:
        jobs = [(["START"], ["END"])]
    else:
        jobs = [(["START"], main_stations(start_city)), (main_stations(end_city), ["END"])]
    all_worked = True
    for starts, ends in jobs:
        table = road_table(*[[(net.stations[s]["lat"], net.stations[s]["lon"]) for s in group]
                             for group in (starts, ends)])
        if table is None:
            all_worked = False
            continue
        for (i, j), road in table.items():
            net.roads[starts[i], ends[j]] = road
    return all_worked


# ---------- STOPS ON THE WAY ----------
# Lists the cities between the start and the end of a journey.
# "change" = get off and take another service. "halt" = the vehicle only stops.
def stops_on_the_way(net, legs):
    names = {city_id: name.title() for name, city_id in net.cities.items()}
    trips, found = [leg for leg in legs if leg["trip_id"]], []
    for number, leg in enumerate(trips):
        if number:
            found.append({"city": names[net.stations[leg["from"]]["city_id"]], "kind": "change"})
        order = [s["station_id"] for s in net.stops[leg["trip_id"]]]
        for station in order[order.index(leg["from"]) + 1:order.index(leg["to"])]:
            found.append({"city": names[net.stations[station]["city_id"]], "kind": "halt"})
    return found


# ---------- PREPARE THE REPLY ----------
# Replace station codes with names and coordinates, and minutes with real dates.
# "part" tells the page which trip or connection of the plan each leg belongs to.
def to_reply(net, journey, travel_date):
    midnight = datetime.combine(travel_date, time())

    def when(minutes):
        return (midnight + timedelta(minutes=minutes)).isoformat(timespec="minutes")

    def where(station_id):
        s = net.stations[station_id]
        return {"id": station_id, "name": s["name"], "lat": s["lat"], "lon": s["lon"]}

    legs = [{**leg, "from": where(leg["from"]), "to": where(leg["to"]),
             "depart": when(leg["depart"]), "arrive": when(leg["arrive"]),
             "fare": group_fare(leg, journey["travellers"])} for leg in journey["legs"]]
    trips_before = 0
    done = len(journey["done"]["legs"]) if journey.get("done") else 0
    for reply_leg in legs[:done]:
        reply_leg["part"] = {"kind": "done", "index": 0}
    for reply_leg in legs[done:]:
        reply_leg["part"] = {"kind": "trip" if reply_leg["trip_id"] else "connection",
                             "index": trips_before}
        trips_before += bool(reply_leg["trip_id"])
    # Trains also get the towns they pass, so the map can draw the railway path.
    for reply_leg, leg in zip(legs, journey["legs"]):
        if leg["mode"] == "train":
            route_id = net.trips[leg["trip_id"]]["route_id"]
            reply_leg["path"] = train_path(route_id, leg["from"], leg["to"])
    return {**journey, "done": None, "depart": when(journey["depart"]), "arrive": when(journey["arrive"]),
            "legs": legs, "plan": make_plan(net, journey),
            "stops": stops_on_the_way(net, journey["legs"])}


# ---------- PLACE SEARCH ADDRESS ----------
# Used by the search boxes, for example /api/places?q=baga beach
@app.get("/api/places")
def places(q: str = Query(min_length=3, max_length=100)):
    return search_places(network, q)


# ---------- ROAD SHAPE ADDRESS ----------
# The map asks for this to draw taxis and buses along real roads.
@app.get("/api/road")
def road(from_lat: float = Query(ge=6, le=38), from_lon: float = Query(ge=68, le=98),
         to_lat: float = Query(ge=6, le=38), to_lon: float = Query(ge=68, le=98)):
    km = distance_km({"lat": from_lat, "lon": from_lon}, {"lat": to_lat, "lon": to_lon})
    return {"path": road_path(from_lat, from_lon, to_lat, to_lon, detailed=km < 80)}


# ---------- PREPARE A SEARCH ----------
# The checks and set-up shared by planning a journey and changing one.
def prepare(request):
    if request.travel_date < date.today():
        raise HTTPException(422, "The travel date has already passed.")
    if distance_km(request.start.model_dump(), request.end.model_dump()) < 0.1:
        raise HTTPException(422, "The start and destination are the same place.")
    start_city, end_city = nearest_city(request.start), nearest_city(request.end)
    net = network.with_places(request.start.model_dump(), start_city,
                              request.end.model_dump(), end_city)
    roads_ok = not request.allow_taxi or add_live_roads(net, start_city, end_city)
    leave = request.leave_after.hour * 60 + request.leave_after.minute if request.leave_after else None
    if start_city == end_city and leave is None:
        leave = 9 * 60              # a trip inside one city starts at 09:00 by default
    return net, start_city, end_city, leave, roads_ok


# ---------- JOURNEY PLAN ADDRESS ----------
# The main request: check it, search, apply the limits and recommend.
@app.post("/api/plan")
def plan(request: PlanRequest):
    net, start_city, end_city, leave, roads_ok = prepare(request)
    notes = ["Flight, train, bus and metro timings and fares are sample data."]
    if not roads_ok:
        notes.append("Live road data is unavailable, so some taxi times are rough estimates.")

    if start_city == end_city:
        journeys = find_local_journeys(net, leave, request.travellers, request.allow_taxi)
    else:
        journeys = find_journeys(net, start_city, end_city, request.travel_date,
                                 travellers=request.travellers, modes=request.modes,
                                 allow_taxi=request.allow_taxi, door_to_door=True)
        journeys = [j for j in journeys if leave is None or j["depart"] >= leave]

    suitable = apply_limits(journeys, request.budget, request.max_hours, request.min_comfort)
    message = None
    if not journeys:
        message = "No journey found. Try another date or time, or allow more modes or taxis."
    elif not suitable:
        message = (f"No journey fits all your limits. The lowest fare is "
                   f"Rs {min(j['fare'] for j in journeys)}, the shortest time is "
                   f"{min(j['minutes'] for j in journeys) / 60:.1f} hours and the best comfort "
                   f"is {max(j['comfort'] for j in journeys)}/10.")
    return {"found": len(suitable), "message": message, "notes": notes,
            "recommendations": [{"labels": pick["labels"],
                                 "journey": to_reply(net, pick["journey"], request.travel_date)}
                                for pick in recommend(suitable)],
            "all_routes": [{"labels": route["labels"],
                            "journey": to_reply(net, route["journey"], request.travel_date)}
                           for route in different_routes(net, suitable)]}


# ---------- CHECK A PLAN ----------
# The plan comes from the browser, so make sure it is a real, connected journey.
def check_plan(net, plan, kind, index, start_city, end_city):
    trips, bad = plan["trips"], HTTPException(422, "This journey is not valid. Please search again.")
    if len(plan["connections"]) != len(trips) + 1 or index >= len(plan[kind + "s"]):
        raise bad
    if not trips and start_city != end_city:
        raise bad
    city = start_city
    if plan["done"]:
        places = [plan["done"]["station"]] + [leg[k] for leg in plan["done"]["legs"]
                                              for k in ("from", "to")]
        known = all(leg["trip_id"] is None or leg["trip_id"] in net.trips
                    for leg in plan["done"]["legs"])
        if not known or any(p not in net.stations for p in places):
            raise bad
        city = net.stations[plan["done"]["station"]]["city_id"]
    for t in trips:
        order = [s["station_id"] for s in net.stops.get(t["trip_id"], [])]
        a, b = t["from_station"], t["to_station"]
        if a not in order or b not in order or order.index(a) >= order.index(b):
            raise bad
        if net.stations[a]["city_id"] != city:
            raise bad
        city = net.stations[b]["city_id"]
    if city != end_city:
        raise bad


# ---------- LIMITS AND TIMES IN WORDS ----------
def broken_limits(journey, search):
    over = []
    if not apply_limits([journey], budget=search.budget):
        over.append("over your budget")
    if not apply_limits([journey], max_hours=search.max_hours):
        over.append("longer than your time limit")
    if not apply_limits([journey], min_comfort=search.min_comfort):
        over.append("below your comfort level")
    return over


def time_text(travel_date, minutes):
    moment = datetime.combine(travel_date, time()) + timedelta(minutes=minutes)
    return f"{moment:%H:%M, %d %b}"


# ---------- CHANGE ADDRESS ----------
# Lists the alternatives for one part, each as a complete recalculated journey.
@app.post("/api/change")
def change(request: ChangeRequest):
    search = request.search
    net, start_city, end_city, leave, _ = prepare(search)
    old_plan = request.plan.model_dump(by_alias=True)
    check_plan(net, old_plan, request.kind, request.index, start_city, end_city)
    net.disrupted = {(t["trip_id"], t["day"]) for t in old_plan["disrupted"]}
    journeys = change_options(net, old_plan, request.kind, request.index, search.travel_date,
                              search.travellers, search.modes, search.allow_taxi, leave)

    def show_time(minutes):
        return time_text(search.travel_date, minutes)

    options = []
    for journey in journeys:
        reply = to_reply(net, journey, search.travel_date)
        options.append({"journey": reply, "limits_broken": broken_limits(journey, search),
                        "also_changes": side_effects(net, old_plan, reply["plan"], request.kind,
                                                     request.index, show_time)})
    return {"options": options}


# ---------- DISRUPTION ADDRESS ----------
# Simulates a delay or cancellation, then explains the result in one sentence
# and recommends the best ways to finish the journey.
@app.post("/api/disrupt")
def disruption(request: DisruptRequest):
    search = request.search
    net, start_city, end_city, leave, _ = prepare(search)
    plan = request.plan.model_dump(by_alias=True)
    check_plan(net, plan, "trip", request.index, start_city, end_city)
    net.disrupted = {(t["trip_id"], t["day"]) for t in plan["disrupted"]}
    result = disrupt(net, plan, request.index, request.delay, end_city, search.travel_date,
                     search.travellers, search.modes, search.allow_taxi, leave)
    if result is None:
        raise HTTPException(422, "This journey is not valid. Please search again.")

    kept, others = result["kept"], recommend(result["alternatives"])
    if kept:
        message = "You can still make this journey. The times below include the delay."
        if others:
            message += " There are also ways to arrive earlier."
    else:
        if request.delay is None:
            message = "This service is cancelled, so the rest of the journey must change."
        else:
            trip = trip_leg(net, plan["trips"][result["missed"]])
            message = (f"Because of the delay, you will miss the {trip['mode']} at "
                       f"{time_text(search.travel_date, trip['depart'])}.")
        message += (" Here are the best ways to continue." if others else
                    " We found no other way to continue within 24 hours.")
    return {"message": message,
            "kept": kept and to_reply(net, kept, search.travel_date),
            "options": [{"labels": pick["labels"],
                         "journey": to_reply(net, pick["journey"], search.travel_date),
                         "limits_broken": broken_limits(pick["journey"], search)}
                        for pick in others]}


# ---------- SAVED JOURNEYS ----------
# Work out the journey again before saving, so only real journeys are stored.
# The id goes in the share link. The key is secret and is needed to delete it.
@app.post("/api/trips")
def save(request: SaveRequest):
    search = request.search
    net, start_city, end_city, leave, _ = prepare(search)
    plan = request.plan.model_dump(by_alias=True)
    check_plan(net, plan, "connection", 0, start_city, end_city)
    net.disrupted = {(t["trip_id"], t["day"]) for t in plan["disrupted"]}
    journey = rebuild(net, plan, search.travel_date, search.travellers,
                      fixed_trips=len(plan["trips"]), allow_taxi=search.allow_taxi,
                      leave_after=leave)
    if journey is None:
        raise HTTPException(422, "This journey is not valid. Please search again.")
    reply = to_reply(net, journey, search.travel_date)
    trip_id, key = save_trip(search.model_dump(mode="json"), reply)
    return {"id": trip_id, "key": key, "journey": reply}


@app.get("/api/trips/{trip_id}")
def open_saved(trip_id: str):
    saved = load_trip(trip_id)
    if saved is None:
        raise HTTPException(404, "This saved journey does not exist or was deleted.")
    return saved


@app.delete("/api/trips/{trip_id}")
def delete_saved(trip_id: str, x_trip_key: str = Header()):
    if not delete_trip(trip_id, x_trip_key):
        raise HTTPException(404, "This saved journey does not exist or was already deleted.")
    return {"deleted": True}


# ---------- CITIES FOR THE MAP ----------
# Every city, and which pairs have a direct flight, train or bus.
@app.get("/api/cities")
def cities():
    pairs = set()
    for trip_id, trip in network.trips.items():
        ids = [network.stations[s["station_id"]]["city_id"] for s in network.stops[trip_id]]
        pairs |= {(*sorted((a, b)), trip["mode"]) for i, a in enumerate(ids) for b in ids[i + 1:] if a != b}
    return {"cities": [{"id": city_id, "city": name.title(), **chat.city_place(network, name)}
                       for name, city_id in network.cities.items()],
            "links": [{"a": a, "b": b, "mode": mode} for a, b, mode in sorted(pairs)]}


# ---------- CHATBOT ----------
# "known" is what the chat has understood so far. The page keeps it and sends it
# back with each message, so the server does not store any conversation.
class KnownTrip(BaseModel):
    start: Place | None = None
    end: Place | None = None
    travel_date: date | None = None
    leave_after: time | None = None
    travellers: int = Field(default=1, ge=1, le=20)
    budget: int | None = Field(default=None, gt=0)
    max_hours: int | None = Field(default=None, gt=0)
    modes: set[Literal["flight", "train", "bus"]] | None = None
    allow_taxi: bool = True


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=300)
    known: KnownTrip = KnownTrip()


@app.post("/api/chat")
def chat_message(request: ChatRequest):
    known = request.known.model_dump(mode="json", exclude_none=True)
    if "modes" in known:
        known["modes"] = sorted(known["modes"])
    if "leave_after" in known:
        known["leave_after"] = known["leave_after"][:5]
    return chat.answer(network, request.message, known)


@app.get("/api/chat/status")
def chat_status():
    return {"ai": ai_model.status}


# ---------- WEB PAGE ----------
# Sends the files in frontend/ to the browser. This must stay below the /api parts.
app.mount("/", StaticFiles(directory=FRONTEND, html=True))
