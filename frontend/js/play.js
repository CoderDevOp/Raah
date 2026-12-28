// Plays the journey: a vehicle moves along the route while the clock runs.

// ---------- SETTINGS ----------
const PLAY_SECONDS = 12;             // about how long the whole journey takes to play
let playing = null;                  // the running animation, or null

// ---------- PLAY BUTTON ----------
function playButton() {
  const button = make("button", "play");
  button.type = "button";
  button.addEventListener("click", () => (playing ? stopPlaying() : playJourney()));
  showPlayState(button, false);
  return button;
}
function showPlayState(button, on) {
  button.replaceChildren(svg("icon", on ? "M6 6h12v12H6z" : "M8 5v14l11-7z"), on ? "Stop" : "Play journey");
}

function stopPlaying() {
  if (!playing) return;
  cancelAnimationFrame(playing.frame);
  playing.marker.remove();
  playing = null;
  const button = document.querySelector(".play");
  if (button) showPlayState(button, false);
}

// ---------- MOVE ALONG A LINE ----------
// Gives the point part-way along a list of map points.
function pointAlong(path) {
  const points = path.map((p) => L.latLng(p));
  const lengths = points.slice(1).map((p, i) => p.distanceTo(points[i]));
  const total = lengths.reduce((sum, n) => sum + n, 0);
  return (part) => {
    let left = total * part, i = 0;
    while (i < lengths.length - 1 && left > lengths[i]) left -= lengths[i++];
    const t = lengths[i] ? left / lengths[i] : 0, a = points[i], b = points[i + 1];
    return [a.lat + (b.lat - a.lat) * t, a.lng + (b.lng - a.lng) * t];
  };
}

// ---------- PLAY ----------
// Short parts get extra time, so that a 10-minute taxi ride can still be seen.
function playJourney() {
  if (!map || !shown) return;
  showAll();
  const journey = shown;
  const weights = journey.legs.map((leg) => Math.sqrt(minutesBetween(leg.depart, leg.arrive)) + 3);
  const total = weights.reduce((sum, n) => sum + n, 0);
  const picture = make("div", "vehicle"), caption = make("span", "");
  const marker = L.marker([journey.legs[0].from.lat, journey.legs[0].from.lon], {
    icon: L.divIcon({ html: make("div", "traveller", picture, caption), className: "", iconSize: [0, 0] }),
    interactive: false, keyboard: false, zIndexOffset: 3000 }).addTo(map);
  playing = { marker, frame: 0 };
  showPlayState(document.querySelector(".play"), true);
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;   // jump instead of gliding
  const buttons = document.querySelectorAll("#trip-bar .part");
  let leg = -1, move, began = performance.now(), before = 0;

  const step = (now) => {
    let done = (now - began) / (PLAY_SECONDS * 1000) * total;
    if (done >= total) return finish();
    let i = 0;
    before = 0;
    while (done > before + weights[i]) before += weights[i++];
    if (i !== leg) {
      leg = i;
      move = pointAlong(paths[i]);
      picture.replaceChildren(icon(journey.legs[i].mode));
      picture.style.setProperty("--colour", MODES[journey.legs[i].mode][1]);
      buttons.forEach((b, n) => b.setAttribute("aria-pressed", n === i + 1));
    }
    const part = calm ? 1 : (done - before) / weights[i];
    marker.setLatLng(move(part));
    const { depart, arrive } = journey.legs[i];
    const time = new Date(+toDate(depart) + part * (toDate(arrive) - toDate(depart))).toISOString();
    caption.textContent = `${clock(time)}, ${dayName(time.slice(0, 16))}`;
    playing.frame = requestAnimationFrame(step);
  };
  const finish = () => {
    stopPlaying();
    buttons.forEach((b, n) => b.setAttribute("aria-pressed", n === 0));
  };
  playing.frame = requestAnimationFrame(step);
}
