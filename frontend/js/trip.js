// Step 8: save, share and download the selected journey.

// ---------- MESSAGES ----------
function toolNote(text, isError = false) {
  $("tool-note").textContent = text;
  $("tool-note").className = isError ? "error" : "";
}

// Runs a button's action. The button is switched off until it has finished.
function onClick(id, action) {
  $(id).addEventListener("click", async () => {
    $(id).disabled = true;
    try { await action(); } catch (error) { toolNote(error.message, true); }
    $(id).disabled = false;
  });
}

// ---------- NAMES ----------
const tripTitle = (journey) => `${journey.legs[0].from.name} to ${journey.legs.at(-1).to.name}`;
const summaryLine = (journey) => `${duration(journey.minutes)}, ${rupees(journey.fare)} for ${journey.travellers} `
  + `${journey.travellers === 1 ? "traveller" : "travellers"}, arrives ${dayName(journey.arrive)} ${clock(journey.arrive)}`;
const linkTo = (id) => `${location.origin}/?trip=${encodeURIComponent(id)}`;

// ---------- LIST OF SAVED JOURNEYS ----------
// The journeys are kept on the server. This browser only remembers which ones
// are yours, so no account is needed.
function readSaved() {
  try { return JSON.parse(localStorage.getItem("saved-journeys")) ?? []; } catch { return []; }
}
function writeSaved(list) {
  localStorage.setItem("saved-journeys", JSON.stringify(list));
  showSaved();
}
function showSaved() {
  const list = readSaved();
  $("saved").hidden = !list.length;
  $("saved").querySelector("summary").textContent = `Saved journeys (${list.length})`;
  $("saved-list").replaceChildren(...list.map((item) => {
    const open = make("button", "", "Open"), remove = make("button", "", "Delete");
    open.type = remove.type = "button";
    open.setAttribute("aria-label", `Open ${item.title}`);
    remove.setAttribute("aria-label", `Delete ${item.title}`);
    open.addEventListener("click", () => openTrip(item.id));
    remove.addEventListener("click", async () => {
      if (remove.textContent === "Delete") {       // ask once before deleting
        remove.textContent = "Confirm";
        remove.setAttribute("aria-label", `Confirm deleting ${item.title}`);
        return;
      }
      const reply = await fetch("/api/trips/" + encodeURIComponent(item.id),
        { method: "DELETE", headers: { "X-Trip-Key": item.key } }).catch(() => null);
      // 404 means that it is already gone, so it can leave the list too.
      if (!reply || (!reply.ok && reply.status !== 404)) {
        showStatus("Could not delete this journey. Is the server running?", true);
        return;
      }
      writeSaved(readSaved().filter((other) => other.id !== item.id));
      if (current?.savedId === item.id) current.savedId = null;
    });
    return make("li", "", make("div", "", item.title, make("small", "", item.detail)), open, remove);
  }));
}

// ---------- SAVE ----------
// Saves the journey once. If it was changed later, it is saved as a new one.
async function saveCurrent() {
  const result = current, journey = result.journey;
  if (result.savedId && result.savedJourney === journey) return result.savedId;
  const answer = await send("/api/trips", { search: lastSearch, plan: journey.plan });
  result.savedId = answer.id;
  result.savedJourney = journey;
  writeSaved([{ id: answer.id, key: answer.key, title: tripTitle(journey),
    detail: `${dayName(journey.depart)}, ${clock(journey.depart)} · ${duration(journey.minutes)} · ${rupees(journey.fare)}`,
  }, ...readSaved()]);
  return answer.id;
}

// ---------- OPEN A SAVED OR SHARED JOURNEY ----------
// Fills in the form too, so the user can search again from it.
async function openTrip(id) {
  showStatus("Opening journey…");
  $("results").hidden = true;
  $("ideas").hidden = true;
  clearMap();
  try {
    const reply = await fetch("/api/trips/" + encodeURIComponent(id))
      .catch(() => { throw new Error("Cannot reach the server. Is app.py running?"); });
    const data = await reply.json().catch(() => ({}));
    if (!reply.ok) throw new Error(errorText(data.detail));
    lastSearch = data.search;
    fillForm(data.search);
    showStatus("");
    showResults({
      all_routes: [{ labels: ["Saved journey"], journey: data.journey }],
      notes: [`Saved on ${dayName(data.saved_at)} at ${clock(data.saved_at)}. Times and fares are from that moment.`,
        "Flight, train, bus and metro timings and fares are sample data."],
    });
    $("results-title").textContent = "Saved journey";
    current.savedId = id;
    current.savedJourney = current.journey;
    history.replaceState(null, "", linkTo(id));
  } catch (error) {
    showStatus(error.message, true);
    showCities();
  }
}

function fillForm(search) {
  for (const id of ["start", "end"]) {
    chosen[id] = search[id];
    $(id).value = search[id].name;
  }
  $("date").value = search.travel_date;
  $("leave").value = search.leave_after?.slice(0, 5) ?? "";
  $("travellers").value = search.travellers ?? 1;
  $("budget").value = search.budget ?? "";
  $("hours").value = search.max_hours ?? "";
  $("comfort").value = search.min_comfort ?? "";
  document.querySelectorAll("[name=mode]").forEach((box) => {
    box.checked = !search.modes || search.modes.includes(box.value);
  });
  $("taxi").checked = search.allow_taxi ?? true;
}

// ---------- JOURNEY AS TEXT ----------
// A short version that can be pasted into WhatsApp or an email.
function journeyText(journey) {
  const lines = journey.legs.map((leg) => {
    const service = leg.trip_id ? ` (${leg.name})` : "";
    const late = leg.delay ? `, ${duration(leg.delay)} late` : "";
    return `${dayName(leg.depart)} ${clock(leg.depart)}-${clock(leg.arrive)}  ${MODES[leg.mode][0]}${service}: `
      + `${leg.from.name} to ${leg.to.name}${leg.fare ? `, ${rupees(leg.fare)}` : ""}${late}`;
  });
  return [tripTitle(journey), summaryLine(journey), "", ...lines, "",
    "Prototype: timings and fares are sample data. Check with the provider before travelling."].join("\n");
}

// ---------- COPY ----------
// If the browser blocks copying, show the text so the user can copy it by hand.
async function copy(text, message) {
  try {
    await navigator.clipboard.writeText(text);
    toolNote(message);
  } catch {
    const box = make("textarea", "", text);
    box.readOnly = true;
    box.setAttribute("aria-label", "Text to copy");
    $("tool-note").className = "";
    $("tool-note").replaceChildren("Copy this:", box);
    box.select();
  }
}

// ---------- CALENDAR FILE ----------
// Makes an .ics file with one event for each part. Google Calendar, Outlook and
// phones can open it. Indian time is 5 hours 30 minutes ahead of UTC.
function calendarText(journey) {
  const utc = (text) => new Date(toDate(text) - 330 * 60000).toISOString().replace(/[-:]|\.\d+/g, "");
  const safe = (text) => text.replace(/([\\;,])/g, "\\$1").replace(/\n/g, "\\n");
  // The format allows at most 75 bytes on a line, so long lines continue below.
  const fold = (line) => {
    const parts = [];
    let part = "", size = 0;
    for (const letter of line) {
      const bytes = new TextEncoder().encode(letter).length;
      if (size + bytes > 73) { parts.push(part); part = ""; size = 0; }
      part += letter;
      size += bytes;
    }
    return [...parts, part].join("\r\n ");
  };
  const stamp = new Date().toISOString().replace(/[-:]|\.\d+/g, "");
  const events = journey.legs.filter((leg) => leg.depart !== leg.arrive).flatMap((leg, i) => [
    "BEGIN:VEVENT", `UID:${stamp}-${i}@raah`, `DTSTAMP:${stamp}`,
    `DTSTART:${utc(leg.depart)}`, `DTEND:${utc(leg.arrive)}`,
    `SUMMARY:${safe(`${MODES[leg.mode][0]}: ${leg.from.name} to ${leg.to.name}`)}`,
    `LOCATION:${safe(leg.from.name)}`,
    `DESCRIPTION:${safe(`${leg.name}, ${rupees(leg.fare)}. ${leg.source}.`)}`, "END:VEVENT"]);
  return ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Raah//Prototype//EN", ...events,
    "END:VCALENDAR"].map(fold).join("\r\n") + "\r\n";
}

function download(name, type, text) {
  const link = make("a", "");
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

// ---------- BUTTONS ----------
onClick("save", async () => {
  await saveCurrent();
  toolNote("Saved. You can find it under Saved journeys above.");
});
onClick("copy-link", async () => {
  const id = await saveCurrent();
  const isLocal = ["localhost", "127.0.0.1"].includes(location.hostname);
  await copy(linkTo(id), "Saved, and the link is copied."
    + (isLocal ? " It works only on this computer until the app is put online." : ""));
});
onClick("copy-text", () => copy(journeyText(current.journey), "Copied. Paste it into a message or email."));
onClick("calendar", () => {
  download("journey.ics", "text/calendar", calendarText(current.journey));
  toolNote("Calendar file downloaded. Open it to add the journey to your calendar.");
});
onClick("print", () => window.print());

// Fill in the printed heading just before printing, also for Ctrl+P.
window.addEventListener("beforeprint", () => {
  if (!current) return;
  $("print-head").replaceChildren(make("h1", "", tripTitle(current.journey)),
    make("p", "", summaryLine(current.journey)));
});

// ---------- START ----------
// Show the saved list, and open a shared journey if the address contains one.
showSaved();
const sharedId = new URLSearchParams(location.search).get("trip");
if (sharedId) openTrip(sharedId);
