// Starts every part of the page, and switches between its sections.

import { startAccount } from "./account.js";
import { startAlerts } from "./alerts.js";
import { startAsk } from "./ask.js";
import { showNewest, startChat } from "./chat.js";
import { startInstall, startListen } from "./extras.js";
import { startFeed } from "./feed.js";
import { startHero } from "./hero.js";
import { start } from "./match.js";
import { startPredict } from "./predict.js";
import { startScorecard } from "./scorecard.js";

// Phones show one section at a time. Wide screens show the main and the side column together.
function go(view) {
  const { dataset } = document.body;
  dataset.view = view;
  if (view === "live" || view === "card") dataset.main = view;
  if (view === "chat" || view === "ask" || view === "leaders") dataset.side = view;
  document.querySelectorAll("[data-go]").forEach((button) => {
    const inTabs = button.closest(".tabs"), name = button.dataset.go;
    button.setAttribute("aria-pressed", inTabs ? name === view : name === dataset.main || name === dataset.side);
  });
  if (view === "chat") showNewest();
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-go]");
  if (!button) return;
  go(button.dataset.go);
  if (button.closest(".tabs")) scrollTo({ top: 0 });
});

go("live");
startHero();
startFeed();
startScorecard();
startAccount();
startPredict();
startChat();
startAsk();
startAlerts();
startListen();
startInstall();
start();
