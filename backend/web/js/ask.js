// "Ask the match", by typing or by voice.

import { api } from "./api.js";
import { $, el } from "./dom.js";

const SUGGESTIONS = ["What did I miss?", "Who is the top scorer?", "Which bowler is the most expensive?", "How many runs in the last 5 overs?",
                     "Kitne run chahiye?"];
const Listener = window.SpeechRecognition ?? window.webkitSpeechRecognition;
let listening = null;

export function startAsk() {
  $("suggestions").replaceChildren(...SUGGESTIONS.map((text) => el("button", { type: "button", onclick: () => ask(text) }, text)));
  $("ask-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = $("ask-text").value.trim();
    if (text) ask(text);
  });
  $("mic").addEventListener("click", listen);
}

async function ask(question, aloud = false) {
  $("ask-text").value = "";
  const answer = el("p", {}, "Looking through the ball data");
  const item = el("li", {}, el("p", { class: "question" }, question), answer);
  $("answers").prepend(item);
  while ($("answers").children.length > 8) $("answers").lastChild.remove();
  try {
    const reply = await api("/api/matches/demo/ask", { question });
    answer.textContent = reply.answer;
    if (reply.source !== "refusal") {
      item.append(el("small", {}, `From the stored balls, up to ball ${reply.seq}.${reply.source === "groq" ? " Question understood by AI." : ""}`));
    }
    if (aloud) speak(reply.answer);
  } catch (error) {
    answer.textContent = error.message;
  }
}

// ---- voice ----

function listen() {
  if (listening) return listening.stop();
  if (!Listener) return say("This browser can't listen. Type your question, or open the page in Chrome or Safari.");
  window.speechSynthesis?.cancel();
  listening = new Listener();
  listening.lang = "en-IN"; // understands Indian English and most Hinglish
  listening.interimResults = true;
  let heard = "";
  listening.onresult = (event) => {
    heard = [...event.results].map((result) => result[0].transcript).join("");
    $("ask-text").value = heard;
  };
  listening.onerror = (event) => say({
    "not-allowed": "The microphone is blocked. Allow it in your browser's site settings.",
    "no-speech": "Nothing heard. Press Speak and try again.",
  }[event.error] ?? "Voice is not available right now. Type your question instead.");
  listening.onend = () => {
    listening = null;
    button(false);
    if (heard.trim()) { say(""); ask(heard.trim(), true); }
  };
  listening.start();
  button(true);
  say("Listening. Ask about the match.");
}

function button(on) {
  $("mic").setAttribute("aria-pressed", on);
  $("mic").textContent = on ? "Stop" : "Speak";
}

function say(text) {
  $("ask-hint").textContent = text || "Answers come only from this match's ball data. Hindi works too.";
}

export function speak(text) {
  if (!window.speechSynthesis) return;
  speechSynthesis.cancel(); // the newest text matters most
  const voice = new SpeechSynthesisUtterance(text.replace(/(\d+)\/(\d+)/g, "$1 for $2").replaceAll("*", " not out").replaceAll("\u2014", ","));
  voice.lang = "en-IN";
  speechSynthesis.speak(voice);
}
