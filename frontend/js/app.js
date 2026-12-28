// Step 5: what happens when the user types, searches and picks a journey.

// ---------- SETTINGS ----------
// The name and colour for each transport mode. map.js uses these too.
const MODES = {
  flight: ["Flight", "#3451c6"], train: ["Train", "#b0440c"], bus: ["Bus", "#24763a"],
  metro: ["Metro", "#8e2fa8"], taxi: ["Taxi", "#8a6100"], walk: ["Walk", "#5c6770"],
};
const $ = (id) => document.getElementById(id);
const chosen = { start: null, end: null };   // the places picked from the lists
let lastSearch = null;                       // the search that made the current results

// ---------- MAKE PAGE ELEMENTS ----------
// Creates an element with safe text, so a place name can never run as code.
function make(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children);
  return node;
}

// ---------- SHOW TIMES AND MONEY ----------
// "Z" stops the browser from shifting times to another time zone.
const toDate = (text) => new Date(text + "Z");
const clock = (text) => text.slice(11, 16);
const dayName = (text) => toDate(text).toLocaleDateString("en-IN",
  { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const sameDay = (a, b) => a.slice(0, 10) === b.slice(0, 10);
const minutesBetween = (a, b) => (toDate(b) - toDate(a)) / 60000;
const rupees = (n) => "₹" + n.toLocaleString("en-IN");
function duration(minutes) {
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return h ? `${h}h ${m}m` : `${m} min`;
}

// ---------- PLACE SUGGESTIONS ----------
// Waits until the user pauses typing, then asks our backend for matching places.
function setUpPlaceBox(id) {
  const box = $(id), list = $(id + "-list");
  let timer, request, places = [], active = -1;

  const close = () => {
    list.hidden = true;
    active = -1;
    box.setAttribute("aria-expanded", "false");
    box.removeAttribute("aria-activedescendant");
  };
  const pick = (place) => {
    chosen[id] = place;
    box.value = place.area ? `${place.name}, ${place.area}` : place.name;
    close();
  };
  const highlight = (index) => {
    active = index;
    [...list.children].forEach((item, i) => item.setAttribute("aria-selected", i === index));
    list.children[index].scrollIntoView({ block: "nearest" });
    box.setAttribute("aria-activedescendant", list.children[index].id);
  };

  box.addEventListener("input", () => {
    chosen[id] = null;               // the text changed, so forget the old choice
    clearTimeout(timer);
    request?.abort();
    places = [];
    close();
    const text = box.value.trim();
    if (text.length < 3) return;
    timer = setTimeout(async () => {
      request = new AbortController();
      try {
        const reply = await fetch("/api/places?q=" + encodeURIComponent(text), { signal: request.signal });
        if (!reply.ok) throw new Error();
        places = await reply.json();
      } catch (error) {
        if (error.name !== "AbortError") showStatus("Place search is not working. Is the server running?", true);
        return;
      }
      if (document.activeElement !== box) return;
      list.replaceChildren(...places.map((place, i) => {
        const item = make("li", "", place.name, make("small", "", place.area));
        item.id = `${id}-option-${i}`;
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", "false");
        // mousedown happens before the box loses focus, so the click is not lost
        item.addEventListener("mousedown", (event) => { event.preventDefault(); pick(place); });
        return item;
      }));
      if (!places.length) list.append(make("li", "", "No place found"));
      list.hidden = false;
      box.setAttribute("aria-expanded", "true");
    }, 350);
  });

  // Arrow keys move through the list, Enter picks and Escape closes.
  box.addEventListener("keydown", (event) => {
    if (list.hidden || !places.length) return;
    if (event.key === "ArrowDown") { event.preventDefault(); highlight((active + 1) % places.length); }
    if (event.key === "ArrowUp") { event.preventDefault(); highlight((active - 1 + places.length) % places.length); }
    if (event.key === "Enter") { event.preventDefault(); pick(places[Math.max(active, 0)]); }
    if (event.key === "Escape") close();
  });
  box.addEventListener("blur", close);
}

// ---------- MESSAGES ----------
function showStatus(text, isError = false) {
  $("status").textContent = text;
  $("status").className = isError ? "error" : "";
}

// ---------- READ THE FORM ----------
// Collects the user's choices in the format our backend expects.
// Empty boxes are sent as null, which means "no limit".
function readForm() {
  if (!chosen.start || !chosen.end) throw new Error("Please pick both places from the suggestion lists.");
  if (!$("date").value) throw new Error("Please choose a travel date.");
  const modes = [...document.querySelectorAll("[name=mode]:checked")].map((box) => box.value);
  if (!modes.length) throw new Error("Please allow at least one of flights, trains or buses.");
  const number = (id) => ($(id).value ? Number($(id).value) : null);
  const place = ({ name, lat, lon }) => ({ name, lat, lon });
  return {
    start: place(chosen.start), end: place(chosen.end), travel_date: $("date").value,
    leave_after: $("leave").value || null, travellers: number("travellers") ?? 1,
    budget: number("budget"), max_hours: number("hours"), min_comfort: number("comfort"),
    modes, allow_taxi: $("taxi").checked,
  };
}

// ---------- TALK TO THE BACKEND ----------
// Sends data and returns the answer. Problems become clear error messages.
async function send(address, data) {
  const reply = await fetch(address, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  }).catch(() => { throw new Error("Cannot reach the server. Is app.py running?"); });
  const answer = await reply.json().catch(() => ({}));
  if (!reply.ok) throw new Error(errorText(answer.detail));
  return answer;
}

// ---------- SEARCH ----------
// Sends the form to the backend and shows the answer or a clear error.
async function search(event) {
  event.preventDefault();
  $("results").hidden = true;
  $("ideas").hidden = true;
  $("loading").hidden = false;
  clearMap();
  $("submit").disabled = true;
  try {
    const request = readForm();
    showStatus("Finding journeys…");
    const data = await send("/api/plan", request);
    if (data.message) throw new Error(data.message);
    showStatus("");
    lastSearch = request;
    history.replaceState(null, "", "/");     // this is no longer a shared journey
    showResults(data);
  } catch (error) {
    showStatus(error.message, true);
    showCities();                            // nothing to draw, so show the city map again
  } finally {
    $("loading").hidden = true;
    $("submit").disabled = false;
  }
}

// Our own errors are plain text. FastAPI's checks send a list of problems.
function errorText(detail) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => `${String(d.loc.at(-1)).replace("_", " ")}: ${d.msg}`).join(". ");
  }
  return "Something went wrong on the server.";
}

// ---------- SHOW RECOMMENDATIONS ----------
// One card for each recommended journey. Clicking a card selects it.
// Each result also remembers its older versions, so changes can be undone.
let current = null;          // the selected result
// "number" is the route number, the same as on the map. A saved journey has none.
function makeResult(labels, journey, number) {
  const card = make("button", "card");
  card.type = "button";
  const result = { labels, journey, number, history: [], card };
  card.addEventListener("click", () => select(result));
  fillCard(result);
  return result;
}

function showResults(data) {
  // Every route gets a card: the recommended ones first, then the others.
  const list = data.all_routes;
  const results = list.map(({ labels, journey }, i) =>
    makeResult(labels, journey, list.length > 1 ? i + 1 : null));
  setUpRoutes(results);
  $("cards").replaceChildren(...results.map((r) => r.card));
  $("notes").replaceChildren(...data.notes.map((note) => make("li", "", note)),
    make("li", "", "On the map, taxis and buses follow real roads. Flight, train and metro lines are approximate."));
  $("results").hidden = false;
  $("results-title").textContent = "Recommended journeys";
  // Open the balanced journey first. A saved journey has only one card.
  select(results.find((r) => r.labels.includes("Balanced")) ?? results[0]);
}

function fillCard({ card, labels, journey, number, history }) {
  const modes = journey.legs.filter((leg) => leg.mode !== "walk").map((leg) => MODES[leg.mode][0]);
  const title = labels.join(" + ") || "Other route";
  const label = make("span", "label", history.length ? `Your changed journey (was ${labels.length ? title : `Route ${number}`})` : title);
  if (number) {
    const badge = make("span", "number", String(number));
    badge.style.setProperty("--colour", ROUTE_COLOURS[number - 1]);
    label.prepend(badge);
  }
  card.replaceChildren(
    label,
    make("span", "big", duration(journey.minutes)), make("span", "big", rupees(journey.fare)),
    timeStrip(journey),
    make("span", "soft", `${dayName(journey.depart)}, ${clock(journey.depart)} to ${
      sameDay(journey.depart, journey.arrive) ? "" : dayName(journey.arrive) + ", "}${clock(journey.arrive)}`),
    make("span", "soft", `${modes.join(", ") || "Walk"} · comfort ${journey.comfort}/10`),
    make("span", "soft", stopsText(journey)));
}

// ---------- TIME STRIP ----------
// A bar as long as the whole journey. Each colour is one part, and the striped
// gaps are waiting time, so routes can be compared at a glance.
function timeStrip(journey) {
  const strip = make("span", "strip");
  strip.setAttribute("aria-hidden", "true");       // the same facts are in the text below
  const add = (minutes, className, title) => {
    const piece = make("span", className);
    piece.style.flexGrow = minutes;
    piece.title = `${title}, ${duration(minutes)}`;
    strip.append(piece);
    return piece;
  };
  journey.legs.forEach((leg, i) => {
    const previous = journey.legs[i - 1];
    const wait = previous ? minutesBetween(previous.arrive, leg.depart) : 0;
    if (wait > 0) add(wait, "gap", "Waiting");
    const minutes = minutesBetween(leg.depart, leg.arrive);
    const piece = add(minutes, "piece", MODES[leg.mode][0]);
    piece.style.setProperty("--colour", MODES[leg.mode][1]);
    if (minutes / journey.minutes > 0.12) piece.append(icon(leg.mode));
  });
  return strip;
}

// ---------- STOPS IN WORDS ----------
// For example "2 stops: Jaipur (change), Ahmedabad". A change means that you get off.
function stopsText({ stops = [] }) {
  if (!stops.length) return "No stops on the way";
  return `${stops.length} ${stops.length === 1 ? "stop" : "stops"}: `
    + stops.map((s) => s.city + (s.kind === "change" ? " (change)" : "")).join(", ");
}

function select(result) {
  current = result;
  closeRoutes();
  document.querySelectorAll(".card").forEach((c) => c.setAttribute("aria-pressed", c === result.card));
  $("change-note").replaceChildren();
  $("undo").hidden = !result.history.length;
  $("tool-note").replaceChildren();
  showTimeline(result.journey);
  drawJourney(result.journey);
}

// ---------- OPEN A PANEL UNDER A PART ----------
// Only one panel is open at a time. Clicking the same button again closes it.
function openPanel(row, name) {
  const wasOpen = row.querySelector(`.options[data-name=${name}]`);
  document.querySelectorAll(".options").forEach((old) => old.remove());
  if (wasOpen) return null;
  const panel = make("div", "options");
  panel.dataset.name = name;
  row.append(panel);
  return panel;
}

// ---------- CHANGE ONE PART ----------
// Asks the backend for the alternatives and lists them under that part.
async function openChanges(part, row) {
  const panel = openPanel(row, "change");
  if (!panel) return;
  panel.textContent = "Looking for alternatives…";
  const journey = current.journey;
  try {
    const data = await send("/api/change", {
      search: lastSearch, plan: journey.plan, kind: part.kind, index: part.index });
    if (!data.options.length) {
      panel.textContent = "There is no other option for this part.";
      return;
    }
    const changed = (j) => j.legs.filter((leg) => leg.part.kind === part.kind && leg.part.index === part.index);
    data.options.sort((a, b) => changed(a.journey)[0].depart.localeCompare(changed(b.journey)[0].depart));
    panel.replaceChildren(...data.options.map((option) => optionRow(option, changed(option.journey), journey)));
  } catch (error) {
    panel.textContent = error.message;
    panel.classList.add("error");
  }
}

// ---------- ONE ALTERNATIVE ----------
// Shows the new service, the effect on the whole trip and any side effects.
function optionRow(option, legs, old) {
  const first = legs[0], last = legs.at(-1), next = option.journey;
  const names = legs.filter((leg) => leg.mode !== "walk" || legs.length === 1).map((leg) => MODES[leg.mode][0]);
  const title = first.trip_id ? `${MODES[first.mode][0]}: ${first.name}` : names.join(", then ");
  const use = make("button", "use", "Use this");
  use.type = "button";
  use.addEventListener("click", () => applyChange(next, old));
  const row = make("div", "option", make("div", "",
    make("div", "option-title", `${clock(first.depart)} to ${clock(last.arrive)}${
      sameDay(first.depart, last.arrive) ? "" : ` on ${dayName(last.arrive)}`} · ${title}`),
    make("div", "", `${first.from.name} to ${last.to.name}, ${dayName(first.depart)}`),
    make("div", "effect", `Whole trip: ${effect(old, next)}`),
    ...option.also_changes.map((text) => make("div", "effect", text)),
    ...option.limits_broken.map((text) => make("div", "warning", `This is ${text}`))), use);
  return row;
}

// ---------- SIMULATE A DELAY OR CANCELLATION ----------
// First ask what went wrong, then show if the journey still works and
// which other routes are possible.
function openProblem(leg, row) {
  const panel = openPanel(row, "problem");
  if (!panel) return;
  const choice = make("select", "");
  const choices = [["30", "30 minutes late"], ["60", "1 hour late"], ["120", "2 hours late"],
    ["240", "4 hours late"], ["480", "8 hours late"], ["", "Cancelled"]];
  choice.append(...choices.map(([value, text]) => new Option(text, value)));
  choice.value = "120";
  choice.setAttribute("aria-label", `What happened to this ${leg.mode}?`);
  const check = make("button", "use", "Check journey");
  check.type = "button";
  const answer = make("div", "");
  answer.setAttribute("role", "status");
  panel.append(make("div", "problem-form", choice, check),
    make("div", "effect", "This is a simulation, not live information."), answer);
  choice.focus();

  check.addEventListener("click", async () => {
    const journey = current.journey;
    check.disabled = true;
    answer.className = "";
    answer.textContent = "Checking…";
    try {
      const data = await send("/api/disrupt", {
        search: lastSearch, plan: journey.plan, index: leg.part.index,
        delay: choice.value ? Number(choice.value) : null });
      const rows = data.options.map((option) => routeRow(option.labels.join(" + "), option.journey,
        option.limits_broken, journey));
      if (data.kept) rows.unshift(routeRow("Keep this journey", data.kept, [], journey));
      answer.replaceChildren(make("p", data.kept ? "good" : "warning", data.message), ...rows);
      if (data.options.length) {
        answer.append(make("div", "effect",
          "Unused tickets are not counted in the total. Refunds depend on the provider."));
      }
    } catch (error) {
      answer.className = "error";
      answer.textContent = error.message;
    } finally {
      check.disabled = false;
    }
  });
}

// One way to finish the journey, listing its services from the problem onwards.
function routeRow(title, next, limits, old) {
  const use = make("button", "use", "Use this");
  use.type = "button";
  use.addEventListener("click", () => applyChange(next, old));
  const trips = next.legs.filter((leg) => leg.part.kind === "trip");
  return make("div", "option", make("div", "",
    make("div", "option-title", title),
    ...trips.map((leg) => make("div", "", `${dayName(leg.depart)}, ${clock(leg.depart)} ${MODES[leg.mode][0]}: `
      + `${leg.from.name} to ${leg.to.name}${leg.delay ? ` (${duration(leg.delay)} late)` : ""}`)),
    make("div", "effect", `Whole trip: ${effect(old, next)}`),
    ...limits.map((text) => make("div", "warning", `This is ${text}`))), use);
}

// Describes the difference in fare and arrival, e.g. "₹7,111 (₹300 more)".
function effect(old, next) {
  const fare = next.fare - old.fare, late = minutesBetween(old.arrive, next.arrive);
  const fareText = fare ? `${rupees(Math.abs(fare))} ${fare > 0 ? "more" : "less"}` : "same fare";
  const timeText = late ? `${duration(Math.abs(late))} ${late > 0 ? "later" : "earlier"}` : "same time";
  return `${rupees(next.fare)} (${fareText}), arrives ${dayName(next.arrive)} ${clock(next.arrive)} (${timeText})`;
}

// ---------- USE OR UNDO A CHANGE ----------
// The new journey is already recalculated, so we only need to show it.
function applyChange(next, old) {
  current.history.push(old);
  current.journey = next;
  fillCard(current);
  select(current);
  $("change-note").textContent = `Journey updated: ${effect(old, next)}`;
  $("step-title").scrollIntoView({ block: "start" });
}
$("undo").addEventListener("click", () => {
  current.journey = current.history.pop();
  fillCard(current);
  select(current);
  $("change-note").textContent = "Last change undone.";
});

// ---------- SHOW THE TIMELINE ----------
// Lists each part in order, with the waiting time between parts.
function showTimeline(journey) {
  const rows = [];
  journey.legs.forEach((leg, i) => {
    const previous = journey.legs[i - 1];
    const wait = previous ? minutesBetween(previous.arrive, leg.depart) : 0;
    if (wait > 0) rows.push(make("li", "wait", `${duration(wait)} to change, board or wait`));
    const time = make("time", "", clock(leg.depart));
    if (!previous || !sameDay(previous.depart, leg.depart)) {
      time.append(make("small", "", dayName(leg.depart)));
    }
    const [name, colour] = MODES[leg.mode];
    const title = leg.trip_id || leg.mode === "metro" || leg.mode === "bus" ? `${name}: ${leg.name}` : name;
    if (leg.delay) time.append(make("small", "late", `${duration(leg.delay)} late`));
    const row = make("li", "leg", time,
      make("div", "", make("div", "mode", title), make("div", "", `${leg.from.name} to ${leg.to.name}`),
        make("div", "source", `${duration(minutesBetween(leg.depart, leg.arrive))}, arrives ${clock(leg.arrive)} · ${leg.source}`)),
      make("span", "fare", leg.fare ? rupees(leg.fare) : "Free"));
    row.style.setProperty("--colour", colour);
    row.querySelector(".mode").prepend(icon(leg.mode));
    const zoom = make("button", "show", "Show on map");
    zoom.type = "button";
    zoom.addEventListener("click", () => showPart(i));
    row.children[1].append(zoom);
    // One Change button for each trip, and one for each transfer.
    const isNewPart = !previous || previous.part.kind !== leg.part.kind || previous.part.index !== leg.part.index;
    // Parts already travelled before a problem cannot be changed.
    if (leg.part.kind === "done") {
      row.children[1].append(make("span", "source", "Already travelled"));
    } else if (isNewPart) {
      const change = make("button", "show", leg.trip_id ? `Change this ${leg.mode}` : "Change this transfer");
      change.type = "button";
      change.addEventListener("click", () => openChanges(leg.part, row));
      row.children[1].append(change);
      if (leg.trip_id) {
        const problem = make("button", "show", "Delay or cancel");
        problem.type = "button";
        problem.addEventListener("click", () => openProblem(leg, row));
        row.children[1].append(problem);
      }
    }
    rows.push(row);
  });
  $("timeline").replaceChildren(...rows);
}

// ---------- SWAP PLACES ----------
$("swap").addEventListener("click", () => {
  [chosen.start, chosen.end] = [chosen.end, chosen.start];
  [$("start").value, $("end").value] = [$("end").value, $("start").value];
});

// ---------- BUTTON PICTURES ----------
$("swap").append(svg("icon", "M16 17.01V10h-2v7.01h-3L15 21l4-3.99h-3zM9 3 5 6.99h3V14h2V6.99h3L9 3z"));
document.querySelectorAll(".chip").forEach((chip) => chip.prepend(icon(chip.dataset.icon)));

// ---------- START THE PAGE ----------
// Get the boxes ready and set the date to tomorrow.
setUpPlaceBox("start");
setUpPlaceBox("end");
const localDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = new Date(), tomorrow = new Date();
tomorrow.setDate(today.getDate() + 1);
$("date").min = localDay(today);
$("date").value = localDay(tomorrow);
$("form").addEventListener("submit", search);
