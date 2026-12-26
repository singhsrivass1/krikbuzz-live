// The top of the page: who is batting, the score, and the ball that just happened.

import { ballsBowled, currentCard, match, on } from "./match.js";
import { clearShots, drawGround, drawShot } from "./ground.js";
import { $, announce, ballKind, clock, el, plural, symbol } from "./dom.js";

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const still = () => calm.matches || document.hidden; // in a hidden tab, animations would wait and all start when the fan returns
let over = [], shownScore = "", cheer;

export function startHero() {
  drawGround();
  on("info", draw);
  on("state", drawStatus);
  on("reset", () => { over = []; clearShots(); });
  on("ball", ({ ball, quiet }) => {
    cheer?.cancel(); // a cheer lasts until the next ball, also when many balls arrive at once after a break
    if (over.length && over.at(-1).over_finished) { over = []; clearShots(); }
    over.push(ball);
    drawShot(ball, !quiet);
    drawOver();
    if (!quiet) { shout(ball); speakToScreenReaders(ball); }
  });
  new IntersectionObserver(([entry]) => { $("mini").hidden = entry.isIntersecting; }, { rootMargin: "-90px 0px 0px" })
    .observe($("hero"));
}

const colourOf = (team) => match.info.teams.find((item) => item.name === team)?.colour;

function draw() {
  const card = currentCard();
  if (!card) return;
  const colour = colourOf(card.team);
  if (colour) {
    document.documentElement.style.setProperty("--team", colour);
    document.querySelector("meta[name=theme-color]").content = colour;
  }
  $("batting").textContent = card.team;
  const score = `${card.runs}/${card.wickets}`;
  if (score !== shownScore) {
    $("score").textContent = score;
    if (shownScore && !still()) {
      $("score").animate([{ transform: "translateY(-.12em)" }, { transform: "none" }], { duration: 180, easing: "ease-out" });
    }
    shownScore = score;
  }
  $("overs").textContent = `${card.overs} overs`;
  $("situation").textContent = situation(card);
  drawCrease(card);
  drawMini(card, score);
  drawStatus();
}

function situation(card) {
  if (match.info.result) return match.info.result;
  if (card.complete) return `Innings over. Target ${card.runs + 1}`;
  if (card.target) {
    const { need, left } = chase(card);
    return `Need ${need} off ${plural(left, "ball")}, ${(need * 6 / left).toFixed(2)} an over`;
  }
  return card.rate ? `Scoring at ${card.rate.toFixed(2)} an over` : `${match.info.teams.map((team) => team.short).join(" v ")}, first innings`;
}

const chase = (card) => ({ need: card.target - card.runs, left: 120 - ballsBowled(card.overs) });

function drawCrease(card) {
  const batters = [card.striker, card.non_striker].map((name) => card.batters.find((batter) => batter.name === name));
  const bowler = card.bowlers.find((item) => item.name === match.balls.at(-1)?.bowler);
  $("crease").replaceChildren(
    ...batters.filter(Boolean).map((batter, place) => el("li", { class: place ? null : "on-strike" },
      el("span", {}, batter.name), el("b", {}, `${batter.runs} (${batter.balls})`),
      place === 0 && el("span", { class: "sr-only" }, "on strike"))),
    ...(bowler ? [el("li", { class: "bowler" }, el("span", {}, bowler.name), el("b", {}, `${bowler.wickets}/${bowler.runs}`))] : []));
  for (const name of $("crease").querySelectorAll("li > span:first-child")) { // "V Gupta" where "Vihaan Gupta" has no room
    if (name.scrollWidth > name.clientWidth) name.textContent = name.textContent.replace(/^(\w)\w+/, "$1");
  }
}

export const chip = (ball) => el("span", { class: `chip ${ballKind(ball)}`, "aria-hidden": "true" }, symbol(ball));

function drawOver() {
  const last = over.at(-1);
  $("over-label").textContent = last ? `Over ${last.over + 1}` : "This over";
  $("this-over").replaceChildren(...over.map((ball) => el("li", { "aria-label": words(ball) }, chip(ball))));
}

export function words(ball) {
  if (ball.wicket) return "wicket";
  if (ball.extra) return ball.extra === "wide" ? "wide" : "no-ball";
  return { 0: "no run", 4: "four", 6: "six" }[ball.bat_runs] ?? plural(ball.bat_runs, "run");
}

function drawMini(card, score) {
  const short = match.info.teams.find((team) => team.name === card.team)?.short ?? card.team;
  document.title = `${short} ${score} (${card.overs}) Krikbuzz Live`; // so the score can be followed from another tab
  $("mini").replaceChildren(el("b", {}, `${short} ${score}`), el("span", {}, `${card.overs} overs`),
    el("span", { class: "mini-need" }, card.target && !card.complete ? `need ${chase(card).need} off ${chase(card).left}` : ""));
}

const STATES = {
  loading: "Loading the match", waking: "Waking up the server. This can take a minute.",
  reconnecting: "Connection lost. Reconnecting", offline: "You're offline",
};

function drawStatus() {
  const { state, savedAt } = match, live = state === "live";
  $("status").dataset.state = state;
  $("status").textContent = live ? "Live" : STATES[state];
  if (!live) document.title = "Krikbuzz Live"; // no old score in the tab
  const old = !live && savedAt && match.info;
  $("notice").hidden = !old;
  $("notice").textContent = old ? `Showing the score as of ${clock(savedAt)}. It updates by itself when you're back.` : "";
}

// One big word for the moments people cheer.
function shout(ball) {
  const word = ball.wicket ? "Out!" : { 4: "Four!", 6: "Six!" }[ball.extra ? 0 : ball.bat_runs];
  if (!word || document.hidden) return;
  $("shout").textContent = word;
  cheer = $("shout").animate(calm.matches
    ? [{ opacity: 1 }, { opacity: 1, offset: 0.9 }, { opacity: 0 }]
    : [{ opacity: 0, transform: "scale(.7)" }, { opacity: 1, transform: "none", offset: 0.12 },
       { opacity: 1, transform: "none", offset: 0.75 }, { opacity: 0, transform: "none" }],
    { duration: 1700, easing: "ease-out" });
}

// Every ball would be too much to listen to, so only the big ones and the end of each over.
function speakToScreenReaders(ball) {
  const { batting_team: team, runs, wickets } = ball.scoreboard;
  if (ball.wicket) announce(`Wicket. ${ball.batter} is out to ${ball.bowler}. ${team} ${runs} for ${wickets}.`);
  else if (ball.over_finished) announce(`End of over ${ball.over + 1}. ${team} ${runs} for ${wickets}.`);
  else if (ball.bat_runs >= 4) announce(`${ball.bat_runs === 4 ? "Four" : "Six"} by ${ball.batter}. ${runs} for ${wickets}.`);
}
