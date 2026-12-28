"""Scores the chatbot on freely worded messages, with and without the AI model.

Run:  python -m tools.check_chatbot
"""
import time

from backend import ai_model, chat
from backend.api import network

# ---------- TEST MESSAGES ----------
# Message, words expected in the start, words expected in the destination, travellers.
MESSAGES = [
    ("Delhi to Goa tomorrow", "delhi", "goa", None),
    ("from Bandra Mumbai to Shaniwar Wada Pune by bus", "bandra", "shaniwar", None),
    ("I need to reach Baga Beach by evening, I am in Pune", "pune", "baga", None),
    ("planning to see Fort Kochi, we stay in Bengaluru", "bengaluru", "fort kochi", None),
    ("my flight lands in Mumbai and then I must get to Udaipur", "mumbai", "udaipur", None),
    ("mumbai se goa jana hai 3 log", "mumbai", "goa", 3),
    ("Taking my wife and two kids to the Taj Mahal, starting in Jaipur", "jaipur", "taj mahal", 4),
    ("how can I get from Charminar to Marina Beach", "charminar", "marina", None),
    ("I live in Lucknow and want to see the ghats in Varanasi", "lucknow", "varanasi", None),
    ("Need to be in Chennai on Monday, currently in Kolkata", "kolkata", "chennai", None),
    ("Golden Temple trip from Chandigarh", "chandigarh", "golden temple", None),
    ("Amritsar jaana hai Delhi se", "delhi", "amritsar", None),
    ("leaving Hyderabad for Pune with 2 friends", "hyderabad", "pune", 3),
    ("me and my brother are in Ahmedabad, we want to visit Udaipur", "ahmedabad", "udaipur", 2),
    ("Can you find something to Manali? I'm starting at Hauz Khas", "hauz khas", "manali", None),
    ("office trip, 6 people, Bengaluru to Hyderabad", "bengaluru", "hyderabad", 6),
    ("I want to go to Kochi", None, "kochi", None),
    ("I'm in Agra", "agra", None, None),
    ("thanks, that was helpful", None, None, None),
    ("tell me a joke", None, None, None),
]


# ---------- CHECK ONE MESSAGE ----------
def is_right(message, start, end, people):
    text = message.lower()
    rules = chat.rule_details(text, chat.date.today())
    places = chat.combine_places(network, text, rules)
    if "either" in places:
        places["end"] = places.pop("either")
    for key, expected in (("start", start), ("end", end)):
        if (expected is None) != (places.get(key) is None) or (expected and expected not in places[key]):
            return False, places
    return rules.get("travellers") == people, {**places, "travellers": rules.get("travellers")}


# ---------- RUN ----------
if __name__ == "__main__":
    for name in ("Keywords only", "Keywords + AI"):
        if name.endswith("AI"):
            ai_model.load()
            if ai_model.status != "ready":
                raise SystemExit("The AI model is not installed. See tools/download_model.py")
        began, right = time.time(), 0
        print(f"\n{name}")
        for message, *expected in MESSAGES:
            good, found = is_right(message, *expected)
            right += good
            if not good:
                print(f"  wrong: {message}  ->  {found}")
        print(f"  {right} of {len(MESSAGES)} right, {(time.time() - began) / len(MESSAGES):.1f} seconds each")
