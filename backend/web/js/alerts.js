// Wicket alerts: a notification for every wicket, even when the page is closed.

import { api, read, save } from "./api.js";
import { withAccount } from "./account.js";
import { on } from "./match.js";
import { $ } from "./dom.js";

const KEY = "krikbuzz-alerts"; // this device's id on the server
const button = $("alerts");
const isOn = () => Boolean(read(KEY)) && Notification.permission === "granted";

export function startAlerts() {
  if (!("serviceWorker" in navigator)) return hide();
  on("connected", () => navigator.serviceWorker.register("/sw.js").catch(() => {})); // after loading, so it doesn't slow that down
  if (!("PushManager" in window) || !("Notification" in window)) {
    // iPhones only allow alerts for pages on the Home Screen.
    if (/iphone|ipad/i.test(navigator.userAgent)) {
      return button.addEventListener("click", () => tell("To get wicket alerts on an iPhone, tap Share, then Add to Home Screen, and open Krikbuzz Live from there."));
    }
    return hide();
  }
  button.addEventListener("click", () => (isOn() ? change(turnOff) : allow()));
  draw();
}

const hide = () => { button.hidden = true; };

function draw() {
  button.setAttribute("aria-pressed", isOn());
  button.textContent = isOn() ? "Alerts on" : "Wicket alerts";
}

function tell(text) {
  $("tip").hidden = false;
  $("tip").textContent = text;
  setTimeout(() => { $("tip").hidden = true; }, 9000);
}

async function change(work) {
  button.disabled = true;
  try {
    tell(await work());
  } catch {
    tell("Alerts could not be changed. Check your connection and try again.");
  } finally {
    button.disabled = false;
    draw();
  }
}

// The browser only shows its question right after a tap, so this comes before signing in.
async function allow() {
  if (await Notification.requestPermission() === "granted") withAccount(() => change(turnOn));
  else tell("Notifications are blocked. Allow them for this page in your browser's site settings.");
}

async function turnOn() {
  const worker = await navigator.serviceWorker.ready;
  const { key } = await api("/api/push/key");
  const subscription = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  try {
    save(KEY, (await api("/api/push", subscription.toJSON())).id);
  } catch (error) {
    await subscription.unsubscribe();
    throw error;
  }
  return "Wicket alerts are on, also when this page is closed.";
}

async function turnOff() {
  const id = read(KEY), worker = await navigator.serviceWorker.ready;
  await (await worker.pushManager.getSubscription())?.unsubscribe();
  save(KEY, null);
  await api(`/api/push/${id}`, null, 12, "DELETE").catch(() => {}); // the server also drops it when a push fails
  return "Wicket alerts are off.";
}
