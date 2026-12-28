"""Step 3: recommend the cheapest, fastest, most comfortable and balanced journeys.

Run:  python -m backend.rank Jaipur Goa --date 2027-01-04 --travellers 3 --budget 25000
Help: python -m backend.rank --help
"""
import argparse
from datetime import date, timedelta

from backend.config import DB_FILE
from backend.search import Network, find_journeys, show

# ---------- BALANCED WEIGHTS ----------
# How much each thing matters in the balanced score. They add up to 1.
WEIGHTS = {"fare": 0.35, "minutes": 0.35, "comfort": 0.20, "changes": 0.10}


# ---------- APPLY LIMITS ----------
# Keep only the journeys that fit the user's budget, time and comfort limits.
def apply_limits(journeys, budget=None, max_hours=None, min_comfort=None):
    return [j for j in journeys
            if (budget is None or j["fare"] <= budget)
            and (max_hours is None or j["minutes"] <= max_hours * 60)
            and (min_comfort is None or j["comfort"] >= min_comfort)]


# ---------- BALANCED SCORE ----------
# Rupees and minutes cannot be added directly, so each value is first changed
# to a 0-1 scale: 0 is the best journey in the list and 1 is the worst.
# The lowest total is the most balanced journey.
def balanced_scores(journeys):
    scores = [0.0] * len(journeys)
    for field, weight in WEIGHTS.items():
        values = [j[field] for j in journeys]
        low, high = min(values), max(values)
        if low == high:
            continue                # all the same, so it cannot help us choose
        for i, value in enumerate(values):
            badness = (value - low) / (high - low)
            if field == "comfort":  # for comfort, a higher value is better
                badness = 1 - badness
            scores[i] += weight * badness
    return scores


# ---------- FOUR RECOMMENDATIONS ----------
# Pick the best journey of each kind. If one journey wins twice, it is
# shown once with both labels, e.g. "Fastest + Balanced".
def recommend(journeys):
    if not journeys:
        return []
    scores = balanced_scores(journeys)
    positions = range(len(journeys))
    winners = {
        "Cheapest": min(positions, key=lambda i: (journeys[i]["fare"], journeys[i]["minutes"])),
        "Fastest": min(positions, key=lambda i: (journeys[i]["minutes"], journeys[i]["fare"])),
        "Most comfortable": min(positions, key=lambda i: (-journeys[i]["comfort"], scores[i])),
        "Balanced": min(positions, key=lambda i: (scores[i], journeys[i]["fare"])),
    }
    labels = {}
    for label, i in winners.items():
        labels.setdefault(i, []).append(label)
    return [{"labels": names, "journey": journeys[i]} for i, names in labels.items()]


# ---------- ALL DIFFERENT ROUTES ----------
# The recommended journeys come first, then one journey for every other path,
# e.g. "train to Jaipur, then bus to Udaipur". Many journeys follow the same path
# at different times, so we keep the best one. The page shows this same list as
# cards and on the map.
def different_routes(net, journeys, limit=8):
    if not journeys:
        return []
    ranked = sorted(zip(balanced_scores(journeys), range(len(journeys))))
    fastest = min(journeys, key=lambda j: (j["minutes"], j["fare"]))
    picks = recommend(journeys)

    # Two journeys have the same path if they use the same modes and cities.
    def path_of(journey):
        city = lambda station: net.stations[station]["city_id"]
        path = tuple((leg["mode"], city(leg["from"]), city(leg["to"]))
                     for leg in journey["legs"] if leg["trip_id"])
        # Inside one city there are no trips, so compare the local modes.
        return path or tuple(leg["mode"] for leg in journey["legs"])

    seen, others = {path_of(pick["journey"]) for pick in picks}, []
    for _, i in ranked:
        # Skip long detours: over 3 times slower than the fastest, and not cheaper.
        if journeys[i]["minutes"] > 3 * fastest["minutes"] and journeys[i]["fare"] >= fastest["fare"]:
            continue
        if path_of(journeys[i]) not in seen:
            seen.add(path_of(journeys[i]))
            others.append({"labels": [], "journey": journeys[i]})
    return (picks + others)[:limit]


# ---------- READ USER CHOICES ----------
# Reads options such as --budget from the command line and rejects bad values.
def read_choices(network):
    def city(text):
        if text.lower() not in network.cities:
            raise argparse.ArgumentTypeError(f"choose from {', '.join(network.cities)}")
        return text.lower()

    def modes(text):
        chosen = set(text.lower().split(","))
        if not chosen <= {"flight", "train", "bus"}:
            raise argparse.ArgumentTypeError("use flight, train and bus, separated by commas")
        return chosen

    def positive(text):
        if not text.isdigit() or int(text) == 0:
            raise argparse.ArgumentTypeError("must be a whole number above 0")
        return int(text)

    parser = argparse.ArgumentParser(description="Recommend journeys between two cities")
    parser.add_argument("from_city", type=city)
    parser.add_argument("to_city", type=city)
    parser.add_argument("--date", type=date.fromisoformat,
                        default=date.today() + timedelta(days=1), help="YYYY-MM-DD")
    parser.add_argument("--travellers", type=positive, default=1)
    parser.add_argument("--budget", type=positive, help="total rupees for the whole group")
    parser.add_argument("--max-hours", type=positive)
    parser.add_argument("--min-comfort", type=float, help="from 0 to 10")
    parser.add_argument("--modes", type=modes, help="for example: train,bus")
    parser.add_argument("--no-taxi", action="store_true")
    choices = parser.parse_args()
    if choices.from_city == choices.to_city:
        parser.error("please choose two different cities")
    return choices


# ---------- RUN ----------
# Search, apply the limits, then print the recommendations.
def main():
    if not DB_FILE.exists():
        raise SystemExit("planner.db not found. Run: python -m backend.build_db")
    network = Network()
    c = read_choices(network)
    journeys = find_journeys(network, network.cities[c.from_city], network.cities[c.to_city],
                             c.date, travellers=c.travellers, modes=c.modes,
                             allow_taxi=not c.no_taxi)
    if not journeys:
        raise SystemExit("No journey found. Try another date or allow more modes.")
    suitable = apply_limits(journeys, c.budget, c.max_hours, c.min_comfort)
    if not suitable:
        raise SystemExit(
            "No journey fits all your limits. Without them, "
            f"the lowest fare is Rs {min(j['fare'] for j in journeys)}, "
            f"the shortest time is {min(j['minutes'] for j in journeys) / 60:.1f} hours and "
            f"the best comfort is {max(j['comfort'] for j in journeys)}/10.")
    print(f"{c.from_city.title()} to {c.to_city.title()} on {c.date:%A, %d %B %Y}: "
          f"{len(suitable)} of {len(journeys)} journeys fit your choices")
    for pick in recommend(suitable):
        show(network, " + ".join(pick["labels"]).upper(), pick["journey"])


if __name__ == "__main__":
    main()
