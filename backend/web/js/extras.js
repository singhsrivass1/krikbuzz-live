// Two small extras: every ball read aloud, and the page as an app on the Home Screen.

import { speak } from "./ask.js";
import { match, on } from "./match.js";
import { $ } from "./dom.js";

export function startListen() {
  const button = $("listen");
  if (!window.speechSynthesis) {
    button.hidden = true;
    return;
  }
  button.addEventListener("click", () => {
    match.listening = !match.listening;
    button.setAttribute("aria-pressed", match.listening);
    button.textContent = match.listening ? "Stop" : "Listen";
    if (match.listening) speak(match.balls.at(-1)?.commentary ?? "Waiting for the next ball.");
    else speechSynthesis.cancel();
  });
  on("ball", ({ ball, quiet }) => match.listening && !quiet && speak(ball.commentary));
}

export function startInstall() {
  let offer;
  addEventListener("beforeinstallprompt", (event) => { // only in browsers that can install a page
    event.preventDefault();
    offer = event;
    $("install").hidden = false;
  });
  $("install").addEventListener("click", async () => {
    $("install").hidden = true;
    await offer.prompt();
  });
}
