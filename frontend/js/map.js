// Draws the chosen journey on the map.

// ---------- ICONS ----------
// Small pictures for each transport mode (Google Material icons, Apache 2.0).
const TRAIN_ICON = "M12 2c-4 0-8 .5-8 4v9.5C4 17.43 5.57 19 7.5 19L6 20.5v.5h12v-.5L16.5 19c1.93 0 3.5-1.57 3.5-3.5V6c0-3.5-3.58-4-8-4zM7.5 17c-.83 0-1.5-.67-1.5-1.5S6.67 14 7.5 14s1.5.67 1.5 1.5S8.33 17 7.5 17zm3.5-6H6V6h5v5zm5.5 6c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm1.5-6h-5V6h5v5z";
const ICONS = {
  flight: "M21 16v-2l-8-5V3.5c0-.83-.67-1.5-1.5-1.5S10 2.67 10 3.5V9l-8 5v2l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5l8 2.5z",
  train: TRAIN_ICON,
  metro: TRAIN_ICON,
  bus: "M4 16c0 .88.39 1.67 1 2.22V20c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1h8v1c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1.78c.61-.55 1-1.34 1-2.22V6c0-3.5-3.58-4-8-4s-8 .5-8 4v10zm3.5 1c-.83 0-1.5-.67-1.5-1.5S6.67 14 7.5 14s1.5.67 1.5 1.5S8.33 17 7.5 17zm9 0c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zm1.5-6H6V6h12v5z",
  taxi: "M18.92 6.01C18.72 5.42 18.16 5 17.5 5h-11c-.66 0-1.21.42-1.42 1.01L3 12v8c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-1h12v1c0 .55.45 1 1 1h1c.55 0 1-.45 1-1v-8l-2.08-5.99zM6.5 16c-.83 0-1.5-.67-1.5-1.5S5.67 13 6.5 13s1.5.67 1.5 1.5S7.33 16 6.5 16zm11 0c-.83 0-1.5-.67-1.5-1.5s.67-1.5 1.5-1.5 1.5.67 1.5 1.5-.67 1.5-1.5 1.5zM5 11l1.5-4.5h11L19 11H5z",
  walk: "M13.5 5.5c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zM9.8 8.9L7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.1-2 .6-3C14.8 12 16.8 13 19 13v-2c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1L6 8.3V13h2V9.6l1.8-.7",
};
function svg(className, path) {
  const picture = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  picture.setAttribute("viewBox", "0 0 24 24");
  picture.setAttribute("class", className);
  picture.setAttribute("aria-hidden", "true");
  const shape = document.createElementNS("http://www.w3.org/2000/svg", "path");
  shape.setAttribute("d", path);
  picture.append(shape);
  return picture;
}
const icon = (mode) => svg("icon", ICONS[mode]);

// ---------- CREATE THE MAP ----------
// Uses free OpenStreetMap pictures. The page still works if the map cannot load.
let map = null, lines, labels;
let cityLayer;           // the clickable cities, filled by explore.js
let shown = null;        // the journey on the map now
let paths = [];          // the points of each part's line
let target = null;       // the points we last zoomed to
let compared = null;     // the routes shown together, or null
if (window.L) {
  map = L.map("map", { zoomSnap: 0.5 }).setView([21, 79], 5);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);
  lines = L.layerGroup().addTo(map);
  labels = L.layerGroup().addTo(map);
  cityLayer = L.layerGroup().addTo(map);
  map.on("zoomend", drawLabels);
  // When the map's box changes size (the trip bar appears), fit the route again.
  new ResizeObserver(() => { map.invalidateSize({ animate: false }); fitTarget(); }).observe(document.getElementById("map"));
} else {
  document.getElementById("map").textContent = "The map could not be loaded.";
}

function clearMap() {
  stopPlaying();
  cityLayer?.clearLayers();
  shown = null;
  target = null;
  compared = null;
  document.getElementById("trip-bar").hidden = true;
  lines?.clearLayers();
  labels?.clearLayers();
}

// ---------- LINE SHAPES ----------
// A flight is a curved arc. A train is a smooth line through the towns it passes.
function flightArc(from, to) {
  const a = map.project(from, 6), b = map.project(to, 6);
  let dx = (b.y - a.y) * 0.18, dy = (a.x - b.x) * 0.18;
  if (dy > 0) { dx = -dx; dy = -dy; }          // always bend towards the north
  const bend = L.point((a.x + b.x) / 2 + dx, (a.y + b.y) / 2 + dy);
  return Array.from({ length: 41 }, (_, i) => {
    const t = i / 40, s = 1 - t;
    return map.unproject(L.point(
      s * s * a.x + 2 * s * t * bend.x + t * t * b.x,
      s * s * a.y + 2 * s * t * bend.y + t * t * b.y), 6);
  });
}

function smooth(points) {
  if (points.length < 3) return points;
  const result = [];
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[i - 1] ?? points[i], p1 = points[i], p2 = points[i + 1], p3 = points[i + 2] ?? p2;
    for (let step = 0; step < 8; step++) {
      const t = step / 8;
      result.push([0, 1].map((k) => 0.5 * (2 * p1[k] + (p2[k] - p0[k]) * t
        + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
        + (3 * p1[k] - p0[k] - 3 * p2[k] + p3[k]) * t * t * t)));
    }
  }
  result.push(points.at(-1));
  return result;
}

function firstPath(leg) {
  const from = [leg.from.lat, leg.from.lon], to = [leg.to.lat, leg.to.lon];
  if (leg.mode === "flight") return flightArc(from, to);
  if (leg.mode === "train") return smooth([from, ...(leg.path ?? []), to]);
  return [from, to];
}

// ---------- LINE STYLES ----------
// Each mode looks different: dashes for flights, a railway track for trains,
// a road for taxis and buses, a double line for metro and dots for walking.
function drawLines() {
  lines.clearLayers();
  shown.legs.forEach((leg, i) => {
    const color = MODES[leg.mode][1];
    const add = (options) => L.polyline(paths[i], { lineCap: "round", ...options }).addTo(lines);
    if (leg.mode === "flight") {
      add({ color: "#fff", weight: 7, opacity: 0.8 });
      add({ color, weight: 4, dashArray: "12 10", className: "flight-line", lineCap: "butt" });
    } else if (leg.mode === "walk") {
      add({ color, weight: 5, dashArray: "1 9" });
    } else {
      add({ color: "#fff", weight: 10, opacity: 0.9 });
      add({ color, weight: 6 });
      if (leg.mode === "train") add({ color: "#fff", weight: 3, dashArray: "9 9", lineCap: "butt" });
      if (leg.mode === "metro") add({ color: "#fff", weight: 1.5 });
    }
    // A wide invisible line makes it easy to point at.
    add({ color, weight: 22, opacity: 0 })
      .bindTooltip(make("span", "", `${MODES[leg.mode][0]}: ${leg.from.name} to ${leg.to.name}`), { sticky: true })
      .on("click", () => showPart(i));
  });
}

// ---------- FIND A POINT ON A LINE ----------
// Gives the position and direction part-way along a line, e.g. 0.5 = the middle.
function measure(path) {
  const points = path.map((p) => map.latLngToLayerPoint(p));
  const lengths = points.slice(1).map((p, i) => p.distanceTo(points[i]));
  const total = lengths.reduce((sum, n) => sum + n, 0);
  const at = (part) => {
    let left = total * part, i = 0;
    while (i < lengths.length - 1 && left > lengths[i]) left -= lengths[i++];
    const a = points[i], b = points[i + 1], t = lengths[i] ? left / lengths[i] : 0;
    return {
      place: map.layerPointToLatLng(L.point(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)),
      angle: Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI,
    };
  };
  return { total, at };
}

// ---------- LABEL SIDE ----------
// Looks where the line goes from the start or end dot. If it goes up, the
// label should sit below the dot, so that it does not cover the line.
function lineGoesUp(points) {
  const dot = map.latLngToLayerPoint(points[0]);
  const next = points.map((p) => map.latLngToLayerPoint(p)).find((p) => p.distanceTo(dot) > 60);
  return next ? next.y < dot.y : false;
}

// ---------- LABELS, ARROWS AND ICONS ----------
// Redrawn after every zoom. Small details appear only when there is room.
function drawLabels() {
  if (compared) return drawRoutes();
  if (!shown) return;
  labels.clearLayers();
  const put = (place, node, zIndexOffset = 0) => L.marker(place, {
    icon: L.divIcon({ html: node, className: "", iconSize: [0, 0] }), interactive: false, keyboard: false, zIndexOffset,
  }).addTo(labels);

  shown.legs.forEach((leg, i) => {
    const { total, at } = measure(paths[i]);
    const colour = MODES[leg.mode][1];
    if (total > 130) {
      for (const part of [0.25, 0.75]) {
        const { place, angle } = at(part);
        const arrow = svg("arrow", "M4 3 21 12 4 21 8 12Z");
        arrow.style.setProperty("--colour", colour);
        arrow.style.transform = `rotate(${angle}deg)`;
        put(place, arrow, 100);
      }
    }
    if (total > 60) {
      const { place, angle } = at(0.5);
      const badge = make("div", "badge", icon(leg.mode));
      badge.style.setProperty("--colour", colour);
      // The plane picture points up, so turn it to face the way it flies.
      if (leg.mode === "flight") badge.firstChild.style.transform = `rotate(${angle + 90}deg)`;
      put(place, badge, 200);
    }
  });

  // Start and end always have a label, on the side away from the line.
  const first = shown.legs[0].from, last = shown.legs.at(-1).to;
  const dot = (p, fillColor, radius) => L.circleMarker([p.lat, p.lon],
    { radius, color: "#fff", weight: 3, fillColor, fillOpacity: 1, interactive: false }).addTo(labels);
  // "used" remembers the boxes covered by labels, so that labels never overlap.
  const used = [];
  const box = (p, width, height, above) => {
    const at = map.latLngToLayerPoint([p.lat, p.lon]);
    const top = above ? at.y - 14 - height : at.y + 14;
    return { left: at.x - width / 2, right: at.x + width / 2, top, bottom: top + height };
  };
  const isFree = (a) => used.every((b) =>
    a.right < b.left || a.left > b.right || a.bottom < b.top || a.top > b.bottom);
  const place = (p, title, time, finish, above) => {
    const pin = make("div", `pin place${finish ? " finish" : ""}${above ? " above" : ""}`,
      make("span", "", `${title}: ${p.name}`), make("small", "", time));
    put([p.lat, p.lon], pin, 1000);
    used.push(box(p, 190, 50, above));
  };
  place(first, "Start", `Leave ${clock(shown.depart)}, ${dayName(shown.depart)}`, false, !lineGoesUp(paths.flat()));
  place(last, "End", `Arrive ${clock(shown.arrive)}, ${dayName(shown.arrive)}`, true, !lineGoesUp(paths.flat().reverse()));

  // Name each stop on the way if there is a free space below or above it.
  shown.legs.slice(1).forEach((leg) => {
    const p = leg.from, width = Math.min(210, p.name.length * 7 + 16);
    dot(p, "#15181d", 6);
    const above = [false, true].find((side) => isFree(box(p, width, 24, side)));
    if (above === undefined) return;
    put([p.lat, p.lon], make("div", `pin stop${above ? " above" : ""}`, make("span", "", p.name)), 500);
    used.push(box(p, width, 24, above));
  });
  dot(first, "#15181d", 10);
  dot(last, "#a61e1e", 10);
}

// ---------- TRIP BAR ----------
// Shows "A to B" and a button for each part. The colours match the map.
function drawTripBar() {
  const bar = document.getElementById("trip-bar");
  const button = (text, picture, colour, action) => {
    const b = make("button", "part", ...(picture ? [picture] : []), text);
    b.type = "button";
    b.style.setProperty("--colour", colour);
    b.addEventListener("click", action);
    return b;
  };
  const parts = make("div", "parts", button("Whole trip", null, "#15181d", showAll),
    ...shown.legs.map((leg, i) => {
      const [name, colour] = MODES[leg.mode];
      const b = button(`${clock(leg.depart)} ${name}`, icon(leg.mode), colour, () => showPart(i));
      b.title = `${leg.from.name} to ${leg.to.name}`;
      return b;
    }));
  bar.replaceChildren(make("div", "bar-head",
    make("strong", "", `${shown.legs[0].from.name} → ${shown.legs.at(-1).to.name}`), playButton()), parts);
  bar.hidden = false;
}

// ---------- ZOOM ----------
// Show the whole trip, or move closer to one part of it.
function zoomTo(points, button) {
  document.querySelectorAll(".part").forEach((b, i) => b.setAttribute("aria-pressed", i === button));
  target = points;
  fitTarget();
}
function fitTarget() {
  // The space on each side leaves room for the start and end labels.
  if (target) map.fitBounds(L.latLngBounds(target), { padding: [70, 80], maxZoom: 16, animate: false });
}
const showAll = () => map && zoomTo(paths.flat(), 0);
function showPart(i) {
  if (!map) return;
  zoomTo(paths[i], i + 1);
  // On a phone the map is below the results, so scroll to it.
  if (window.innerWidth <= 820) document.querySelector(".map-side").scrollIntoView();
}

// ---------- REAL ROADS ----------
// Gets the road shape for a taxi or bus. Shapes are remembered, so that each
// road is requested only once. Gives null if it is not available.
const roads = new Map();
async function roadFor(leg) {
  const query = String(new URLSearchParams({
    from_lat: leg.from.lat, from_lon: leg.from.lon, to_lat: leg.to.lat, to_lon: leg.to.lon }));
  if (roads.has(query)) return roads.get(query);
  const reply = await fetch("/api/road?" + query).then((r) => r.ok ? r.json() : {}).catch(() => ({}));
  if (!reply.path) return null;
  // Join the road to the exact stops, because OSRM starts at the nearest road.
  const path = [[leg.from.lat, leg.from.lon], ...reply.path, [leg.to.lat, leg.to.lon]];
  roads.set(query, path);
  return path;
}

// ---------- DRAW A JOURNEY ----------
// Draw simple lines at once, then swap in real roads as they arrive.
async function drawJourney(journey) {
  stopPlaying();
  cityLayer?.clearLayers();
  shown = journey;
  compared = null;
  drawTripBar();
  if (!map) return;
  map.invalidateSize();
  paths = journey.legs.map(firstPath);
  drawLines();
  showAll();
  drawLabels();
  for (const [i, leg] of journey.legs.entries()) {
    if (leg.mode !== "taxi" && leg.mode !== "bus") continue;
    const road = await roadFor(leg);
    if (shown !== journey || compared) return;             // the user picked another journey
    if (!road) continue;
    paths[i] = road;
    drawLines();
    drawLabels();
  }
}
