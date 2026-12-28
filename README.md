# Raah: Journey Planner (prototype)

*Raah* (राह) is Hindi for "path".

Plans door-to-door journeys between 18 Indian cities by combining flights, trains, buses, metro,
taxis and walking. It recommends the cheapest, fastest, most comfortable and balanced journeys.
It does not sell tickets or take payments.

**Cities:** Delhi, Mumbai, Jaipur, Bengaluru, Goa, Hyderabad, Chennai, Kolkata, Pune, Ahmedabad,
Udaipur, Agra, Lucknow, Varanasi, Chandigarh, Amritsar, Kochi, Manali

## Run it

You need Python (tested with version 3.13). Open PowerShell in this folder.

First time only:

```powershell
python -m venv .venv
```
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Every time:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:8000. The API test page is at http://127.0.0.1:8000/docs.
Press `Ctrl+C` to stop.

If you copy the project to another computer, leave out the `.venv` folder and create it there.

## Chatbot AI model (optional)

The chatbot works straight away with simple keyword matching. To also use the free AI model
([Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), Apache 2.0 licence)
from Hugging Face, run these once. The model is a 3.1 GB download and needs about 4 GB of free memory.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
```
```powershell
.\.venv\Scripts\python.exe -m tools.download_model
```

Then restart the app. The model runs on your own computer, so no account or key is needed.
The AI only works out the places and travellers in a message. Routes, times and fares always
come from Raah's own search, so the AI cannot make them up. A place the user mentions is still
looked up with Photon, as in the search form.

## Features

- Place search and real road distances from free live APIs
- Limits for budget, time, comfort, group size, transport modes and leaving time
- Clickable city map showing direct flights, trains and buses
- **Play journey** moves a vehicle along the route with a running clock
- A coloured time strip on each route shows travel and waiting time
- **Ask Raah** chatbot answers questions about the open journey, and can start a delay or cancellation check
- Type in the chat "Delhi to Manali on Friday under 3000" and get routes
- Every route is listed as a numbered card, recommended ones first, and all can be compared on one map
- Change any part of a journey: later connections, times and fares are recalculated
- Simulate a delay or cancellation and get alternative routes
- Route map with a different style for each transport mode
- Save, share by link or text, add to a calendar, print or save as PDF

## Where the data comes from

| Data | Source |
|---|---|
| Flight, train, bus and metro timings, frequencies and fares | **Sample data made for this project** |
| Station names | Real, with approximate coordinates |
| Place search | Photon, using OpenStreetMap (live) |
| Road distance, driving time and road shapes | OSRM (live). 40% is added to driving time for traffic |
| Taxi fares | Our formula: Rs 60 + Rs 17 per km, up to 4 people in a taxi |
| Walking time | Estimated from distance |
| Map | OpenStreetMap and Leaflet |
| Train lines on the map | Approximate, through hand-picked towns |

If a live API is down, the app uses its own stations and distance estimates.

## How it works

1. **Data:** `build_db.py` checks the CSV files in `data/` and builds `planner.db`.
2. **Search:** `search.py` follows trips from city to city (depth-first search, at most 2 changes).
   It rejects a connection if there is not enough time to get off, transfer and board.
   Dijkstra's algorithm finds the quickest metro or city bus route inside a city.
3. **Remove poor options:** a journey is dropped if another is at least as good in fare, departure,
   arrival, changes and comfort (a Pareto filter).
4. **Rank:** `rank.py` puts fare, time, comfort and changes on a 0-1 scale and combines them with
   weights of 35%, 35%, 20% and 10% for the balanced journey.
5. **Change:** `change.py` keeps everything before the changed part and rebuilds everything after it.
6. **Problems:** `disrupt.py` searches again from the station where the traveller is stuck.

## Folder structure

```
raah/
├── app.py                 starts the app
├── requirements.txt       Python packages to install
├── requirements-ai.txt    extra packages for the chatbot's AI model
├── README.md
├── backend/               everything the server does
│   ├── api.py             receives requests and sends replies
│   ├── config.py          where the files and folders are
│   ├── build_db.py        checks the CSV files and builds the database
│   ├── search.py          route search
│   ├── rank.py            limits and recommendations
│   ├── change.py          changing one part of a journey
│   ├── disrupt.py         delays and cancellations
│   ├── chat.py            chatbot: turns a message into a search
│   ├── ai_model.py        runs the Hugging Face model
│   ├── live_apis.py       Photon and OSRM, with backups
│   ├── map_paths.py       shapes of roads and railways for the map
│   └── storage.py         saved journeys
├── frontend/              the web page
│   ├── index.html
│   ├── css/style.css
│   ├── js/                app.js, map.js, compare.js, trip.js, chat.js,
│   │                      explore.js (city map), play.js (animation)
│   └── libs/leaflet/      the map library
├── data/                  sample data (CSV files)
├── database/              made by the app: planner.db, saved_trips.db
├── tools/                 terminal helpers: explore.py, fetch_roads.py,
│                          download_model.py, check_chatbot.py
└── tests/                 automatic tests
```

Run `.\.venv\Scripts\python.exe -m tools.fetch_roads` after moving a station, to update its road distances.

## Change the sample data

Edit the files in `data/`, then run this and restart the app:

```powershell
.\.venv\Scripts\python.exe -m backend.build_db
```

The build stops with a clear message if a station is unknown or a trip is impossibly fast.
Saved journeys are not affected.

## Test it

The tests need no internet. They run four at a time:

```powershell
.\.venv\Scripts\python.exe tests\run_tests.py
```

## Limits

- Timings and fares are not real, so do not use them for actual travel.
- Delays and cancellations are simulated. There is no live status.
- An address must be within 60 km of a main station in one of the 18 cities.
- Comfort points and balanced weights are our own design choices.
- Share links work only on the same computer until the app is put online.

## Future work

Live data for all services, live traffic, more cities and more languages.
