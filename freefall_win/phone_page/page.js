// The phone's half of the walkie-talkie: hold the button, talk, let go. What was said goes to the PC as sound, and the
// page shows the card that is on the PC. The key is in the address after "#", and only ever goes to that PC.

import { joined, loudness, to16k } from "/sound.js";

const KEY = location.hash.slice(1);
const BEFORE_S = 0.25; // kept from before the button was down: the first word often starts early
const AFTER_MS = 150; // and the last one ends late
const SHORTEST_S = 0.5;
const LONGEST_MS = 55_000;
const ASK_TIMEOUT_MS = 30_000; // the PC answers after 20 seconds when there is no news
const AGAIN_MS = 2000;
const WAKE_MS = 1000;

const OFF = "off", OPENING = "opening", READY = "ready"; // the microphone
const page = Object.fromEntries(
  ["card", "title", "line", "text", "question", "yes", "no", "talk", "word", "level", "stop"].map((id) => [
    id,
    document.getElementById(id),
  ]),
);

let microphone = OFF;
let context = null;
let stream = null;
let source = null;
let pieces = [];
let held = false;
let sending = false;
let reachable = false;
let over = false; // the key is no good: nothing here can work any more
let shown = { kind: "none" };
let own = null; // a message of this page, until the PC has something new to say
let asking = new AbortController();
let longest = 0;

// ------------------------------------------------------------------ what is on the page
const QUIET = { title: "Ready", line: "Hold the button and say what you want done." };
const FIRST = { title: "Almost ready", line: "Your browser asks once whether this page may use the microphone." };

function draw() {
  const quiet = reachable && microphone !== READY ? FIRST : QUIET;
  const card = own ?? (shown.kind === "none" ? quiet : shown);
  page.title.textContent = card.title;
  page.line.textContent = card.line ?? "";
  page.text.textContent = card.text ?? "";
  page.card.className = card.signal ?? "";
  const question = !own && shown.kind === "asking";
  page.question.hidden = !question;
  page.talk.hidden = question;
  page.stop.hidden = question;
  page.stop.classList.toggle("away", !reachable || shown.kind !== "busy"); // its place stays, so the big button never moves
  page.talk.classList.toggle("held", held);
  page.talk.disabled = over || !reachable || sending || microphone === OPENING;
  page.word.textContent = word();
}

function word() {
  if (over) return "Not connected";
  if (!reachable) return "Connecting";
  if (held) return "Listening";
  if (sending) return "Sending";
  return { [OFF]: "Turn on the microphone", [OPENING]: "One moment", [READY]: "Hold to talk" }[microphone];
}

function say(title, line = "", signal = "") {
  own = { title, line, signal };
  draw();
}

// ------------------------------------------------------------------ the PC
async function call(path, options = {}) {
  const answer = await fetch(path, {
    ...options,
    headers: { Authorization: `Bearer ${KEY}` },
    cache: "no-store",
    credentials: "omit",
  });
  if (answer.status === 401) {
    over = true;
    say("This code has run out", "Scan the new one: on your PC, in Freefall's settings, under Phone.", "wrong");
  }
  if (!answer.ok) throw new Error(answer.status === 403 ? await answer.text() : `${answer.status}`);
  return answer.json();
}

const send = (path, body = "") => call(path, { method: "POST", body });
const pause = (ms) => new Promise((done) => setTimeout(done, ms));
const untilSeen = () =>
  document.hidden && new Promise((done) => document.addEventListener("visibilitychange", done, { once: true }));

async function watch() {
  let number = 0;
  while (!over) {
    await untilSeen();
    asking = new AbortController();
    const timer = setTimeout(() => asking.abort(), ASK_TIMEOUT_MS);
    try {
      const news = await call(`/card?after=${number}`, { signal: asking.signal });
      if (!reachable || news.number !== number) {
        own = held || sending ? own : null;
        shown = news.card.kind ? news.card : { kind: "none" };
      }
      number = news.number;
      reachable = true;
      draw();
    } catch (error) {
      if (over || document.hidden) continue;
      if (asking.signal.aborted) continue; // it took too long, or the page came back: ask again
      reachable = false;
      const known = error.message.includes(" ") && !(error instanceof TypeError);
      say(
        "Can't reach your PC",
        known ? error.message : "Is it on, with Freefall running? Tailscale has to be on here too.",
        "wrong",
      );
      await pause(AGAIN_MS);
    } finally {
      clearTimeout(timer);
    }
  }
}

// ------------------------------------------------------------------ the microphone
async function openMicrophone() {
  if (microphone !== OFF) return;
  microphone = OPENING;
  draw();
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    if (document.hidden) throw new Error("hidden");
    if (!context) {
      context = new AudioContext();
      await context.audioWorklet.addModule("/recorder.js");
    }
    await Promise.race([context.resume(), pause(WAKE_MS)]); // some phones wait for a touch: hold() asks again
    const recorder = new AudioWorkletNode(context, "recorder", { numberOfOutputs: 1 });
    recorder.port.onmessage = (event) => hear(event.data);
    source = context.createMediaStreamSource(stream);
    source.connect(recorder).connect(context.destination); // it plays nothing: a phone only runs what leads somewhere
    stream.getTracks()[0].addEventListener("ended", closeMicrophone);
    microphone = READY;
    own = null;
    draw();
  } catch (error) {
    closeMicrophone();
    if (error.message === "hidden") return;
    const refused = error.name === "NotAllowedError";
    say(
      refused ? "The microphone is not allowed" : "The microphone did not open",
      refused ? "Allow it for this page in your browser's settings, then try again." : "Close other apps that use it, then try again.",
      "wrong",
    );
  }
}

function closeMicrophone() {
  if (held) letGo(false);
  source?.disconnect();
  for (const track of stream?.getTracks() ?? []) track.stop();
  source = stream = null;
  pieces = [];
  microphone = OFF;
  draw();
}

function hear(heard) {
  pieces.push(...heard);
  if (held) {
    page.level.style.setProperty("--loud", 1 + Math.min(0.32, 3 * loudness(joined(heard))));
    return;
  }
  if (sending) return;
  let kept = pieces.reduce((sum, piece) => sum + piece.length, 0);
  while (kept - pieces[0].length > BEFORE_S * context.sampleRate) kept -= pieces.shift().length; // the rest is forgotten
}

// ------------------------------------------------------------------ talking
function hold() {
  if (held || page.talk.disabled || microphone !== READY) return;
  held = true;
  own = { title: "Listening", line: "Let go when you have said it." };
  context.resume();
  navigator.vibrate?.(15);
  send("/talking", "on").catch(() => {}); // so that the PC's own microphone doesn't hear it too
  longest = setTimeout(() => letGo(true), LONGEST_MS);
  draw();
}

async function letGo(finished) {
  if (!held) return;
  clearTimeout(longest);
  held = false;
  sending = true;
  draw();
  if (finished) await pause(AFTER_MS);
  const rate = context.sampleRate;
  const samples = joined(pieces);
  pieces = [];
  try {
    if (finished && !samples.length) {
      await send("/talking", "off");
      say("The microphone gave no sound", "Close this page and open it again.", "wrong");
    } else if (!finished || samples.length < SHORTEST_S * rate) {
      await send("/talking", "off");
      say(finished ? "Too short" : "That was cut off", finished ? "Hold the button while you talk." : "Say it again.");
    } else {
      own = { title: "Sent" };
      await send("/sound", to16k(samples, rate));
    }
  } catch {
    if (!over) say("It did not reach your PC", "Say it again.", "wrong");
  }
  sending = false;
  draw();
}

page.talk.addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  page.talk.setPointerCapture(event.pointerId);
  hold();
});
page.talk.addEventListener("pointerup", () => letGo(true));
page.talk.addEventListener("pointercancel", () => letGo(false));
page.talk.addEventListener("click", openMicrophone);
page.talk.addEventListener("contextmenu", (event) => event.preventDefault());
page.talk.addEventListener("keydown", (event) => {
  if (event.key !== " " && event.key !== "Enter") return;
  if (microphone === READY) event.preventDefault(); // else it is a click, which turns the microphone on
  if (!event.repeat) hold();
});
page.talk.addEventListener("keyup", (event) => {
  if (event.key === " " || event.key === "Enter") letGo(true);
});
page.stop.addEventListener("click", () => send("/stop").catch(() => {}));
for (const [button, yes] of [[page.yes, true], [page.no, false]]) {
  button.addEventListener("click", () => send("/answer", JSON.stringify({ id: shown.id, yes })).catch(() => {}));
}

let wasOn = false;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    wasOn = microphone !== OFF;
    closeMicrophone();
    asking.abort();
  } else if (wasOn) {
    openMicrophone();
  }
});

if (/^[\w-]{43}$/.test(KEY)) {
  draw();
  watch();
} else {
  over = true;
  say("Scan the code", "It is on your PC, in Freefall's settings, under Phone.");
}
