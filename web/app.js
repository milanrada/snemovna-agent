"use strict";

const byId = (id) => document.getElementById(id);
const make = (tag, text = "", attributes = {}) => {
  const element = document.createElement(tag);
  element.textContent = text;
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
  return element;
};

// The private key is after # in the link. We remember it, so a reload works too.
function readKey() {
  const fromLink = location.hash.slice(1);
  try {
    if (fromLink) localStorage.setItem("key", fromLink);
    return fromLink || localStorage.getItem("key") || "";
  } catch {
    return fromLink; // the browser doesn't let us remember anything
  }
}
let key = readKey();

async function call(path, body) {
  let response;
  try {
    response = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { "X-Access-Key": key, ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(180_000),
    });
  } catch {
    throw new Error("Nepodařilo se spojit se serverem. Zkuste to prosím znovu.");
  }
  const reply = await response.json().catch(() => ({}));
  if (response.ok) return reply;
  throw new Error(typeof reply.detail === "string" ? reply.detail : "Něco se pokazilo. Zkuste to prosím znovu.");
}

// The Chamber has 200 seats: here in 8 rows, longer ones at the back.
function drawSeats() {
  const radii = Array.from({ length: 8 }, (_, row) => 84 + row * 15.5);
  const total = radii.reduce((sum, radius) => sum + radius, 0);
  let left = 200;
  radii.forEach((radius, row) => {
    const count = row === radii.length - 1 ? left : Math.round((200 * radius) / total);
    left -= count;
    for (let seat = 0; seat < count; seat++) {
      const share = seat / (count - 1);
      const angle = Math.PI * (1 - share);
      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("cx", (200 + radius * Math.cos(angle)).toFixed(1));
      circle.setAttribute("cy", (199 - radius * Math.sin(angle)).toFixed(1));
      circle.setAttribute("r", "4.6");
      circle.style.animationDelay = `${(share * 0.9).toFixed(2)}s`;
      byId("seats").append(circle);
    }
  });
}

// Everything goes in as text, never as HTML, so an answer can't run any code here.
function addText(parent, text, links) {
  for (const part of text.split(/(\*\*.+?\*\*|\[\d+\])/)) {
    const number = part.match(/^\[(\d+)\]$/)?.[1];
    if (number && links[number]) {
      parent.append(make("a", part, { ...links[number], class: "cite", "aria-label": `Zdroj ${number}` }));
    } else if (/^\*\*.+\*\*$/.test(part)) {
      const bold = make("strong");
      addText(bold, part.slice(2, -2), links);
      parent.append(bold);
    } else {
      parent.append(part);
    }
  }
}

function showAnswer(question, reply) {
  const links = {};
  for (const { number, link } of reply.sources) {
    // Mostly psp.cz, but who leads a party comes from the party's own website or the news.
    if (link.startsWith("https://")) links[number] = { href: link, target: "_blank", rel: "noreferrer" };
  }
  byId("asked").textContent = question;
  byId("answer").replaceChildren();
  let list = null;
  for (const line of reply.text.split("\n").filter((line) => line.trim())) {
    const item = line.match(/^\s*[-*•]\s+(.*)/);
    if (item && !list) byId("answer").append((list = make("ul")));
    if (!item) list = null;
    const element = make(item ? "li" : "p");
    addText(element, item ? item[1] : line, links);
    (list ?? byId("answer")).append(element);
  }
  if (!reply.is_complete) byId("answer").append(make("p", "(Odpověď není celá.)"));

  byId("links").replaceChildren(
    ...reply.sources.filter(({ number }) => links[number]).map(({ number, label }) => {
      const link = make("a", "", links[number]);
      link.append(make("span", `[${number}]`), make("span", label));
      const item = make("li");
      item.append(link);
      return item;
    }),
  );
  byId("sources").hidden = !byId("links").children.length;
  byId("result").hidden = false;
  byId("result").focus({ preventScroll: true });
  byId("result").scrollIntoView({ block: "nearest" });
}

function showStatus(text, isError = false) {
  byId("status").textContent = text;
  byId("status").classList.toggle("error", isError);
}

let isBusy = false;
async function ask(question) {
  if (isBusy || question.length < 3) return;
  isBusy = true;
  document.body.classList.add("busy");
  for (const button of document.querySelectorAll("button")) button.disabled = true;
  byId("result").hidden = true;
  showStatus("Hledám v projevech a hlasováních. Obvykle to trvá 5 až 15 sekund.");
  try {
    showAnswer(question, await call("api/ask", { question }));
    byId("examples").hidden = true;
    showStatus("");
  } catch (error) {
    showStatus(error.message, true);
  }
  for (const button of document.querySelectorAll("button")) button.disabled = false;
  document.body.classList.remove("busy");
  isBusy = false;
}

async function showState() {
  const format = (day) => new Date(`${day}T12:00`).toLocaleDateString("cs", { day: "numeric", month: "long", year: "numeric" });
  try {
    const state = await call("api/state");
    byId("state").textContent = `Projevy od listopadu 2025 do ${format(state.last_speech)}, hlasování do ${format(state.last_vote)}.`;
    showStatus("");
  } catch (error) {
    showStatus(error.message, true);
  }
}

byId("form").addEventListener("submit", (event) => {
  event.preventDefault();
  ask(byId("question").value.trim());
});
byId("question").addEventListener("keydown", (event) => {
  // Enter sends, Shift+Enter makes a new line. While a letter is being composed, Enter only confirms it.
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId("form").requestSubmit();
  }
});
for (const button of document.querySelectorAll("#examples button")) {
  button.addEventListener("click", () => {
    byId("question").value = button.textContent;
    ask(button.textContent);
  });
}
addEventListener("hashchange", () => {
  key = readKey();
  showState();
});
drawSeats();
showState();
