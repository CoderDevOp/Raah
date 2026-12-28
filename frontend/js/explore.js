// The first map: every city as a small station board. Click two cities to plan a trip.

// ---------- SETTINGS ----------
const IDEAS = [["Delhi", "Manali", "Night bus to the mountains"], ["Jaipur", "Udaipur", "Forts to lakes"],
  ["Mumbai", "Goa", "Train along the coast"], ["Kolkata", "Varanasi", "To the ghats"]];
const LEFT_SIDE = ["Mumbai", "Ahmedabad", "Goa", "Jaipur", "Amritsar", "Bengaluru", "Udaipur"];   // labels that sit left of the dot
const BELOW = ["Agra"];               // labels that sit under the dot
let cityData = null;                 // cities and direct links from the backend
let hoverCity = null;
const linkModes = new Set(["flight", "train", "bus"]);

// ---------- LOAD ----------
async function loadCities() {
  cityData = await fetch("/api/cities").then((r) => r.ok ? r.json() : null).catch(() => null);
  if (!cityData) return void ($("ideas").hidden = true);
  $("idea-list").replaceChildren(...IDEAS.map(([from, to, why]) => {
    const card = make("button", "idea", make("strong", "", `${from} → ${to}`), make("span", "", why));
    card.type = "button";
    card.addEventListener("click", () => {
      choose("start", cityNamed(from));
      choose("end", cityNamed(to));
      $("form").requestSubmit();
    });
    return card;
  }));
  if (!shown && $("results").hidden && $("loading").hidden) showCities();
}
const cityNamed = (name) => cityData.cities.find((c) => c.city === name);
const isChosen = (id, city) => chosen[id]?.lat === city.lat && chosen[id]?.lon === city.lon;

// ---------- CHOOSE A CITY ----------
// The first click sets the start and the second sets the destination.
function choose(id, { name, lat, lon }) {
  chosen[id] = { name, lat, lon };
  $(id).value = name;
}
function clickCity(city) {
  if (isChosen("start", city)) { chosen.start = null; $("start").value = ""; }
  else if (isChosen("end", city)) { chosen.end = null; $("end").value = ""; }
  else choose(chosen.start ? "end" : "start", city);
  showCities();
}

// ---------- DRAW THE CITIES ----------
function showCities() {
  if (!cityData || !map) return;
  shown = compared = null;
  target = cityData.cities.map((c) => [c.lat, c.lon]);
  drawExploreBar();
  map.invalidateSize();
  map.fitBounds(L.latLngBounds(target), { padding: [40, 40], animate: false });
  cityLayer.clearLayers();
  drawLinks();
  for (const city of cityData.cities) {
    const state = isChosen("start", city) ? " is-start" : isChosen("end", city) ? " is-end" : "";
    const board = make("div", `city${LEFT_SIDE.includes(city.city) ? " left" : BELOW.includes(city.city) ? " below" : ""}${state}`, make("i", ""), make("b", "", city.city));
    L.marker([city.lat, city.lon], {
      icon: L.divIcon({ html: board, className: "", iconSize: [0, 0] }), title: `Choose ${city.city}`, alt: city.city,
    }).on("click", () => clickCity(city))
      .on("keypress", (event) => { if (event.originalEvent.key === "Enter") clickCity(city); })
      .on("mouseover", () => { hoverCity = city.id; drawLinks(); })
      .on("mouseout", () => { hoverCity = null; drawLinks(); })
      .addTo(cityLayer);
  }
}

// ---------- DIRECT SERVICES ----------
// Thin lines for direct flights, trains and buses. Pointing at a city, or
// choosing it as the start, shows only the lines from that city.
let linkLines = [];
function drawLinks() {
  if (shown || compared) return;
  linkLines.forEach((line) => line.remove());
  linkLines = [];
  const place = Object.fromEntries(cityData.cities.map((c) => [c.id, c]));
  const focus = hoverCity ?? cityData.cities.find((c) => isChosen("start", c))?.id;
  for (const { a, b, mode } of cityData.links) {
    if (!linkModes.has(mode) || (focus && a !== focus && b !== focus)) continue;
    const from = [place[a].lat, place[a].lon], to = [place[b].lat, place[b].lon];
    const line = L.polyline(mode === "flight" ? flightArc(from, to) : [from, to], {
      color: MODES[mode][1], weight: focus ? 3 : 1.5, opacity: focus ? 0.85 : 0.35,
      dashArray: mode === "flight" ? "6 6" : null, interactive: false });
    linkLines.push(line.addTo(cityLayer));
  }
}

// ---------- BAR ABOVE THE CITY MAP ----------
// Says what to do next, and switches each kind of line on or off.
function drawExploreBar() {
  const text = !chosen.start ? "Click a city on the map to start"
    : !chosen.end ? `From ${chosen.start.name}. Now click where you want to go`
      : `${chosen.start.name} → ${chosen.end.name}`;
  const head = make("div", "bar-head", make("strong", "", text));
  if (chosen.start && chosen.end) {
    const go = make("button", "go", "Find journeys");
    go.type = "button";
    go.addEventListener("click", () => $("form").requestSubmit());
    head.append(go);
  }
  const parts = make("div", "parts", ...["flight", "train", "bus"].map((mode) => {
    const [name, colour] = MODES[mode];
    const button = make("button", "part", icon(mode), `Direct ${name === "Bus" ? "buses" : name.toLowerCase() + "s"}`);
    button.type = "button";
    button.style.setProperty("--colour", colour);
    button.setAttribute("aria-pressed", linkModes.has(mode));
    button.addEventListener("click", () => {
      linkModes[linkModes.has(mode) ? "delete" : "add"](mode);
      button.setAttribute("aria-pressed", linkModes.has(mode));
      drawLinks();
    });
    return button;
  }));
  $("trip-bar").replaceChildren(head, parts);
  $("trip-bar").hidden = false;
}

// ---------- START ----------
// Keep the city map in step with the form.
for (const id of ["start", "end"]) $(id).addEventListener("blur", () => { if (!shown && !compared && $("loading").hidden) showCities(); });
$("swap").addEventListener("click", () => { if (!shown && !compared) showCities(); });
loadCities();
