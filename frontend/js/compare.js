// Shows all the different routes together, in a list and on the map.

// ---------- SETTINGS ----------
// One colour for each route. The numbers also tell the routes apart.
const ROUTE_COLOURS = ["#3451c6", "#c2410c", "#24763a", "#8e2fa8", "#8a6100", "#0e7c86", "#c81e63", "#4b5563"];
let routeResults = [];       // the cards on the page, one for each route
let routes = [];             // the journey on each card
let activeRoute = null;      // the route being pointed at or picked, or null

// ---------- PREPARE ----------
// Runs after every search. The button is hidden if there is nothing to compare.
function setUpRoutes(results) {
  routeResults = results;
  routes = results.map((r) => r.journey);
  $("compare").hidden = routes.length < 2;
  closeRoutes();
}

// ---------- OPEN AND CLOSE ----------
$("compare").addEventListener("click", () => {
  if ($("routes").hidden) openRoutes();
  else select(current);                      // go back to one journey
});

function openRoutes() {
  stopPlaying();
  routes = routeResults.map((r) => r.journey);   // includes the user's changes
  activeRoute = pinnedRoute = null;
  $("routes").hidden = false;
  $("one-journey").hidden = true;            // hide the single journey meanwhile
  $("compare").textContent = "Back to one journey";
  $("compare").setAttribute("aria-expanded", "true");
  document.querySelectorAll(".card").forEach((c) => c.setAttribute("aria-pressed", "false"));
  $("routes").replaceChildren(...routes.map(routeCard));
  compared = routes;
  drawRouteBar();
  if (!map) return;
  map.invalidateSize();
  drawRoutes();
  zoomTo(compared.flatMap((r) => r.legs.flatMap(firstPath)), 0);
  loadBusRoads();
}

// ---------- BUS ROADS ----------
// Buses start as straight lines, then follow the real roads once these arrive.
// Taxi rides are too short to see at this zoom level, so they stay straight.
async function loadBusRoads() {
  const search = routes;
  for (const leg of search.flatMap((r) => r.legs).filter((x) => x.trip_id && x.mode === "bus")) {
    if (leg.road) continue;
    leg.road = await roadFor(leg);
    if (compared !== search) return;         // the user closed the view
    if (leg.road) drawRoutes();
  }
}

function closeRoutes() {
  $("routes").hidden = true;
  $("one-journey").hidden = false;
  $("compare").textContent = `Compare all ${routes.length} routes on the map`;
  $("compare").setAttribute("aria-expanded", "false");
  compared = null;
}

// ---------- ROUTE LIST ----------
// Time, price, stops and transport for one route.
function routeCard(journey, i) {
  const trips = journey.legs.filter((leg) => leg.trip_id);
  const path = (trips.length ? trips : journey.legs).map((leg) =>
    make("span", "", icon(leg.mode), `${MODES[leg.mode][0]} ${clock(leg.depart)}`));
  const button = (text, action) => {
    const b = make("button", "show", text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  };
  const card = make("div", "route",
    make("span", "number", String(i + 1)),
    make("div", "", make("div", "big", duration(journey.minutes)), make("div", "path", ...path)),
    make("span", "big", rupees(journey.fare)),
    timeStrip(journey),
    make("span", ""),
    make("div", "", make("div", "", stopsText(journey)),
      make("div", "soft", `Leave ${dayName(journey.depart)} ${clock(journey.depart)}, arrive ${dayName(journey.arrive)} ${clock(journey.arrive)}`),
      make("div", "soft", `Comfort ${journey.comfort}/10`),
      make("div", "route-buttons", button("Highlight", () => {
        highlight(i, true);
        // On a phone the map is below the list, so scroll to it.
        if (window.innerWidth <= 820) document.querySelector(".map-side").scrollIntoView();
      }), button("Open route", () => openRoute(i)))));
  card.style.setProperty("--colour", ROUTE_COLOURS[i]);
  card.addEventListener("mouseenter", () => highlight(i));
  card.addEventListener("mouseleave", () => highlight(null));
  return card;
}

// ---------- ROUTE BAR ABOVE THE MAP ----------
function drawRouteBar() {
  const first = routes[0], bar = $("trip-bar");
  const button = (text, colour, action) => {
    const b = make("button", "part", text);
    b.type = "button";
    b.style.setProperty("--colour", colour);
    b.addEventListener("click", action);
    return b;
  };
  bar.replaceChildren(
    make("strong", "", `${routes.length} routes: ${first.legs[0].from.name} → ${first.legs.at(-1).to.name}`),
    make("div", "parts", button("All routes", "#15181d", () => highlight(null, true)),
      ...routes.map((r, i) => button(`${i + 1}. ${rupees(r.fare)}, ${duration(r.minutes)}`,
        ROUTE_COLOURS[i], () => highlight(i, true)))));
  bar.hidden = false;
}

// ---------- HIGHLIGHT ONE ROUTE ----------
// The other routes become pale. "pinned" keeps it after the mouse moves away.
let pinnedRoute = null;
function highlight(i, pinned = false) {
  if (!compared) return;
  if (pinned) pinnedRoute = i;
  const next = i ?? pinnedRoute;
  document.querySelectorAll(".part").forEach((b, n) => b.setAttribute("aria-pressed", n === (next ?? -1) + 1));
  document.querySelectorAll(".route").forEach((card, n) => card.classList.toggle("active", n === next));
  if (next === activeRoute) return;
  activeRoute = next;
  if (map) drawRoutes();
}

// ---------- OPEN ONE ROUTE ----------
// Shows it like the other cards, so it can be changed, cancelled or saved.
function openRoute(i) {
  select(routeResults[i]);
  routeResults[i].card.scrollIntoView({ block: "start" });
}

// ---------- SIDE BY SIDE LINES ----------
// Routes often share a path. Move each line a few pixels sideways, so that one
// route does not hide another.
function moveSideways(path, pixels) {
  const points = L.LineUtil.simplify(path.map((p) => map.latLngToLayerPoint(p)), 1.5);
  return points.map((p, i) => {
    const a = points[Math.max(0, i - 1)], b = points[Math.min(points.length - 1, i + 1)];
    const dx = b.x - a.x, dy = b.y - a.y;
    const length = Math.hypot(dx, dy) || 1;
    return map.layerPointToLatLng(L.point(p.x - dy / length * pixels, p.y + dx / length * pixels));
  });
}

// ---------- DRAW ALL ROUTES ----------
// Runs again after every zoom, because the spacing is measured in pixels.
function drawRoutes() {
  lines.clearLayers();
  labels.clearLayers();
  const used = [];
  const isFree = (a) => used.every((b) => a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom);
  const boxAt = (place, width, height) => {
    const p = map.latLngToLayerPoint(place);
    return { left: p.x - width / 2, right: p.x + width / 2, top: p.y - height / 2, bottom: p.y + height / 2 };
  };
  const put = (place, node, zIndexOffset) => L.marker(place, {
    icon: L.divIcon({ html: node, className: "", iconSize: [0, 0] }), interactive: false, keyboard: false, zIndexOffset,
  }).addTo(labels);

  // Start and end labels first, so that route labels avoid them.
  const first = routes[0].legs[0].from, last = routes[0].legs.at(-1).to;
  for (const [p, other, title, finish] of [[first, last, "Start", false], [last, first, "End", true]]) {
    const above = p.lat >= other.lat;
    put([p.lat, p.lon], make("div", `pin place${finish ? " finish" : ""}${above ? " above" : ""}`,
      make("span", "", `${title}: ${p.name}`)), 1000);
    const at = map.latLngToLayerPoint([p.lat, p.lon]);
    used.push({ left: at.x - 100, right: at.x + 100, top: at.y - (above ? 50 : 12), bottom: at.y + (above ? 12 : 50) });
  }

  // Draw the highlighted route last, so that it is on top.
  const order = routes.map((_, i) => i).sort((a, b) => (a === activeRoute) - (b === activeRoute));
  const moved = {};
  for (const i of order) {
    const pale = activeRoute !== null && activeRoute !== i;
    moved[i] = routes[i].legs.map((leg) => moveSideways(leg.road ?? firstPath(leg), (i - (routes.length - 1) / 2) * 5));
    routes[i].legs.forEach((leg, n) => {
      const color = ROUTE_COLOURS[i], opacity = pale ? 0.18 : 1;
      if (!pale) L.polyline(moved[i][n], { color: "#fff", weight: 7, interactive: false }).addTo(lines);
      L.polyline(moved[i][n], { color, opacity, weight: activeRoute === i ? 6 : 4,
        dashArray: leg.mode === "flight" ? "10 8" : null, lineCap: "butt" })
        .bindTooltip(make("span", "", `Route ${i + 1}, ${MODES[leg.mode][0]}: ${leg.from.name} to ${leg.to.name}`), { sticky: true })
        .on("click", () => highlight(i, true)).addTo(lines);
    });
  }

  // Name the cities where the user changes or the vehicle halts.
  const cities = new Map();
  routes.forEach((route, i) => {
    if (activeRoute !== null && activeRoute !== i) return;
    const trips = route.legs.filter((leg) => leg.trip_id);
    const changes = route.stops.filter((s) => s.kind === "change");
    trips.slice(1).forEach((leg, n) => cities.set(changes[n].city, leg.from));
  });
  const cityLabels = [...cities].map(([name, p]) => {
    L.circleMarker([p.lat, p.lon], { radius: 6, color: "#fff", weight: 2, fillColor: "#15181d", fillOpacity: 1, interactive: false }).addTo(labels);
    return [name, p];
  });

  // Price, time and stops on each route, placed where there is free space.
  for (const i of [...order].reverse()) {
    if (activeRoute !== null && activeRoute !== i) continue;
    const count = routes[i].stops.length;
    const text = `${rupees(routes[i].fare)}, ${duration(routes[i].minutes)}, ${count ? `${count} ${count === 1 ? "stop" : "stops"}` : "no stops"}`;
    const width = text.length * 7 + 50;
    const longest = moved[i].map((path) => measure(path)).sort((a, b) => b.total - a.total)[0];
    const place = [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.12, 0.88].map((part) => longest.at(part).place)
      .find((p) => isFree(boxAt(p, width, 28)));
    if (!place) continue;                      // no room: the bar above still shows it
    const label = make("div", "pin route-label", make("span", "number", String(i + 1)), text);
    label.style.setProperty("--colour", ROUTE_COLOURS[i]);
    put(place, label, 800);
    used.push(boxAt(place, width, 28));
  }
  for (const [name, p] of cityLabels) {
    const at = map.latLngToLayerPoint([p.lat, p.lon]), width = name.length * 7 + 16;
    const above = [false, true].find((up) => isFree({ left: at.x - width / 2, right: at.x + width / 2,
      top: at.y + (up ? -38 : 14), bottom: at.y + (up ? -14 : 38) }));
    if (above === undefined) continue;
    put([p.lat, p.lon], make("div", `pin stop${above ? " above" : ""}`, make("span", "", name)), 500);
    used.push({ left: at.x - width / 2, right: at.x + width / 2, top: at.y + (above ? -38 : 14), bottom: at.y + (above ? -14 : 38) });
  }
}
