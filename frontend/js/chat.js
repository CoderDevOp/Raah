// Step 9: the chatbot. It understands a message, fills in the search form and
// runs the normal search, so the cards and the map always match the chat.

// ---------- WHAT THE CHAT REMEMBERS ----------
let known = {};              // the trip details understood so far
let chatSearch = null;       // the last search made by the chat

// ---------- OPEN AND CLOSE ----------
function toggleChat(open) {
  $("chat").hidden = !open;
  $("chat-open").hidden = open;
  $("chat-open").setAttribute("aria-expanded", open);
  if (!open) return $("chat-open").focus();
  if (!$("chat-log").children.length) {
    say("Namaste! Tell me where you want to go, and I'll find the routes.");
    ideas(["Delhi to Udaipur on Friday", "Cheapest way from Mumbai to Goa tomorrow", "What if my bus is cancelled?"]);
  }
  showMode();
  $("chat-text").focus();
}
$("chat-open").prepend(svg("icon", "M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zM7 9h10v2H7V9zm7 5H7v-2h7v2zm3-6H7V6h10v2z"));
$("chat-open").addEventListener("click", () => toggleChat(true));
$("chat-close").addEventListener("click", () => toggleChat(false));
$("chat").addEventListener("keydown", (event) => { if (event.key === "Escape") toggleChat(false); });

// ---------- AI ON OR OFF ----------
// Tells the user whether the AI model or the simple keyword rules are used.
async function showMode() {
  const { ai } = await fetch("/api/chat/status").then((r) => r.json()).catch(() => ({}));
  $("chat-mode").textContent = { ready: "AI model running on this computer",
    loading: "AI model is loading, using keywords until then" }[ai] ?? "Keyword mode, AI model is off";
  if (ai === "loading" && !$("chat").hidden) setTimeout(showMode, 3000);
}

// ---------- ADD MESSAGES ----------
function say(...parts) {
  const bubble = make("div", "bubble", ...parts.map((part) => typeof part === "string" ? make("p", "", part) : part));
  addToLog(bubble);
  return bubble;
}

function addToLog(node) {
  $("chat-log").append(node);
  $("chat-log").scrollTop = $("chat-log").scrollHeight;
}

// Buttons with ready-made messages. Only the newest set stays visible.
function ideas(texts) {
  document.querySelectorAll(".ideas").forEach((old) => old.remove());
  addToLog(make("div", "ideas", ...texts.map((text) => {
    const button = make("button", "", text);
    button.type = "button";
    button.addEventListener("click", () => ask(text));
    return button;
  })));
}

// ---------- SEND A MESSAGE ----------
$("chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("chat-text").value.trim();
  if (text) ask(text);
});

async function ask(text) {
  if ($("chat-send").disabled) return;
  $("chat-send").disabled = true;
  $("chat-text").value = "";
  document.querySelectorAll(".ideas").forEach((old) => old.remove());
  addToLog(make("div", "bubble mine", text));
  const waiting = make("div", "bubble typing", make("i", ""), make("i", ""), make("i", ""));
  waiting.setAttribute("aria-label", "Raah is thinking");
  addToLog(waiting);
  try {
    if (answerAboutJourney(text)) return;
    // If the user searched with the form meanwhile, continue from that search.
    if (lastSearch && lastSearch !== chatSearch) {
      const { min_comfort, ...details } = lastSearch;
      known = details;
      chatSearch = lastSearch;
    }
    const answer = await send("/api/chat", { message: text, known });
    known = answer.known;
    if (answer.search) await searchFromChat(answer);
    else say(answer.reply);
  } catch (error) {
    say(error.message);
  } finally {
    waiting.remove();
    $("chat-send").disabled = false;
    $("chat-text").focus();
  }
}

// ---------- RUN THE SEARCH ----------
// fillForm (trip.js) puts the details in the form, so the user can correct them.
async function searchFromChat({ understood, search: details, prefer }) {
  fillForm(details);
  const heard = make("div", "heard", make("small", "", "I understood"),
    ...understood.map((part) => make("span", "", part)));
  await search(new Event("submit"));
  chatSearch = lastSearch;
  if ($("results").hidden) {                       // nothing found, or an error
    say(heard, $("status").textContent);
    return ideas(["Any budget", "Any transport"]);
  }
  // Pick the kind of journey the user asked for, or the balanced one.
  const wanted = routeResults.find((r) => r.labels.includes(prefer ?? "Balanced")) ?? current;
  select(wanted);
  const count = routeResults.length;
  const best = [wanted, ...routeResults.filter((r) => r !== wanted)].slice(0, 3);
  const bubble = say(heard, `I found ${count} ${count === 1 ? "route" : "routes"}. ${
    count > 1 ? `The ${prefer ? prefer.toLowerCase() : "best balanced"} one is first.` : ""}`,
  ...best.map(chatCard));
  ideas(["Cheapest", "Fastest", "Only trains", "Return trip", "When do I arrive?"].filter((text) => text !== prefer));
  $("chat-log").scrollTop = bubble.offsetTop - $("chat-log").offsetTop - 10;    // start of the answer
}

// ---------- ROUTE CARDS IN THE CHAT ----------
// The same facts and time strip as the big cards. Clicking one shows it.
function chatCard(result) {
  const { journey, labels, number } = result;
  const trips = journey.legs.filter((leg) => leg.trip_id).map((leg) => MODES[leg.mode][0]);
  const card = make("button", "chat-card",
    make("span", "label", labels.join(" + ") || `Route ${number}`),
    make("strong", "", duration(journey.minutes)), make("strong", "", rupees(journey.fare)),
    timeStrip(journey),
    make("span", "soft", `${trips.join(", then ") || "Local transport"} · leaves ${clock(journey.depart)}, ${dayName(journey.depart)}`));
  card.type = "button";
  card.addEventListener("click", () => {
    if (!document.contains(result.card)) return say("That was an earlier search. Ask me again to see it.");
    select(result);
    if (window.innerWidth <= 820) toggleChat(false);      // the chat covers the page on a phone
    result.card.scrollIntoView({ block: "start" });
  });
  return card;
}

// ---------- QUESTIONS ABOUT THE OPEN JOURNEY ----------
// Answered from the journey on the page, so these are instant and exact.
// Returns true if the message was such a question.
function answerAboutJourney(text) {
  if (!current || $("results").hidden || /\b(from|to|via|on|tomorrow|today)\b/i.test(text)) return false;
  const { journey } = current;
  const trips = journey.legs.filter((leg) => leg.trip_id && leg.part.kind === "trip");
  if (/\b(cancel|cancelled|canceled|delay|delayed|late|missed)\b/i.test(text) && trips.length) {
    say("Let's see what happens. Which one has the problem?");
    chooseProblem(trips, !/delay|late/i.test(text));
  } else if (/\b(when|what time)\b.*\b(arrive|reach|get there)\b|\barrival\b/i.test(text)) {
    say(`You arrive at ${journey.legs.at(-1).to.name} at ${clock(journey.arrive)} on ${dayName(journey.arrive)}.`);
  } else if (/\b(when|what time)\b.*\b(leave|start|depart)\b/i.test(text)) {
    say(`Leave at ${clock(journey.depart)} on ${dayName(journey.depart)}.`);
  } else if (/\bhow long\b|\bduration\b/i.test(text)) {
    say(`It takes ${duration(journey.minutes)} door to door.`);
  } else if (/\bhow much\b|\b(price|cost|fare)\b/i.test(text)) {
    say(`The total is ${rupees(journey.fare)} for ${journey.travellers} ${journey.travellers === 1 ? "traveller" : "travellers"}. Fares are sample data.`);
  } else if (/\b(stops?|changes)\b/i.test(text)) {
    say(`${stopsText(journey)}.`);
  } else if (/\b(explain|details?|steps?|describe)\b/i.test(text)) {
    const list = make("ol", "", ...journey.legs.map((leg) =>
      make("li", "", `${clock(leg.depart)} ${MODES[leg.mode][0]}: ${leg.from.name} to ${leg.to.name}`)));
    say("Here is the open journey, step by step:", list);
  } else return false;
  return true;
}

// ---------- DELAY OR CANCEL FROM THE CHAT ----------
// Opens the same panel as the "Delay or cancel" button and runs the check.
function chooseProblem(trips, cancelled) {
  const what = cancelled ? "cancelled" : "2 hours late";
  addToLog(make("div", "ideas", ...trips.map((leg) => {
    const button = make("button", "", icon(leg.mode), `${clock(leg.depart)} ${MODES[leg.mode][0].toLowerCase()} is ${what}`);
    button.type = "button";
    button.addEventListener("click", () => {
      const row = [...document.querySelectorAll("#timeline .leg")][current.journey.legs.indexOf(leg)];
      const open = row && [...row.querySelectorAll("button")].find((b) => b.textContent === "Delay or cancel");
      if (!open) return say("That journey has changed. Please ask me again.");
      document.querySelectorAll(".options").forEach((old) => old.remove());
      open.click();
      row.querySelector(".problem-form select").value = cancelled ? "" : "120";
      row.querySelector(".problem-form .use").click();
      document.querySelectorAll(".ideas").forEach((old) => old.remove());
      say(`I've opened the ${clock(leg.depart)} ${MODES[leg.mode][0].toLowerCase()} on the left, with what you can do next. This is a simulation, not live information.`);
      if (window.innerWidth <= 820) toggleChat(false);
      row.scrollIntoView({ block: "start" });
    });
    return button;
  })));
}
