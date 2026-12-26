// Ball-by-ball commentary, newest first, with the innings summary on top.

import { match, on } from "./match.js";
import { chip, words } from "./hero.js";
import { $, el, plural } from "./dom.js";

const ROWS = 90;
const onlyKey = () => $("key-only").checked;
const isKey = (ball) => ball.wicket || ball.bat_runs >= 4;

export function startFeed() {
  on("reset", () => $("feed").replaceChildren());
  on("ball", ({ ball }) => add(ball));
  on("summary", drawSummary);
  $("key-only").addEventListener("change", () => {
    $("feed").replaceChildren();
    match.balls.forEach(add);
    if (!$("feed").children.length) {
      $("feed").append(el("li", { class: "empty" }, "No wickets or boundaries in the last few overs."));
    }
  });
}

function add(ball) {
  if (onlyKey() && !isKey(ball)) return;
  const feed = $("feed");
  feed.querySelector(".empty")?.remove();
  feed.prepend(row(ball));
  if (ball.over_finished && !onlyKey()) feed.prepend(endOfOver(ball));
  while (feed.children.length > ROWS) feed.lastChild.remove();
}

function row(ball) {
  const { commentary, moment = "" } = ball; // a moment, such as "That's 50 for Shah", is the end of the commentary
  return el("li", { id: `ball-${ball.seq}`, class: ball.wicket ? "wicket" : null },
    el("span", { class: "when" }, `${ball.over}.${ball.ball}`), chip(ball),
    el("p", {}, el("span", { class: "sr-only" }, `${words(ball)}. `),
      commentary.slice(0, commentary.length - moment.length).trim(), "\u00a0", // keeps the tag on the last word's line
      ball.commentary_source !== "fallback" && el("small", { title: "The words are by AI. Every name and number comes from the ball data." }, "AI"),
      moment && el("b", {}, ` ${moment}`)));
}

function endOfOver(ball) {
  const { batting_team: team, runs, wickets } = ball.scoreboard;
  const short = match.info.teams.find((item) => item.name === team)?.short ?? team;
  return el("li", { class: "over-end" }, el("b", {}, `End of over ${ball.over + 1}`),
    el("span", {}, plural(ball.over_runs, "run")), el("span", {}, `${short} ${runs}/${wickets}`));
}

const PICKED_BY_AI = "Highlights picked by AI. Every number comes from the ball data.";

function drawSummary(last) {
  $("summary").replaceChildren(...(last ? [el("article", { class: "summary" },
    el("h3", {}, `Last innings: ${match.info.teams[last.innings - 1].name}`), // the first team in the list always bats first
    el("ul", {}, ...last.summary.map((text) => el("li", {}, text))),
    el("small", {}, last.summary_source === "fallback" ? "From the ball data." : PICKED_BY_AI))] : []));
}
