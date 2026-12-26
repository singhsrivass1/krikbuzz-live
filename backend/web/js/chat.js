// Fan chat. Messages arrive over the same WebSocket as the balls.

import { api, user } from "./api.js";
import { withAccount } from "./account.js";
import { on } from "./match.js";
import { $, clock, el } from "./dom.js";

let messages = [];

export function startChat() {
  on("chat", (message) => merge([message]));
  on("connected", async () => {
    try {
      merge((await api("/api/matches/demo/chat?limit=60")).messages);
    } catch {
      if (!messages.length) $("messages").replaceChildren(el("p", { class: "empty" }, "Messages could not be loaded. They appear when the connection is back."));
    }
  });
  $("chat-form").addEventListener("submit", (event) => {
    event.preventDefault();
    withAccount(send);
  });
  draw();
}

async function send() {
  const box = $("chat-text"), button = $("chat-form").querySelector("button"), text = box.value.trim();
  if (!text) return;
  button.disabled = true;
  $("chat-hint").textContent = "Checking your message";
  try {
    merge([await api("/api/matches/demo/chat", { text })]);
    box.value = "";
    $("chat-hint").textContent = "";
  } catch (error) {
    $("chat-hint").textContent = error.message;
  } finally {
    button.disabled = false;
    box.focus();
  }
}

function merge(fresh) {
  const byId = new Map([...messages, ...fresh].map((message) => [message.id, message])); // a message can arrive twice
  messages = [...byId.values()].sort((a, b) => a.id - b.id).slice(-100);
  draw();
}

function draw() {
  const box = $("messages"), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60, me = user()?.id;
  box.replaceChildren(...(messages.length
    ? messages.map((message) => el("p", { class: message.user_id === me ? "mine" : null },
        el("b", {}, message.name), el("time", {}, clock(message.timestamp_ms)), el("span", {}, message.text)))
    : [el("p", { class: "empty" }, "No messages yet. What did you think of that last ball?")]));
  if (atEnd) box.scrollTop = box.scrollHeight;
}

export function showNewest() {
  $("messages").scrollTop = $("messages").scrollHeight;
}
