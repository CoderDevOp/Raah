"""Step 9: the chatbot. It turns a message into a normal Raah search.

Two helpers read each message:
  1. Rules (this file) read exact things: dates, prices, numbers and modes.
  2. The AI model (ai_model.py) finds places in freely worded sentences.
Routes and fares always come from Raah's own search, never from the AI.
"""
import re
from datetime import date, timedelta

from backend import ai_model
from backend.build_db import distance_km
from backend.live_apis import search_places

# ---------- WORDS WE KNOW ----------
OTHER_NAMES = {"new delhi": "delhi", "dilli": "delhi", "bombay": "mumbai", "bangalore": "bengaluru",
               "calcutta": "kolkata", "madras": "chennai", "banaras": "varanasi", "benares": "varanasi",
               "kashi": "varanasi", "cochin": "kochi", "poona": "pune", "amdavad": "ahmedabad"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
NUMBERS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
MODE_WORDS = {"flight": r"flights?|planes?|fly|flying|by air", "train": r"trains?|rail", "bus": r"bus(?:es)?"}
PREFER_WORDS = {"Cheapest": r"cheap(?:est|er)?|lowest (?:fare|price)|sasta",
                "Fastest": r"fast(?:est|er)?|quick(?:est|er)?|shortest|jaldi",
                "Most comfortable": r"comfort(?:able|ably)?|comfy",
                "Balanced": r"balanced|best"}
NUMBER = r"(\d+|" + "|".join(NUMBERS) + ")"
# Words that end a place name, as in "to Goa | on Friday" or "to Goa | under 3000".
PLACE_END = (r"(?=\s+(?:on|under|below|within|with|for|by|via|after|before|at|less|max|budget|only|using|"
             r"today|tomorrow|tonight|day|next|this|instead|and|but|without|no|leaving|please|in the|"
             + "|".join(WEEKDAYS) + r"|\d)\b|\s*[,.?!;]|\s*$)")

# ---------- HELP ANSWERS ----------
# Questions about using the site. The first group of words that matches wins.
HELP = [
    (r"\b(book|ticket|pay|payment|buy)", "Raah doesn't sell tickets or take payments. Plan your journey here, "
     "then book with the airline, railway or bus company."),
    (r"\b(real|live|accurate|correct|sample|data)\b", "Flight, train, bus and metro timings and fares are sample "
     "data made for this project. Place search and road distances are real."),
    (r"\b(cancel|cancelled|canceled|delay|delayed|late|missed)\b", "Open a journey, find that flight, train or bus "
     "under Step by step, and click \"Delay or cancel\". Raah then shows what you can still catch."),
    (r"\b(save|share|download|print|pdf|calendar|link)\b", "Open a journey and use the buttons above Step by step: "
     "Save, Copy link, Copy as text, Calendar file, or Print or PDF."),
    (r"\b(change|edit|replace|undo)\b", "Open a journey and click \"Change this train\" (or bus, flight or transfer) "
     "under Step by step. Everything after it is recalculated, and you can undo it."),
    (r"\b(compare|all routes|map)\b", "After a search, click \"Compare all routes on the map\" to see every route "
     "together with its time, price and stops."),
]


# ---------- FIND CITIES ----------
# Returns the city names in the text, in order, as (position, end, city).
def cities_in(net, text):
    names = {**{name: name for name in net.cities}, **OTHER_NAMES}
    pattern = r"\b(" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\b"
    return [(m.start(), m.end(), names[m[1]]) for m in re.finditer(pattern, text)]


# ---------- READ THE PLACES WITH RULES ----------
# Understands "from A to B", "to B from A" and the Hindi style "A se B".
def rule_places(net, text):
    for pattern, order in ((r"\bfrom (.+?) to (.+?)" + PLACE_END, ("start", "end")),
                           (r".*\bto (.+?) from (.+?)" + PLACE_END, ("end", "start"))):
        m = re.search(pattern, text)
        if m:
            return dict(zip(order, (m[1].strip(), m[2].strip())))
    # A short answer such as "to Taj Mahal" or "from Hauz Khas".
    m = re.search(r"^(?:(?:i |we )?(?:want|need|have) to )?(?:go |travel |going )?(from|to|visit|reach) (?!go\b|travel\b|visit\b|reach\b|see\b)(.+?)" + PLACE_END, text)
    if m:
        return {"start" if m[1] == "from" else "end": m[2].strip()}
    found, unknown = {}, []
    for begin, end, city in cities_in(net, text):
        before, after = text[:begin].rstrip(), text[end:].lstrip()
        if re.search(r"\b(from|in|at)$", before) or re.match(r"(se|to)\b", after):
            found.setdefault("start", city)
        elif re.search(r"\b(to|for|reach|visit|visiting|towards)$", before) or re.match(r"(tak|jana|jaana)\b", after):
            found.setdefault("end", city)
        else:
            unknown.append(city)
    if len(unknown) == 2 and not found:
        found = {"start": unknown[0], "end": unknown[1]}
    elif len(unknown) == 1 and len(found) == 1:
        found["end" if "start" in found else "start"] = unknown[0]
    elif len(unknown) == 1 and not found:
        found = {"either": unknown[0]}
    return found


# ---------- READ THE DATE ----------
# The AI is poor at calendar sums, so Python works out the date.
def read_date(text, today):
    if "day after tomorrow" in text or re.search(r"\bparso\b", text):
        return today + timedelta(days=2)
    if re.search(r"\b(tomorrow|kal)\b", text):
        return today + timedelta(days=1)
    if re.search(r"\b(today|tonight|aaj)\b", text):
        return today
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if m:
        return safe_date(int(m[1]), int(m[2]), int(m[3]))
    month = "(" + "|".join(MONTHS) + r")[a-z]*"
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: of)? " + month + r"\b", text)
    day, name = (m[1], m[2]) if m else (None, None)
    if not m and (m := re.search(r"\b" + month + r" (\d{1,2})(?:st|nd|rd|th)?\b", text)):
        name, day = m[1], m[2]
    if day:
        number = MONTHS.index(name) + 1
    elif m := re.search(r"\b(\d{1,2})/(\d{1,2})\b", text):
        day, number = m[1], int(m[2])
    if day:                                  # a date that has passed means next year
        found = safe_date(today.year, number, int(day))
        return safe_date(today.year + 1, number, int(day)) if found and found < today else found
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b|\bon {name[:3]}\b", text):
            return today + timedelta(days=(i - today.weekday()) % 7 or 7)
    if "weekend" in text:
        return today + timedelta(days=(5 - today.weekday()) % 7 or 7)
    return None


def safe_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


# ---------- READ NUMBERS AND CHOICES ----------
def to_number(word):
    return NUMBERS.get(word) or int(word)


def rule_details(text, today):
    found = {}
    if day := read_date(text, today):
        found["travel_date"] = day
    # Travellers: "3 people", "with 2 friends" (plus the user), "2 of us".
    if m := re.search(NUMBER + r" (?:people|persons?|travell?ers?|adults?|passengers?|members|of us|tickets?|log)\b", text):
        found["travellers"] = to_number(m[1])
    elif m := re.search(r"\bwith (?:my )?" + NUMBER + r" (?:friends?|others?|kids|children|colleagues)\b", text):
        found["travellers"] = to_number(m[1]) + 1
    elif re.search(r"\b(me and my|with my) (wife|husband|friend|brother|sister|mother|father|mom|dad)\b", text):
        found["travellers"] = 2
    elif re.search(r"\b(alone|solo|just me)\b", text):
        found["travellers"] = 1
    # Money and time limits: "under 3000", "budget 5k", "within 10 hours".
    limit = r"(?:under|below|within|less than|max(?:imum)?|up ?to|at most|budget(?: of| is)?)"
    if m := re.search(limit + r" (\d+) ?(?:hours?|hrs?|h)\b", text):
        found["max_hours"] = int(m[1])
    money = re.search(limit + r" (?:rs\.?|₹|inr)? ?(\d[\d,]*(?:\.\d+)?) ?(k|thousand)?\b(?! ?(?:hours?|hrs?|h|people|persons?)\b)", text) \
        or re.search(r"(?:₹|\brs\.?) ?(\d[\d,]*(?:\.\d+)?) ?(k|thousand)?\b", text)
    if money:
        found["budget"] = int(float(money[1].replace(",", "")) * (1000 if money[2] else 1))
        found["per_person"] = bool(re.search(r"\b(each|per person|per head)\b", text))
    elif re.search(r"\b(no|any) (budget|price|limit)\b", text):
        found["budget"] = None
    # Leaving time: "after 6 pm", "in the evening". But "by evening" means arriving, so skip it.
    if m := re.search(r"\bafter (\d{1,2})(?::(\d\d))? ?(am|pm)\b", text):
        hour = int(m[1]) % 12 + (12 if m[3] == "pm" else 0)
        if int(m[2] or 0) < 60:
            found["leave_after"] = f"{hour:02}:{m[2] or '00'}"
    elif m := re.search(r"(?<!\bby )(?<!\bby the )\b(morning|afternoon|evening|night|tonight)\b", text):
        found["leave_after"] = {"morning": "06:00", "afternoon": "12:00", "evening": "17:00"}.get(m[1], "20:00")
    # Transport: "no flights" removes one, "by train or bus" keeps only those.
    no = r"\b(?:no|without|avoid|not by|except|don't want(?: a| to)?|not) (?:a |any )?"
    removed = {mode for mode, words in MODE_WORDS.items() if re.search(no + rf"(?:{words})\b", text)}
    named = {mode for mode, words in MODE_WORDS.items() if re.search(rf"\b(?:{words})\b", text)} - removed
    if removed or named:
        found["modes"] = sorted(named or set(MODE_WORDS) - removed)
    elif re.search(r"\b(any|all) (transport|modes?|options?)\b", text):
        found["modes"] = None
    if re.search(no + r"(?:taxis?|cabs?)\b", text):
        found["allow_taxi"] = False
    for label, words in PREFER_WORDS.items():
        if re.search(rf"\b(?:{words})\b", text):
            found["prefer"] = label
            break
    # A limit of 0 makes no sense, so ignore it.
    return {k: v for k, v in found.items() if not (k in ("budget", "max_hours") and v == 0)}


# ---------- ASK THE AI ----------
# The examples teach the model which JSON we want.
INSTRUCTIONS = (
    "You read messages for an Indian travel planner. Find where the trip starts and where it ends. "
    'Reply only with JSON: {"from": place or null, "to": place or null, "travellers": number or null}. '
    "Copy place names exactly as the user wrote them, with the city if given. "
    "Use null for anything that is not in the message. Never guess.")
EXAMPLES = [
    ("I'm at Hauz Khas Delhi and need to reach the Taj Mahal tomorrow",
     '{"from": "Hauz Khas Delhi", "to": "Taj Mahal", "travellers": null}'),
    ("planning a trip to baga beach with my parents", '{"from": null, "to": "baga beach", "travellers": 3}'),
    ("mujhe jaipur se udaipur jana hai", '{"from": "jaipur", "to": "udaipur", "travellers": null}'),
    ("we live in Pune, the four of us want to see Fort Kochi",
     '{"from": "Pune", "to": "Fort Kochi", "travellers": 4}'),
    ("hello, what can you do?", '{"from": null, "to": null, "travellers": null}'),
]


def ai_places(net, text):
    messages = [{"role": "system", "content": INSTRUCTIONS}]
    for question, answer in EXAMPLES:
        messages += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
    answer = ai_model.ask(messages + [{"role": "user", "content": text}]) or {}
    # Keep a place only if its words are really in the message, so the AI cannot invent one.
    found, said = {}, set(re.findall(r"\w+", text))
    for key, name in (("start", "from"), ("end", "to")):
        place = answer.get(name)
        if isinstance(place, str) and place.strip():
            words = re.findall(r"\w+", place.lower())
            if words and all(word in said for word in words):
                found[key] = " ".join(words)
    if found.get("start") == found.get("end"):
        found = {}
    people = answer.get("travellers")
    if isinstance(people, int) and 1 < people <= 20:
        found["travellers"] = people
    return found


# ---------- RULES AND AI TOGETHER ----------
# The rules are quick and exact, so they go first. The AI reads the sentence
# only if the rules did not find both places. It may also add the travellers.
def combine_places(net, text, rules):
    places = rule_places(net, text)
    if {"start", "end"} <= set(places):
        return places
    # Short messages such as "only trains", "to Goa" or "Agra" need no AI.
    if (len(text.split()) <= 4 and (rules or places) and "either" not in places) or text == places.get("either"):
        return places
    guess = ai_places(net, text)
    people = guess.pop("travellers", None)
    if people:
        rules.setdefault("travellers", people)
    if guess:
        places = {**{k: v for k, v in places.items() if k != "either"}, **guess}
    return places


# ---------- FROM A NAME TO A PLACE ----------
# A city name means its main railway station (or bus stand).
def city_place(net, city):
    stations = {net.stations[s]["type"]: net.stations[s] for s in net.stations_in[net.cities[city]]}
    station = stations.get("rail") or stations["bus"]
    return {"name": f"{city.title()} ({station['name']})", "lat": station["lat"], "lon": station["lon"]}


# Anything else is looked up in the place search. Returns None if it is not near our cities.
def find_place(net, name):
    name = re.sub(r"^(the|my home in|home in) ", "", name.strip())
    cities = cities_in(net, name)
    if len(cities) == 1 and cities[0][0] == 0 and cities[0][1] == len(name):
        return city_place(net, cities[0][2])
    main = [net.stations[s] for s in net.trips_at]
    if cities:                               # "city palace udaipur" must be in Udaipur
        main = [s for s in main if s["city_id"] == net.cities[cities[-1][2]]]
    for place in search_places(net, name):
        if min(distance_km(place, s) for s in main) <= 60:
            return {"name": ", ".join(filter(None, (place["name"], place["area"]))),
                    "lat": place["lat"], "lon": place["lon"]}
    return None


# ---------- SAY WHAT WAS UNDERSTOOD ----------
# Shown to the user, so that they can notice a mistake.
def in_words(known):
    day = date.fromisoformat(known["travel_date"])
    parts = [f"{known['start']['name']} → {known['end']['name']}", f"{day:%a} {day.day} {day:%b}"]
    if known.get("leave_after"):
        parts.append(f"after {known['leave_after']}")
    if known.get("travellers", 1) > 1:
        parts.append(f"{known['travellers']} travellers")
    if known.get("budget"):
        parts.append(f"total under ₹{known['budget']:,}")
    if known.get("max_hours"):
        parts.append(f"within {known['max_hours']} hours")
    if known.get("modes"):
        parts.append(" or ".join(known["modes"]) + " only")
    if known.get("allow_taxi") is False:
        parts.append("no taxis")
    return parts


# ---------- ANSWER A MESSAGE ----------
# "known" holds what the user said earlier, so "make it Saturday" also works.
# "search" in the answer is a complete search for the page to run, or None.
def answer(net, message, known, today=None):
    today = today or date.today()
    text = re.sub(r"\s+", " ", message.lower().replace("’", "'")).strip()
    rules, places = rule_details(text, today), rule_places(net, text)

    def reply(words, search=None, prefer=None):
        return {"reply": words, "known": known, "search": search, "prefer": prefer,
                "understood": in_words(known) if search else [], "ai": ai_model.status}

    # Questions about the site, when no place is mentioned.
    if not places:
        for words, help_text in HELP:
            if re.search(words, text) and not ({"travel_date", "budget"} & set(rules)):
                return reply(help_text)

    places = combine_places(net, text, rules)

    if re.search(r"\b(return trip|return journey|reverse|other way|way back)\b", text) and known.get("end") and known.get("start"):
        known = {**known, "start": known["end"], "end": known["start"]}
        places = {}
    elif not places and not rules:
        return reply("I can plan a trip for you. Tell me where you start, where you want to go, and when. "
                     "For example: \"Delhi to Manali on Friday under ₹3000\".")

    # A single city fills whichever place is still missing.
    if "either" in places:
        city = places.pop("either")
        places["start" if known.get("end") and not known.get("start") else "end"] = city
    if {"start", "end"} <= set(places):
        known = {}                           # a completely new trip
    known = dict(known)
    for key, name in places.items():
        place = find_place(net, name)
        if not place:
            return reply(f"I couldn't find \"{name}\" near a city we cover. The cities are "
                         + ", ".join(sorted(c.title() for c in net.cities)) + ".")
        known[key] = place

    prefer = rules.pop("prefer", None)
    if rules.pop("per_person", False) and rules.get("budget"):
        rules["budget"] *= rules.get("travellers", known.get("travellers", 1))
    if "travel_date" in rules:
        rules["travel_date"] = rules["travel_date"].isoformat()
    if not 1 <= rules.get("travellers", 1) <= 20:
        return reply("I can plan for 1 to 20 travellers. How many are you?")
    known.update(rules)

    if not known.get("start") and not known.get("end"):
        return reply("Where are you starting from, and where do you want to go?")
    if not known.get("start"):
        return reply(f"Where will you start your trip to {known['end']['name']}?")
    if not known.get("end"):
        return reply(f"Where do you want to go from {known['start']['name']}?")
    if distance_km(known["start"], known["end"]) < 0.1:
        return reply("The start and destination are the same place. Where do you want to go?")
    known.setdefault("travel_date", (today + timedelta(days=1)).isoformat())
    return reply(", ".join(in_words(known)), {k: v for k, v in known.items() if v is not None}, prefer)
