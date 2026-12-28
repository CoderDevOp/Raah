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
    say("Hi! Tell me where you want to go, and I'll find the routes.");
    ideas(["Delhi to Udaipur on Friday", "Cheapest way from Mumbai to Goa tomorrow", "What if my bus is cancelled?"]);
  }
  showMode();
  $("chat-text").focus();
}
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
  const waiting = say("Thinking…");
  try {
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
// Fills in the form, so the user can see and correct every detail.
function fillForm(details) {
  for (const id of ["start", "end"]) {
    chosen[id] = details[id];
    $(id).value = details[id].name;
  }
  $("date").value = details.travel_date;
  $("leave").value = details.leave_after ?? "";
  $("travellers").value = details.travellers ?? 1;
  $("budget").value = details.budget ?? "";
  $("hours").value = details.max_hours ?? "";
  $("comfort").value = "";
  document.querySelectorAll("[name=mode]").forEach((box) => {
    box.checked = !details.modes || details.modes.includes(box.value);
  });
  $("taxi").checked = details.allow_taxi ?? true;
}

async function searchFromChat({ reply, search: details, prefer }) {
  fillForm(details);
  const understood = make("p", "understood", `I understood: ${reply}`);
  await search(new Event("submit"));
  chatSearch = lastSearch;
  if ($("results").hidden) {                       // nothing found, or an error
    say(understood, $("status").textContent);
    return ideas(["Any budget", "Any transport"]);
  }
  // Pick the kind of journey the user asked for, or the balanced one.
  const wanted = routeResults.find((r) => r.labels.includes(prefer ?? "Balanced")) ?? current;
  select(wanted);
  const { journey } = wanted;
  const trips = journey.legs.filter((leg) => leg.trip_id).map((leg) => MODES[leg.mode][0].toLowerCase());
  const label = prefer ? `The ${prefer.toLowerCase()} one` : "The best balanced one";
  const count = routeResults.length;
  say(understood, `I found ${count} ${count === 1 ? "route" : "routes"}. ${label} is by ${
    trips.join(", then ") || "local transport"}: ${rupees(journey.fare)}, ${duration(journey.minutes)}, leaving ${
    dayName(journey.depart)} at ${clock(journey.depart)}.`, seeResults(wanted));
  ideas(["Cheapest", "Fastest", "Only trains", "Return trip"].filter((text) => text !== prefer));
}

// On a phone the chat covers the results, so this button closes it.
function seeResults(result) {
  const button = make("button", "show", "See this route");
  button.type = "button";
  button.addEventListener("click", () => {
    toggleChat(false);
    result.card.scrollIntoView({ block: "start" });
  });
  return button;
}
